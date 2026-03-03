from __future__ import annotations

import argparse
import asyncio
import logging

try:
    import discord
except ModuleNotFoundError as exc:
    raise SystemExit(
        "discord.py が見つかりません。`pip install discord.py` を実行してください。"
    ) from exc

from x_feed_config import MonitorConfig, build_browser_args
from x_feed_lock import XFeedLockError, XFeedMonitorLock
from x_feed_monitor import XFeedMonitor
from x_feed_scraper import XScraper, async_playwright
from x_feed_state import JsonStateStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="X feed monitor for Discord (Playwright)")
    parser.add_argument(
        "--prepare-login",
        action="store_true",
        help="監視前にブラウザを開いて X のログインセッションを保存する",
    )
    return parser


async def prepare_login(config: MonitorConfig) -> None:
    config.user_data_dir.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(config.user_data_dir),
            headless=False,
            viewport={"width": 1280, "height": 960},
            args=build_browser_args(),
        )
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto("https://x.com/login", wait_until="domcontentloaded")
        print("ブラウザで X にログインし、完了したらこのターミナルで Enter を押してください。")
        await asyncio.to_thread(input)
        await context.close()
    print("ログインセッションを保存しました。")


async def run_bot(config: MonitorConfig) -> None:
    monitor_lock = XFeedMonitorLock(config.lock_path)
    try:
        monitor_lock.acquire()
    except XFeedLockError as exc:
        raise RuntimeError(str(exc)) from exc

    intents = discord.Intents.default()
    intents.typing = False
    intents.messages = True
    intents.members = True
    client = discord.Client(intents=intents)

    config.user_data_dir.mkdir(parents=True, exist_ok=True)
    state_store = JsonStateStore(config.state_path, config.max_notified_ids)

    try:
        async with async_playwright() as playwright:
            context = await playwright.chromium.launch_persistent_context(
                user_data_dir=str(config.user_data_dir),
                headless=config.headless,
                viewport={"width": 1280, "height": 960},
                args=build_browser_args(),
            )
            scraper = XScraper(
                context,
                config.navigation_timeout_ms,
                login_username=config.login_username,
                login_password=config.login_password,
                login_email=config.login_email,
            )
            monitor = XFeedMonitor(client, config, scraper, state_store)

            @client.event
            async def on_ready() -> None:
                logging.info("Discord login: %s", client.user)
                await monitor.start_once()

            try:
                await client.start(config.discord_token)
            finally:
                await monitor.stop()
                state_store.save(force=True)
                await context.close()
    finally:
        monitor_lock.release()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s][x_feed] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    args = build_parser().parse_args()
    config = MonitorConfig.from_env()
    logging.info("監視対象アカウント: %s", ", ".join(config.target_accounts))
    logging.info(
        "起動時同期モード: sync_on_start_only=%s bootstrap_silent=%s",
        config.sync_on_start_only,
        config.bootstrap_silent,
    )

    if args.prepare_login:
        asyncio.run(prepare_login(config))
        return

    asyncio.run(run_bot(config))
