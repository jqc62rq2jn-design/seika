from __future__ import annotations

import asyncio
import datetime as dt
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Optional

from seika_env import SeikaConfig


@dataclass
class RuntimeState:
    recent_messages: dict[int, deque[dict]]
    recent_channel_speakers_are_bot: dict[int, deque[bool]]
    bot_message_timestamps: dict[int, deque[dt.datetime]]
    pending_bot_reply_at: dict[int, dt.datetime]
    bot_reply_outcomes: dict[int, deque[bool]]
    messages_since_join: dict[int, int]
    last_bot_activity_at: dict[int, dt.datetime]
    join_talk_last_activity_at: dict[int, dt.datetime]
    starter_talk_last_activity_at: dict[int, dt.datetime]
    last_human_message_at: dict[int, dt.datetime]
    last_human_message_id: dict[int, int]
    starter_last_activity_at: dict[int, dt.datetime]
    starter_recent_topics: dict[int, deque[str]]
    feature_paused: dict[str, bool]
    generation_locks: dict[int, asyncio.Lock]
    starter_loop_task: Optional[asyncio.Task]

    def note_human_turn(self, channel_id: int, message_id: int | None, created_at: dt.datetime) -> None:
        # One human turn can cross several awaits. Never rewind to a delayed event.
        previous = self.last_human_message_at.get(channel_id)
        if previous is not None and previous > created_at:
            return
        if isinstance(message_id, int):
            if previous == created_at and self.last_human_message_id.get(channel_id, 0) > message_id:
                return
            self.last_human_message_id[channel_id] = message_id
        self.last_human_message_at[channel_id] = created_at

    def human_turn(self, channel_id: int) -> tuple[int | None, dt.datetime | None]:
        return self.last_human_message_id.get(channel_id), self.last_human_message_at.get(channel_id)


def create_runtime_state(config: SeikaConfig) -> RuntimeState:
    recent_speaker_history_size = max(12, config.join_context_messages * 2)
    return RuntimeState(
        recent_messages=defaultdict(lambda: deque(maxlen=config.join_context_messages)),
        recent_channel_speakers_are_bot=defaultdict(
            lambda: deque(maxlen=recent_speaker_history_size)
        ),
        bot_message_timestamps=defaultdict(lambda: deque(maxlen=256)),
        pending_bot_reply_at={},
        bot_reply_outcomes=defaultdict(lambda: deque(maxlen=64)),
        messages_since_join=defaultdict(int),
        last_bot_activity_at=defaultdict(
            lambda: dt.datetime.min.replace(tzinfo=dt.timezone.utc)
        ),
        join_talk_last_activity_at=defaultdict(
            lambda: dt.datetime.min.replace(tzinfo=dt.timezone.utc)
        ),
        starter_talk_last_activity_at=defaultdict(
            lambda: dt.datetime.min.replace(tzinfo=dt.timezone.utc)
        ),
        last_human_message_at={},
        last_human_message_id={},
        starter_last_activity_at={},
        starter_recent_topics=defaultdict(
            lambda: deque(maxlen=config.starter_recent_history_size)
        ),
        feature_paused={
            "join": False,
            "starter": False,
            "year_progress": False,
            "kintai_auto_run": False,
            "apple_music_presence": False,
            "x_feed": False,
            "pixiv_feed": False,
            "youtube_feed": False,
            "cover_feed": False,
            "coveredge_feed": False,
            "apple_newsroom_feed": False,
            "white_house_feed": False,
            "openai_release_feed": False,
            "zzz_redemption": False,
        },
        generation_locks=defaultdict(asyncio.Lock),
        starter_loop_task=None,
    )


def generation_lock_for_channel(state: RuntimeState, channel_id: int) -> asyncio.Lock:
    return state.generation_locks[channel_id]
