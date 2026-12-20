"""STP v1 binary framing protocol for PC <-> CoreS3 USB Serial communication."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum
from typing import List, Optional, Tuple

MAGIC = b"STP\x01"
HEADER_LEN = 12  # 4 magic + 1 type + 1 flags + 2 seq + 4 length
CRC_LEN = 2
MAX_PAYLOAD_BYTES = 49152
VIDEO_FLAG_PRIVACY = 0x01


class MsgType(IntEnum):
    # PC -> CoreS3
    PING = 0x01
    HELLO = 0x02
    SERVO_MOVE = 0x10
    SERVO_CONFIG = 0x11
    SET_MODE = 0x20
    LIP_SYNC = 0x21
    VIDEO_FRAME = 0x22
    EXPRESSION_POPUP = 0x23
    CAMERA_CTRL = 0x30
    BEEP = 0x31
    LED_CTRL = 0x32
    DANCE_CTRL = 0x33
    VOLUME_CTRL = 0x34

    # CoreS3 -> PC
    PONG = 0x81
    STATE = 0x82
    CAMERA_FRAME = 0x90
    MODE_CHANGED = 0x91
    LOG = 0x92


class DisplayMode(IntEnum):
    FACE = 0
    VIDEO = 1
    VIDEO_PRIVACY = 2


def next_display_mode(mode: DisplayMode) -> DisplayMode:
    """Cycle through FACE -> VIDEO -> VIDEO_PRIVACY -> FACE."""
    if mode == DisplayMode.FACE:
        return DisplayMode.VIDEO
    if mode == DisplayMode.VIDEO:
        return DisplayMode.VIDEO_PRIVACY
    return DisplayMode.FACE


class BoardKind(IntEnum):
    UNKNOWN = 0
    M5_BASE = 1
    TAKAO_BASE = 2


class Expression(IntEnum):
    NEUTRAL = 0
    HAPPY = 1
    SLEEPY = 2
    SURPRISED = 3
    SAD = 4
    ANGRY = 5
    DOUBT = 6


ACTIVE_EXPRESSIONS: Tuple[Expression, ...] = (
    Expression.NEUTRAL,
    Expression.HAPPY,
    Expression.SURPRISED,
    Expression.ANGRY,
    Expression.SAD,
    Expression.DOUBT,
)


class ServoMoveMode(IntEnum):
    RELATIVE = 0
    ABSOLUTE = 1
    HOME = 2


class LedMode(IntEnum):
    OFF = 0
    RAINBOW = 1


DEFAULT_LED_BRIGHTNESS = 100
DANCE_FLAG_SOUND = 0x01
VOLUME_FLAG_SAMPLE = 0x01
DEFAULT_EXPRESSION_POPUP_MS = 2600


class VolumeLevel(IntEnum):
    MUTE = 0
    LOW = 1
    MEDIUM = 2
    HIGH = 3


VOLUME_LEVEL_VALUES = {
    VolumeLevel.MUTE: 0,
    VolumeLevel.LOW: 80,
    VolumeLevel.MEDIUM: 140,
    VolumeLevel.HIGH: 215,
}
DEFAULT_VOLUME_LEVEL = VolumeLevel.MEDIUM


@dataclass(frozen=True)
class Frame:
    msg_type: int
    flags: int
    seq: int
    payload: bytes


@dataclass
class DeviceState:
    display_mode: DisplayMode = DisplayMode.FACE
    camera_enabled: bool = False
    camera_ok: bool = False
    servo_ok: bool = False
    board_kind: BoardKind = BoardKind.UNKNOWN
    yaw_deg: float = 0.0
    pitch_deg: float = 0.0
    yaw_min_deg: int = -75
    yaw_max_deg: int = 75
    pitch_min_deg: int = -10
    pitch_max_deg: int = 90
    battery_pct: int = -1
    dance_active: bool = False
    led_rainbow: bool = False


def clamp_servo_angles(
    yaw_deg: float, pitch_deg: float, state: Optional[DeviceState] = None
) -> Tuple[float, float]:
    """Clamp target yaw/pitch degrees to device limits (default: Yaw -75..75, Pitch -10..90)."""
    st = state if state is not None else DeviceState()
    y = max(float(st.yaw_min_deg), min(float(st.yaw_max_deg), float(yaw_deg)))
    p = max(float(st.pitch_min_deg), min(float(st.pitch_max_deg), float(pitch_deg)))
    return y, p


def crc16_ccitt(data: bytes) -> int:
    """CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF)."""
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def encode_frame(msg_type: int, payload: bytes = b"", seq: int = 0, flags: int = 0) -> bytes:
    """Encode an STP v1 binary frame with CRC-16."""
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise ValueError(f"Payload too large: {len(payload)} > {MAX_PAYLOAD_BYTES}")
    body_hdr = struct.pack("<BBHI", int(msg_type), int(flags), seq & 0xFFFF, len(payload))
    crc = crc16_ccitt(body_hdr + payload)
    return MAGIC + body_hdr + payload + struct.pack("<H", crc)


class FrameParser:
    """Streaming STP v1 parser that automatically resynchronizes past raw boot logs."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self.crc_errors = 0

    def feed(self, data: bytes) -> List[Frame]:
        if data:
            self._buf.extend(data)
        frames: List[Frame] = []

        while True:
            idx = self._buf.find(MAGIC)
            if idx < 0:
                # Keep at most last 3 bytes in case MAGIC is split across reads
                if len(self._buf) > 3:
                    del self._buf[:-3]
                break
            if idx > 0:
                del self._buf[:idx]

            if len(self._buf) < HEADER_LEN:
                break

            msg_type, flags, seq, length = struct.unpack_from("<BBHI", self._buf, 4)
            if length > MAX_PAYLOAD_BYTES:
                # False magic match in noise; advance past first byte and resync
                del self._buf[:1]
                continue

            total_len = HEADER_LEN + length + CRC_LEN
            if len(self._buf) < total_len:
                break

            crc_region = bytes(self._buf[4 : HEADER_LEN + length])
            rx_crc = struct.unpack_from("<H", self._buf, HEADER_LEN + length)[0]
            calc_crc = crc16_ccitt(crc_region)
            if rx_crc != calc_crc:
                self.crc_errors += 1
                del self._buf[:1]
                continue

            payload = bytes(self._buf[HEADER_LEN : HEADER_LEN + length])
            del self._buf[:total_len]
            frames.append(Frame(msg_type=msg_type, flags=flags, seq=seq, payload=payload))

        return frames


