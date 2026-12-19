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
from .protocol import DisplayMode, Expression

logger = logging.getLogger(__name__)

DEFAULT_YAW_STEP_DEG = 12.0
DEFAULT_PITCH_STEP_DEG = 8.0


def format_mode_label(mode: DisplayMode, privacy_block_size: int = 10) -> str:
    if mode == DisplayMode.FACE:
        return "😊 ｽﾀｯｸﾁｬﾝ顔モード（リップシンク）"
    if mode == DisplayMode.VIDEO:
        return "🎥 仮想カメラ映像モード（そのまま描画）"
    return f"🧩 仮想カメラ映像モード（プライバシー保護 / {privacy_block_size}pxモザイク）"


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


def build_status_embed(
    bridge: TelepresenceBridge, last_actor: Optional[str] = None
) -> discord.Embed:
    st = bridge.state
    connected = bridge.device.connected
    color = discord.Color.green() if connected else discord.Color.red()
    block_size = getattr(bridge, "privacy_block_size", 10)
    mode_label = format_mode_label(st.display_mode, block_size)
    expr_label = format_expression_label(getattr(bridge, "expression", Expression.NEUTRAL))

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

    @discord.ui.button(label="😊 顔", style=discord.ButtonStyle.secondary, row=0)
    async def btn_mode_face(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._set_mode(interaction, DisplayMode.FACE, "顔")

    # Row 1: Left, Home, Right, Video Mode
    @discord.ui.button(label="⬅️ 左", style=discord.ButtonStyle.primary, row=1)
    async def btn_left(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._move(interaction, -1, 0, "左")

    @discord.ui.button(label="🎯 正面", style=discord.ButtonStyle.secondary, row=1)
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

    @discord.ui.button(label="🎥 映像", style=discord.ButtonStyle.secondary, row=1)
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

    @discord.ui.button(label="🟦 プライバシー", style=discord.ButtonStyle.secondary, row=2)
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

    # Row 4: Expressions (2/2) + Refresh
    @discord.ui.button(label="😠 怒った", style=discord.ButtonStyle.secondary, row=4)
    async def btn_expr_angry(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._set_expression(interaction, Expression.ANGRY, "怒った")

    @discord.ui.button(label="😢 かなしい", style=discord.ButtonStyle.secondary, row=4)
    async def btn_expr_sad(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._set_expression(interaction, Expression.SAD, "かなしい")

    @discord.ui.button(label="🤔 ぎもん", style=discord.ButtonStyle.secondary, row=4)
    async def btn_expr_doubt(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._set_expression(interaction, Expression.DOUBT, "ぎもん")

    @discord.ui.button(label="🔄 更新", style=discord.ButtonStyle.secondary, row=4)
    async def btn_refresh(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if not await self._guard(interaction):
            return
        self.bridge.device.send_hello()
        await asyncio.sleep(0.08)
        self._sync_mode_button_styles()
        await interaction.response.edit_message(
            embed=build_status_embed(
                self.bridge, f"{interaction.user.display_name}: 状態更新"
            ),
            view=self,
        )


def create_discord_bot(
    bridge: TelepresenceBridge,
    allowed_channel_id: Optional[int] = None,
    allowed_role_id: Optional[int] = None,
) -> commands.Bot:
    intents = discord.Intents.default()
    intents.message_content = True
    bot = commands.Bot(command_prefix="!", intents=intents)

    @bot.event
    async def on_ready() -> None:
        try:
            synced = await bot.tree.sync()
            logger.info("Discord Bot ready as %s (synced %d slash commands)", bot.user, len(synced))
        except Exception as exc:
            logger.warning("Slash command sync warning: %s", exc)

    @bot.tree.command(name="stackchan", description="ｽﾀｯｸﾁｬﾝ遠隔操作パネルを表示します")
    async def slash_stackchan(interaction: discord.Interaction) -> None:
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

    @bot.command(name="stackchan")
    async def prefix_stackchan(ctx: commands.Context) -> None:
        if allowed_channel_id and ctx.channel.id != allowed_channel_id:
            return
        view = TelepresenceControlView(
            bridge, allowed_channel_id=allowed_channel_id, allowed_role_id=allowed_role_id
        )
        await ctx.send(embed=build_status_embed(bridge), view=view)

    return bot
