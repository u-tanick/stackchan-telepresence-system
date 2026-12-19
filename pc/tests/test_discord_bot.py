"""Unit tests for Discord Bot status embed, 3-mode labels, 6 expressions, and step presets."""

import asyncio
from collections import Counter
from types import SimpleNamespace

import discord

from telepresence.discord_bot import (
    STEP_PRESETS,
    TelepresenceControlView,
    build_status_embed,
    format_expression_label,
    format_mode_label,
)
from telepresence.protocol import (
    ACTIVE_EXPRESSIONS,
    BoardKind,
    DeviceState,
    DisplayMode,
    Expression,
    next_display_mode,
)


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
        expression: Expression = Expression.NEUTRAL,
    ) -> None:
        self.device = DummyDevice(connected=connected, mode=mode)
        self.cam_fps = 7.8
        self.privacy_block_size = privacy_block_size
        self.expression = expression

    @property
    def state(self) -> DeviceState:
        return self.device.state

    def set_expression(self, expr: Expression) -> None:
        self.expression = expr


def test_build_status_embed_online():
    bridge = DummyBridge(connected=True, mode=DisplayMode.FACE, expression=Expression.HAPPY)
    embed = build_status_embed(bridge, step_idx=1, last_actor="Alice: 右")
    assert "ｽﾀｯｸﾁｬﾝ" in embed.title
    assert embed.footer.text == "最終操作: Alice: 右"
    field_values = " ".join(f.value for f in embed.fields)
    assert "COM3" in field_values
    assert "+10.5°" in field_values
    assert STEP_PRESETS[1][0] in field_values
    assert "顔モード" in field_values
    assert "うれしい" in field_values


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


def test_discord_view_has_6_expression_buttons_on_rows_3_and_4():
    async def _run() -> None:
        bridge = DummyBridge(connected=True, mode=DisplayMode.FACE)
        view = TelepresenceControlView(bridge, cooldown_sec=0.0)
        buttons = [c for c in view.children if isinstance(c, discord.ui.Button)]

        # Discord component limits: max 25 buttons, rows 0..4, max 5 buttons/row
        assert len(buttons) == 18
        assert len(buttons) <= 25
        row_counts = Counter(b.row for b in buttons)
        assert set(row_counts.keys()) == {0, 1, 2, 3, 4}
        assert all(count <= 5 for count in row_counts.values())
        assert row_counts[3] == 3
        assert row_counts[4] == 3

        row3_labels = [b.label for b in buttons if b.row == 3]
        row4_labels = [b.label for b in buttons if b.row == 4]
        assert row3_labels == ["🙂 通常", "😄 うれしい", "😮 おどろき"]
        assert row4_labels == ["😠 おこり", "😢 かなしい", "🤔 ぎもん"]

        # Clicking each of the 6 expression buttons updates bridge.expression and status embed
        expected_sequence = [
            ("🙂 通常", Expression.NEUTRAL, "通常"),
            ("😄 うれしい", Expression.HAPPY, "うれしい"),
            ("😮 おどろき", Expression.SURPRISED, "おどろき"),
            ("😠 おこり", Expression.ANGRY, "おこり"),
            ("😢 かなしい", Expression.SAD, "かなしい"),
            ("🤔 ぎもん", Expression.DOUBT, "ぎもん"),
        ]
        by_label = {b.label: b for b in buttons}
        for label, expected_expr, short_name in expected_sequence:
            captured = {}

            async def _edit_message(*, embed=None, view=None):
                captured["embed"] = embed

            interaction = SimpleNamespace(
                channel_id=123,
                user=SimpleNamespace(display_name="Bob"),
                response=SimpleNamespace(edit_message=_edit_message),
            )
            await by_label[label].callback(interaction)
            assert bridge.expression == expected_expr
            embed = captured["embed"]
            assert embed.footer.text == f"最終操作: Bob: 表情={short_name}"
            expr_field = next(f.value for f in embed.fields if f.name == "現在の表情")
            assert expr_field == format_expression_label(expected_expr)

        # Ensure ACTIVE_EXPRESSIONS matches the 6 Discord buttons
        assert {e for _, e, _ in expected_sequence} == set(ACTIVE_EXPRESSIONS)

    asyncio.run(_run())
