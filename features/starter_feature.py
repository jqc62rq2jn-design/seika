from __future__ import annotations

import datetime as dt
import logging
import random
import re
from collections import deque
from typing import Optional
from typing import Any

from features.common import can_call_openai
from openai_retry import create_chat_completion_with_retry
from seika_env import SeikaConfig, clamp
from seika_state import RuntimeState
from usage_tracker import UsageTracker, utc_now


TOPIC_SPACE_RE = re.compile(r"[\s\u3000]+")
TOPIC_PUNCT_RE = re.compile(
    r"[!！?？。、，．,.\-ー~〜:：;；\"'`´「」『』（）()\[\]{}【】<>〈〉《》・…]"
)


class StarterFeature:
    def __init__(
        self,
        *,
        config: SeikaConfig,
        state: RuntimeState,
        usage_tracker: UsageTracker,
        openai_client: Any,
        discord_client,
    ) -> None:
        self.config = config
        self.state = state
        self.usage_tracker = usage_tracker
        self.openai_client = openai_client
        self.discord_client = discord_client
        self.logger = logging.getLogger(__name__)

    def normalize_topic_text(self, text: str) -> str:
        lowered = text.lower()
        no_punct = TOPIC_PUNCT_RE.sub("", lowered)
        return TOPIC_SPACE_RE.sub("", no_punct)

    def topic_similarity(self, text_a: str, text_b: str) -> float:
        if not text_a or not text_b:
            return 0.0
        if text_a == text_b:
            return 1.0

        grams_a = {text_a[i : i + 2] for i in range(max(1, len(text_a) - 1))}
        grams_b = {text_b[i : i + 2] for i in range(max(1, len(text_b) - 1))}
        union = grams_a | grams_b
        if not union:
            return 0.0
        return len(grams_a & grams_b) / len(union)

    def is_similar_to_recent_topic(self, candidate: str, recent_topics: deque[str]) -> bool:
        candidate_norm = self.normalize_topic_text(candidate)
        if not candidate_norm:
            return False

        for prev in recent_topics:
            prev_norm = self.normalize_topic_text(prev)
            if not prev_norm:
                continue
            if candidate_norm in prev_norm or prev_norm in candidate_norm:
                return True
            similarity = self.topic_similarity(candidate_norm, prev_norm)
            if similarity >= self.config.starter_similarity_threshold:
                return True
        return False

    def starter_count_anchor(self, channel_id: int) -> Optional[dt.datetime]:
        last_human = self.state.last_human_message_at.get(channel_id)
        last_starter = self.state.starter_last_activity_at.get(channel_id)
        if last_human is None:
            return last_starter
        if last_starter is None:
            return last_human
        return max(last_human, last_starter)

    def starter_probability(self, silence_seconds: float) -> float:
        min_p = self.config.starter_probability_min
        max_p = self.config.starter_probability_max
        if max_p < min_p:
            max_p = min_p

        if silence_seconds < self.config.starter_idle_start_seconds:
            return 0.0

        ramp = self.config.starter_idle_max_seconds - self.config.starter_idle_start_seconds
        if ramp <= 0:
            return max_p

        progress = clamp(
            (silence_seconds - self.config.starter_idle_start_seconds) / ramp,
            0.0,
            1.0,
        )
        return min_p + (max_p - min_p) * progress

    def build_prompt(
        self,
        channel_name: str,
        context: deque[dict],
        silence_seconds: float,
        recent_topics: list[str],
    ) -> list[dict]:
        lines = [f"{m['author_name']}: {m['text']}" for m in context if m["text"]]
        transcript = "\n".join(lines[-self.config.join_context_messages :])
        idle_minutes = int(silence_seconds // 60)
        topic_lines = [f"- {topic}" for topic in recent_topics if topic.strip()]
        topic_block = "\n".join(topic_lines) if topic_lines else "(なし)"

        system_prompt = (
            "あなたはDiscordサーバーの参加者です。"
            "会話のきっかけになる短い話題を、自然に1〜2文で投稿してください。"
            "質問や軽いネタ振りは可。"
            "特定ユーザーへのメンションや指示口調は避けてください。"
        )
        user_prompt = (
            f"チャンネル: {channel_name}\n"
            f"無言時間(分): {idle_minutes}\n"
            "最近の会話:\n"
            f"{transcript if transcript else '(最近の会話なし)'}\n\n"
            "直近にあなたが投稿した話題:\n"
            f"{topic_block}\n\n"
            "上の話題と同じテーマの繰り返しは避けてください。\n"
            "会話を始める一言を作ってください。"
        )
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

    async def generate_starter(
        self,
        channel_name: str,
        channel_id: int,
        context: deque[dict],
        silence_seconds: float,
        recent_topics: list[str],
    ) -> tuple[str, int]:
        response = await create_chat_completion_with_retry(
            openai_client=self.openai_client,
            model=self.config.openai_model,
            messages=self.build_prompt(channel_name, context, silence_seconds, recent_topics),
            temperature=0.9,
            max_completion_tokens=self.config.join_max_completion_tokens,
            timeout_seconds=self.config.openai_timeout_seconds,
            retry_count=self.config.openai_retry_count,
            backoff_base_seconds=self.config.openai_retry_backoff_base_seconds,
            backoff_max_seconds=self.config.openai_retry_max_backoff_seconds,
            rate_limit_wait_seconds=self.config.openai_rate_limit_wait_seconds,
            feature_name="starter",
            channel_id=channel_id,
            logger=self.logger,
        )
        text = (response.choices[0].message.content or "").strip()
        used_tokens = int(getattr(response.usage, "total_tokens", 0) or 0)
        return text, used_tokens

    async def seed_last_human_activity(self) -> None:
        now = utc_now()
        for channel_id in sorted(self.config.target_channel_ids):
            channel = self.discord_client.get_channel(channel_id)
            if channel is None:
                try:
                    channel = await self.discord_client.fetch_channel(channel_id)
                except Exception:
                    self.state.last_human_message_at[channel_id] = now
                    continue

            if not hasattr(channel, "history"):
                self.state.last_human_message_at[channel_id] = now
                continue

            last_seen = now
            try:
                async for msg in channel.history(limit=20):
                    if not msg.author.bot:
                        last_seen = msg.created_at
                        break
            except Exception:
                pass

            self.state.last_human_message_at[channel_id] = last_seen

    async def maybe_start(self, channel_id: int) -> bool:
        anchor = self.starter_count_anchor(channel_id)
        if anchor is None:
            return False

        now = utc_now()
        silence_seconds = (now - anchor).total_seconds()
        probability = self.starter_probability(silence_seconds)
        if probability <= 0:
            return False
        if random.random() >= probability:
            return False
        if not can_call_openai(
            config=self.config,
            state=self.state,
            usage_tracker=self.usage_tracker,
            channel_id=channel_id,
        ):
            return False
        if self.state.generation_lock.locked():
            return False

        async with self.state.generation_lock:
            anchor = self.starter_count_anchor(channel_id)
            if anchor is None:
                return False

            now = utc_now()
            silence_seconds = (now - anchor).total_seconds()
            probability = self.starter_probability(silence_seconds)
            if probability <= 0 or random.random() >= probability:
                return False
            if not can_call_openai(
                config=self.config,
                state=self.state,
                usage_tracker=self.usage_tracker,
                channel_id=channel_id,
            ):
                return False

            channel = self.discord_client.get_channel(channel_id)
            if channel is None:
                try:
                    channel = await self.discord_client.fetch_channel(channel_id)
                except Exception:
                    return False
            if not hasattr(channel, "send"):
                return False

            try:
                used_tokens_total = 0
                starter_text = ""
                for attempt in range(1, self.config.starter_generation_attempts + 1):
                    candidate_text, used_tokens = await self.generate_starter(
                        getattr(channel, "name", "unknown"),
                        channel_id,
                        self.state.recent_messages[channel_id],
                        silence_seconds,
                        list(self.state.starter_recent_topics[channel_id]),
                    )
                    used_tokens_total += used_tokens
                    if not candidate_text:
                        continue
                    if self.is_similar_to_recent_topic(
                        candidate_text,
                        self.state.starter_recent_topics[channel_id],
                    ):
                        self.logger.info(
                            "[starter] similar topic skipped channel=%s attempt=%s/%s",
                            channel_id,
                            attempt,
                            self.config.starter_generation_attempts,
                        )
                        continue
                    starter_text = candidate_text
                    break

                if not starter_text:
                    if used_tokens_total > 0:
                        self.usage_tracker.add_tokens(used_tokens_total)
                    return False

                await channel.send(starter_text[:300])
                if used_tokens_total > 0:
                    self.usage_tracker.add_tokens(used_tokens_total)
                now_sent = utc_now()
                self.state.last_bot_activity_at[channel_id] = now_sent
                self.state.starter_last_activity_at[channel_id] = now_sent
                self.state.starter_recent_topics[channel_id].append(starter_text)
                self.state.messages_since_join[channel_id] = 0
                self.logger.info(
                    "[starter] sent channel=%s silence=%ss p=%.3f used_tokens=%s today=%s/%s",
                    channel_id,
                    int(silence_seconds),
                    probability,
                    used_tokens_total,
                    self.usage_tracker.tokens_used_today(),
                    self.config.join_daily_token_budget,
                )
                return True
            except Exception:
                self.logger.exception("[starter] failed channel=%s", channel_id)
                return False
