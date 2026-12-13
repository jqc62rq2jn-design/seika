from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import logging
import time
from collections.abc import Callable

import discord

from feed_delivery import (
    FeedDeliveryReceipt,
    checkpoint_feed_delivery,
    delivered_feed_receipt,
    has_pending_feed_delivery,
    prepare_feed_delivery,
    suppressed_feed_receipt,
)
from feed_target_status import TargetHealth, log_target_exception, summarize_degraded_targets
from feed_sync import split_startup_sync_items
from x_feed_config import DISCORD_MESSAGE_MAX_LENGTH, MonitorConfig
from x_feed_parsing import x_to_gfxtwitter
from x_feed_scraper import PlaywrightError, PlaywrightTimeoutError, XScraper
from x_feed_state import JsonStateStore, Tweet


class XFeedMonitor:
    def __init__(
        self,
        client: discord.Client,
        config: MonitorConfig,
        scraper: XScraper,
        state_store: JsonStateStore,
        notify_allowed_resolver: Callable[[int], bool] | None = None,
    ) -> None:
        self.client = client
        self.config = config
        self.scraper = scraper
        self.state_store = state_store
        self.semaphore = asyncio.Semaphore(config.parallelism)
        self.delivery_lock = asyncio.Lock()
        self.loop_task: asyncio.Task | None = None
        self.started = False
        self.startup_synced_accounts: set[str] = set()
        self.notify_allowed_resolver = notify_allowed_resolver
        self.loop_failure_count = 0
        self.consecutive_loop_failures = 0
        self.last_loop_error = ""
        self.last_loop_error_at: dt.datetime | None = None
        self.last_success_at: dt.datetime | None = None
        self.last_error = ""
        self.last_error_at: dt.datetime | None = None
        self.degraded_targets: tuple[str, ...] = ()
        self.failure_count = 0
        self.target_health: dict[str, TargetHealth] = {}

    async def start_once(self) -> None:
        if self.started:
            return
        self.started = True
        self.loop_task = asyncio.create_task(self._run_loop(), name="x-feed-monitor")

    async def stop(self) -> None:
        if self.loop_task:
            self.loop_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.loop_task

    async def _run_loop(self) -> None:
        while True:
            try:
                await self.check_all_accounts()
                self.state_store.save()
                if not self.degraded_targets:
                    self.consecutive_loop_failures = 0
                    self.last_success_at = dt.datetime.now(dt.timezone.utc)
                await self._sleep_until_next_tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await self._handle_loop_failure(exc)

    async def _handle_loop_failure(self, exc: Exception) -> None:
        self.loop_failure_count += 1
        self.failure_count += 1
        self.consecutive_loop_failures += 1
        self.last_loop_error = f"{type(exc).__name__}: {exc}"
        self.last_loop_error_at = dt.datetime.now(dt.timezone.utc)
        self.last_error = self.last_loop_error
        self.last_error_at = self.last_loop_error_at
        self.degraded_targets = tuple(self.config.target_accounts)
        backoff = min(
            max(10, self.config.interval_seconds),
            300,
            10 * self.consecutive_loop_failures,
        )
        logging.exception(
            "[x_feed] monitor loop failed failures=%s consecutive=%s retry_in=%ss",
            self.loop_failure_count,
            self.consecutive_loop_failures,
            backoff,
        )
        await asyncio.sleep(backoff)

    async def check_all_accounts(self) -> None:
        tasks = self._build_account_tasks()
        results = await asyncio.gather(*tasks, return_exceptions=True)
        failed_accounts = self._log_account_check_errors(results)
        if failed_accounts:
            first_error = next(result for result in results if isinstance(result, Exception))
            self.failure_count += 1
            self.consecutive_loop_failures += 1
            self.last_error = f"{type(first_error).__name__}: {first_error}"
            self.last_error_at = dt.datetime.now(dt.timezone.utc)
            self.degraded_targets = tuple(failed_accounts)
            return
        self.consecutive_loop_failures = 0
        self.degraded_targets = ()
        self.last_success_at = dt.datetime.now(dt.timezone.utc)

    def _build_account_tasks(self) -> list[asyncio.Task]:
        return [
            asyncio.create_task(self._check_account_guarded(account))
            for account in self.config.target_accounts
        ]

    def _log_account_check_errors(self, results: list[object]) -> list[str]:
        failed_accounts: list[str] = []
        for account, result in zip(self.config.target_accounts, results):
            if isinstance(result, Exception):
                failed_accounts.append(account)
                self._record_target_failure(account, result)
                log_target_exception("account", account, result)
                continue
            self._record_target_success(account)
        return failed_accounts

    def degraded_targets_summary(self) -> str:
        return summarize_degraded_targets(self.target_health)

    def _record_target_success(self, target: str) -> None:
        health = self.target_health.setdefault(target, TargetHealth())
        health.mark_success(now=dt.datetime.now(dt.timezone.utc))

    def _record_target_failure(self, target: str, exc: Exception) -> None:
        health = self.target_health.setdefault(target, TargetHealth())
        health.mark_failure(
            f"{type(exc).__name__}: {exc}",
            now=dt.datetime.now(dt.timezone.utc),
        )

    async def _check_account_guarded(self, handle: str) -> None:
        async with self.semaphore:
            await self._check_account(handle)

    async def _check_account(self, handle: str) -> None:
        startup_sync_pending = handle not in self.startup_synced_accounts
        was_bootstrapped = self.state_store.is_bootstrapped(handle)
        previous_latest_seen_id = self.state_store.latest_seen_id(handle)
        tweets = await self._fetch_with_retry(handle)
        candidates = self._filter_candidates(handle, tweets)

        if not self._run_bootstrap_sync(handle, candidates):
            self._run_startup_sync(
                handle,
                candidates,
                was_bootstrapped,
                startup_sync_pending,
                previous_latest_seen_id=previous_latest_seen_id,
            )
            await self._notify_new_tweets(handle, candidates)

        # Another account's checkpoint may persist our state while we are sending.
        if candidates:
            self.state_store.set_latest_seen(handle, candidates[0].tweet_id)

    def _filter_candidates(self, handle: str, tweets: list[Tweet]) -> list[Tweet]:
        return [
            tweet
            for tweet in tweets
            if tweet.account == handle
            and (self.config.include_replies or not tweet.is_reply)
            and (self.config.include_pinned or not tweet.is_pinned)
        ]

    def _run_bootstrap_sync(self, handle: str, candidates: list[Tweet]) -> bool:
        if self.state_store.is_bootstrapped(handle):
            return False
        if self.config.bootstrap_silent:
            self._mark_notified(handle, candidates)
            self.state_store.set_bootstrapped(handle, True)
            self.startup_synced_accounts.add(handle)
            logging.info("account=%s を初期同期しました。件数=%d", handle, len(candidates))
            return True
        self.state_store.set_bootstrapped(handle, True)
        return False

    def _run_startup_sync(
        self,
        handle: str,
        candidates: list[Tweet],
        was_bootstrapped: bool,
        startup_sync_pending: bool,
        *,
        previous_latest_seen_id: str | None,
    ) -> None:
        if not (was_bootstrapped and self.config.sync_on_start_only and startup_sync_pending):
            return
        known_tweets, pending_tweets = split_startup_sync_items(
            candidates,
            latest_seen_id=previous_latest_seen_id,
            id_getter=lambda tweet: tweet.tweet_id,
        )
        self._mark_notified(handle, known_tweets)
        self.startup_synced_accounts.add(handle)
        logging.info(
            "account=%s を起動時同期しました。件数=%d 既知=%d 通知候補=%d",
            handle,
            len(candidates),
            len(known_tweets),
            len(pending_tweets),
        )

    async def _notify_new_tweets(self, handle: str, candidates: list[Tweet]) -> None:
        new_tweets = [
            tweet
            for tweet in reversed(candidates)
            if not self.state_store.has_notified(handle, tweet.tweet_id)
        ]
        self.startup_synced_accounts.add(handle)
        if not new_tweets:
            logging.info("account=%s 新着なし", handle)
            return

        for tweet in new_tweets:
            async with self.delivery_lock:
                receipt = await self._notify_tweet(tweet)
                checkpoint_feed_delivery(
                    self.state_store,
                    feed_name="x_feed",
                    item_key=tweet.tweet_id,
                    mark_notified=lambda tweet_id=tweet.tweet_id: self.state_store.add_notified(
                        handle,
                        tweet_id,
                    ),
                    receipt=receipt,
                    max_receipts=getattr(self.config, "max_notified_ids", 500),
                )

        logging.info("account=%s 新着 %d 件を通知", handle, len(new_tweets))

    def _mark_notified(self, handle: str, tweets: list[Tweet]) -> None:
        for tweet in tweets:
            if has_pending_feed_delivery(
                self.state_store,
                feed_name="x_feed",
                item_key=tweet.tweet_id,
            ):
                continue
            self.state_store.add_notified(handle, tweet.tweet_id)

    async def _fetch_with_retry(self, handle: str) -> list[Tweet]:
        for attempt in range(1, self.config.retry_count + 1):
            try:
                return await self.scraper.fetch_recent_tweets(
                    handle,
                    self.config.max_posts_per_account,
                )
            except (PlaywrightTimeoutError, PlaywrightError, RuntimeError) as exc:
                if attempt >= self.config.retry_count:
                    raise RuntimeError(f"fetch 失敗: account={handle}, retry={attempt}") from exc
                backoff = min(2 * attempt, 8)
                logging.warning(
                    "account=%s 取得失敗 (%d/%d): %s。%d 秒後に再試行します。",
                    handle,
                    attempt,
                    self.config.retry_count,
                    exc,
                    backoff,
                )
                await asyncio.sleep(backoff)
        return []

    async def _notify_tweet(self, tweet: Tweet) -> FeedDeliveryReceipt:
        if self.notify_allowed_resolver is not None and not self.notify_allowed_resolver(
            self.config.notify_channel_id
        ):
            logging.info(
                "[x_feed] notification skipped by channel policy channel=%s account=%s",
                self.config.notify_channel_id,
                tweet.account,
            )
            return suppressed_feed_receipt(
                feed_name="x_feed",
                item_key=tweet.tweet_id,
            )
        channel = self.client.get_channel(self.config.notify_channel_id)
        if channel is None:
            channel = await self.client.fetch_channel(self.config.notify_channel_id)

        share_url = x_to_gfxtwitter(tweet.url) if self.config.use_fxtwitter else tweet.url
        embed = self._build_notify_embed(tweet)
        content = share_url if self.config.use_fxtwitter and tweet.media_kind != "none" else None
        nonce = prepare_feed_delivery(
            self.state_store,
            feed_name="x_feed",
            item_key=tweet.tweet_id,
        )
        sent_message = await channel.send(content=content, embed=embed, nonce=nonce)
        return delivered_feed_receipt(nonce=nonce, message=sent_message)

    def _build_notify_embed(self, tweet: Tweet) -> discord.Embed:
        author_label = self._build_author_label(tweet)
        body = tweet.text.replace("\r\n", "\n").replace("\r", "\n").strip()
        embed = discord.Embed(url=tweet.url)
        embed.set_author(name=author_label, url=tweet.url)
        embed.set_footer(text=author_label)
        if not body:
            return embed

        allowed_body = DISCORD_MESSAGE_MAX_LENGTH
        if len(body) > allowed_body:
            if allowed_body <= 1:
                body = "…"
            else:
                body = body[: allowed_body - 1].rstrip() + "…"
        embed.description = body
        return embed

    def _build_author_label(self, tweet: Tweet) -> str:
        display_name = tweet.display_name.strip()
        if not display_name:
            return f"@{tweet.account}"
        return f"{display_name} (@{tweet.account})"

    async def _sleep_until_next_tick(self) -> None:
        interval = self.config.interval_seconds
        now = time.time()
        sleep_for = interval - (now % interval)
        if sleep_for < 0.5:
            sleep_for += interval
        await asyncio.sleep(sleep_for)
