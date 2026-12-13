"""Unit tests for Discord Bot status embed and step presets."""

from telepresence.discord_bot import STEP_PRESETS, build_status_embed
from telepresence.protocol import BoardKind, DeviceState, DisplayMode


class DummyDevice:
    def __init__(self, connected: bool = True) -> None:
        self.port = "COM3"
        self.connected = connected
        self.state = DeviceState(
            display_mode=DisplayMode.FACE,
            camera_enabled=True,
            camera_ok=True,
            servo_ok=True,
            board_kind=BoardKind.M5_BASE,
            yaw_deg=10.5,
            pitch_deg=-3.0,
        )


class DummyBridge:
    def __init__(self, connected: bool = True) -> None:
        self.device = DummyDevice(connected=connected)
        self.cam_fps = 7.8

    @property
    def state(self) -> DeviceState:
        return self.device.state


def test_build_status_embed_online():
    bridge = DummyBridge(connected=True)
    embed = build_status_embed(bridge, step_idx=1, last_actor="Alice: 右")
    assert "ｽﾀｯｸﾁｬﾝ" in embed.title
    assert embed.footer.text == "最終操作: Alice: 右"
    field_values = " ".join(f.value for f in embed.fields)
    assert "COM3" in field_values
    assert "+10.5°" in field_values
    assert STEP_PRESETS[1][0] in field_values


def test_build_status_embed_offline():
    bridge = DummyBridge(connected=False)
    embed = build_status_embed(bridge, step_idx=0)
    field_values = " ".join(f.value for f in embed.fields)
    assert "未接続" in field_values
