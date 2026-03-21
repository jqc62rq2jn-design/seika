from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Literal

import discord
from discord import app_commands


@dataclass(frozen=True)
class SenryuCommandDeps:
    tree: app_commands.CommandTree
    store: Any
    is_operator: Any


class SenryuCommandHandlers:
    def __init__(self, deps: SenryuCommandDeps) -> None:
        self.deps = deps

    def register(self) -> None:
        @self.deps.tree.command(name="rank", description="このサーバーで川柳を詠んだ回数ランキング")
        async def rank(interaction: discord.Interaction) -> None:
            await self.rank(interaction)

        @self.deps.tree.command(name="detect", description="自分の川柳検出 on/off/status")
        @app_commands.describe(mode="on / off / status")
        async def detect(
            interaction: discord.Interaction,
            mode: Literal["on", "off", "status"] = "status",
        ) -> None:
            await self.detect(interaction, mode=mode)

        @self.deps.tree.command(name="mute", description="このチャンネルの川柳検出をミュート")
        async def mute(interaction: discord.Interaction) -> None:
            await self.mute(interaction, muted=True)

        @self.deps.tree.command(name="unmute", description="このチャンネルの川柳検出ミュートを解除")
        async def unmute(interaction: discord.Interaction) -> None:
            await self.mute(interaction, muted=False)

        @self.deps.tree.command(name="delete", description="自分の最新川柳を削除（管理者は user 指定可）")
        @app_commands.describe(user="削除対象ユーザー（管理者のみ他人を指定可）")
        async def delete(
            interaction: discord.Interaction,
            user: discord.User | discord.Member | None = None,
        ) -> None:
            await self.delete(interaction, user=user)

    async def rank(self, interaction: discord.Interaction) -> None:
        guild_id = getattr(getattr(interaction, "guild", None), "id", None)
        if not isinstance(guild_id, int) or guild_id <= 0:
            await interaction.response.send_message("サーバー内で使ってね。", ephemeral=True)
            return
        rows = await asyncio.to_thread(self.deps.store.rank_by_user, guild_id)
        if not rows:
            await interaction.response.send_message("まだ川柳は見つかってないよ。")
            return
        lines = [f"{idx}. {name} — {count}句" for idx, (name, count) in enumerate(rows, start=1)]
        await interaction.response.send_message("川柳ランキング\n" + "\n".join(lines))

    async def detect(self, interaction: discord.Interaction, *, mode: Literal["on", "off", "status"]) -> None:
        guild_id = getattr(getattr(interaction, "guild", None), "id", None)
        user_id = getattr(getattr(interaction, "user", None), "id", None)
        if not isinstance(guild_id, int) or guild_id <= 0 or not isinstance(user_id, int) or user_id <= 0:
            await interaction.response.send_message("サーバー内で使ってね。", ephemeral=True)
            return
        if mode == "status":
            enabled = await asyncio.to_thread(self.deps.store.user_detection_enabled, guild_id, user_id)
            await interaction.response.send_message(
                f"あなたの川柳検出は {'on' if enabled else 'off'} です。",
                ephemeral=True,
            )
            return
        enabled = mode == "on"
        await asyncio.to_thread(self.deps.store.set_user_detection_enabled, guild_id, user_id, enabled)
        await interaction.response.send_message(
            f"あなたの川柳検出を {'on' if enabled else 'off'} にしたよ。",
            ephemeral=True,
        )

    async def mute(self, interaction: discord.Interaction, *, muted: bool) -> None:
        guild_id = getattr(getattr(interaction, "guild", None), "id", None)
        channel_id = getattr(getattr(interaction, "channel", None), "id", None)
        user = getattr(interaction, "user", None)
        if not isinstance(guild_id, int) or guild_id <= 0 or not isinstance(channel_id, int) or channel_id <= 0:
            await interaction.response.send_message("サーバー内で使ってね。", ephemeral=True)
            return
        permissions = getattr(getattr(interaction, "permissions", None), "manage_channels", False)
        if not permissions and not bool(self.deps.is_operator(getattr(user, "id", 0))):
            await interaction.response.send_message(
                "チャンネル管理権限がある人だけ変更できるよ。",
                ephemeral=True,
            )
            return
        await asyncio.to_thread(self.deps.store.set_channel_muted, guild_id, channel_id, muted)
        await interaction.response.send_message(
            f"このチャンネルの川柳検出を {'ミュート' if muted else '再開'} したよ。",
            ephemeral=True,
        )

    async def delete(
        self,
        interaction: discord.Interaction,
        *,
        user: discord.User | discord.Member | None,
    ) -> None:
        guild_id = getattr(getattr(interaction, "guild", None), "id", None)
        actor_id = getattr(getattr(interaction, "user", None), "id", None)
        if not isinstance(guild_id, int) or guild_id <= 0 or not isinstance(actor_id, int) or actor_id <= 0:
            await interaction.response.send_message("サーバー内で使ってね。", ephemeral=True)
            return
        target_id = getattr(user, "id", actor_id)
        target_name = getattr(user, "display_name", None) or getattr(user, "name", None) or "あなた"
        permissions = getattr(getattr(interaction, "permissions", None), "manage_guild", False)
        if target_id != actor_id and not permissions and not bool(self.deps.is_operator(actor_id)):
            await interaction.response.send_message(
                "他の人の句を消すにはサーバー管理権限が必要だよ。",
                ephemeral=True,
            )
            return
        deleted = await asyncio.to_thread(self.deps.store.delete_latest_entry, guild_id, target_id)
        if deleted is None:
            await interaction.response.send_message(
                f"{target_name} の削除できる川柳が見つからなかったよ。",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            "川柳を削除したよ。\n"
            f"{deleted.lines[0]}\n{deleted.lines[1]}\n{deleted.lines[2]}",
            ephemeral=True,
        )
