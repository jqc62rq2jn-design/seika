import asyncio

import discord
from openai import AsyncOpenAI

from features.join_feature import JoinFeature
from features.link_translation_feature import LinkTranslationFeature
from features.starter_feature import StarterFeature
from message_pipeline import MessagePipeline
from seika_env import load_config
from seika_state import create_runtime_state
from usage_tracker import UsageTracker
from x_feed_service import XFeedService

config = load_config()

client_openai = AsyncOpenAI(
    api_key=config.openai_api_key,
    organization=config.openai_org_id or None,
)

intents = discord.Intents.default()
intents.guilds = True
intents.messages = True
intents.message_content = True
intents.members = True
client = discord.Client(intents=intents)

state = create_runtime_state(config)
usage_tracker = UsageTracker(config.usage_file)

join_feature = JoinFeature(
    config=config,
    state=state,
    usage_tracker=usage_tracker,
    openai_client=client_openai,
    discord_client=client,
)
starter_feature = StarterFeature(
    config=config,
    state=state,
    usage_tracker=usage_tracker,
    openai_client=client_openai,
    discord_client=client,
)
link_translation_feature = LinkTranslationFeature(state=state)
pipeline = MessagePipeline(
    config=config,
    state=state,
    join_feature=join_feature,
    starter_feature=starter_feature,
    link_translation_feature=link_translation_feature,
)
x_feed_service = XFeedService(discord_client=client, enabled=config.x_feed_enabled)


async def starter_loop() -> None:
    await client.wait_until_ready()
    while not client.is_closed():
        try:
            for channel_id in sorted(config.target_channel_ids):
                await pipeline.handle_starter_tick(channel_id)
        except Exception as exc:
            print(f"[starter] loop error: {exc}")
        await asyncio.sleep(max(10, config.starter_check_interval_seconds))


@client.event
async def on_ready() -> None:
    print(f"[boot] Logged in as {client.user} ({client.user.id})")
    print(
        "[join] Config: "
        f"guild={config.target_guild_id or 'ALL'} "
        f"channels={sorted(config.target_channel_ids) if config.target_channel_ids else 'ALL'} "
        f"cooldown={config.join_cooldown_seconds}s "
        f"min_msgs={config.join_min_messages} "
        f"daily_budget={config.join_daily_token_budget}"
    )
    print(
        "[starter] Config: "
        f"idle_start={config.starter_idle_start_seconds}s "
        f"idle_max={config.starter_idle_max_seconds}s "
        f"p_min={config.starter_probability_min} "
        f"p_max={config.starter_probability_max} "
        f"similarity={config.starter_similarity_threshold} "
        f"attempts={config.starter_generation_attempts} "
        f"check={config.starter_check_interval_seconds}s"
    )

    await starter_feature.seed_last_human_activity()
    if state.starter_loop_task is None or state.starter_loop_task.done():
        state.starter_loop_task = asyncio.create_task(starter_loop(), name="seika-starter-loop")

    try:
        await x_feed_service.start()
    except Exception as exc:
        print(f"[boot] x_feed startup failed. shutting down seika: {exc}")
        await client.close()


@client.event
async def on_message(message: discord.Message) -> None:
    await pipeline.handle_message(message)


async def shutdown() -> None:
    task = state.starter_loop_task
    state.starter_loop_task = None
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    await x_feed_service.stop()


async def main() -> None:
    try:
        await client.start(config.bot_token)
    finally:
        await shutdown()
        if not client.is_closed():
            await client.close()


if __name__ == "__main__":
    asyncio.run(main())
