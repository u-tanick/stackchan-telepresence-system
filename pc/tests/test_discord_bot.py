"""Unit tests for Discord Bot status embed, 3-mode labels, and step presets."""

from telepresence.discord_bot import STEP_PRESETS, build_status_embed, format_mode_label
from telepresence.protocol import BoardKind, DeviceState, DisplayMode, next_display_mode


class DummyDevice:
    def __init__(self, connected: bool = True, mode: DisplayMode = DisplayMode.FACE) -> None:
        self.port = "COM3"
        self.connected = connected
        self.state = DeviceState(
            display_mode=mode,
            camera_enabled=True,
            camera_ok=True,
            servo_ok=True,
            board_kind=BoardKind.M5_BASE,
            yaw_deg=10.5,
            pitch_deg=-3.0,
        )


class DummyBridge:
    def __init__(
        self,
        connected: bool = True,
        mode: DisplayMode = DisplayMode.FACE,
        privacy_block_size: int = 10,
    ) -> None:
        self.device = DummyDevice(connected=connected, mode=mode)
        self.cam_fps = 7.8
        self.privacy_block_size = privacy_block_size

    @property
    def state(self) -> DeviceState:
        return self.device.state


def test_build_status_embed_online():
    bridge = DummyBridge(connected=True, mode=DisplayMode.FACE)
    embed = build_status_embed(bridge, step_idx=1, last_actor="Alice: 右")
    assert "ｽﾀｯｸﾁｬﾝ" in embed.title
    assert embed.footer.text == "最終操作: Alice: 右"
    field_values = " ".join(f.value for f in embed.fields)
    assert "COM3" in field_values
    assert "+10.5°" in field_values
    assert STEP_PRESETS[1][0] in field_values
    assert "顔モード" in field_values


def test_build_status_embed_all_3_modes_and_cycling():
    m = DisplayMode.FACE
    seen = []
    for _ in range(3):
        bridge = DummyBridge(connected=True, mode=m, privacy_block_size=12)
        embed = build_status_embed(bridge, step_idx=0)
        mode_field = next(f.value for f in embed.fields if f.name == "現在の表示モード")
        seen.append((m, mode_field))
        m = next_display_mode(m)

    assert m == DisplayMode.FACE
    assert "顔モード" in seen[0][1]
    assert "そのまま描画" in seen[1][1]
    assert "プライバシー保護" in seen[2][1]
    assert "12pxモザイク" in seen[2][1]
    assert "10px" in format_mode_label(DisplayMode.VIDEO_PRIVACY, 10)


def test_build_status_embed_offline():
    bridge = DummyBridge(connected=False)
    embed = build_status_embed(bridge, step_idx=0)
    field_values = " ".join(f.value for f in embed.fields)
    assert "未接続" in field_values
