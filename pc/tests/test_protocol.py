"""Unit tests for STP v1 binary framing protocol."""

import struct
import pytest

from telepresence.protocol import (
    ACTIVE_EXPRESSIONS,
    BoardKind,
    DANCE_FLAG_SOUND,
    DeviceState,
    DisplayMode,
    Expression,
    FrameParser,
    LedMode,
    MAX_PAYLOAD_BYTES,
    MsgType,
    ServoMoveMode,
    clamp_servo_angles,
    crc16_ccitt,
    decode_camera_frame,
    decode_mode_changed,
    decode_state,
    encode_frame,
    next_display_mode,
    payload_beep,
    payload_camera_ctrl,
    payload_dance_ctrl,
    payload_hello,
    payload_led_ctrl,
    payload_lip_sync,
    payload_ping,
    payload_servo_config,
    payload_servo_move,
    payload_set_mode,
)


def test_crc16_standard_vector():
    assert crc16_ccitt(b"123456789") == 0x29B1


def test_encode_and_parse_roundtrip():
    raw = encode_frame(MsgType.PING, payload_ping(123456), seq=42)
    parser = FrameParser()
    frames = parser.feed(raw)
    assert len(frames) == 1
    f = frames[0]
    assert f.msg_type == MsgType.PING
    assert f.seq == 42
    assert struct.unpack("<I", f.payload)[0] == 123456
    assert parser.crc_errors == 0


def test_servo_default_limits_and_relative_clamping():
    st = DeviceState()
    assert (st.yaw_min_deg, st.yaw_max_deg) == (-75, 75)
    assert (st.pitch_min_deg, st.pitch_max_deg) == (-10, 90)

    # Repeated +15 deg yaw / +10 deg pitch relative steps clamp cleanly at +75 / +90
    yaw, pitch = 0.0, 0.0
    for _ in range(12):
        yaw, pitch = clamp_servo_angles(yaw + 15.0, pitch + 10.0, st)
    assert (yaw, pitch) == (75.0, 90.0)

    # Repeated -15 deg yaw / -10 deg pitch relative steps clamp cleanly at -75 / -10
    for _ in range(15):
        yaw, pitch = clamp_servo_angles(yaw - 15.0, pitch - 10.0, st)
    assert (yaw, pitch) == (-75.0, -10.0)


def test_led_ctrl_encode_and_parse_roundtrip():
    assert payload_led_ctrl(LedMode.OFF, 0) == b"\x00\x00"
    assert payload_led_ctrl(LedMode.RAINBOW, 100) == b"\x01\x64"
    assert payload_led_ctrl(LedMode.RAINBOW, 300) == b"\x01\xff"
    assert payload_led_ctrl(LedMode.OFF, -5) == b"\x00\x00"

    parser = FrameParser()
    f_on = encode_frame(MsgType.LED_CTRL, payload_led_ctrl(LedMode.RAINBOW, 100), seq=1)
    f_off = encode_frame(MsgType.LED_CTRL, payload_led_ctrl(LedMode.OFF, 0), seq=2)
    frames = parser.feed(f_on + f_off)
    assert len(frames) == 2
    assert frames[0].msg_type == MsgType.LED_CTRL
    assert frames[0].payload == b"\x01\x64"
    assert frames[1].msg_type == MsgType.LED_CTRL
    assert frames[1].payload == b"\x00\x00"
    assert parser.crc_errors == 0


def test_dance_ctrl_encode_and_parse_roundtrip():
    assert payload_dance_ctrl(True, sound=True) == bytes([1, DANCE_FLAG_SOUND])
    assert payload_dance_ctrl(True, sound=False) == b"\x01\x00"
    assert payload_dance_ctrl(False, sound=True) == bytes([0, DANCE_FLAG_SOUND])
    assert payload_dance_ctrl(False, sound=False) == b"\x00\x00"

    parser = FrameParser()
    f_on = encode_frame(MsgType.DANCE_CTRL, payload_dance_ctrl(True, sound=True), seq=1)
    f_off = encode_frame(MsgType.DANCE_CTRL, payload_dance_ctrl(False, sound=False), seq=2)
    frames = parser.feed(f_on + f_off)
    assert len(frames) == 2
    assert frames[0].msg_type == MsgType.DANCE_CTRL
    assert frames[0].payload == b"\x01\x01"
    assert frames[1].msg_type == MsgType.DANCE_CTRL
    assert frames[1].payload == b"\x00\x00"
    assert parser.crc_errors == 0


