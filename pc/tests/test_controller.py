"""Unit tests for audio envelope, video encoding, and TelepresenceBridge mode routing."""

import time
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
import pytest

from telepresence.audio_meter import LipSyncEnvelope
from telepresence.controller import TelepresenceBridge
from telepresence.protocol import (
    ACTIVE_EXPRESSIONS,
    DEFAULT_LED_BRIGHTNESS,
    VOLUME_LEVEL_VALUES,
    DeviceState,
    DisplayMode,
    Expression,
    LedMode,
    VolumeLevel,
)
from telepresence.video_source import (
    CaptureRegion,
    TestCardSource,
    VideoSource,
    encode_bgr_to_jpeg,
    pixelate_block_average,
    resize_letterbox,
)


class FakeDevice:
    def __init__(self) -> None:
        self.port = "FAKE_COM"
        self.connected = True
        self._state = DeviceState(display_mode=DisplayMode.FACE, camera_ok=True, servo_ok=True)
        self.on_state = None
        self.on_mode_changed = None
        self.on_camera_frame = None
        self.on_log = None
        self.lip_sync_calls = []
        self.video_frames = []
        self.camera_ctrl_calls = []
        self.led_calls = []
        self.dance_calls = []
        self.volume_calls = []
        self.expression_popup_calls = []

    @property
    def state(self) -> DeviceState:
        return DeviceState(**self._state.__dict__)

    def start(self) -> None:
        pass

    def stop(self) -> None:
        self.connected = False

    def wait_for_state(self, timeout: float = 1.0) -> Optional[DeviceState]:
        return self.state

    def set_camera(self, enable: bool, fps_max: int = 8, quality: int = 22) -> bool:
        self.camera_ctrl_calls.append((enable, fps_max, quality))
        return True

    def send_lip_sync(self, level: float, expr: Expression = Expression.NEUTRAL) -> bool:
        self.lip_sync_calls.append((level, expr))
        return True

    def send_video_frame(self, jpg: bytes, privacy: bool = False) -> bool:
        self.video_frames.append((jpg, privacy))
        return True

    def set_led(self, mode: LedMode, brightness: int = DEFAULT_LED_BRIGHTNESS) -> bool:
        self.led_calls.append((mode, brightness))
        return True

    def set_dance(self, enabled: bool, sound: bool = True) -> bool:
        self.dance_calls.append((enabled, sound))
        return True

    def set_volume(self, volume: int, play_sample: bool = True) -> bool:
        self.volume_calls.append((volume, play_sample))
        return True

    def send_expression_popup(self, expression: Expression, duration_ms: int = 2600) -> bool:
        self.expression_popup_calls.append((expression, duration_ms))
        return True


class FakeAudio:
    def __init__(self, val: float = 0.7) -> None:
        self.val = val
        self.synthetic = False

    def read_level(self) -> float:
        return self.val

    def close(self) -> None:
        pass


def test_lip_sync_envelope_noise_gate_and_smoothing():
    env = LipSyncEnvelope(noise_floor=0.05, gain=2.0, attack=0.5, release=0.5)
    assert env.update(0.02) == 0.0
    v1 = env.update(0.55)
    assert 0.45 <= v1 <= 0.55
    v2 = env.update(0.0)
    assert v2 < v1


def test_video_letterbox_and_jpeg_encode():
    wide = np.full((100, 400, 3), 200, dtype=np.uint8)
    fitted = resize_letterbox(wide, 320, 240)
    assert fitted.shape == (240, 320, 3)
    # Top and bottom should have letterbox bars (black)
    assert fitted[0, 160].sum() == 0
    assert fitted[120, 160].sum() > 0

    src = TestCardSource()
    jpg = src.grab_jpeg(quality=60)
    assert jpg is not None
    assert jpg[:2] == b"\xff\xd8"
    assert len(jpg) <= 32000


def test_capture_region_save_load(tmp_path: Path):
    p = tmp_path / "region.json"
    reg = CaptureRegion(left=100, top=200, width=640, height=480)
    reg.save(p)
    loaded = CaptureRegion.load(p)
    assert loaded == reg


