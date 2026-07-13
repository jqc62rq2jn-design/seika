from __future__ import annotations

import unittest
from unittest.mock import AsyncMock

from discord_output import (
    DISCORD_MESSAGE_MAX_UNITS,
    discord_text_units,
    escape_discord_mentions,
    send_discord_text,
    truncate_discord_text,
)


MENTION_TOKENS = (
    "@everyone",
    "@here",
    "<@123456789012345678>",
    "<@!123456789012345678>",
    "<@&123456789012345678>",
    "<#123456789012345678>",
)


class DiscordOutputTests(unittest.IsolatedAsyncioTestCase):
    def test_truncate_discord_text_counts_utf16_units(self) -> None:
        result = truncate_discord_text("😀" * 2_000, DISCORD_MESSAGE_MAX_UNITS)

        self.assertLessEqual(discord_text_units(result), DISCORD_MESSAGE_MAX_UNITS)
        self.assertTrue(result.endswith("…"))
        result.encode("utf-16-le", errors="strict")

    def test_escape_discord_mentions_covers_all_supported_forms(self) -> None:
        result = escape_discord_mentions(" ".join(MENTION_TOKENS))

        for token in MENTION_TOKENS:
            self.assertNotIn(token, result)
        self.assertEqual(result.count("\u200b"), len(MENTION_TOKENS))

    async def test_send_discord_text_disables_mentions_and_clamps_after_escaping(self) -> None:
        send = AsyncMock(return_value=object())
        payload = " ".join(MENTION_TOKENS) + " " + ("😀" * 2_000)

        await send_discord_text(send, payload, nonce=123)

        send.assert_awaited_once()
        content = send.await_args.args[0]
        kwargs = send.await_args.kwargs
        self.assertLessEqual(discord_text_units(content), DISCORD_MESSAGE_MAX_UNITS)
        for token in MENTION_TOKENS:
            self.assertNotIn(token, content)
        self.assertEqual(kwargs["nonce"], 123)
        allowed_mentions = kwargs["allowed_mentions"]
        self.assertFalse(allowed_mentions.everyone)
        self.assertFalse(allowed_mentions.users)
        self.assertFalse(allowed_mentions.roles)
        self.assertFalse(allowed_mentions.replied_user)


if __name__ == "__main__":
    unittest.main()
