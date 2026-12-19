"""Unit tests for audio envelope, video encoding, and TelepresenceBridge mode routing."""

import time
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
import pytest

from telepresence.audio_meter import LipSyncEnvelope
from telepresence.controller import TelepresenceBridge
from telepresence.protocol import DeviceState, DisplayMode, Expression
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

    def send_video_frame(self, jpg: bytes) -> bool:
        self.video_frames.append(jpg)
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
        normal_bgr = cv2.imdecode(np.frombuffer(dev.video_frames[-1], dtype=np.uint8), cv2.IMREAD_COLOR)
        assert normal_bgr is not None
        assert normal_bgr.shape == (240, 320, 3)
        normal_std = float(normal_bgr[0:10, 0:10].std())

        # 3. VIDEO_PRIVACY mode: sends 10x10 block-averaged VIDEO_FRAME, stops LIP_SYNC
        dev._state.display_mode = DisplayMode.VIDEO_PRIVACY
        time.sleep(0.22)
        assert bridge.privacy_video_tx_count >= 2
        assert len(dev.lip_sync_calls) == lip_count_after_face
        priv_bgr = cv2.imdecode(np.frombuffer(dev.video_frames[-1], dtype=np.uint8), cv2.IMREAD_COLOR)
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