# --- Payload encoders (PC -> CoreS3) ---


def payload_ping(ts_ms: int) -> bytes:
    return struct.pack("<I", ts_ms & 0xFFFFFFFF)


def payload_hello(proto_ver: int = 1) -> bytes:
    return struct.pack("<BB", proto_ver & 0xFF, 0)


def payload_servo_move(
    mode: ServoMoveMode, yaw_deg: float = 0.0, pitch_deg: float = 0.0, speed: int = 0
) -> bytes:
    return struct.pack(
        "<BhhH",
        int(mode),
        int(round(yaw_deg * 10.0)),
        int(round(pitch_deg * 10.0)),
        max(0, min(1000, int(speed))),
    )


def payload_servo_config(
    yaw_min: int,
    yaw_max: int,
    pitch_min: int,
    pitch_max: int,
    yaw_zero: int = 0,
    pitch_zero: int = 0,
    auto_home_sec: int = 0,
) -> bytes:
    return struct.pack(
        "<hhhhHHH",
        int(yaw_min),
        int(yaw_max),
        int(pitch_min),
        int(pitch_max),
        int(yaw_zero),
        int(pitch_zero),
        int(auto_home_sec),
    )


def payload_set_mode(mode: DisplayMode) -> bytes:
    return struct.pack("<B", int(mode))


def payload_lip_sync(mouth_level: float, expression: Expression = Expression.NEUTRAL) -> bytes:
    clamped = max(0.0, min(1.0, float(mouth_level)))
    return struct.pack("<BB", int(round(clamped * 255.0)), int(expression))


def payload_camera_ctrl(enable: bool, fps_max: int = 8, quality: int = 70) -> bytes:
    return struct.pack(
        "<BBB",
        1 if enable else 0,
        max(1, min(30, int(fps_max))),
        max(10, min(95, int(quality))),
    )


def payload_beep(freq_hz: int = 880, duration_ms: int = 100) -> bytes:
    return struct.pack("<HH", int(freq_hz), int(duration_ms))


def payload_led_ctrl(
    mode: LedMode, brightness: int = DEFAULT_LED_BRIGHTNESS
) -> bytes:
    b = max(0, min(255, int(brightness)))
    return struct.pack("<BB", int(mode), b)


def payload_dance_ctrl(enabled: bool, sound: bool = True) -> bytes:
    flags = DANCE_FLAG_SOUND if sound else 0
    return struct.pack("<BB", 1 if enabled else 0, flags)


def payload_volume_ctrl(volume: int, play_sample: bool = True) -> bytes:
    v = max(0, min(255, int(volume)))
    flags = VOLUME_FLAG_SAMPLE if (play_sample and v > 0) else 0
    return struct.pack("<BB", v, flags)


def payload_expression_popup(
    expression: Expression, duration_ms: int = DEFAULT_EXPRESSION_POPUP_MS
) -> bytes:
    dur = max(0, min(10000, int(duration_ms)))
    return struct.pack("<BH", int(expression), dur)


# --- Payload decoders (CoreS3 -> PC) ---


def decode_state(payload: bytes) -> Optional[DeviceState]:
    if len(payload) < 18:
        return None
    (
        display_mode,
        camera_enabled,
        camera_ok,
        servo_ok,
        board_kind,
        yaw_x10,
        pitch_x10,
        yaw_min,
        yaw_max,
        pitch_min,
        pitch_max,
        battery_pct,
    ) = struct.unpack_from("<BBBBBhhhhhhb", payload, 0)
    try:
        dm = DisplayMode(display_mode)
    except ValueError:
        dm = DisplayMode.FACE
    try:
        bk = BoardKind(board_kind)
    except ValueError:
        bk = BoardKind.UNKNOWN
    extra_flags = payload[18] if len(payload) >= 19 else 0
    return DeviceState(
        display_mode=dm,
        camera_enabled=bool(camera_enabled),
        camera_ok=bool(camera_ok),
        servo_ok=bool(servo_ok),
        board_kind=bk,
        yaw_deg=yaw_x10 / 10.0,
        pitch_deg=pitch_x10 / 10.0,
        yaw_min_deg=yaw_min,
        yaw_max_deg=yaw_max,
        pitch_min_deg=pitch_min,
        pitch_max_deg=pitch_max,
        battery_pct=battery_pct,
        dance_active=bool(extra_flags & 0x01),
        led_rainbow=bool(extra_flags & 0x02),
    )


def decode_camera_frame(payload: bytes) -> Optional[Tuple[int, int, bytes]]:
    if len(payload) <= 4:
        return None
    w, h = struct.unpack_from("<HH", payload, 0)
    return w, h, payload[4:]


def decode_mode_changed(payload: bytes) -> Optional[Tuple[DisplayMode, int]]:
    if len(payload) < 2:
        return None
    mode_raw, src = struct.unpack_from("<BB", payload, 0)
    try:
        mode = DisplayMode(mode_raw)
    except ValueError:
        mode = DisplayMode.FACE
    return mode, src
