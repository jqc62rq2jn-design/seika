from __future__ import annotations

import datetime as dt
import io
import json
import stat
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError

from discord_channel_exporter import (
    DiscordReadOnlyClient,
    DiscordReadOnlyExportError,
    export_channel_messages,
    parse_datetime,
    snowflake_before_datetime,
)


def _snowflake(timestamp: dt.datetime, increment: int = 0) -> str:
    epoch = dt.datetime(2015, 1, 1, tzinfo=dt.timezone.utc)
    milliseconds = int((timestamp - epoch).total_seconds() * 1000)
    return str((milliseconds << 22) + increment)


def _message(
    timestamp: dt.datetime,
    *,
    content: str,
    increment: int = 0,
    author_id: str = "111111111111111111",
) -> dict[str, object]:
    return {
        "id": _snowflake(timestamp, increment),
        "channel_id": "969628492314574918",
        "author": {
            "id": author_id,
            "username": "test-user",
            "global_name": "表示名",
            "discriminator": "0",
        },
        "timestamp": timestamp.isoformat().replace("+00:00", "Z"),
        "edited_timestamp": None,
        "content": content,
        "type": 0,
    }


class _FakeResponse:
    def __init__(self, payload: object, headers: dict[str, str] | None = None) -> None:
        self._body = json.dumps(payload).encode("utf-8")
        self.headers = headers or {}
        self.closed = False

    def read(self, size: int = -1) -> bytes:
        return self._body[:size] if size >= 0 else self._body

    def close(self) -> None:
        self.closed = True


class _PagedClient:
    def __init__(self, pages: list[list[dict[str, object]]]) -> None:
        self.pages = list(pages)
        self.calls: list[tuple[str, str, int]] = []

    def fetch_message_page(
        self, channel_id: str, *, before: str, limit: int
    ) -> list[dict[str, object]]:
        self.calls.append((channel_id, before, limit))
        return self.pages.pop(0) if self.pages else []


class DiscordReadOnlyClientTests(unittest.TestCase):
    def test_message_request_is_get_only_and_scoped_to_history_endpoint(self) -> None:
        captured = []
        response = _FakeResponse([])

        def fake_urlopen(request, **kwargs):
            captured.append((request, kwargs))
            return response

        client = DiscordReadOnlyClient("secret-token", urlopen=fake_urlopen)
        messages = client.fetch_message_page(
            "969628492314574918",
            before="1480000000000000000",
            limit=100,
        )

        self.assertEqual(messages, [])
        self.assertEqual(len(captured), 1)
        request, kwargs = captured[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.data)
        self.assertEqual(
            request.full_url,
            "https://discord.com/api/v10/channels/969628492314574918/messages"
            "?before=1480000000000000000&limit=100",
        )
        self.assertEqual(kwargs["allowed_hosts"], frozenset({"discord.com"}))
        self.assertEqual(kwargs["max_redirects"], 0)
        self.assertTrue(response.closed)

    def test_rate_limit_retries_the_same_get_after_retry_after(self) -> None:
        calls = []
        sleeps = []

        def fake_urlopen(request, **kwargs):
            calls.append(request)
            if len(calls) == 1:
                body = io.BytesIO(b'{"retry_after":0.25}')
                raise HTTPError(
                    request.full_url,
                    429,
                    "rate limited",
                    {"Retry-After": "0.5"},
                    body,
                )
            return _FakeResponse([])

        client = DiscordReadOnlyClient(
            "secret-token",
            urlopen=fake_urlopen,
            sleep=sleeps.append,
        )
        client.fetch_message_page(
            "969628492314574918",
            before="1480000000000000000",
        )

        self.assertEqual([request.get_method() for request in calls], ["GET", "GET"])
        self.assertEqual(sleeps, [0.25])

    def test_non_readable_channel_has_specific_error_without_response_body(self) -> None:
        def fake_urlopen(request, **kwargs):
            raise HTTPError(
                request.full_url,
                403,
                "forbidden",
                {},
                io.BytesIO(b'{"message":"sensitive response"}'),
            )

        client = DiscordReadOnlyClient("secret-token", urlopen=fake_urlopen)
        with self.assertRaisesRegex(
            DiscordReadOnlyExportError, "メッセージ履歴閲覧の権限"
        ) as raised:
            client.fetch_message_page(
                "969628492314574918",
                before="1480000000000000000",
            )
        self.assertNotIn("sensitive", str(raised.exception))


