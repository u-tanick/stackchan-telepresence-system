"""Core TelepresenceBridge orchestrating USB device, audio lip-sync, video streaming, and virtual cam."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional

import cv2
import numpy as np

from .audio_meter import SystemAudioMeter
from .device import StackchanDevice
from .protocol import (
    DEFAULT_LED_BRIGHTNESS,
    DEFAULT_VOLUME_LEVEL,
    VOLUME_LEVEL_VALUES,
    DeviceState,
    DisplayMode,
    Expression,
    LedMode,
    VolumeLevel,
)
from .video_source import TestCardSource, VideoSource
from .virtual_cam import VirtualCameraOutput

logger = logging.getLogger(__name__)


class TelepresenceBridge:
    """Bridges CoreS3 with PC audio, remote video capture, virtual camera, and remote UIs."""

    def __init__(
        self,
        device: StackchanDevice,
        audio_meter: Optional[SystemAudioMeter] = None,
        video_source: Optional[VideoSource] = None,
        virtual_cam: Optional[VirtualCameraOutput] = None,
        camera_fps: int = 8,
        camera_quality: int = 70,
        video_fps: int = 8,
        video_quality: int = 62,
        lip_sync_hz: int = 20,
        privacy_block_size: int = 10,
    ) -> None:
        self.device = device
        self.audio_meter = audio_meter
        self.video_source: VideoSource = video_source or TestCardSource()
        self.virtual_cam = virtual_cam
        self.camera_fps = camera_fps
        self.camera_quality = camera_quality
        self.video_fps = video_fps
        self.video_quality = video_quality
        self.lip_sync_hz = lip_sync_hz
        self.privacy_block_size = max(2, int(privacy_block_size))

        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._frame_lock = threading.Lock()
        self._latest_cam_bgr: Optional[np.ndarray] = None
        self._latest_cam_jpeg: Optional[bytes] = None
        self._cam_frame_count = 0
        self._cam_fps_estimate = 0.0
        self._cam_fps_window_start = time.monotonic()
        self._cam_fps_window_frames = 0
        self._expression = Expression.NEUTRAL
        self._led_rainbow = False
        self._led_brightness = DEFAULT_LED_BRIGHTNESS
        self._dance_active = False
        self._dance_sound = True
        self._last_dance_cmd_ts = 0.0
        self._volume_level = DEFAULT_VOLUME_LEVEL
        self._camera_wanted = False
        self._last_mouth_level = 0.0
        self._video_tx_count = 0
        self._privacy_video_tx_count = 0

        self.on_mode_changed: Optional[Callable[[DisplayMode, int], None]] = None
        self.on_extra_changed: Optional[Callable[[str], None]] = None

        self.device.on_camera_frame = self._on_camera_frame
        self.device.on_mode_changed = self._on_mode_changed
        self.device.on_connected = self._on_device_connected
        self.device.on_state = self._on_device_state

    @property
    def state(self) -> DeviceState:
        return self.device.state

    @property
    def cam_frame_count(self) -> int:
        return self._cam_frame_count

    @property
    def cam_fps(self) -> float:
        return self._cam_fps_estimate

    @property
    def last_mouth_level(self) -> float:
        return self._last_mouth_level

    @property
    def video_tx_count(self) -> int:
        return self._video_tx_count

    @property
    def privacy_video_tx_count(self) -> int:
        return self._privacy_video_tx_count

    def set_video_source(self, source: VideoSource) -> None:
        old = self.video_source
        self.video_source = source
        if old is not None and old is not source:
            try:
                old.close()
            except Exception:
                pass

    @property
    def expression(self) -> Expression:
        return self._expression

    def set_expression(self, expr: Expression) -> None:
        self._expression = expr
        if self.device.connected:
            self.device.send_expression_popup(expr)

    @property
    def led_rainbow(self) -> bool:
        return self._led_rainbow

    def set_led_rainbow(
        self, enabled: bool, brightness: Optional[int] = None
    ) -> bool:
        self._led_rainbow = bool(enabled)
        if brightness is not None:
            self._led_brightness = max(0, min(255, int(brightness)))
        mode = LedMode.RAINBOW if self._led_rainbow else LedMode.OFF
        return self.device.set_led(mode, self._led_brightness)

    @property
    def dance_active(self) -> bool:
        return self._dance_active

    def set_dance(self, enabled: bool, sound: bool = True) -> bool:
        self._dance_active = bool(enabled)
        self._dance_sound = bool(sound)
        self._last_dance_cmd_ts = time.monotonic()
        return self.device.set_dance(self._dance_active, sound=self._dance_sound)

    @property
    def volume_level(self) -> VolumeLevel:
        return self._volume_level

    def set_volume_level(self, level: VolumeLevel, play_sample: bool = True) -> bool:
        self._volume_level = VolumeLevel(level)
        vol_u8 = VOLUME_LEVEL_VALUES[self._volume_level]
        return self.device.set_volume(vol_u8, play_sample=play_sample and vol_u8 > 0)

    def get_latest_camera_bgr(self) -> Optional[np.ndarray]:
        with self._frame_lock:
            return None if self._latest_cam_bgr is None else self._latest_cam_bgr.copy()

    def get_latest_camera_jpeg(self) -> Optional[bytes]:
        with self._frame_lock:
            return self._latest_cam_jpeg

    def start(self, enable_camera: bool = True) -> None:
        if self._running:
            return
        self._running = True
        self._camera_wanted = bool(enable_camera)
        self.device.start()
        # Synchronize initial state & enable camera streaming
        st = self.device.wait_for_state(timeout=2.5)
        if st is not None:
            logger.info(
                "Synced with CoreS3: board=%s mode=%s cam_ok=%s servo_ok=%s yaw=%.1f pitch=%.1f",
                st.board_kind.name,
                st.display_mode.name,
                st.camera_ok,
                st.servo_ok,
                st.yaw_deg,
                st.pitch_deg,
            )
        if enable_camera:
            self.device.set_camera(True, fps_max=self.camera_fps, quality=self.camera_quality)

        self._thread = threading.Thread(target=self._upstream_loop, name="tp-upstream", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        if self.device.connected:
            if self._dance_active:
                self._dance_active = False
                self.device.set_dance(False, sound=False)
            if self._led_rainbow:
                self._led_rainbow = False
                self.device.set_led(LedMode.OFF, 0)
            self.device.set_camera(False)
        self.device.stop()
        if self.video_source is not None:
            self.video_source.close()
        if self.audio_meter is not None:
            self.audio_meter.close()
        if self.virtual_cam is not None:
            self.virtual_cam.close()

    def _on_camera_frame(self, width: int, height: int, jpeg_bytes: bytes) -> None:
        arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
        bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if bgr is None:
            return
        with self._frame_lock:
            self._latest_cam_bgr = bgr
            self._latest_cam_jpeg = jpeg_bytes
            self._cam_frame_count += 1
            self._cam_fps_window_frames += 1
            now = time.monotonic()
            dt = now - self._cam_fps_window_start
            if dt >= 1.0:
                self._cam_fps_estimate = self._cam_fps_window_frames / dt
                self._cam_fps_window_frames = 0
                self._cam_fps_window_start = now

        if self.virtual_cam is not None and self.virtual_cam.active:
            self.virtual_cam.send_bgr(bgr)

    def _on_device_connected(self) -> None:
        """Re-sync state safely after a serial reconnect.

        Never auto-resume dance on reconnect: force dance OFF so a transient USB drop
        or a CoreS3 tap-to-stop can never restart dancing unexpectedly.
        """
        if not self._running:
            return
        was_dancing = self._dance_active
        self._dance_active = False
        self._last_dance_cmd_ts = time.monotonic()
        self.device.set_dance(False, sound=False)
        self.device.set_volume(
            VOLUME_LEVEL_VALUES[self._volume_level], play_sample=False
        )
        mode = LedMode.RAINBOW if self._led_rainbow else LedMode.OFF
        self.device.set_led(mode, self._led_brightness)
        if self._camera_wanted:
            self.device.set_camera(
                True, fps_max=self.camera_fps, quality=self.camera_quality
            )
        if was_dancing and self.on_extra_changed is not None:
            try:
                self.on_extra_changed("USB再接続でダンス停止")
            except Exception as exc:
                logger.warning("on_extra_changed callback error: %s", exc)

    def _on_device_state(self, st: DeviceState) -> None:
        """Mirror CoreS3-side dance stops (e.g. screen tap or USB timeout) back to PC/Discord."""
        if (
            self._dance_active
            and not st.dance_active
            and (time.monotonic() - self._last_dance_cmd_ts) >= 0.8
        ):
            self._dance_active = False
            logger.info("CoreS3 reported dance stopped; syncing PC/Discord state to OFF")
            if self.on_extra_changed is not None:
                try:
                    self.on_extra_changed("CoreS3 タップ停止")
                except Exception as exc:
                    logger.warning("on_extra_changed callback error: %s", exc)

    def _on_mode_changed(self, mode: DisplayMode, source: int) -> None:
        src_name = "CoreS3 touch menu" if source == 0 else "PC command"
        logger.info("Display mode changed -> %s (source: %s)", mode.name, src_name)
        if self.on_mode_changed is not None:
            self.on_mode_changed(mode, source)

    def _upstream_loop(self) -> None:
        """Mode-aware upstream pump: LIP_SYNC in Face mode, VIDEO_FRAME in Video / Privacy modes."""
        last_lip = 0.0
        last_vid = 0.0
        lip_period = 1.0 / max(1, self.lip_sync_hz)
        vid_period = 1.0 / max(1, self.video_fps)

        while self._running:
            if not self.device.connected:
                time.sleep(0.1)
                continue

            now = time.monotonic()
            mode = self.device.state.display_mode

            if mode == DisplayMode.FACE:
                if now - last_lip >= lip_period:
                    last_lip = now
                    level = self.audio_meter.read_level() if self.audio_meter is not None else 0.0
                    self._last_mouth_level = level
                    self.device.send_lip_sync(level, self._expression)
                time.sleep(0.01)
            else:
                if now - last_vid >= vid_period:
                    last_vid = now
                    src = self.video_source
                    if src is not None:
                        block_sz = (
                            self.privacy_block_size
                            if mode == DisplayMode.VIDEO_PRIVACY
                            else 0
                        )
                        jpg = src.grab_jpeg(
                            quality=self.video_quality, privacy_block_size=block_sz
                        )
                        if jpg:
                            is_privacy = mode == DisplayMode.VIDEO_PRIVACY
                            if self.device.send_video_frame(jpg, privacy=is_privacy):
                                self._video_tx_count += 1
                                if is_privacy:
                                    self._privacy_video_tx_count += 1
                time.sleep(0.015)
