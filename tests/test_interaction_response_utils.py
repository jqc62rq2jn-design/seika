from __future__ import annotations

import unittest

from interaction_response_utils import (
    is_expired_interaction_error,
    send_followup_with_channel_fallback,
)


class _FakeError(Exception):
    def __init__(self, *, code=None, status=None):
        super().__init__("fake error")
        self.code = code
        self.status = status


class _FakeFollowup:
    def __init__(self, *, error: Exception | None = None):
        self._error = error
        self.calls: list[tuple[str, bool]] = []

    async def send(self, content: str, *, ephemeral: bool = False) -> object:
        self.calls.append((content, ephemeral))
        if self._error is not None:
            raise self._error
        return object()


class _FakeInteraction:
    def __init__(self, *, followup, channel=None, channel_id: int | None = None):
        self.followup = followup
        self.channel = channel
        self.channel_id = channel_id


class _FakeLogger:
    def __init__(self) -> None:
        self.warning_calls: list[tuple[tuple, dict]] = []

    def warning(self, *args, **kwargs) -> None:
        self.warning_calls.append((args, kwargs))


class InteractionResponseUtilsTests(unittest.IsolatedAsyncioTestCase):
    def test_is_expired_interaction_error_detects_known_codes(self) -> None:
        self.assertTrue(is_expired_interaction_error(_FakeError(code=50027)))
        self.assertTrue(is_expired_interaction_error(_FakeError(code=10062)))
        self.assertTrue(is_expired_interaction_error(_FakeError(status=401)))
        self.assertTrue(is_expired_interaction_error(_FakeError(status=404)))
        self.assertFalse(is_expired_interaction_error(_FakeError(code=40001, status=400)))

    async def test_send_followup_without_fallback(self) -> None:
        followup = _FakeFollowup()
        interaction = _FakeInteraction(followup=followup, channel=object(), channel_id=123)
        logger = _FakeLogger()
        sent: list[tuple[object, str, str]] = []

        async def _send_to_channel(channel: object, tag: str, content: str) -> None:
            sent.append((channel, tag, content))

        await send_followup_with_channel_fallback(
            interaction=interaction,
            content="ok",
            logger=logger,  # type: ignore[arg-type]
            send_to_channel=_send_to_channel,
            tag="[kintai結果]",
            ephemeral=False,
        )

        self.assertEqual(followup.calls, [("ok", False)])
        self.assertEqual(sent, [])
        self.assertEqual(len(logger.warning_calls), 0)

    async def test_send_followup_falls_back_for_expired_token(self) -> None:
        followup = _FakeFollowup(error=_FakeError(code=50027, status=401))
        channel = object()
        interaction = _FakeInteraction(followup=followup, channel=channel, channel_id=123)
        logger = _FakeLogger()
        sent: list[tuple[object, str, str]] = []

        async def _send_to_channel(target_channel: object, tag: str, content: str) -> None:
            sent.append((target_channel, tag, content))

        await send_followup_with_channel_fallback(
            interaction=interaction,
            content="fallback",
            logger=logger,  # type: ignore[arg-type]
            send_to_channel=_send_to_channel,
            tag="[kintai結果]",
            ephemeral=False,
        )

        self.assertEqual(len(logger.warning_calls), 1)
        self.assertEqual(sent, [(channel, "[kintai結果]", "fallback")])

    async def test_send_followup_raises_for_non_expired_error(self) -> None:
        followup = _FakeFollowup(error=_FakeError(code=40001, status=400))
        interaction = _FakeInteraction(followup=followup, channel=object(), channel_id=123)
        logger = _FakeLogger()

        async def _send_to_channel(channel: object, tag: str, content: str) -> None:
            raise AssertionError("must not be called")

        with self.assertRaises(_FakeError):
            await send_followup_with_channel_fallback(
                interaction=interaction,
                content="ng",
                logger=logger,  # type: ignore[arg-type]
                send_to_channel=_send_to_channel,
                tag="[kintai結果]",
                ephemeral=False,
            )

    async def test_send_followup_fetches_channel_when_missing(self) -> None:
        followup = _FakeFollowup(error=_FakeError(code=50027))
        fetched_channel = object()
        interaction = _FakeInteraction(followup=followup, channel=None, channel_id=777)
        logger = _FakeLogger()
        sent: list[tuple[object, str, str]] = []
        fetch_calls: list[int] = []

        async def _send_to_channel(channel: object, tag: str, content: str) -> None:
            sent.append((channel, tag, content))

        async def _fetch_channel(channel_id: int) -> object:
            fetch_calls.append(channel_id)
            return fetched_channel

        await send_followup_with_channel_fallback(
            interaction=interaction,
            content="fetch",
            logger=logger,  # type: ignore[arg-type]
            send_to_channel=_send_to_channel,
            tag="[kintai結果]",
            ephemeral=False,
            fetch_channel=_fetch_channel,
        )

        self.assertEqual(fetch_calls, [777])
        self.assertEqual(sent, [(fetched_channel, "[kintai結果]", "fetch")])


if __name__ == "__main__":
    unittest.main()