class DiscordChannelExportTests(unittest.TestCase):
    def test_naive_datetime_uses_requested_timezone(self) -> None:
        parsed = parse_datetime(
            "2026-01-01T00:00:00", default_timezone="Asia/Tokyo"
        )
        self.assertEqual(
            parsed.astimezone(dt.timezone.utc),
            dt.datetime(2025, 12, 31, 15, tzinfo=dt.timezone.utc),
        )

    def test_snowflake_cursor_is_exclusive_at_exact_millisecond(self) -> None:
        boundary = dt.datetime(
            2026, 1, 2, 3, 4, 5, 123000, tzinfo=dt.timezone.utc
        )
        self.assertEqual(snowflake_before_datetime(boundary), _snowflake(boundary))

    def test_snowflake_cursor_rounds_partial_millisecond_up(self) -> None:
        boundary = dt.datetime(
            2026, 1, 2, 3, 4, 5, 123001, tzinfo=dt.timezone.utc
        )
        next_millisecond = boundary.replace(microsecond=124000)
        self.assertEqual(
            snowflake_before_datetime(boundary), _snowflake(next_millisecond)
        )

    def test_export_paginates_filters_range_and_writes_secure_files(self) -> None:
        utc = dt.timezone.utc
        start = dt.datetime(2026, 1, 1, 0, 0, tzinfo=utc)
        end = dt.datetime(2026, 1, 4, 0, 0, tzinfo=utc)
        page_one = [
            _message(dt.datetime(2026, 1, 3, 12, tzinfo=utc), content="新しい"),
            _message(dt.datetime(2026, 1, 2, 12, tzinfo=utc), content=""),
        ]
        page_two = [
            _message(dt.datetime(2026, 1, 1, 0, tzinfo=utc), content="境界"),
            _message(dt.datetime(2025, 12, 31, 23, 59, tzinfo=utc), content="範囲外"),
        ]
        client = _PagedClient([page_one, page_two])
        progress = []

        with tempfile.TemporaryDirectory() as temporary:
            result = export_channel_messages(
                client,  # type: ignore[arg-type]
                channel_id="969628492314574918",
                start=start,
                end=end,
                timezone_name="Asia/Tokyo",
                output_root=Path(temporary),
                page_size=2,
                progress=lambda pages, count: progress.append((pages, count)),
            )

            messages_path = Path(result.messages_path)
            manifest_path = Path(result.manifest_path)
            records = [
                json.loads(line)
                for line in messages_path.read_text(encoding="utf-8").splitlines()
            ]
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

            self.assertEqual([record["content"] for record in records], ["新しい", "", "境界"])
            self.assertEqual(records[0]["author"]["display_name"], "表示名")
            self.assertEqual(records[-1]["timestamp_utc"], "2026-01-01T00:00:00Z")
            self.assertEqual(result.message_count, 3)
            self.assertEqual(result.page_count, 2)
            self.assertEqual(result.empty_content_count, 1)
            self.assertEqual(progress, [(1, 2), (2, 3)])
            self.assertEqual(len(client.calls), 2)
            self.assertEqual(client.calls[1][1], page_one[-1]["id"])
            self.assertEqual(manifest["discord_access"]["http_methods"], ["GET"])
            self.assertFalse(manifest["discord_access"]["writes_enabled"])
            self.assertEqual(
                stat.S_IMODE(messages_path.stat().st_mode),
                0o600,
            )
            self.assertEqual(stat.S_IMODE(manifest_path.stat().st_mode), 0o600)
            self.assertEqual(
                stat.S_IMODE(messages_path.parent.stat().st_mode),
                0o700,
            )

    def test_invalid_range_stops_before_any_api_request(self) -> None:
        boundary = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
        client = _PagedClient([])
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(DiscordReadOnlyExportError, "start"):
                export_channel_messages(
                    client,  # type: ignore[arg-type]
                    channel_id="969628492314574918",
                    start=boundary,
                    end=boundary,
                    output_root=Path(temporary),
                )
        self.assertEqual(client.calls, [])

    def test_existing_export_is_not_overwritten(self) -> None:
        utc = dt.timezone.utc
        start = dt.datetime(2026, 1, 1, tzinfo=utc)
        end = dt.datetime(2026, 1, 2, tzinfo=utc)
        client = _PagedClient([[]])

        with tempfile.TemporaryDirectory() as temporary:
            first = export_channel_messages(
                client,  # type: ignore[arg-type]
                channel_id="969628492314574918",
                start=start,
                end=end,
                output_root=Path(temporary),
            )
            original_manifest = Path(first.manifest_path).read_bytes()

            with self.assertRaisesRegex(
                DiscordReadOnlyExportError, "上書きしません"
            ):
                export_channel_messages(
                    _PagedClient([[]]),  # type: ignore[arg-type]
                    channel_id="969628492314574918",
                    start=start,
                    end=end,
                    output_root=Path(temporary),
                )

            self.assertEqual(Path(first.manifest_path).read_bytes(), original_manifest)


if __name__ == "__main__":
    unittest.main()
