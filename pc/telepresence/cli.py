"""Unified CLI for Stack-chan Telepresence System (Stage 1 local & Stage 2 Discord)."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

from .audio_meter import SystemAudioMeter
from .controller import TelepresenceBridge
from .device import StackchanDevice, find_stackchan_port
from .local_gui import run_local_gui
from .protocol import ACTIVE_EXPRESSIONS, DisplayMode, Expression
from .select_region import select_screen_region_interactive
from .video_source import CaptureRegion, ScreenRegionSource, TestCardSource, VideoSource, WebcamSource
from .virtual_cam import VirtualCameraOutput

logger = logging.getLogger("telepresence")


def _make_video_source(kind: str, region_file: str) -> VideoSource:
    if kind == "screen":
        reg = CaptureRegion.load(region_file)
        return ScreenRegionSource(region=reg)
    if kind == "webcam":
        cam = WebcamSource(0)
        if cam.ok:
            return cam
        cam.close()
        logger.warning("Webcam failed to open; falling back to testcard")
    return TestCardSource()


def cmd_probe(args: argparse.Namespace) -> int:
    port = args.port or find_stackchan_port()
    if not port:
        print("ERROR: No ESP32-S3 / Stack-chan COM port detected.")
        return 1
    print(f"Connecting to {port}...")
    dev = StackchanDevice(port=port, auto_reconnect=False)
    logs: list[str] = []
    dev.on_log = lambda msg: logs.append(msg)
    dev.start()
    try:
        st = dev.wait_for_state(timeout=3.0)
        rtt = dev.ping(timeout=1.5)
        if st is None:
            print("ERROR: Timed out waiting for STATE from CoreS3.")
            return 2
        print("OK: Handshake succeeded!")
        print(f"  Port         : {dev.port}")
        print(f"  Ping RTT     : {f'{rtt:.1f} ms' if rtt is not None else 'timeout'}")
        print(f"  Board Kind   : {st.board_kind.name}")
        print(f"  Display Mode : {st.display_mode.name}")
        print(f"  Camera OK    : {st.camera_ok} (enabled={st.camera_enabled})")
        print(f"  Servo OK     : {st.servo_ok}")
        print(
            f"  Servo Angles : yaw={st.yaw_deg:+.1f} [{st.yaw_min_deg}..{st.yaw_max_deg}], "
            f"pitch={st.pitch_deg:+.1f} [{st.pitch_min_deg}..{st.pitch_max_deg}]"
        )
        print(f"  Battery      : {st.battery_pct}%")
        print(f"  CRC Errors   : {dev.crc_errors}")
        if logs:
            print("  Recent FW Logs:")
            for line in logs[-10:]:
                print(f"    {line}")
        return 0
    finally:
        dev.stop()


def cmd_verify_stage1(args: argparse.Namespace) -> int:
    """Automated Stage 1 hardware verification script against USB-connected CoreS3."""
    port = args.port or find_stackchan_port()
    if not port:
        print("ERROR: No Stack-chan COM port detected.")
        return 1

    print(f"=== Stage 1 Hardware Verification ({port}) ===")
    dev = StackchanDevice(port=port, auto_reconnect=False)
    fw_logs: list[str] = []
    mode_events: list[tuple[DisplayMode, int]] = []
    dev.on_log = lambda s: fw_logs.append(s)

    audio = SystemAudioMeter()
    audio.synthetic = True
    vid_src = TestCardSource()
    vcam = VirtualCameraOutput(enabled=args.virtual_cam)
    bridge = TelepresenceBridge(
        device=dev,
        audio_meter=audio,
        video_source=vid_src,
        virtual_cam=vcam,
        camera_fps=args.camera_fps,
        camera_quality=args.camera_quality,
        privacy_block_size=args.privacy_block_size,
    )
    bridge.on_mode_changed = lambda m, s: mode_events.append((m, s))

    try:
        bridge.start(enable_camera=True)
        st = dev.wait_for_state(timeout=3.0)
        if st is None:
            print("FAIL: No STATE received on HELLO.")
            return 2

        rtt = dev.ping(timeout=1.5)
        print(
            f"[1/7] Handshake & Ping: board={st.board_kind.name}, rtt={rtt:.1f}ms, "
            f"cam_ok={st.camera_ok}, servo_ok={st.servo_ok}, "
            f"limits=yaw[{st.yaw_min_deg}..{st.yaw_max_deg}] pitch[{st.pitch_min_deg}..{st.pitch_max_deg}]"
        )

        # 2. Safe small-angle servo sweep
        print("[2/7] Servo test (safe small offsets: +10/-10 yaw, +8/-5 pitch, home)...")
        for yaw, pitch in [(10.0, 0.0), (-10.0, 0.0), (0.0, 8.0), (0.0, -5.0), (0.0, 0.0)]:
            dev.move_absolute(yaw, pitch, speed=200)
            time.sleep(0.55)
        st_after = dev.wait_for_state(timeout=2.0)
        print(f"      Final servo state: yaw={st_after.yaw_deg:+.1f}, pitch={st_after.pitch_deg:+.1f}")

        # 3. Camera capture check
        print("[3/7] Camera streaming check (3.0s)...")
        t0 = time.monotonic()
        start_frames = bridge.cam_frame_count
        while time.monotonic() - t0 < 3.0:
            time.sleep(0.1)
        got_frames = bridge.cam_frame_count - start_frames
        cam_bgr = bridge.get_latest_camera_bgr()
        cam_shape = cam_bgr.shape if cam_bgr is not None else None
        print(f"      Received {got_frames} JPEG frames in 3.0s (~{got_frames/3.0:.1f} fps), shape={cam_shape}")
        if args.save_snapshot and bridge.get_latest_camera_jpeg():
            snap_path = Path(args.save_snapshot)
            snap_path.parent.mkdir(parents=True, exist_ok=True)
            snap_path.write_bytes(bridge.get_latest_camera_jpeg())
            print(f"      Saved camera snapshot to {snap_path}")

        # 4. Face mode lip-sync + all 6 expressions + M5_BASE rainbow LED bar check
        print("[4/7] Face mode + synthetic lip-sync + 6 expressions + LED rainbow check...")
        dev.set_mode(DisplayMode.FACE)
        bridge.set_led_rainbow(True)
        for expr in ACTIVE_EXPRESSIONS:
            bridge.set_expression(expr)
            time.sleep(0.45)
        bridge.set_led_rainbow(False)
        bridge.set_expression(Expression.NEUTRAL)
        time.sleep(0.3)
        print(
            f"      Mode now: {dev.state.display_mode.name}, "
            f"tested={','.join(e.name for e in ACTIVE_EXPRESSIONS)}, "
            f"led_rainbow=ON->OFF, last_mouth={bridge.last_mouth_level:.2f}"
        )

        # 5. Video mode (normal) JPEG streaming check
        print("[5/7] Video mode (normal) + TestCard JPEG streaming check (2.0s)...")
        tx_before = bridge.video_tx_count
        dev.set_mode(DisplayMode.VIDEO)
        time.sleep(2.0)
        tx_sent = bridge.video_tx_count - tx_before
        print(f"      Mode now: {dev.state.display_mode.name}, sent {tx_sent} normal video frames")

        # 6. Video mode (privacy mosaic) JPEG streaming check
        print(f"[6/7] VideoPrivacy mode ({args.privacy_block_size}px block-average) check (2.0s)...")
        priv_before = bridge.privacy_video_tx_count
        dev.set_mode(DisplayMode.VIDEO_PRIVACY)
        time.sleep(2.0)
        priv_sent = bridge.privacy_video_tx_count - priv_before
        print(f"      Mode now: {dev.state.display_mode.name}, sent {priv_sent} privacy mosaic frames")
        if args.save_privacy_snapshot:
            sample_jpg = vid_src.grab_jpeg(quality=62, privacy_block_size=args.privacy_block_size)
            if sample_jpg:
                p_path = Path(args.save_privacy_snapshot)
                p_path.parent.mkdir(parents=True, exist_ok=True)
                p_path.write_bytes(sample_jpg)
                print(f"      Saved privacy mosaic sample JPEG ({len(sample_jpg)} B) to {p_path}")

        # Return cleanly to Face mode + brief Dopagaki Dance smoke test (0.5s ON -> OFF)
        dev.set_mode(DisplayMode.FACE)
        time.sleep(0.25)
        bridge.set_dance(True, sound=False)
        time.sleep(0.5)
        bridge.set_dance(False, sound=False)
        time.sleep(0.45)

        # 7. Summary
        print(
            f"[7/7] Summary: crc_errors={dev.crc_errors}, mode_events={len(mode_events)}, "
            f"dance=ON->OFF, fw_logs={len(fw_logs)}"
        )
        if fw_logs:
            print("      FW logs captured:")
            for line in fw_logs[:10]:
                print(f"        {line}")
        return 0
    finally:
        bridge.stop()


def cmd_local(args: argparse.Namespace) -> int:
    # Keep port=None when not explicitly pinned so auto-reconnect re-detects new COM numbers.
    port = (args.port or "").strip() or None
    dev = StackchanDevice(port=port, auto_reconnect=True)
    audio = SystemAudioMeter()
    audio.synthetic = args.synthetic_audio
    vid_src = _make_video_source(args.video_source, args.region_file)
    vcam = VirtualCameraOutput(enabled=args.virtual_cam)
    bridge = TelepresenceBridge(
        device=dev,
        audio_meter=audio,
        video_source=vid_src,
        virtual_cam=vcam,
        camera_fps=args.camera_fps,
        camera_quality=args.camera_quality,
        privacy_block_size=args.privacy_block_size,
    )
    bridge.start(enable_camera=True)
    try:
        run_local_gui(
            bridge,
            step_deg=args.step_deg,
            pitch_step_deg=args.pitch_step_deg,
            region_file=args.region_file,
        )
    finally:
        bridge.stop()
    return 0


def cmd_discord(args: argparse.Namespace) -> int:
    load_dotenv(args.env_file)
    token = args.token or os.getenv("DISCORD_BOT_TOKEN", "").strip()
    if not token or token == "your_discord_bot_token_here":
        print("ERROR: DISCORD_BOT_TOKEN is not set. Configure pc/.env or pass --token.")
        return 1

    ch_env = os.getenv("DISCORD_CHANNEL_ID", "").strip()
    role_env = os.getenv("DISCORD_ALLOWED_ROLE_ID", "").strip()
    allowed_channel = args.channel_id or (int(ch_env) if ch_env.isdigit() else None)
    allowed_role = args.role_id or (int(role_env) if role_env.isdigit() else None)

    # Keep port=None when neither --port nor SERIAL_PORT is set so hot-swapping USB
    # cables/ports re-detects the new COM number automatically on reconnect.
    port = (args.port or "").strip() or os.getenv("SERIAL_PORT", "").strip() or None
    region_file = args.region_file or os.getenv("CAPTURE_REGION_FILE", "capture_region.json")
    enable_vcam = args.virtual_cam and (os.getenv("ENABLE_VIRTUAL_CAM", "1") != "0")
    cam_fps = int(os.getenv("CAMERA_FPS", str(args.camera_fps)))
    cam_quality = int(os.getenv("CAMERA_QUALITY", str(args.camera_quality)))
    privacy_block = (
        args.privacy_block_size
        if args.privacy_block_size is not None
        else int(os.getenv("PRIVACY_BLOCK_SIZE", "10"))
    )

    from .discord_bot import create_discord_bot

    dev = StackchanDevice(port=port, auto_reconnect=True)
    audio = SystemAudioMeter()
    vid_src = _make_video_source(args.video_source, region_file)
    vcam = VirtualCameraOutput(enabled=enable_vcam)
    bridge = TelepresenceBridge(
        device=dev,
        audio_meter=audio,
        video_source=vid_src,
        virtual_cam=vcam,
        camera_fps=cam_fps,
        camera_quality=cam_quality,
        privacy_block_size=privacy_block,
    )
    bridge.start(enable_camera=True)
    bot = create_discord_bot(
        bridge, allowed_channel_id=allowed_channel, allowed_role_id=allowed_role
    )
    try:
        bot.run(token)
    finally:
        bridge.stop()
    return 0


def cmd_select_region(args: argparse.Namespace) -> int:
    reg = select_screen_region_interactive(save_path=args.output, monitor_index=args.monitor)
    if reg is None:
        print("Selection cancelled.")
        return 1
    print(f"Saved region to {args.output}: {reg}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="telepresence", description="Stack-chan Telepresence CLI")
    p.add_argument("--debug", action="store_true", help="Enable debug logging")
    sub = p.add_subparsers(dest="command", required=True)

    p_probe = sub.add_parser("probe", help="Handshake and query CoreS3 hardware status")
    p_probe.add_argument("--port", default=None, help="Serial port (default: auto-detect)")
    p_probe.set_defaults(func=cmd_probe)

    p_ver = sub.add_parser("verify-stage1", help="Run automated Stage 1 hardware verification")
    p_ver.add_argument("--port", default=None)
    p_ver.add_argument("--camera-fps", type=int, default=8)
    p_ver.add_argument("--camera-quality", type=int, default=70)
    p_ver.add_argument("--privacy-block-size", type=int, default=10)
    p_ver.add_argument("--virtual-cam", action="store_true", default=False)
    p_ver.add_argument("--save-snapshot", default=None, help="Optional path to save captured JPEG")
    p_ver.add_argument(
        "--save-privacy-snapshot",
        default=None,
        help="Optional path to save privacy-mosaic sample JPEG",
    )
    p_ver.set_defaults(func=cmd_verify_stage1)

    p_loc = sub.add_parser("local", help="Run Stage 1 interactive local verification GUI")
    p_loc.add_argument("--port", default=None)
    p_loc.add_argument("--video-source", choices=["testcard", "screen", "webcam"], default="testcard")
    p_loc.add_argument("--region-file", default="capture_region.json")
    p_loc.add_argument("--step-deg", type=float, default=15.0)
    p_loc.add_argument("--pitch-step-deg", type=float, default=10.0)
    p_loc.add_argument("--camera-fps", type=int, default=8)
    p_loc.add_argument("--camera-quality", type=int, default=70)
    p_loc.add_argument("--privacy-block-size", type=int, default=10)
    p_loc.add_argument("--synthetic-audio", action="store_true", default=False)
    p_loc.add_argument("--virtual-cam", action="store_true", default=True)
    p_loc.add_argument("--no-virtual-cam", dest="virtual_cam", action="store_false")
    p_loc.set_defaults(func=cmd_local)

    p_bot = sub.add_parser("discord", help="Run Stage 2 Discord Bot + Telepresence Bridge")
    p_bot.add_argument("--env-file", default=".env")
    p_bot.add_argument("--token", default=None)
    p_bot.add_argument("--channel-id", type=int, default=None)
    p_bot.add_argument("--role-id", type=int, default=None)
    p_bot.add_argument("--port", default=None)
    p_bot.add_argument("--video-source", choices=["screen", "testcard", "webcam"], default="screen")
    p_bot.add_argument("--region-file", default=None)
    p_bot.add_argument("--camera-fps", type=int, default=8)
    p_bot.add_argument("--camera-quality", type=int, default=70)
    p_bot.add_argument("--privacy-block-size", type=int, default=None)
    p_bot.add_argument("--no-virtual-cam", dest="virtual_cam", action="store_false", default=True)
    p_bot.set_defaults(func=cmd_discord)

    p_sel = sub.add_parser("select-region", help="Select screen region for remote video capture")
    p_sel.add_argument("--output", default="capture_region.json")
    p_sel.add_argument("--monitor", type=int, default=1)
    p_sel.set_defaults(func=cmd_select_region)

    return p


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