def test_resync_past_boot_noise_and_split_chunks():
    f1 = encode_frame(MsgType.HELLO, payload_hello(1), seq=1)
    f2 = encode_frame(MsgType.SET_MODE, payload_set_mode(DisplayMode.VIDEO), seq=2)
    stream = b"ESP-ROM:esp32s3-20210327\r\nBuild:Mar 27 2021\r\n" + f1 + b"junkSTP" + f2

    parser = FrameParser()
    out = []
    # Feed 3 bytes at a time to verify streaming reassembly
    for i in range(0, len(stream), 3):
        out.extend(parser.feed(stream[i : i + 3]))

    assert len(out) == 2
    assert out[0].msg_type == MsgType.HELLO
    assert out[1].msg_type == MsgType.SET_MODE
    assert out[1].payload == b"\x01"


def test_crc_corruption_rejected_and_recovers():
    bad = bytearray(encode_frame(MsgType.PING, payload_ping(1), seq=10))
    bad[-3] ^= 0xFF  # corrupt payload byte
    good = encode_frame(MsgType.PING, payload_ping(2), seq=11)

    parser = FrameParser()
    frames = parser.feed(bytes(bad) + good)
    assert len(frames) == 1
    assert frames[0].seq == 11
    assert parser.crc_errors >= 1


def test_payload_size_limit():
    with pytest.raises(ValueError):
        encode_frame(MsgType.VIDEO_FRAME, b"\x00" * (MAX_PAYLOAD_BYTES + 1))


def test_decode_state_and_camera_and_mode():
    state_payload = struct.pack(
        "<BBBBBhhhhhhb",
        1,  # DisplayMode.VIDEO
        1,  # camera_enabled
        1,  # camera_ok
        1,  # servo_ok
        1,  # BoardKind.M5_BASE
        125,  # yaw +12.5
        -50,  # pitch -5.0
        -75,
        75,
        -10,
        90,
        88,
    )
    st = decode_state(state_payload)
    assert st is not None
    assert st.display_mode == DisplayMode.VIDEO
    assert st.board_kind == BoardKind.M5_BASE
    assert st.camera_ok is True
    assert st.servo_ok is True
    assert st.yaw_deg == pytest.approx(12.5)
    assert st.pitch_deg == pytest.approx(-5.0)
    assert st.yaw_min_deg == -75
    assert st.yaw_max_deg == 75
    assert st.pitch_min_deg == -10
    assert st.pitch_max_deg == 90
    assert st.battery_pct == 88

    cam = decode_camera_frame(struct.pack("<HH", 320, 240) + b"\xff\xd8\xff\xd9")
    assert cam == (320, 240, b"\xff\xd8\xff\xd9")

    mc = decode_mode_changed(struct.pack("<BB", 0, 0))
    assert mc == (DisplayMode.FACE, 0)


def test_command_payload_encoders():
    assert len(payload_servo_move(ServoMoveMode.RELATIVE, 15.0, -10.0, 200)) == 7
    assert len(payload_servo_config(-75, 75, -10, 90, 460, 620, 60)) == 14
    assert payload_lip_sync(1.5, Expression.HAPPY) == b"\xff\x01"
    assert payload_lip_sync(-0.5, Expression.NEUTRAL) == b"\x00\x00"
    assert payload_camera_ctrl(True, 8, 70) == b"\x01\x08\x46"
    assert payload_beep(880, 120) == struct.pack("<HH", 880, 120)


