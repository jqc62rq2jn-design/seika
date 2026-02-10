from __future__ import annotations

import random
from collections import deque
from typing import Any

import discord

from features.common import can_call_openai
from seika_env import SeikaConfig
from seika_state import RuntimeState
from usage_tracker import UsageTracker, utc_now


class JoinFeature:
    def __init__(
        self,
        *,
        config: SeikaConfig,
        state: RuntimeState,
        usage_tracker: UsageTracker,
        openai_client: Any,
        discord_client: discord.Client,
    ) -> None:
        self.config = config
        self.state = state
        self.usage_tracker = usage_tracker
        self.openai_client = openai_client
        self.discord_client = discord_client

    def should_try_join(self, message: discord.Message, channel_id: int) -> bool:
        if not can_call_openai(
            config=self.config,
            state=self.state,
            usage_tracker=self.usage_tracker,
            channel_id=channel_id,
        ):
            return False
        if self.state.messages_since_join[channel_id] < self.config.join_min_messages:
            return False

        context = self.state.recent_messages[channel_id]
        unique_authors = {item["author_id"] for item in context}
        if len(unique_authors) < 2:
            return False

        probability = self.config.join_probability
        if self.discord_client.user and self.discord_client.user in message.mentions:
            probability = min(0.75, probability * self.config.join_mention_boost)
        return random.random() < probability

    def build_prompt(self, channel_name: str, context: deque[dict]) -> list[dict]:
        lines = [f"{m['author_name']}: {m['text']}" for m in context if m["text"]]
        transcript = "\n".join(lines[-self.config.join_context_messages :])

        system_prompt = (
            "あなたはDiscordサーバーの参加者として、たまに自然に会話へ参加します。"
            "返答は日本語で1〜2文、簡潔に。"
            "断定しすぎず、攻撃的・説教口調・宣伝は避ける。"
            "わからない事実は推測で断言しない。"
        )
        user_prompt = (
            f"チャンネル: {channel_name}\n"
            "最近の会話:\n"
            f"{transcript}\n\n"
            "今の流れに自然に混ざる短い一言を返してください。"
        )
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

    async def generate_join(self, channel_name: str, context: deque[dict]) -> tuple[str, int]:
        response = await self.openai_client.chat.completions.create(
            model=self.config.openai_model,
            messages=self.build_prompt(channel_name, context),
            temperature=0.9,
            max_completion_tokens=self.config.join_max_completion_tokens,
        )
        text = (response.choices[0].message.content or "").strip()
        used_tokens = int(getattr(response.usage, "total_tokens", 0) or 0)
        return text, used_tokens

    async def handle_message(self, message: discord.Message, channel_id: int) -> bool:
        if not self.should_try_join(message, channel_id):
            return False
        if self.state.generation_lock.locked():
            return False

        async with self.state.generation_lock:
            if not self.should_try_join(message, channel_id):
                return False

            try:
                join_text, used_tokens = await self.generate_join(
                    getattr(message.channel, "name", "unknown"),
                    self.state.recent_messages[channel_id],
                )
                if not join_text:
                    return False

                await message.channel.send(join_text[:300])
                self.usage_tracker.add_tokens(used_tokens)
                now_sent = utc_now()
                self.state.last_bot_activity_at[channel_id] = now_sent
                self.state.starter_last_activity_at[channel_id] = now_sent
                self.state.messages_since_join[channel_id] = 0
                print(
                    f"[join] sent to channel={channel_id} "
                    f"used_tokens={used_tokens} "
                    f"today={self.usage_tracker.tokens_used_today()}/"
                    f"{self.config.join_daily_token_budget}"
                )
                return True
            except Exception as exc:
                print(f"[join] failed: {exc}")
                return False