def test_pixelate_block_average_exact_10x10_and_non_divisible():
    # Build a 240x320 BGR frame with known per-block pixel patterns
    img = np.zeros((240, 320, 3), dtype=np.uint8)
    # Block (0, 0) [0:10, 0:10]: half 0, half 200 -> exact mean = 100
    img[0:5, 0:10] = (0, 20, 40)
    img[5:10, 0:10] = (200, 180, 160)
    # Block (2, 3) [20:30, 30:40]: constant (10, 120, 250)
    img[20:30, 30:40] = (10, 120, 250)

    out = pixelate_block_average(img, block_size=10)
    assert out.shape == (240, 320, 3)
    assert out.dtype == np.uint8
    assert np.all(out[0:10, 0:10] == np.array([100, 100, 100], dtype=np.uint8))
    assert np.all(out[20:30, 30:40] == np.array([10, 120, 250], dtype=np.uint8))
    assert np.all(out[10:20, 10:20] == 0)

    # Non-divisible edge dimensions (25x35 with 10x10 blocks)
    odd = np.zeros((25, 35, 3), dtype=np.uint8)
    odd[20:25, 30:35] = (30, 60, 90)
    odd_out = pixelate_block_average(odd, block_size=10)
    assert odd_out.shape == (25, 35, 3)
    assert np.all(odd_out[20:25, 30:35] == np.array([30, 60, 90], dtype=np.uint8))

    # block_size <= 1 returns unchanged copy
    unchanged = pixelate_block_average(img, block_size=1)
    assert np.array_equal(unchanged, img)


class CheckerboardSource(VideoSource):
    name = "checker"

    def grab_bgr(self) -> Optional[np.ndarray]:
        # High-frequency 1-pixel checkerboard (0 vs 250) -> 10x10 block average becomes flat ~125
        y, x = np.indices((240, 320))
        pat = (((x + y) % 2) * 250).astype(np.uint8)
        return np.stack([pat, pat, pat], axis=-1)


def test_bridge_mode_aware_bandwidth_switching_all_3_modes():
    dev = FakeDevice()
    audio = FakeAudio(0.8)
    bridge = TelepresenceBridge(
        device=dev,
        audio_meter=audio,
        video_source=CheckerboardSource(),
        lip_sync_hz=30,
        video_fps=20,
        privacy_block_size=10,
    )
    bridge.start(enable_camera=True)
    try:
        # 1. FACE mode: sends LIP_SYNC, NOT VIDEO_FRAME
        time.sleep(0.18)
        assert len(dev.lip_sync_calls) >= 2
        assert len(dev.video_frames) == 0

        # 2. VIDEO mode (normal): sends sharp unpixelated VIDEO_FRAME, stops LIP_SYNC
        dev._state.display_mode = DisplayMode.VIDEO
        lip_count_after_face = len(dev.lip_sync_calls)
        time.sleep(0.22)
        assert len(dev.video_frames) >= 2
        assert bridge.privacy_video_tx_count == 0
        assert len(dev.lip_sync_calls) == lip_count_after_face
        normal_jpg, normal_priv = dev.video_frames[-1]
        assert normal_priv is False
        normal_bgr = cv2.imdecode(np.frombuffer(normal_jpg, dtype=np.uint8), cv2.IMREAD_COLOR)
        assert normal_bgr is not None
        assert normal_bgr.shape == (240, 320, 3)
        normal_std = float(normal_bgr[0:10, 0:10].std())

        # 3. VIDEO_PRIVACY mode: sends 10x10 block-averaged VIDEO_FRAME with privacy=True, stops LIP_SYNC
        dev._state.display_mode = DisplayMode.VIDEO_PRIVACY
        time.sleep(0.22)
        assert bridge.privacy_video_tx_count >= 2
        assert len(dev.lip_sync_calls) == lip_count_after_face
        priv_jpg, priv_flag = dev.video_frames[-1]
        assert priv_flag is True
        priv_bgr = cv2.imdecode(np.frombuffer(priv_jpg, dtype=np.uint8), cv2.IMREAD_COLOR)
        assert priv_bgr is not None
        assert priv_bgr.shape == (240, 320, 3)
        priv_std = float(priv_bgr[0:10, 0:10].std())
        # Checkerboard collapses to a uniform ~125 block in privacy mode (near-zero intra-block std)
        assert normal_std > 40.0
        assert priv_std < 3.0
        assert abs(float(priv_bgr[0:10, 0:10].mean()) - 125.0) < 5.0

        # Simulate receiving a CoreS3 camera JPEG frame
        test_jpg = encode_bgr_to_jpeg(np.zeros((240, 320, 3), dtype=np.uint8))
        assert test_jpg is not None
        dev.on_camera_frame(320, 240, test_jpg)
        assert bridge.cam_frame_count == 1
        assert bridge.get_latest_camera_bgr().shape == (240, 320, 3)
    finally:
        bridge.stop()