def test_video_privacy_mode_protocol_roundtrip_and_cycle():
    assert payload_set_mode(DisplayMode.FACE) == b"\x00"
    assert payload_set_mode(DisplayMode.VIDEO) == b"\x01"
    assert payload_set_mode(DisplayMode.VIDEO_PRIVACY) == b"\x02"

    # Cycling order: FACE -> VIDEO -> VIDEO_PRIVACY -> FACE
    assert next_display_mode(DisplayMode.FACE) == DisplayMode.VIDEO
    assert next_display_mode(DisplayMode.VIDEO) == DisplayMode.VIDEO_PRIVACY
    assert next_display_mode(DisplayMode.VIDEO_PRIVACY) == DisplayMode.FACE

    # STATE decode with DisplayMode.VIDEO_PRIVACY (2)
    state_payload = struct.pack(
        "<BBBBBhhhhhhb",
        2, 1, 1, 1, 1, 0, 0, -75, 75, -10, 90, 90
    )
    st = decode_state(state_payload)
    assert st is not None
    assert st.display_mode == DisplayMode.VIDEO_PRIVACY

    # MODE_CHANGED decode for touch menu selection of VIDEO_PRIVACY
    mc = decode_mode_changed(struct.pack("<BB", 2, 0))
    assert mc == (DisplayMode.VIDEO_PRIVACY, 0)


def test_all_expressions_lip_sync_encode_and_parse_roundtrip():
    expected_ids = {
        Expression.NEUTRAL: 0,
        Expression.HAPPY: 1,
        Expression.SLEEPY: 2,
        Expression.SURPRISED: 3,
        Expression.SAD: 4,
        Expression.ANGRY: 5,
        Expression.DOUBT: 6,
    }
    assert ACTIVE_EXPRESSIONS == (
        Expression.NEUTRAL,
        Expression.HAPPY,
        Expression.SURPRISED,
        Expression.ANGRY,
        Expression.SAD,
        Expression.DOUBT,
    )

    parser = FrameParser()
    for seq, (expr, expected_id) in enumerate(expected_ids.items(), start=1):
        assert int(expr) == expected_id
        payload = payload_lip_sync(0.5, expr)
        assert payload == bytes([128, expected_id])
        raw = encode_frame(MsgType.LIP_SYNC, payload, seq=seq)
        frames = parser.feed(raw)
        assert len(frames) == 1
        assert frames[0].msg_type == MsgType.LIP_SYNC
        assert frames[0].payload == bytes([128, expected_id])
    assert parser.crc_errors == 0


def test_servo_default_limits_and_relative_clamping():
    st = DeviceState()
    assert (st.yaw_min_deg, st.yaw_max_deg) == (-75, 75)
    assert (st.pitch_min_deg, st.pitch_max_deg) == (-10, 90)

    # Repeated +15 deg yaw / +10 deg pitch relative steps clamp cleanly at +75 / +90
    yaw, pitch = 0.0, 0.0
    for _ in range(12):
        yaw, pitch = clamp_servo_angles(yaw + 15.0, pitch + 10.0, st)
    assert (yaw, pitch) == (75.0, 90.0)

    # Repeated -15 deg yaw / -10 deg pitch relative steps clamp cleanly at -75 / -10
    for _ in range(15):
        yaw, pitch = clamp_servo_angles(yaw - 15.0, pitch - 10.0, st)
    assert (yaw, pitch) == (-75.0, -10.0)


def test_led_ctrl_encode_and_parse_roundtrip():
    assert payload_led_ctrl(LedMode.OFF, 0) == b"\x00\x00"
    assert payload_led_ctrl(LedMode.RAINBOW, 100) == b"\x01\x64"
    assert payload_led_ctrl(LedMode.RAINBOW, 300) == b"\x01\xff"
    assert payload_led_ctrl(LedMode.OFF, -5) == b"\x00\x00"

    parser = FrameParser()
    f_on = encode_frame(MsgType.LED_CTRL, payload_led_ctrl(LedMode.RAINBOW, 100), seq=1)
    f_off = encode_frame(MsgType.LED_CTRL, payload_led_ctrl(LedMode.OFF, 0), seq=2)
    frames = parser.feed(f_on + f_off)
    assert len(frames) == 2
    assert frames[0].msg_type == MsgType.LED_CTRL
    assert frames[0].payload == b"\x01\x64"
    assert frames[1].msg_type == MsgType.LED_CTRL
    assert frames[1].payload == b"\x00\x00"
    assert parser.crc_errors == 0


