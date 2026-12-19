"""Stage 1 local verification & local operator monitor GUI (OpenCV)."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from .controller import TelepresenceBridge
from .protocol import ACTIVE_EXPRESSIONS, DisplayMode, Expression, next_display_mode
from .select_region import select_screen_region_interactive
from .video_source import CaptureRegion, ScreenRegionSource, TestCardSource, WebcamSource

logger = logging.getLogger(__name__)

# OpenCV waitKeyEx codes on Windows for arrow keys
KEY_LEFT = 2424832
KEY_UP = 2490368
KEY_RIGHT = 2555904
KEY_DOWN = 2621440


def run_local_gui(
    bridge: TelepresenceBridge,
    step_deg: float = 15.0,
    pitch_step_deg: float = 10.0,
    region_file: str = "capture_region.json",
) -> None:
    """Interactive OpenCV window showing Stack-chan eye-view + keyboard controls."""
    window_name = "Stack-chan Telepresence - Local Console"
    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(window_name, 720, 580)

    source_modes = ["testcard", "screen", "webcam"]
    cur_src_idx = 0
    if bridge.video_source.name in source_modes:
        cur_src_idx = source_modes.index(bridge.video_source.name)

    expr_list = list(ACTIVE_EXPRESSIONS)
    expr_idx = 0
    if bridge.expression in expr_list:
        expr_idx = expr_list.index(bridge.expression)

    def switch_video_source(name: str) -> None:
        if name == "testcard":
            bridge.set_video_source(TestCardSource())
        elif name == "screen":
            reg = CaptureRegion.load(region_file)
            bridge.set_video_source(ScreenRegionSource(region=reg))
        elif name == "webcam":
            cam = WebcamSource(0)
            if cam.ok:
                bridge.set_video_source(cam)
            else:
                cam.close()
                logger.warning("Webcam unavailable; falling back to testcard")
                bridge.set_video_source(TestCardSource())

    try:
        while True:
            cam = bridge.get_latest_camera_bgr()
            if cam is None:
                frame = np.zeros((480, 640, 3), dtype=np.uint8)
                cv2.putText(
                    frame,
                    "Waiting for CoreS3 camera stream...",
                    (90, 240),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.8,
                    (180, 210, 240),
                    2,
                    cv2.LINE_AA,
                )
            else:
                frame = cv2.resize(cam, (640, 480), interpolation=cv2.INTER_LINEAR)

            st = bridge.state
            hud = np.zeros((110, 640, 3), dtype=np.uint8)
            hud[:] = (24, 28, 36)

            conn_str = f"USB:{bridge.device.port}" if bridge.device.connected else "USB:DISCONNECTED"
            vcam_str = "VCAM:ON" if (bridge.virtual_cam and bridge.virtual_cam.active) else "VCAM:OFF"
            audio_mode = "SYNTH" if (bridge.audio_meter and bridge.audio_meter.synthetic) else "WASAPI"
            mode_str = (
                f"{st.display_mode.name}({bridge.privacy_block_size}px)"
                if st.display_mode == DisplayMode.VIDEO_PRIVACY
                else st.display_mode.name
            )

            led_str = "LED:ON" if bridge.led_rainbow else "LED:OFF"
            dance_str = "DANCE:ON" if bridge.dance_active else "DANCE:OFF"
            line1 = (
                f"{conn_str} | {st.board_kind.name} | Mode:{mode_str} | "
                f"Expr:{bridge.expression.name} | {dance_str}"
            )
            line2 = (
                f"Yaw:{st.yaw_deg:+5.1f} Pitch:{st.pitch_deg:+5.1f} | "
                f"Cam:{bridge.cam_fps:4.1f}fps | {vcam_str} | "
                f"Src:{bridge.video_source.name} | {led_str}"
            )
            line3 = (
                "Keys: Arrows=Move H=Home M=Mode V=VidSrc R=ROI "
                "T=Audio E=Expr L=LED D=Dance P=Snap Q=Quit"
            )

            cv2.putText(hud, line1, (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (120, 230, 170), 1, cv2.LINE_AA)
            cv2.putText(hud, line2, (10, 56), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (220, 230, 245), 1, cv2.LINE_AA)
            cv2.putText(hud, line3, (10, 88), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (160, 180, 210), 1, cv2.LINE_AA)

            combined = np.vstack([frame, hud])
            cv2.imshow(window_name, combined)

            key = cv2.waitKeyEx(33)
            if key == -1:
                continue
            low = key & 0xFF

            if low in (ord("q"), ord("Q"), 27):
                break
            elif key == KEY_LEFT:
                bridge.device.move_relative(-step_deg, 0.0)
            elif key == KEY_RIGHT:
                bridge.device.move_relative(+step_deg, 0.0)
            elif key == KEY_UP:
                bridge.device.move_relative(0.0, +pitch_step_deg)
            elif key == KEY_DOWN:
                bridge.device.move_relative(0.0, -pitch_step_deg)
            elif low in (ord("d"), ord("D")):
                nxt = not bridge.dance_active
                bridge.set_dance(nxt, sound=True)
                logger.info("Dopagaki Dance -> %s", "ON" if nxt else "OFF")
            elif low in (ord("h"), ord("H")):
                bridge.device.go_home()
            elif low in (ord("m"), ord("M")):
                bridge.device.set_mode(next_display_mode(st.display_mode))
            elif low in (ord("v"), ord("V")):
                cur_src_idx = (cur_src_idx + 1) % len(source_modes)
                switch_video_source(source_modes[cur_src_idx])
            elif low in (ord("r"), ord("R")):
                reg = select_screen_region_interactive(save_path=region_file)
                if reg is not None:
                    bridge.set_video_source(ScreenRegionSource(region=reg))
                    cur_src_idx = source_modes.index("screen")
            elif low in (ord("t"), ord("T")):
                if bridge.audio_meter is not None:
                    bridge.audio_meter.synthetic = not bridge.audio_meter.synthetic
                    logger.info("Synthetic audio lip-sync test: %s", bridge.audio_meter.synthetic)
            elif low in (ord("e"), ord("E")):
                expr_idx = (expr_idx + 1) % len(expr_list)
                bridge.set_expression(expr_list[expr_idx])
                logger.info("Expression -> %s", expr_list[expr_idx].name)
            elif low in (ord("l"), ord("L")):
                nxt = not bridge.led_rainbow
                bridge.set_led_rainbow(nxt)
                logger.info("LED rainbow -> %s", "ON" if nxt else "OFF")
            elif low in (ord("p"), ord("P")):
                jpg = bridge.get_latest_camera_jpeg()
                if jpg:
                    out_dir = Path("captures")
                    out_dir.mkdir(exist_ok=True)
                    out_path = out_dir / f"cam_{int(time.time())}.jpg"
                    out_path.write_bytes(jpg)
                    logger.info("Saved camera snapshot -> %s", out_path)
    finally:
        cv2.destroyAllWindows()
