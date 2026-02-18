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
    messages_since_join: dict[int, int]
    last_bot_activity_at: dict[int, dt.datetime]
    last_human_message_at: dict[int, dt.datetime]
    starter_last_activity_at: dict[int, dt.datetime]
    starter_recent_topics: dict[int, deque[str]]
    feature_paused: dict[str, bool]
    generation_lock: asyncio.Lock
    starter_loop_task: Optional[asyncio.Task]


def create_runtime_state(config: SeikaConfig) -> RuntimeState:
    return RuntimeState(
        recent_messages=defaultdict(lambda: deque(maxlen=config.join_context_messages)),
        messages_since_join=defaultdict(int),
        last_bot_activity_at=defaultdict(
            lambda: dt.datetime.min.replace(tzinfo=dt.timezone.utc)
        ),
        last_human_message_at={},
        starter_last_activity_at={},
        starter_recent_topics=defaultdict(
            lambda: deque(maxlen=config.starter_recent_history_size)
        ),
        feature_paused={"join": False, "starter": False, "x_feed": False, "pixiv_feed": False},
        generation_lock=asyncio.Lock(),
        starter_loop_task=None,
    )
