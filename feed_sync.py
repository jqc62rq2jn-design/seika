from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TypeVar


ItemT = TypeVar("ItemT")


def split_startup_sync_items(
    items: Sequence[ItemT],
    *,
    latest_seen_id: str | None,
    id_getter: Callable[[ItemT], str],
) -> tuple[list[ItemT], list[ItemT]]:
    if not latest_seen_id:
        return [], list(items)

    latest_index = next(
        (index for index, item in enumerate(items) if id_getter(item) == latest_seen_id),
        -1,
    )
    if latest_index < 0:
        return [], list(items)
    return list(items[latest_index:]), list(items[:latest_index])
