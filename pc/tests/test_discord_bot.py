"""Unit tests for Discord Bot status embed, 18-button layout, 3-mode buttons, 6 expressions, and auto-sync."""

import asyncio
import threading
from collections import Counter
from types import SimpleNamespace

import discord

from telepresence.discord_bot import (
    DEFAULT_PITCH_STEP_DEG,
    DEFAULT_YAW_STEP_DEG,
    PanelSyncManager,
    TelepresenceControlView,
    TelepresenceExtraView,
    build_status_embed,
    create_discord_bot,
    format_expression_label,
    format_extra_status_text,
    format_mode_label,
)
from telepresence.protocol import (
    ACTIVE_EXPRESSIONS,
    BoardKind,
    DEFAULT_VOLUME_LEVEL,
    DeviceState,
    DisplayMode,
    Expression,
    VolumeLevel,
    next_display_mode,
)


class DummyDevice:
    def __init__(self, connected: bool = True, mode: DisplayMode = DisplayMode.FACE) -> None:
        self.port = "COM3"
        self.connected = connected
        self.mode_calls: list[DisplayMode] = []
        self.move_calls: list[tuple[float, float]] = []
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
        self.led_rainbow = False
        self.led_toggle_calls: list[bool] = []
        self.dance_active = False
        self.dance_toggle_calls: list[tuple[bool, bool]] = []
        self.volume_level = DEFAULT_VOLUME_LEVEL
        self.volume_calls: list[tuple[VolumeLevel, bool]] = []
        self.on_mode_changed = None

    @property
    def state(self) -> DeviceState:
        return self.device.state

    def set_expression(self, expr: Expression) -> None:
        self.expression = expr

    def set_led_rainbow(self, enabled: bool) -> bool:
        self.led_rainbow = bool(enabled)
        self.led_toggle_calls.append(self.led_rainbow)
        return True

    def set_dance(self, enabled: bool, sound: bool = True) -> bool:
        self.dance_active = bool(enabled)
        self.dance_toggle_calls.append((self.dance_active, sound))
        return True

    def set_volume_level(self, level: VolumeLevel, play_sample: bool = True) -> bool:
        self.volume_level = VolumeLevel(level)
        self.volume_calls.append((self.volume_level, play_sample))
        return True


def test_build_status_embed_online():
    bridge = DummyBridge(connected=True, mode=DisplayMode.FACE, expression=Expression.HAPPY)
    bridge.device.state.battery_pct = 72
    embed = build_status_embed(bridge, last_actor="Alice: 右")
    assert "ｽﾀｯｸﾁｬﾝ" in embed.title
    assert embed.footer.text == "最終操作: Alice: 右"
    field_names = {f.name for f in embed.fields}
    assert "移動幅" not in field_names
    assert "バッテリー残量" in field_names
    batt_field = next(f.value for f in embed.fields if f.name == "バッテリー残量")
    assert batt_field == "🔋 72%"
    field_values = " ".join(f.value for f in embed.fields)
    assert "COM3" in field_values
    assert "+10.5°" in field_values
    assert "-75..75°" in field_values
    assert "-10..90°" in field_values
    assert "顔モード" in field_values
    assert "うれしい" in field_values

    # Low battery (<= 20%) highlights 要充電
    bridge.device.state.battery_pct = 12
    low_embed = build_status_embed(bridge)
    low_batt = next(f.value for f in low_embed.fields if f.name == "バッテリー残量")
    assert low_batt == "🪫 12%（要充電）"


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
    bridge.device.state.battery_pct = 50
    embed = build_status_embed(bridge)
    field_values = " ".join(f.value for f in embed.fields)
    assert "未接続" in field_values
    batt_field = next(f.value for f in embed.fields if f.name == "バッテリー残量")
    assert batt_field == "🔋 未取得"


