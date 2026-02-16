from __future__ import annotations

import logging
from typing import Awaitable, Callable, Protocol


_EXPIRED_INTERACTION_ERROR_CODES = {50027, 10062}
_EXPIRED_INTERACTION_STATUSES = {401, 404}


def is_expired_interaction_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    status = getattr(exc, "status", None)
    return (
        code in _EXPIRED_INTERACTION_ERROR_CODES
        or status in _EXPIRED_INTERACTION_STATUSES
    )


class _FollowupLike(Protocol):
    async def send(self, content: str, *, ephemeral: bool = False) -> object:
        ...


class _InteractionLike(Protocol):
    followup: _FollowupLike
    channel: object
    channel_id: int | None


async def send_followup_with_channel_fallback(
    *,
    interaction: _InteractionLike,
    content: str,
    logger: logging.Logger,
    send_to_channel: Callable[[object, str, str], Awaitable[None]],
    tag: str,
    ephemeral: bool = False,
    fetch_channel: Callable[[int], Awaitable[object]] | None = None,
) -> None:
    try:
        await interaction.followup.send(content, ephemeral=ephemeral)
        return
    except Exception as exc:
        if not is_expired_interaction_error(exc):
            raise
        logger.warning(
            "[command] followup expired; fallback to channel send status=%s code=%s",
            getattr(exc, "status", None),
            getattr(exc, "code", None),
        )

    channel = getattr(interaction, "channel", None)
    channel_id = getattr(interaction, "channel_id", None)
    if channel is None and fetch_channel is not None and channel_id is not None:
        try:
            channel = await fetch_channel(channel_id)
        except Exception:
            logger.warning(
                "[command] followup fallback channel fetch failed channel_id=%s",
                channel_id,
                exc_info=True,
            )

    if channel is None:
        raise RuntimeError("followup失敗時のフォールバック先チャンネルを取得できませんでした。")

    await send_to_channel(channel, tag, content)