def test_dance_ctrl_encode_and_parse_roundtrip():
    assert payload_dance_ctrl(True, sound=True) == bytes([1, DANCE_FLAG_SOUND])
    assert payload_dance_ctrl(True, sound=False) == b"\x01\x00"
    assert payload_dance_ctrl(False, sound=True) == bytes([0, DANCE_FLAG_SOUND])
    assert payload_dance_ctrl(False, sound=False) == b"\x00\x00"

    parser = FrameParser()
    f_on = encode_frame(MsgType.DANCE_CTRL, payload_dance_ctrl(True, sound=True), seq=1)
    f_off = encode_frame(MsgType.DANCE_CTRL, payload_dance_ctrl(False, sound=False), seq=2)
    frames = parser.feed(f_on + f_off)
    assert len(frames) == 2
    assert frames[0].msg_type == MsgType.DANCE_CTRL
    assert frames[0].payload == b"\x01\x01"
    assert frames[1].msg_type == MsgType.DANCE_CTRL
    assert frames[1].payload == b"\x00\x00"
    assert parser.crc_errors == 0


def test_state_19byte_extra_flags_backward_compatible():
    st18 = decode_state(struct.pack("<BBBBBhhhhhhb", 0, 0, 1, 1, 1, 0, 0, -75, 75, -10, 90, 50))
    assert st18 is not None
    assert st18.dance_active is False
    assert st18.led_rainbow is False

    st19 = decode_state(struct.pack("<BBBBBhhhhhhbB", 0, 0, 1, 1, 1, 0, 0, -75, 75, -10, 90, 50, 0x03))
    assert st19 is not None
    assert st19.dance_active is True
    assert st19.led_rainbow is True


def test_volume_ctrl_encode_and_parse_roundtrip():
    from telepresence.protocol import (
        DEFAULT_VOLUME_LEVEL,
        VOLUME_FLAG_SAMPLE,
        VOLUME_LEVEL_VALUES,
        VolumeLevel,
        payload_volume_ctrl,
    )

    assert DEFAULT_VOLUME_LEVEL == VolumeLevel.MEDIUM
    assert VOLUME_LEVEL_VALUES[VolumeLevel.MUTE] == 0
    assert VOLUME_LEVEL_VALUES[VolumeLevel.LOW] == 80
    assert VOLUME_LEVEL_VALUES[VolumeLevel.MEDIUM] == 140
    assert VOLUME_LEVEL_VALUES[VolumeLevel.HIGH] == 215

    assert payload_volume_ctrl(0, play_sample=True) == b"\x00\x00"
    assert payload_volume_ctrl(80, play_sample=True) == bytes([80, VOLUME_FLAG_SAMPLE])
    assert payload_volume_ctrl(140, play_sample=False) == bytes([140, 0])
    assert payload_volume_ctrl(300, play_sample=True) == bytes([255, VOLUME_FLAG_SAMPLE])

    parser = FrameParser()
    raw = encode_frame(MsgType.VOLUME_CTRL, payload_volume_ctrl(215, play_sample=True), seq=7)
    frames = parser.feed(raw)
    assert len(frames) == 1
    assert frames[0].msg_type == MsgType.VOLUME_CTRL
    assert frames[0].payload == bytes([215, VOLUME_FLAG_SAMPLE])
    assert parser.crc_errors == 0


def test_expression_popup_encode_and_parse_roundtrip():
    from telepresence.protocol import DEFAULT_EXPRESSION_POPUP_MS, payload_expression_popup

    assert payload_expression_popup(Expression.HAPPY) == struct.pack(
        "<BH", Expression.HAPPY, DEFAULT_EXPRESSION_POPUP_MS
    )
    assert payload_expression_popup(Expression.NEUTRAL, 0) == struct.pack("<BH", 0, 0)
    assert payload_expression_popup(Expression.DOUBT, 20000) == struct.pack(
        "<BH", Expression.DOUBT, 10000
    )

    parser = FrameParser()
    raw = encode_frame(
        MsgType.EXPRESSION_POPUP, payload_expression_popup(Expression.SURPRISED, 2600), seq=11
    )
    frames = parser.feed(raw)
    assert len(frames) == 1
    assert frames[0].msg_type == MsgType.EXPRESSION_POPUP
    assert struct.unpack("<BH", frames[0].payload) == (Expression.SURPRISED, 2600)
    assert parser.crc_errors == 0