def test_cores3_touch_mode_changed_switches_testcard_to_pixelated_with_privacy_flag():
    """Regression: CoreS3-originated MSG_MODE_CHANGED (source=0) updates StackchanDevice & pixelates TestCardSource."""
    import struct
    from telepresence.device import StackchanDevice
    from telepresence.protocol import FrameParser, MsgType, VIDEO_FLAG_PRIVACY, encode_frame

    sent_raw: list[bytes] = []

    class LoopbackSerial:
        is_open = True

        def write(self, data: bytes) -> int:
            sent_raw.append(data)
            return len(data)

        def close(self) -> None:
            self.is_open = False

    dev = StackchanDevice(port="TEST", auto_reconnect=False)
    dev._ser = LoopbackSerial()
    dev._connected = True

    bridge = TelepresenceBridge(
        device=dev,
        audio_meter=FakeAudio(0.5),
        video_source=TestCardSource(),
        lip_sync_hz=30,
        video_fps=25,
        privacy_block_size=10,
    )
    # Start upstream loop directly without opening real serial port
    bridge._running = True
    import threading

    t = threading.Thread(target=bridge._upstream_loop, daemon=True)
    t.start()
    try:
        rx_parser = FrameParser()

        # Simulate CoreS3 touch menu switching FACE -> VIDEO (source=0)
        for f in rx_parser.feed(encode_frame(MsgType.MODE_CHANGED, struct.pack("<BB", 1, 0), seq=1)):
            dev._handle_frame(f)
        assert bridge.state.display_mode == DisplayMode.VIDEO
        time.sleep(0.16)

        tx_parser = FrameParser()
        normal_frames = [
            f for chunk in sent_raw for f in tx_parser.feed(chunk) if f.msg_type == MsgType.VIDEO_FRAME
        ]
        assert len(normal_frames) >= 1
        assert normal_frames[-1].flags == 0
        normal_img = cv2.imdecode(np.frombuffer(normal_frames[-1].payload, dtype=np.uint8), cv2.IMREAD_COLOR)

        sent_raw.clear()

        # Simulate CoreS3 touch menu switching VIDEO -> VIDEO_PRIVACY (source=0)
        for f in rx_parser.feed(encode_frame(MsgType.MODE_CHANGED, struct.pack("<BB", 2, 0), seq=2)):
            dev._handle_frame(f)
        assert bridge.state.display_mode == DisplayMode.VIDEO_PRIVACY
        time.sleep(0.16)

        tx_parser2 = FrameParser()
        priv_frames = [
            f for chunk in sent_raw for f in tx_parser2.feed(chunk) if f.msg_type == MsgType.VIDEO_FRAME
        ]
        assert len(priv_frames) >= 1
        assert priv_frames[-1].flags == VIDEO_FLAG_PRIVACY
        priv_img = cv2.imdecode(np.frombuffer(priv_frames[-1].payload, dtype=np.uint8), cv2.IMREAD_COLOR)

        # Verify the "REMOTE VIDEO TEST" text band (y=170..200) is visibly pixelated in VIDEO_PRIVACY vs sharp in VIDEO
        sharp_edges = float(cv2.Laplacian(normal_img[170:200, 20:260], cv2.CV_64F).var())
        mosaic_edges = float(cv2.Laplacian(priv_img[170:200, 20:260], cv2.CV_64F).var())
        assert sharp_edges > mosaic_edges * 3.0
    finally:
        bridge._running = False
        t.join(timeout=2.0)


def test_bridge_sends_all_6_active_expressions_in_face_mode():
    dev = FakeDevice()
    audio = FakeAudio(0.6)
    bridge = TelepresenceBridge(
        device=dev,
        audio_meter=audio,
        video_source=TestCardSource(),
        lip_sync_hz=50,
    )
    bridge.start(enable_camera=False)
    try:
        for expr in ACTIVE_EXPRESSIONS:
            bridge.set_expression(expr)
            assert bridge.expression == expr
            before = len(dev.lip_sync_calls)
            deadline = time.monotonic() + 0.3
            while len(dev.lip_sync_calls) == before and time.monotonic() < deadline:
                time.sleep(0.01)
            sent_exprs = [e for _, e in dev.lip_sync_calls[before:]]
            assert expr in sent_exprs
    finally:
        bridge.stop()


def test_bridge_set_led_rainbow_and_auto_clear_on_stop():
    dev = FakeDevice()
    bridge = TelepresenceBridge(
        device=dev,
        audio_meter=FakeAudio(0.0),
        video_source=TestCardSource(),
    )
    assert bridge.led_rainbow is False
    assert bridge.set_led_rainbow(True) is True
    assert bridge.led_rainbow is True
    assert dev.led_calls[-1] == (LedMode.RAINBOW, DEFAULT_LED_BRIGHTNESS)

    assert bridge.set_led_rainbow(False) is True
    assert bridge.led_rainbow is False
    assert dev.led_calls[-1] == (LedMode.OFF, DEFAULT_LED_BRIGHTNESS)

    # Turning rainbow ON then stopping bridge clears LEDs cleanly
    bridge.set_led_rainbow(True, brightness=120)
    assert dev.led_calls[-1] == (LedMode.RAINBOW, 120)
    bridge.stop()
    assert bridge.led_rainbow is False
    assert dev.led_calls[-1] == (LedMode.OFF, 0)


