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
    starter_last_activity_at: dict[int, dt.datetime]
    starter_recent_topics: dict[int, deque[str]]
    feature_paused: dict[str, bool]
    generation_locks: dict[int, asyncio.Lock]
    starter_loop_task: Optional[asyncio.Task]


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
