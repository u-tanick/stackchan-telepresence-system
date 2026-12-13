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
from telepresence.video_source import CaptureRegion, TestCardSource, encode_bgr_to_jpeg, resize_letterbox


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


def test_bridge_mode_aware_bandwidth_switching():
    dev = FakeDevice()
    audio = FakeAudio(0.8)
    bridge = TelepresenceBridge(
        device=dev,
        audio_meter=audio,
        video_source=TestCardSource(),
        lip_sync_hz=30,
        video_fps=20,
    )
    bridge.start(enable_camera=True)
    try:
        # In FACE mode: sends LIP_SYNC, NOT VIDEO_FRAME
        time.sleep(0.18)
        assert len(dev.lip_sync_calls) >= 2
        assert len(dev.video_frames) == 0

        # Simulate CoreS3 touch long-press switch to VIDEO mode
        dev._state.display_mode = DisplayMode.VIDEO
        lip_count_before = len(dev.lip_sync_calls)
        time.sleep(0.22)
        assert len(dev.video_frames) >= 2
        assert len(dev.lip_sync_calls) == lip_count_before

        # Simulate receiving a CoreS3 camera JPEG frame
        test_jpg = encode_bgr_to_jpeg(np.zeros((240, 320, 3), dtype=np.uint8))
        assert test_jpg is not None
        dev.on_camera_frame(320, 240, test_jpg)
        assert bridge.cam_frame_count == 1
        assert bridge.get_latest_camera_bgr().shape == (240, 320, 3)
    finally:
        bridge.stop()