def test_bridge_set_dance_and_auto_stop_on_bridge_stop():
    dev = FakeDevice()
    bridge = TelepresenceBridge(
        device=dev,
        audio_meter=FakeAudio(0.0),
        video_source=TestCardSource(),
    )
    assert bridge.dance_active is False
    assert bridge.set_dance(True, sound=True) is True
    assert bridge.dance_active is True
    assert dev.dance_calls[-1] == (True, True)

    assert bridge.set_dance(False, sound=True) is True
    assert bridge.dance_active is False
    assert dev.dance_calls[-1] == (False, True)

    # Turning dance ON then stopping bridge stops dance cleanly
    bridge.set_dance(True, sound=True)
    bridge.stop()
    assert bridge.dance_active is False
    assert dev.dance_calls[-1] == (False, False)


def test_bridge_resyncs_dance_and_led_on_device_reconnect():
    dev = FakeDevice()
    extra_events: list[str] = []
    bridge = TelepresenceBridge(
        device=dev,
        audio_meter=FakeAudio(0.0),
        video_source=TestCardSource(),
    )
    bridge.on_extra_changed = lambda reason: extra_events.append(reason)
    bridge.start(enable_camera=True)
    try:
        # Even if dance was ON before a USB disconnect, reconnect MUST force dance OFF
        # (never auto-restart dance on reconnect) and notify Discord extra panel.
        bridge.set_led_rainbow(True)
        bridge.set_dance(True, sound=True)
        dev.dance_calls.clear()
        dev.led_calls.clear()
        dev.on_connected()
        assert bridge.dance_active is False
        assert dev.dance_calls == [(False, False)]
        assert dev.led_calls == [(LedMode.RAINBOW, DEFAULT_LED_BRIGHTNESS)]
        assert len(extra_events) == 1

        # CoreS3 tap-to-stop reflected via STATE frame syncs dance_active -> False
        bridge.set_dance(True, sound=True)
        bridge._last_dance_cmd_ts -= 1.0  # past 0.8s grace window
        extra_events.clear()
        dev.on_state(DeviceState(dance_active=False))
        assert bridge.dance_active is False
        assert len(extra_events) == 1
    finally:
        bridge.stop()


def test_bridge_volume_presets_and_reconnect_sync():
    dev = FakeDevice()
    bridge = TelepresenceBridge(
        device=dev,
        audio_meter=FakeAudio(0.0),
        video_source=TestCardSource(),
    )
    assert bridge.volume_level == VolumeLevel.MEDIUM
    bridge.start(enable_camera=False)
    try:
        assert bridge.set_volume_level(VolumeLevel.LOW, play_sample=True) is True
        assert bridge.volume_level == VolumeLevel.LOW
        assert dev.volume_calls[-1] == (VOLUME_LEVEL_VALUES[VolumeLevel.LOW], True)

        assert bridge.set_volume_level(VolumeLevel.MUTE, play_sample=True) is True
        assert bridge.volume_level == VolumeLevel.MUTE
        # Mute never requests sample chime
        assert dev.volume_calls[-1] == (0, False)

        assert bridge.set_volume_level(VolumeLevel.HIGH, play_sample=True) is True
        assert dev.volume_calls[-1] == (VOLUME_LEVEL_VALUES[VolumeLevel.HIGH], True)

        # Reconnect re-syncs chosen volume quietly (play_sample=False)
        dev.volume_calls.clear()
        dev.on_connected()
        assert dev.volume_calls == [(VOLUME_LEVEL_VALUES[VolumeLevel.HIGH], False)]
    finally:
        bridge.stop()


def test_bridge_set_expression_triggers_popup_in_video_and_privacy_modes():
    dev = FakeDevice()
    dev._state.display_mode = DisplayMode.VIDEO_PRIVACY
    bridge = TelepresenceBridge(
        device=dev,
        audio_meter=FakeAudio(0.0),
        video_source=TestCardSource(),
    )
    bridge.set_expression(Expression.HAPPY)
    bridge.set_expression(Expression.HAPPY)
    bridge.set_expression(Expression.NEUTRAL)

    assert [e for e, _ in dev.expression_popup_calls] == [
        Expression.HAPPY,
        Expression.HAPPY,
        Expression.NEUTRAL,
    ]
    assert bridge.expression == Expression.NEUTRAL
