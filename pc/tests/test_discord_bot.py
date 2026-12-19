"""Unit tests for Discord Bot status embed, dedicated 3-mode buttons, and 6 expressions."""

import asyncio
from collections import Counter
from types import SimpleNamespace

import discord

from telepresence.discord_bot import (
    DEFAULT_PITCH_STEP_DEG,
    DEFAULT_YAW_STEP_DEG,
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
        self.mode_calls: list[DisplayMode] = []
        self.move_calls: list[tuple[float, float]] = []
        self.hello_calls: int = 0
        self.state = DeviceState(
            display_mode=mode,
            camera_enabled=True,
            camera_ok=True,
            servo_ok=True,
            board_kind=BoardKind.M5_BASE,
            yaw_deg=10.5,
            pitch_deg=-3.0,
        )

    def move_relative(self, dyaw_deg: float, dpitch_deg: float, speed: int = 220) -> bool:
        self.move_calls.append((dyaw_deg, dpitch_deg))
        return True

    def set_mode(self, mode: DisplayMode) -> bool:
        self.mode_calls.append(mode)
        self.state.display_mode = mode
        return True

    def send_hello(self) -> bool:
        self.hello_calls += 1
        return True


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
    embed = build_status_embed(bridge, last_actor="Alice: 右")
    assert "ｽﾀｯｸﾁｬﾝ" in embed.title
    assert embed.footer.text == "最終操作: Alice: 右"
    field_names = {f.name for f in embed.fields}
    assert "移動幅" not in field_names
    field_values = " ".join(f.value for f in embed.fields)
    assert "COM3" in field_values
    assert "+10.5°" in field_values
    assert "顔モード" in field_values
    assert "うれしい" in field_values


def test_build_status_embed_all_3_modes_and_cycling():
    m = DisplayMode.FACE
    seen = []
    for _ in range(3):
        bridge = DummyBridge(connected=True, mode=m, privacy_block_size=12)
        embed = build_status_embed(bridge)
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
    embed = build_status_embed(bridge)
    field_values = " ".join(f.value for f in embed.fields)
    assert "未接続" in field_values


def test_discord_view_19_button_layout_dedicated_modes_and_6_expressions():
    async def _run() -> None:
        bridge = DummyBridge(connected=True, mode=DisplayMode.FACE)
        view = TelepresenceControlView(bridge, cooldown_sec=0.0)
        buttons = [c for c in view.children if isinstance(c, discord.ui.Button)]

        # Discord component limits: max 25 buttons, 19 buttons across 5 rows (no step-size button)
        assert len(buttons) == 19
        assert len(buttons) <= 25
        row_counts = Counter(b.row for b in buttons)
        assert row_counts == {0: 4, 1: 4, 2: 4, 3: 3, 4: 4}
        assert all(count <= 5 for count in row_counts.values())

        rows = {r: [b.label for b in buttons if b.row == r] for r in range(5)}
        assert rows[0] == ["↖", "⬆️ 上", "↗", "😊 顔"]
        assert rows[1] == ["⬅️ 左", "🎯 正面", "➡️ 右", "🎥 映像"]
        assert rows[2] == ["↙", "⬇️ 下", "↘", "🟦 プライバシー"]
        assert rows[3] == ["🙂 通常", "😄 うれしい", "😮 おどろき"]
        assert rows[4] == ["😠 怒った", "😢 かなしい", "🤔 ぎもん", "🔄 更新"]
        assert "📐 移動幅" not in {b.label for b in buttons}

        by_label = {b.label: b for b in buttons}

        # Initial active-mode highlight: FACE is green (success), others secondary
        assert by_label["😊 顔"].style == discord.ButtonStyle.success
        assert by_label["🎥 映像"].style == discord.ButtonStyle.secondary
        assert by_label["🟦 プライバシー"].style == discord.ButtonStyle.secondary

        def _make_interaction(user_name: str, captured: dict):
            async def _edit_message(*, embed=None, view=None):
                captured["embed"] = embed
                captured["view"] = view

            return SimpleNamespace(
                channel_id=123,
                user=SimpleNamespace(display_name=user_name),
                response=SimpleNamespace(edit_message=_edit_message),
            )

        # Direction button uses fixed default step (12 deg yaw / 8 deg pitch)
        captured = {}
        await by_label["↗"].callback(_make_interaction("Alice", captured))
        assert bridge.device.move_calls[-1] == (DEFAULT_YAW_STEP_DEG, DEFAULT_PITCH_STEP_DEG)
        assert bridge.device.move_calls[-1] == (12.0, 8.0)

        # Clicking each of the 3 dedicated mode buttons switches mode and updates green highlight
        mode_sequence = [
            ("🎥 映像", DisplayMode.VIDEO, "映像"),
            ("🟦 プライバシー", DisplayMode.VIDEO_PRIVACY, "プライバシー"),
            ("😊 顔", DisplayMode.FACE, "顔"),
        ]
        for label, expected_mode, short_name in mode_sequence:
            captured = {}
            await by_label[label].callback(_make_interaction("Alice", captured))
            assert bridge.device.mode_calls[-1] == expected_mode
            assert bridge.state.display_mode == expected_mode
            assert captured["embed"].footer.text == f"最終操作: Alice: モード={short_name}"
            for btn_lbl, btn_mode, _ in mode_sequence:
                expected_style = (
                    discord.ButtonStyle.success
                    if btn_mode == expected_mode
                    else discord.ButtonStyle.secondary
                )
                assert by_label[btn_lbl].style == expected_style

        # Refresh syncs green highlight even if CoreS3 touch menu changed mode externally
        bridge.device.state.display_mode = DisplayMode.VIDEO_PRIVACY
        captured = {}
        await by_label["🔄 更新"].callback(_make_interaction("Alice", captured))
        assert bridge.device.hello_calls == 1
        assert by_label["🟦 プライバシー"].style == discord.ButtonStyle.success
        assert by_label["😊 顔"].style == discord.ButtonStyle.secondary
        assert by_label["🎥 映像"].style == discord.ButtonStyle.secondary

        # Clicking each of the 6 expression buttons updates bridge.expression and status embed
        expected_sequence = [
            ("🙂 通常", Expression.NEUTRAL, "通常"),
            ("😄 うれしい", Expression.HAPPY, "うれしい"),
            ("😮 おどろき", Expression.SURPRISED, "おどろき"),
            ("😠 怒った", Expression.ANGRY, "怒った"),
            ("😢 かなしい", Expression.SAD, "かなしい"),
            ("🤔 ぎもん", Expression.DOUBT, "ぎもん"),
        ]
        for label, expected_expr, short_name in expected_sequence:
            captured = {}
            await by_label[label].callback(_make_interaction("Bob", captured))
            assert bridge.expression == expected_expr
            embed = captured["embed"]
            assert embed.footer.text == f"最終操作: Bob: 表情={short_name}"
            expr_field = next(f.value for f in embed.fields if f.name == "現在の表情")
            assert expr_field == format_expression_label(expected_expr)

        # Ensure ACTIVE_EXPRESSIONS matches the 6 Discord buttons
        assert {e for _, e, _ in expected_sequence} == set(ACTIVE_EXPRESSIONS)

    asyncio.run(_run())
