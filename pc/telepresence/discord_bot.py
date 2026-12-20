"""Stage 2 MVP Discord Bot with interactive button UI for remote Stack-chan control."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from .controller import TelepresenceBridge
from .protocol import DEFAULT_VOLUME_LEVEL, DisplayMode, Expression, VolumeLevel

logger = logging.getLogger(__name__)

DEFAULT_YAW_STEP_DEG = 15.0
DEFAULT_PITCH_STEP_DEG = 10.0


def format_mode_label(mode: DisplayMode, privacy_block_size: int = 10) -> str:
    if mode == DisplayMode.FACE:
        return "😊 ｽﾀｯｸﾁｬﾝ顔モード（リップシンク）"
    if mode == DisplayMode.VIDEO:
        return "🎥 仮想カメラ映像モード（そのまま描画）"
    return f"🧩 仮想カメラ映像モード（プライバシー保護 / {privacy_block_size}pxモザイク）"


def format_mode_short_label(mode: DisplayMode) -> str:
    if mode == DisplayMode.FACE:
        return "顔"
    if mode == DisplayMode.VIDEO:
        return "映像"
    return "プライバシー"


def format_volume_label(level: VolumeLevel) -> str:
    labels = {
        VolumeLevel.MUTE: "🔇 ミュート",
        VolumeLevel.LOW: "🔉 小",
        VolumeLevel.MEDIUM: "🔊 中",
        VolumeLevel.HIGH: "📢 大",
    }
    return labels.get(VolumeLevel(level), "🔊 中")


def format_extra_status_text(
    led_on: bool,
    dance_on: bool = False,
    actor: Optional[str] = None,
    volume_level: VolumeLevel = DEFAULT_VOLUME_LEVEL,
) -> str:
    led_part = "✨ LED：🌈 ON" if led_on else "✨ LED：OFF"
    dance_part = "🕺 ダンス中！" if dance_on else "🕺 ダンス：OFF"
    vol_part = f"音量：{format_volume_label(volume_level)}"
    base = f"{led_part} ｜ {dance_part} ｜ {vol_part}"
    if actor:
        return f"{base}（{actor}）"
    return base


def format_led_status_text(enabled: bool, actor: Optional[str] = None) -> str:
    return format_extra_status_text(led_on=enabled, dance_on=False, actor=actor)


def format_expression_label(expr: Expression) -> str:
    labels = {
        Expression.NEUTRAL: "🙂 通常",
        Expression.HAPPY: "😄 うれしい",
        Expression.SLEEPY: "😪 ねむい",
        Expression.SURPRISED: "😮 おどろき",
        Expression.SAD: "😢 かなしい",
        Expression.ANGRY: "😠 怒った",
        Expression.DOUBT: "🤔 ぎもん",
    }
    return labels.get(expr, f"🙂 {expr.name}")


def format_battery_label(battery_pct: int, connected: bool = True) -> str:
    if not connected or battery_pct < 0:
        return "🔋 未取得"
    pct = max(0, min(100, int(battery_pct)))
    if pct <= 20:
        return f"🪫 {pct}%（要充電）"
    return f"🔋 {pct}%"


def build_status_embed(
    bridge: TelepresenceBridge, last_actor: Optional[str] = None
) -> discord.Embed:
    st = bridge.state
    connected = bridge.device.connected
    color = discord.Color.green() if connected else discord.Color.red()
    block_size = getattr(bridge, "privacy_block_size", 10)
    mode_label = format_mode_label(st.display_mode, block_size)
    expr_label = format_expression_label(getattr(bridge, "expression", Expression.NEUTRAL))
    battery_label = format_battery_label(st.battery_pct, connected=connected)

    embed = discord.Embed(
        title="🤖 ｽﾀｯｸﾁｬﾝ テレプレゼンス操作パネル",
        description="下のボタンで現地のｽﾀｯｸﾁｬﾝの向き（視線）・表示モード・表情を遠隔操作できます。",
        color=color,
    )
    embed.add_field(
        name="接続状態",
        value=f"{'🟢 オンライン' if connected else '🔴 未接続'} (`{bridge.device.port or '-'}`)",
        inline=True,
    )
    embed.add_field(name="現在の表示モード", value=mode_label, inline=True)
    embed.add_field(
        name="首の角度 (Yaw / Pitch)",
        value=f"`{st.yaw_deg:+.1f}°` / `{st.pitch_deg:+.1f}°`\n(範囲: Yaw `{st.yaw_min_deg}..{st.yaw_max_deg}°`, Pitch `{st.pitch_min_deg}..{st.pitch_max_deg}°`)",
        inline=False,
    )
    embed.add_field(name="現在の表情", value=expr_label, inline=True)
    embed.add_field(
        name="カメラ配信",
        value=f"{'🟢 ON' if st.camera_enabled else '⚪ OFF'} ({bridge.cam_fps:.1f} fps)",
        inline=True,
    )
    embed.add_field(name="バッテリー残量", value=battery_label, inline=True)
    if last_actor:
        embed.set_footer(text=f"最終操作: {last_actor}")
    return embed


class TelepresenceControlView(discord.ui.View):
    """Interactive Discord Button UI (works on PC, smartphone, and tablet)."""

    def __init__(
        self,
        bridge: TelepresenceBridge,
        allowed_channel_id: Optional[int] = None,
        allowed_role_id: Optional[int] = None,
        cooldown_sec: float = 0.25,
    ) -> None:
        super().__init__(timeout=None)
        self.bridge = bridge
        self.allowed_channel_id = allowed_channel_id
        self.allowed_role_id = allowed_role_id
        self.cooldown_sec = cooldown_sec
        self._last_action_ts = 0.0
        self._sync_mode_button_styles()

    def _sync_mode_button_styles(self) -> None:
        """Highlight the active display mode button in green (success)."""
        cur = self.bridge.state.display_mode
        self.btn_mode_face.style = (
            discord.ButtonStyle.success
            if cur == DisplayMode.FACE
            else discord.ButtonStyle.secondary
        )
        self.btn_mode_video.style = (
            discord.ButtonStyle.success
            if cur == DisplayMode.VIDEO
            else discord.ButtonStyle.secondary
        )
        self.btn_mode_privacy.style = (
            discord.ButtonStyle.success
            if cur == DisplayMode.VIDEO_PRIVACY
            else discord.ButtonStyle.secondary
        )

    async def _guard(self, interaction: discord.Interaction) -> bool:
        if self.allowed_channel_id and interaction.channel_id != self.allowed_channel_id:
            await interaction.response.send_message(
                "このチャンネルでは操作できません。", ephemeral=True
            )
            return False
        if self.allowed_role_id and isinstance(interaction.user, discord.Member):
            role_ids = {r.id for r in interaction.user.roles}
            if self.allowed_role_id not in role_ids:
                await interaction.response.send_message(
                    "操作権限ロールがありません。", ephemeral=True
                )
                return False
        now = time.monotonic()
        if now - self._last_action_ts < self.cooldown_sec:
            await interaction.response.defer()
            return False
        self._last_action_ts = now
        if not self.bridge.device.connected:
            self._sync_mode_button_styles()
            await interaction.response.edit_message(
                embed=build_status_embed(
                    self.bridge, f"{interaction.user.display_name} (未接続)"
                ),
                view=self,
            )
            return False
        return True

    async def _move(
        self, interaction: discord.Interaction, yaw_sign: int, pitch_sign: int, label: str
    ) -> None:
        if not await self._guard(interaction):
            return
        self.bridge.device.move_relative(
            yaw_sign * DEFAULT_YAW_STEP_DEG, pitch_sign * DEFAULT_PITCH_STEP_DEG
        )
        await asyncio.sleep(0.08)
        self._sync_mode_button_styles()
        await interaction.response.edit_message(
            embed=build_status_embed(
                self.bridge, f"{interaction.user.display_name}: {label}"
            ),
            view=self,
        )

    async def _set_mode(
        self, interaction: discord.Interaction, mode: DisplayMode, label: str
    ) -> None:
        if not await self._guard(interaction):
            return
        self.bridge.device.set_mode(mode)
        await asyncio.sleep(0.08)
        self._sync_mode_button_styles()
        await interaction.response.edit_message(
            embed=build_status_embed(
                self.bridge,
                f"{interaction.user.display_name}: モード={label}",
            ),
            view=self,
        )

    async def _set_expression(
        self, interaction: discord.Interaction, expr: Expression, label: str
    ) -> None:
        if not await self._guard(interaction):
            return
        self.bridge.set_expression(expr)
        self._sync_mode_button_styles()
        await interaction.response.edit_message(
            embed=build_status_embed(
                self.bridge, f"{interaction.user.display_name}: 表情={label}"
            ),
            view=self,
        )

    # Row 0: Up-Left, Up, Up-Right, Face Mode
    @discord.ui.button(label="↖", style=discord.ButtonStyle.secondary, row=0)
    async def btn_up_left(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._move(interaction, -1, +1, "左上")

    @discord.ui.button(label="⬆️ 上", style=discord.ButtonStyle.primary, row=0)
    async def btn_up(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._move(interaction, 0, +1, "上")

    @discord.ui.button(label="↗", style=discord.ButtonStyle.secondary, row=0)
    async def btn_up_right(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._move(interaction, +1, +1, "右上")

    @discord.ui.button(label="表示モード：ｽﾀｯｸﾁｬﾝの顔", style=discord.ButtonStyle.secondary, row=0)
    async def btn_mode_face(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._set_mode(interaction, DisplayMode.FACE, "顔")

    # Row 1: Left, Home, Right, Video Mode
    @discord.ui.button(label="⬅️ 左", style=discord.ButtonStyle.primary, row=1)
    async def btn_left(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._move(interaction, -1, 0, "左")

    @discord.ui.button(label="正面", style=discord.ButtonStyle.secondary, row=1)
    async def btn_home(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if not await self._guard(interaction):
            return
        self.bridge.device.go_home()
        await asyncio.sleep(0.08)
        self._sync_mode_button_styles()
        await interaction.response.edit_message(
            embed=build_status_embed(
                self.bridge, f"{interaction.user.display_name}: 正面へ戻る"
            ),
            view=self,
        )

    @discord.ui.button(label="➡️ 右", style=discord.ButtonStyle.primary, row=1)
    async def btn_right(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._move(interaction, +1, 0, "右")

    @discord.ui.button(label="表示モード：カメラ映像（そのまま）", style=discord.ButtonStyle.secondary, row=1)
    async def btn_mode_video(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._set_mode(interaction, DisplayMode.VIDEO, "映像")

    # Row 2: Down-Left, Down, Down-Right, Privacy Mode
    @discord.ui.button(label="↙", style=discord.ButtonStyle.secondary, row=2)
    async def btn_down_left(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._move(interaction, -1, -1, "左下")

    @discord.ui.button(label="⬇️ 下", style=discord.ButtonStyle.primary, row=2)
    async def btn_down(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._move(interaction, 0, -1, "下")

    @discord.ui.button(label="↘", style=discord.ButtonStyle.secondary, row=2)
    async def btn_down_right(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._move(interaction, +1, -1, "右下")

    @discord.ui.button(label="表示モード：カメラ映像（プライバシー保護）", style=discord.ButtonStyle.secondary, row=2)
    async def btn_mode_privacy(
        self, interaction: discord.Interaction, _: discord.ui.Button
    ) -> None:
        await self._set_mode(interaction, DisplayMode.VIDEO_PRIVACY, "プライバシー")

    # Row 3: Expressions (1/2)
    @discord.ui.button(label="🙂 通常", style=discord.ButtonStyle.secondary, row=3)
    async def btn_expr_neutral(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._set_expression(interaction, Expression.NEUTRAL, "通常")

    @discord.ui.button(label="😄 うれしい", style=discord.ButtonStyle.secondary, row=3)
    async def btn_expr_happy(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._set_expression(interaction, Expression.HAPPY, "うれしい")

    @discord.ui.button(label="😮 おどろき", style=discord.ButtonStyle.secondary, row=3)
    async def btn_expr_surprised(
        self, interaction: discord.Interaction, _: discord.ui.Button
    ) -> None:
        await self._set_expression(interaction, Expression.SURPRISED, "おどろき")

    # Row 4: Expressions (2/2)
    @discord.ui.button(label="😠 怒った", style=discord.ButtonStyle.secondary, row=4)
    async def btn_expr_angry(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._set_expression(interaction, Expression.ANGRY, "怒った")

    @discord.ui.button(label="😢 かなしい", style=discord.ButtonStyle.secondary, row=4)
    async def btn_expr_sad(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._set_expression(interaction, Expression.SAD, "かなしい")

    @discord.ui.button(label="🤔 ぎもん", style=discord.ButtonStyle.secondary, row=4)
    async def btn_expr_doubt(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._set_expression(interaction, Expression.DOUBT, "ぎもん")


class TelepresenceExtraView(discord.ui.View):
    """Compact follow-up sub-panel positioned right beneath the main 5-row panel."""

    def __init__(
        self,
        bridge: TelepresenceBridge,
        allowed_channel_id: Optional[int] = None,
        allowed_role_id: Optional[int] = None,
        cooldown_sec: float = 0.25,
    ) -> None:
        super().__init__(timeout=None)
        self.bridge = bridge
        self.allowed_channel_id = allowed_channel_id
        self.allowed_role_id = allowed_role_id
        self.cooldown_sec = cooldown_sec
        self._last_action_ts = 0.0
        self._sync_extra_button_styles()

    def _sync_extra_button_styles(self) -> None:
        led_on = bool(getattr(self.bridge, "led_rainbow", False))
        if led_on:
            self.btn_led_rainbow.label = "✨ キラキラ (ON)"
            self.btn_led_rainbow.style = discord.ButtonStyle.success
        else:
            self.btn_led_rainbow.label = "✨ キラキラ"
            self.btn_led_rainbow.style = discord.ButtonStyle.secondary

        dance_on = bool(getattr(self.bridge, "dance_active", False))
        if dance_on:
            self.btn_dance.label = "🕺 ドパガキダンス (ON)"
            self.btn_dance.style = discord.ButtonStyle.success
        else:
            self.btn_dance.label = "🕺 ドパガキダンス"
            self.btn_dance.style = discord.ButtonStyle.secondary

        cur_vol = VolumeLevel(getattr(self.bridge, "volume_level", DEFAULT_VOLUME_LEVEL))
        self.btn_vol_mute.style = (
            discord.ButtonStyle.success
            if cur_vol == VolumeLevel.MUTE
            else discord.ButtonStyle.secondary
        )
        self.btn_vol_low.style = (
            discord.ButtonStyle.success
            if cur_vol == VolumeLevel.LOW
            else discord.ButtonStyle.secondary
        )
        self.btn_vol_medium.style = (
            discord.ButtonStyle.success
            if cur_vol == VolumeLevel.MEDIUM
            else discord.ButtonStyle.secondary
        )
        self.btn_vol_high.style = (
            discord.ButtonStyle.success
            if cur_vol == VolumeLevel.HIGH
            else discord.ButtonStyle.secondary
        )

    def _current_status_text(self, actor: Optional[str] = None) -> str:
        return format_extra_status_text(
            led_on=bool(getattr(self.bridge, "led_rainbow", False)),
            dance_on=bool(getattr(self.bridge, "dance_active", False)),
            actor=actor,
            volume_level=VolumeLevel(
                getattr(self.bridge, "volume_level", DEFAULT_VOLUME_LEVEL)
            ),
        )

    async def _guard(
        self, interaction: discord.Interaction, allow_offline: bool = False
    ) -> bool:
        if self.allowed_channel_id and interaction.channel_id != self.allowed_channel_id:
            await interaction.response.send_message(
                "このチャンネルでは操作できません。", ephemeral=True
            )
            return False
        if self.allowed_role_id and isinstance(interaction.user, discord.Member):
            role_ids = {r.id for r in interaction.user.roles}
            if self.allowed_role_id not in role_ids:
                await interaction.response.send_message(
                    "操作権限ロールがありません。", ephemeral=True
                )
                return False
        now = time.monotonic()
        if not allow_offline and (now - self._last_action_ts < self.cooldown_sec):
            await interaction.response.defer()
            return False
        self._last_action_ts = now
        if not allow_offline and not self.bridge.device.connected:
            self._sync_extra_button_styles()
            await interaction.response.edit_message(
                content=self._current_status_text(
                    f"{interaction.user.display_name} / 未接続"
                ),
                view=self,
            )
            return False
        return True

    @discord.ui.button(label="✨ キラキラ", style=discord.ButtonStyle.secondary, row=0)
    async def btn_led_rainbow(
        self, interaction: discord.Interaction, _: discord.ui.Button
    ) -> None:
        currently_on = bool(getattr(self.bridge, "led_rainbow", False))
        # Always allow turning OFF even if USB is transiently reconnecting
        if not await self._guard(interaction, allow_offline=currently_on):
            return
        next_on = not currently_on
        self.bridge.set_led_rainbow(next_on)
        self._sync_extra_button_styles()
        await interaction.response.edit_message(
            content=self._current_status_text(interaction.user.display_name),
            view=self,
        )

    @discord.ui.button(label="🕺 ドパガキダンス", style=discord.ButtonStyle.secondary, row=0)
    async def btn_dance(
        self, interaction: discord.Interaction, _: discord.ui.Button
    ) -> None:
        currently_on = bool(getattr(self.bridge, "dance_active", False))
        # Always allow turning OFF even if USB is transiently reconnecting so the button
        # immediately flips to OFF and never restarts dancing on reconnect.
        if not await self._guard(interaction, allow_offline=currently_on):
            return
        next_on = not currently_on
        self.bridge.set_dance(next_on, sound=True)
        self._sync_extra_button_styles()
        await interaction.response.edit_message(
            content=self._current_status_text(interaction.user.display_name),
            view=self,
        )

    async def _set_volume(
        self, interaction: discord.Interaction, level: VolumeLevel
    ) -> None:
        # Always allow Mute even if USB is transiently reconnecting
        allow_offline = level == VolumeLevel.MUTE
        if not await self._guard(interaction, allow_offline=allow_offline):
            return
        self.bridge.set_volume_level(level, play_sample=(level != VolumeLevel.MUTE))
        self._sync_extra_button_styles()
        await interaction.response.edit_message(
            content=self._current_status_text(interaction.user.display_name),
            view=self,
        )

    # Row 1: SE / Dance volume presets (Mute / Low / Medium[default] / High)
    @discord.ui.button(label="🔇 ミュート", style=discord.ButtonStyle.secondary, row=1)
    async def btn_vol_mute(
        self, interaction: discord.Interaction, _: discord.ui.Button
    ) -> None:
        await self._set_volume(interaction, VolumeLevel.MUTE)

    @discord.ui.button(label="🔉 小", style=discord.ButtonStyle.secondary, row=1)
    async def btn_vol_low(
        self, interaction: discord.Interaction, _: discord.ui.Button
    ) -> None:
        await self._set_volume(interaction, VolumeLevel.LOW)

    @discord.ui.button(label="🔊 中", style=discord.ButtonStyle.success, row=1)
    async def btn_vol_medium(
        self, interaction: discord.Interaction, _: discord.ui.Button
    ) -> None:
        await self._set_volume(interaction, VolumeLevel.MEDIUM)

    @discord.ui.button(label="📢 大", style=discord.ButtonStyle.secondary, row=1)
    async def btn_vol_high(
        self, interaction: discord.Interaction, _: discord.ui.Button
    ) -> None:
        await self._set_volume(interaction, VolumeLevel.HIGH)


class PanelSyncManager:
    """Tracks active /stackchan panel messages and auto-syncs them when CoreS3 changes mode."""

    def __init__(
        self,
        bridge: TelepresenceBridge,
        loop: Optional[asyncio.AbstractEventLoop] = None,
    ) -> None:
        self.bridge = bridge
        self._loop: Optional[asyncio.AbstractEventLoop] = loop
        # Latest panel (message, view) per channel_id
        self._panels: dict[int, tuple[discord.Message, TelepresenceControlView]] = {}
        self._extra_panels: dict[int, tuple[discord.Message, TelepresenceExtraView]] = {}

    def set_loop(self, loop: Optional[asyncio.AbstractEventLoop]) -> None:
        self._loop = loop

    def register(self, message: discord.Message, view: TelepresenceControlView) -> None:
        channel_id = getattr(message, "channel_id", None)
        if channel_id is None:
            ch = getattr(message, "channel", None)
            channel_id = getattr(ch, "id", None)
        if channel_id is None:
            channel_id = id(message)
        self._panels[int(channel_id)] = (message, view)

    def register_extra(
        self, message: discord.Message, view: TelepresenceExtraView
    ) -> None:
        channel_id = getattr(message, "channel_id", None)
        if channel_id is None:
            ch = getattr(message, "channel", None)
            channel_id = getattr(ch, "id", None)
        if channel_id is None:
            channel_id = id(message)
        self._extra_panels[int(channel_id)] = (message, view)

    @property
    def tracked_count(self) -> int:
        return len(self._panels)

    async def sync_extra_panels(self, actor: Optional[str] = None) -> None:
        if not self._extra_panels:
            return
        for ch_id, (msg, view) in list(self._extra_panels.items()):
            try:
                view._sync_extra_button_styles()
                await msg.edit(content=view._current_status_text(actor), view=view)
            except (discord.NotFound, discord.Forbidden) as exc:
                logger.debug(
                    "Removing unreachable Discord extra panel in channel %s: %s", ch_id, exc
                )
                if self._extra_panels.get(ch_id, (None, None))[0] is msg:
                    self._extra_panels.pop(ch_id, None)
            except discord.HTTPException as exc:
                logger.warning(
                    "Failed to auto-sync Discord extra panel in channel %s: %s", ch_id, exc
                )
            except Exception as exc:
                logger.warning(
                    "Unexpected error syncing Discord extra panel in channel %s: %s", ch_id, exc
                )

    def schedule_extra_sync(self, actor: Optional[str] = None) -> Optional[asyncio.Future]:
        """Thread-safe callback invoked from bridge RX thread when CoreS3 stops dance."""
        loop = self._loop
        if loop is None or loop.is_closed() or not loop.is_running():
            logger.debug("Discord event loop not running; skipping extra panel auto-sync")
            return None
        try:
            return asyncio.run_coroutine_threadsafe(self.sync_extra_panels(actor), loop)
        except Exception as exc:
            logger.warning("Could not schedule Discord extra panel auto-sync: %s", exc)
            return None

    async def sync_panels(self, mode: DisplayMode, source: int = 0) -> None:
        if not self._panels:
            return
        actor = (
            f"CoreS3 タッチ切替 -> {format_mode_short_label(mode)}"
            if source == 0
            else f"PC 切替 -> {format_mode_short_label(mode)}"
        )
        for ch_id, (msg, view) in list(self._panels.items()):
            try:
                view._sync_mode_button_styles()
                embed = build_status_embed(self.bridge, last_actor=actor)
                await msg.edit(embed=embed, view=view)
            except (discord.NotFound, discord.Forbidden) as exc:
                logger.debug("Removing unreachable Discord panel in channel %s: %s", ch_id, exc)
                if self._panels.get(ch_id, (None, None))[0] is msg:
                    self._panels.pop(ch_id, None)
            except discord.HTTPException as exc:
                logger.warning("Failed to auto-sync Discord panel in channel %s: %s", ch_id, exc)
            except Exception as exc:
                logger.warning("Unexpected error syncing Discord panel in channel %s: %s", ch_id, exc)

    def schedule_mode_sync(self, mode: DisplayMode, source: int) -> Optional[asyncio.Future]:
        """Thread-safe callback invoked from bridge RX thread on CoreS3 mode changes."""
        if source != 0:
            # Discord/PC-originated switches already edit the panel in their interaction handler.
            return None
        loop = self._loop
        if loop is None or loop.is_closed() or not loop.is_running():
            logger.debug("Discord event loop not running; skipping panel auto-sync")
            return None
        try:
            return asyncio.run_coroutine_threadsafe(self.sync_panels(mode, source), loop)
        except Exception as exc:
            logger.warning("Could not schedule Discord panel auto-sync: %s", exc)
            return None


def create_discord_bot(
    bridge: TelepresenceBridge,
    allowed_channel_id: Optional[int] = None,
    allowed_role_id: Optional[int] = None,
) -> commands.Bot:
    intents = discord.Intents.default()
    intents.message_content = True
    bot = commands.Bot(command_prefix="!", intents=intents)
    panel_sync = PanelSyncManager(bridge)
    setattr(bot, "panel_sync", panel_sync)

    prev_on_mode_changed = bridge.on_mode_changed

    def _on_bridge_mode_changed(mode: DisplayMode, source: int) -> None:
        if prev_on_mode_changed is not None:
            try:
                prev_on_mode_changed(mode, source)
            except Exception as exc:
                logger.warning("Previous on_mode_changed callback error: %s", exc)
        # Prefer explicitly captured loop, fall back to bot.loop if running
        try:
            bot_loop = getattr(bot, "loop", None)
            if isinstance(bot_loop, asyncio.AbstractEventLoop) and bot_loop.is_running():
                panel_sync.set_loop(bot_loop)
        except Exception:
            pass
        panel_sync.schedule_mode_sync(mode, source)

    bridge.on_mode_changed = _on_bridge_mode_changed

    prev_on_extra_changed = getattr(bridge, "on_extra_changed", None)

    def _on_bridge_extra_changed(actor: str) -> None:
        if prev_on_extra_changed is not None:
            try:
                prev_on_extra_changed(actor)
            except Exception as exc:
                logger.warning("Previous on_extra_changed callback error: %s", exc)
        try:
            bot_loop = getattr(bot, "loop", None)
            if isinstance(bot_loop, asyncio.AbstractEventLoop) and bot_loop.is_running():
                panel_sync.set_loop(bot_loop)
        except Exception:
            pass
        panel_sync.schedule_extra_sync(actor)

    bridge.on_extra_changed = _on_bridge_extra_changed

    @bot.event
    async def on_ready() -> None:
        panel_sync.set_loop(asyncio.get_running_loop())
        try:
            synced = await bot.tree.sync()
            logger.info("Discord Bot ready as %s (synced %d slash commands)", bot.user, len(synced))
        except Exception as exc:
            logger.warning("Slash command sync warning: %s", exc)

    @bot.tree.command(name="stackchan", description="ｽﾀｯｸﾁｬﾝ遠隔操作パネルを表示します")
    async def slash_stackchan(interaction: discord.Interaction) -> None:
        panel_sync.set_loop(asyncio.get_running_loop())
        if allowed_channel_id and interaction.channel_id != allowed_channel_id:
            await interaction.response.send_message(
                "指定チャンネルで `/stackchan` を実行してください。", ephemeral=True
            )
            return
        view = TelepresenceControlView(
            bridge, allowed_channel_id=allowed_channel_id, allowed_role_id=allowed_role_id
        )
        await interaction.response.send_message(
            embed=build_status_embed(bridge), view=view
        )
        try:
            msg = await interaction.original_response()
            panel_sync.register(msg, view)
        except Exception as exc:
            logger.debug("Could not register slash panel for auto-sync: %s", exc)
        extra_view = TelepresenceExtraView(
            bridge, allowed_channel_id=allowed_channel_id, allowed_role_id=allowed_role_id
        )
        extra_msg = await interaction.followup.send(
            content=format_extra_status_text(
                led_on=bool(getattr(bridge, "led_rainbow", False)),
                dance_on=bool(getattr(bridge, "dance_active", False)),
                volume_level=VolumeLevel(
                    getattr(bridge, "volume_level", DEFAULT_VOLUME_LEVEL)
                ),
            ),
            view=extra_view,
            wait=True,
        )
        if extra_msg is not None:
            panel_sync.register_extra(extra_msg, extra_view)

    @bot.command(name="stackchan")
    async def prefix_stackchan(ctx: commands.Context) -> None:
        panel_sync.set_loop(asyncio.get_running_loop())
        if allowed_channel_id and ctx.channel.id != allowed_channel_id:
            return
        view = TelepresenceControlView(
            bridge, allowed_channel_id=allowed_channel_id, allowed_role_id=allowed_role_id
        )
        msg = await ctx.send(embed=build_status_embed(bridge), view=view)
        panel_sync.register(msg, view)
        extra_view = TelepresenceExtraView(
            bridge, allowed_channel_id=allowed_channel_id, allowed_role_id=allowed_role_id
        )
        extra_msg = await ctx.send(
            content=format_extra_status_text(
                led_on=bool(getattr(bridge, "led_rainbow", False)),
                dance_on=bool(getattr(bridge, "dance_active", False)),
                volume_level=VolumeLevel(
                    getattr(bridge, "volume_level", DEFAULT_VOLUME_LEVEL)
                ),
            ),
            view=extra_view,
        )
        panel_sync.register_extra(extra_msg, extra_view)

    return bot