def test_discord_view_18_button_layout_dedicated_modes_and_6_expressions():
    async def _run() -> None:
        bridge = DummyBridge(connected=True, mode=DisplayMode.FACE)
        view = TelepresenceControlView(bridge, cooldown_sec=0.0)
        buttons = [c for c in view.children if isinstance(c, discord.ui.Button)]

        # Clean 18-button layout across 5 rows (no 移動幅, no 更新)
        assert len(buttons) == 18
        assert len(buttons) <= 25
        row_counts = Counter(b.row for b in buttons)
        assert row_counts == {0: 4, 1: 4, 2: 4, 3: 3, 4: 3}
        assert all(count <= 5 for count in row_counts.values())

        rows = {r: [b.label for b in buttons if b.row == r] for r in range(5)}
        assert rows[0] == ["↖", "⬆️ 上", "↗", "表示モード：ｽﾀｯｸﾁｬﾝの顔"]
        assert rows[1] == ["⬅️ 左", "正面", "➡️ 右", "表示モード：カメラ映像（そのまま）"]
        assert rows[2] == ["↙", "⬇️ 下", "↘", "表示モード：カメラ映像（プライバシー保護）"]
        assert rows[3] == ["🙂 通常", "😄 うれしい", "😮 おどろき"]
        assert rows[4] == ["😠 怒った", "😢 かなしい", "🤔 ぎもん"]
        all_labels = {b.label for b in buttons}
        assert "📐 移動幅" not in all_labels
        assert "🔄 更新" not in all_labels

        by_label = {b.label: b for b in buttons}

        # Initial active-mode highlight: FACE is green (success), others secondary
        assert by_label["表示モード：ｽﾀｯｸﾁｬﾝの顔"].style == discord.ButtonStyle.success
        assert by_label["表示モード：カメラ映像（そのまま）"].style == discord.ButtonStyle.secondary
        assert by_label["表示モード：カメラ映像（プライバシー保護）"].style == discord.ButtonStyle.secondary

        def _make_interaction(user_name: str, captured: dict):
            async def _edit_message(*, embed=None, view=None):
                captured["embed"] = embed
                captured["view"] = view

            return SimpleNamespace(
                channel_id=123,
                user=SimpleNamespace(display_name=user_name),
                response=SimpleNamespace(edit_message=_edit_message),
            )

        # Direction button uses fixed default step (15 deg yaw / 10 deg pitch)
        captured = {}
        await by_label["↗"].callback(_make_interaction("Alice", captured))
        assert bridge.device.move_calls[-1] == (DEFAULT_YAW_STEP_DEG, DEFAULT_PITCH_STEP_DEG)
        assert bridge.device.move_calls[-1] == (15.0, 10.0)

        # Clicking each of the 3 dedicated mode buttons switches mode and updates green highlight
        mode_sequence = [
            ("表示モード：カメラ映像（そのまま）", DisplayMode.VIDEO, "映像"),
            ("表示モード：カメラ映像（プライバシー保護）", DisplayMode.VIDEO_PRIVACY, "プライバシー"),
            ("表示モード：ｽﾀｯｸﾁｬﾝの顔", DisplayMode.FACE, "顔"),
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


def test_cores3_touch_mode_change_auto_syncs_discord_panel_and_prunes_missing():
    async def _run() -> None:
        bridge = DummyBridge(connected=True, mode=DisplayMode.FACE)
        bot = create_discord_bot(bridge)
        panel_sync: PanelSyncManager = bot.panel_sync
        loop = asyncio.get_running_loop()
        panel_sync.set_loop(loop)

        view = TelepresenceControlView(bridge, cooldown_sec=0.0)
        edits: list[tuple[discord.Embed, TelepresenceControlView]] = []
        edit_done = asyncio.Event()

        class FakeMessage:
            def __init__(self, channel_id: int) -> None:
                self.channel = SimpleNamespace(id=channel_id)

            async def edit(self, *, embed=None, view=None) -> None:
                edits.append((embed, view))
                edit_done.set()

        panel_sync.register(FakeMessage(channel_id=1001), view)
        assert panel_sync.tracked_count == 1

        # Simulate CoreS3 touch menu switching FACE -> VIDEO_PRIVACY from background RX thread
        def _rx_thread_trigger() -> None:
            bridge.device.state.display_mode = DisplayMode.VIDEO_PRIVACY
            bridge.on_mode_changed(DisplayMode.VIDEO_PRIVACY, 0)

        t = threading.Thread(target=_rx_thread_trigger)
        t.start()
        t.join(timeout=2.0)

        await asyncio.wait_for(edit_done.wait(), timeout=2.0)
        assert len(edits) == 1
        embed, updated_view = edits[0]
        assert updated_view is view
        assert embed.footer.text == "最終操作: CoreS3 タッチ切替 -> プライバシー"
        mode_field = next(f.value for f in embed.fields if f.name == "現在の表示モード")
        assert "プライバシー保護" in mode_field
        assert view.btn_mode_privacy.style == discord.ButtonStyle.success
        assert view.btn_mode_face.style == discord.ButtonStyle.secondary
        assert view.btn_mode_video.style == discord.ButtonStyle.secondary

        # PC/Discord-originated mode change (source=1) does not trigger duplicate edit
        edits.clear()
        bridge.device.state.display_mode = DisplayMode.VIDEO
        bridge.on_mode_changed(DisplayMode.VIDEO, 1)
        await asyncio.sleep(0.05)
        assert len(edits) == 0

        # Panel returning discord.NotFound is cleanly pruned without crashing
        class DeletedMessage:
            channel = SimpleNamespace(id=2002)

            async def edit(self, *, embed=None, view=None) -> None:
                resp = SimpleNamespace(status=404, reason="Not Found")
                raise discord.NotFound(resp, "Unknown Message")

        panel_sync.register(DeletedMessage(), TelepresenceControlView(bridge, cooldown_sec=0.0))
        assert panel_sync.tracked_count == 2
        bridge.device.state.display_mode = DisplayMode.FACE
        await panel_sync.sync_panels(DisplayMode.FACE, source=0)
        assert panel_sync.tracked_count == 1

    asyncio.run(_run())


def test_discord_extra_view_led_and_dance_toggles_and_guards():
    async def _run() -> None:
        bridge = DummyBridge(connected=True, mode=DisplayMode.FACE)
        extra = TelepresenceExtraView(
            bridge, allowed_channel_id=555, cooldown_sec=0.0
        )
        buttons = [c for c in extra.children if isinstance(c, discord.ui.Button)]
        assert len(buttons) == 6
        assert [b.row for b in buttons] == [0, 0, 1, 1, 1, 1]
        btn_led, btn_dance, btn_mute, btn_low, btn_med, btn_high = buttons
        assert btn_led.label == "✨ キラキラ"
        assert btn_led.style == discord.ButtonStyle.secondary
        assert btn_dance.label == "🕺 ドパガキダンス"
        assert btn_dance.style == discord.ButtonStyle.secondary
        assert [b.label for b in (btn_mute, btn_low, btn_med, btn_high)] == [
            "🔇 ミュート",
            "🔉 小",
            "🔊 中",
            "📢 大",
        ]
        # Default volume is Medium (green highlight)
        assert btn_med.style == discord.ButtonStyle.success
        assert btn_mute.style == discord.ButtonStyle.secondary
        assert btn_low.style == discord.ButtonStyle.secondary
        assert btn_high.style == discord.ButtonStyle.secondary

        # Channel guard rejects clicks from wrong channel
        rejected = {}

        async def _send_msg(content: str, *, ephemeral: bool = False):
            rejected["content"] = content
            rejected["ephemeral"] = ephemeral

        wrong_ch = SimpleNamespace(
            channel_id=999,
            user=SimpleNamespace(display_name="Mallory"),
            response=SimpleNamespace(send_message=_send_msg),
        )
        await btn_led.callback(wrong_ch)
        assert rejected["ephemeral"] is True
        assert bridge.led_toggle_calls == []
        await btn_dance.callback(wrong_ch)
        assert bridge.dance_toggle_calls == []

        # Clicking in allowed channel toggles LED and Dance independently
        edits: list[str] = []

        async def _edit_msg(*, content=None, view=None):
            edits.append(content)

        ok_inter = SimpleNamespace(
            channel_id=555,
            user=SimpleNamespace(display_name="Alice"),
            response=SimpleNamespace(edit_message=_edit_msg),
        )
        await btn_led.callback(ok_inter)
        assert bridge.led_rainbow is True
        assert bridge.led_toggle_calls == [True]
        assert btn_led.label == "✨ キラキラ (ON)"
        assert btn_led.style == discord.ButtonStyle.success
        assert edits[-1] == format_extra_status_text(True, False, "Alice")

        await btn_dance.callback(ok_inter)
        assert bridge.dance_active is True
        assert bridge.dance_toggle_calls == [(True, True)]
        assert btn_dance.label == "🕺 ドパガキダンス (ON)"
        assert btn_dance.style == discord.ButtonStyle.success
        assert edits[-1] == format_extra_status_text(True, True, "Alice")

        await btn_dance.callback(ok_inter)
        assert bridge.dance_active is False
        assert bridge.dance_toggle_calls == [(True, True), (False, True)]
        assert btn_dance.label == "🕺 ドパガキダンス"
        assert btn_dance.style == discord.ButtonStyle.secondary
        assert edits[-1] == format_extra_status_text(True, False, "Alice")

        await btn_led.callback(ok_inter)
        assert bridge.led_rainbow is False
        assert bridge.led_toggle_calls == [True, False]
        assert btn_led.label == "✨ キラキラ"
        assert btn_led.style == discord.ButtonStyle.secondary
        assert edits[-1] == format_extra_status_text(False, False, "Alice")

        # Disconnected device rejects turning ON and reports 未接続
        bridge.device.connected = False
        await btn_dance.callback(ok_inter)
        assert bridge.dance_toggle_calls == [(True, True), (False, True)]
        assert "未接続" in edits[-1]

        # Turning OFF while USB is transiently disconnected MUST still succeed so the
        # button flips to OFF immediately and dance never restarts on reconnect.
        bridge.device.connected = True
        await btn_dance.callback(ok_inter)
        assert bridge.dance_active is True
        assert btn_dance.style == discord.ButtonStyle.success
        bridge.device.connected = False
        await btn_dance.callback(ok_inter)
        assert bridge.dance_active is False
        assert btn_dance.label == "🕺 ドパガキダンス"
        assert btn_dance.style == discord.ButtonStyle.secondary

        # PanelSyncManager auto-syncs extra panel when CoreS3 stops dance
        bridge.device.connected = True
        await btn_dance.callback(ok_inter)
        assert bridge.dance_active is True
        extra_edits: list[str] = []

        class FakeExtraMsg:
            channel_id = 555

            async def edit(self, *, content=None, view=None) -> None:
                extra_edits.append(content)

        sync_mgr = PanelSyncManager(bridge, loop=asyncio.get_running_loop())
        sync_mgr.register_extra(FakeExtraMsg(), extra)
        bridge.dance_active = False
        await sync_mgr.sync_extra_panels("CoreS3 タップ停止")
        assert btn_dance.label == "🕺 ドパガキダンス"
        assert btn_dance.style == discord.ButtonStyle.secondary
        assert "CoreS3 タップ停止" in extra_edits[-1]

        # Volume preset buttons update active highlight and trigger sample chime except Mute
        bridge.device.connected = True
        await btn_low.callback(ok_inter)
        assert bridge.volume_level == VolumeLevel.LOW
        assert bridge.volume_calls[-1] == (VolumeLevel.LOW, True)
        assert btn_low.style == discord.ButtonStyle.success
        assert btn_med.style == discord.ButtonStyle.secondary

        await btn_high.callback(ok_inter)
        assert bridge.volume_level == VolumeLevel.HIGH
        assert bridge.volume_calls[-1] == (VolumeLevel.HIGH, True)
        assert btn_high.style == discord.ButtonStyle.success
        assert btn_low.style == discord.ButtonStyle.secondary

        await btn_mute.callback(ok_inter)
        assert bridge.volume_level == VolumeLevel.MUTE
        assert bridge.volume_calls[-1] == (VolumeLevel.MUTE, False)
        assert btn_mute.style == discord.ButtonStyle.success
        assert btn_high.style == discord.ButtonStyle.secondary

        # Mute is still allowed even when device is transiently offline
        bridge.device.connected = False
        await btn_mute.callback(ok_inter)
        assert bridge.volume_level == VolumeLevel.MUTE

    asyncio.run(_run())
