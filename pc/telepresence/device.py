"""USB Serial transport and high-level client for Stack-chan CoreS3."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional

import serial
from serial.tools import list_ports

from .protocol import (
    DEFAULT_EXPRESSION_POPUP_MS,
    DEFAULT_LED_BRIGHTNESS,
    DeviceState,
    DisplayMode,
    Expression,
    Frame,
    FrameParser,
    LedMode,
    MsgType,
    ServoMoveMode,
    VIDEO_FLAG_PRIVACY,
    decode_camera_frame,
    decode_mode_changed,
    decode_state,
    encode_frame,
    payload_beep,
    payload_camera_ctrl,
    payload_dance_ctrl,
    payload_expression_popup,
    payload_hello,
    payload_led_ctrl,
    payload_lip_sync,
    payload_ping,
    payload_servo_config,
    payload_servo_move,
    payload_set_mode,
    payload_volume_ctrl,
)

logger = logging.getLogger(__name__)

ESP32_S3_USB_VID = 0x303A
ESP32_S3_USB_PID = 0x1001


def find_stackchan_port() -> Optional[str]:
    """Auto-detect an ESP32-S3 USB-Serial/JTAG COM port."""
    ports = list(list_ports.comports())
    for p in ports:
        if p.vid == ESP32_S3_USB_VID and p.pid == ESP32_S3_USB_PID:
            return p.device
    for p in ports:
        desc = (p.description or "").lower()
        if "usb serial" in desc or "esp32" in desc or "jtag" in desc:
            return p.device
    return ports[0].device if len(ports) == 1 else None


class StackchanDevice:
    """Thread-safe USB Serial client with background RX and auto-reconnect."""

    def __init__(
        self,
        port: Optional[str] = None,
        baudrate: int = 921600,
        auto_reconnect: bool = True,
    ) -> None:
        normalized_port = port.strip() if isinstance(port, str) and port.strip() else None
        self.requested_port = normalized_port
        self.port: Optional[str] = normalized_port
        self.baudrate = baudrate
        self.auto_reconnect = auto_reconnect

        self._ser: Optional[serial.Serial] = None
        self._tx_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._seq = 0
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._parser = FrameParser()

        self._state = DeviceState()
        self._state_event = threading.Event()
        self._pong_event = threading.Event()
        self._last_pong_ts: int = 0
        self._connected = False
        self._last_rx_time: float = 0.0

        # Callbacks
        self.on_state: Optional[Callable[[DeviceState], None]] = None
        self.on_mode_changed: Optional[Callable[[DisplayMode, int], None]] = None
        self.on_camera_frame: Optional[Callable[[int, int, bytes], None]] = None
        self.on_log: Optional[Callable[[str], None]] = None
        self.on_connected: Optional[Callable[[], None]] = None

    @property
    def connected(self) -> bool:
        return self._connected and self._ser is not None and self._ser.is_open

    @property
    def state(self) -> DeviceState:
        with self._state_lock:
            return DeviceState(**self._state.__dict__)

    @property
    def crc_errors(self) -> int:
        return self._parser.crc_errors

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._open_port()
        self._thread = threading.Thread(target=self._rx_loop, name="stackchan-rx", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self._close_port()

    def wait_for_state(self, timeout: float = 3.0) -> Optional[DeviceState]:
        self._state_event.clear()
        self.send_hello()
        if self._state_event.wait(timeout=timeout):
            return self.state
        return None

    def ping(self, timeout: float = 1.5) -> Optional[float]:
        self._pong_event.clear()
        t0 = time.monotonic()
        ts = int(t0 * 1000) & 0xFFFFFFFF
        if not self._send(MsgType.PING, payload_ping(ts)):
            return None
        if self._pong_event.wait(timeout=timeout):
            return (time.monotonic() - t0) * 1000.0
        return None

    def send_hello(self) -> bool:
        return self._send(MsgType.HELLO, payload_hello(1))

    def move_relative(self, dyaw_deg: float, dpitch_deg: float, speed: int = 220) -> bool:
        return self._send(
            MsgType.SERVO_MOVE,
            payload_servo_move(ServoMoveMode.RELATIVE, dyaw_deg, dpitch_deg, speed),
        )

    def move_absolute(self, yaw_deg: float, pitch_deg: float, speed: int = 220) -> bool:
        return self._send(
            MsgType.SERVO_MOVE,
            payload_servo_move(ServoMoveMode.ABSOLUTE, yaw_deg, pitch_deg, speed),
        )

    def go_home(self, speed: int = 200) -> bool:
        return self._send(
            MsgType.SERVO_MOVE,
            payload_servo_move(ServoMoveMode.HOME, 0.0, 0.0, speed),
        )

    def configure_servo(
        self,
        yaw_min: int = -75,
        yaw_max: int = 75,
        pitch_min: int = -10,
        pitch_max: int = 90,
        yaw_zero: int = 0,
        pitch_zero: int = 0,
        auto_home_sec: int = 0,
    ) -> bool:
        return self._send(
            MsgType.SERVO_CONFIG,
            payload_servo_config(
                yaw_min, yaw_max, pitch_min, pitch_max, yaw_zero, pitch_zero, auto_home_sec
            ),
        )

    def set_mode(self, mode: DisplayMode) -> bool:
        return self._send(MsgType.SET_MODE, payload_set_mode(mode))

    def send_lip_sync(
        self, mouth_level: float, expression: Expression = Expression.NEUTRAL
    ) -> bool:
        return self._send(MsgType.LIP_SYNC, payload_lip_sync(mouth_level, expression))

    def send_video_frame(self, jpeg_bytes: bytes, privacy: bool = False) -> bool:
        flags = VIDEO_FLAG_PRIVACY if privacy else 0
        return self._send(MsgType.VIDEO_FRAME, jpeg_bytes, flags=flags)

    def send_expression_popup(
        self, expression: Expression, duration_ms: int = DEFAULT_EXPRESSION_POPUP_MS
    ) -> bool:
        return self._send(
            MsgType.EXPRESSION_POPUP,
            payload_expression_popup(expression, duration_ms=duration_ms),
        )

    def set_camera(self, enable: bool, fps_max: int = 8, quality: int = 70) -> bool:
        return self._send(MsgType.CAMERA_CTRL, payload_camera_ctrl(enable, fps_max, quality))

    def beep(self, freq_hz: int = 880, duration_ms: int = 100) -> bool:
        return self._send(MsgType.BEEP, payload_beep(freq_hz, duration_ms))

    def set_led(
        self, mode: LedMode, brightness: int = DEFAULT_LED_BRIGHTNESS
    ) -> bool:
        return self._send(MsgType.LED_CTRL, payload_led_ctrl(mode, brightness))

    def set_dance(self, enabled: bool, sound: bool = True) -> bool:
        return self._send(MsgType.DANCE_CTRL, payload_dance_ctrl(enabled, sound=sound))

    def set_volume(self, volume: int, play_sample: bool = True) -> bool:
        return self._send(
            MsgType.VOLUME_CTRL, payload_volume_ctrl(volume, play_sample=play_sample)
        )

    # --- Internal ---

    def _open_port(self) -> bool:
        port = self.requested_port or find_stackchan_port()
        if not port:
            self._connected = False
            return False
        try:
            # Avoid toggling DTR/RTS on open so we don't accidentally reset ESP32-S3
            ser = serial.Serial()
            ser.port = port
            ser.baudrate = self.baudrate
            ser.timeout = 0.05
            ser.write_timeout = 0.25
            ser.dtr = False
            ser.rts = False
            ser.open()
            ser.reset_input_buffer()
            self._ser = ser
            self.port = port
            self._connected = True
            self._parser = FrameParser()
            logger.info("Opened Stack-chan serial port %s", port)
            # Synchronize initial state on connect/reconnect
            self.send_hello()
            if self.on_connected is not None:
                try:
                    self.on_connected()
                except Exception as exc:
                    logger.warning("on_connected callback error: %s", exc)
            return True
        except Exception as exc:
            logger.debug("Failed to open serial port %s: %s", port, exc)
            self._connected = False
            self._ser = None
            return False

    def _close_port(self) -> None:
        self._connected = False
        self.port = self.requested_port
        ser = self._ser
        self._ser = None
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass

    def _send(self, msg_type: MsgType, payload: bytes, flags: int = 0) -> bool:
        with self._tx_lock:
            ser = self._ser
            if ser is None or not ser.is_open:
                return False
            seq = self._seq
            self._seq = (self._seq + 1) & 0xFFFF
            frame = encode_frame(msg_type, payload, seq=seq, flags=flags)
            try:
                ser.write(frame)
                return True
            except Exception as exc:
                logger.warning("Serial write error on %s: %s", self.port, exc)
                self._close_port()
                return False

    def _rx_loop(self) -> None:
        last_keepalive = 0.0
        while self._running:
            if not self.connected:
                if not self.auto_reconnect:
                    time.sleep(0.1)
                    continue
                if not self._open_port():
                    time.sleep(1.0)
                    continue

            ser = self._ser
            if ser is None:
                continue

            try:
                waiting = ser.in_waiting
                chunk = ser.read(max(1, min(waiting, 4096)))
            except Exception as exc:
                logger.warning("Serial read error on %s: %s", self.port, exc)
                self._close_port()
                time.sleep(1.0)
                continue

            if chunk:
                self._last_rx_time = time.monotonic()
                for frame in self._parser.feed(chunk):
                    self._handle_frame(frame)

            # Periodic keepalive ping every 1.5 seconds so firmware's 5s USB-loss failsafe stays fed
            now = time.monotonic()
            if now - last_keepalive >= 1.5:
                last_keepalive = now
                self._send(MsgType.PING, payload_ping(int(now * 1000) & 0xFFFFFFFF))

    def _handle_frame(self, frame: Frame) -> None:
        mtype = frame.msg_type
        if mtype == MsgType.PONG:
            self._pong_event.set()
        elif mtype == MsgType.STATE:
            st = decode_state(frame.payload)
            if st is not None:
                with self._state_lock:
                    self._state = st
                self._state_event.set()
                if self.on_state is not None:
                    self.on_state(st)
        elif mtype == MsgType.MODE_CHANGED:
            res = decode_mode_changed(frame.payload)
            if res is not None:
                mode, src = res
                with self._state_lock:
                    self._state.display_mode = mode
                if self.on_mode_changed is not None:
                    self.on_mode_changed(mode, src)
        elif mtype == MsgType.CAMERA_FRAME:
            res = decode_camera_frame(frame.payload)
            if res is not None and self.on_camera_frame is not None:
                w, h, jpg = res
                self.on_camera_frame(w, h, jpg)
        elif mtype == MsgType.LOG:
            text = frame.payload.decode("utf-8", errors="replace")
            if self.on_log is not None:
                self.on_log(text)
            else:
                logger.debug("[FW] %s", text)
