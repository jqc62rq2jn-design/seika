import asyncio
import datetime as dt
import json
import os
import random
from collections import defaultdict, deque
from typing import Optional

import discord
from dotenv import load_dotenv
from openai import AsyncOpenAI

load_dotenv()


def _clean_env(raw: Optional[str]) -> str:
    if raw is None:
        return ""
    return raw.strip().strip("'").strip('"')


def env_int(name: str, default: int) -> int:
    raw = _clean_env(os.getenv(name))
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    raw = _clean_env(os.getenv(name))
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def env_csv_ints(name: str) -> set[int]:
    raw = _clean_env(os.getenv(name))
    if not raw:
        return set()
    values: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            values.add(int(part))
        except ValueError:
            continue
    return values


BOT_TOKEN = _clean_env(os.getenv("REPLY_TOKEN")) or _clean_env(os.getenv("TOKEN"))
OPENAI_API_KEY = _clean_env(os.getenv("OPENAI_API_KEY"))
OPENAI_ORG_ID = _clean_env(os.getenv("OPENAI_ORG_ID"))

OPENAI_MODEL = _clean_env(os.getenv("REPLY_OPENAI_MODEL")) or "gpt-4.1-mini-2025-04-14"
TARGET_GUILD_ID = env_int("REPLY_TARGET_GUILD_ID", 0)
TARGET_CHANNEL_IDS = set()
TARGET_CHANNEL_IDS.update(env_csv_ints("REPLY_TARGET_CHANNEL_ID"))
TARGET_CHANNEL_IDS.update(env_csv_ints("REPLY_CHANNEL_IDS"))
if not TARGET_CHANNEL_IDS:
    fallback_channel_id = env_int("HBR_GENERAL_CHANNEL_ID", 0)
    if fallback_channel_id:
        TARGET_CHANNEL_IDS.add(fallback_channel_id)

REPLY_PROBABILITY = env_float("REPLY_PROBABILITY", 0.07)
MENTION_BOOST = env_float("REPLY_MENTION_BOOST", 2.5)
COOLDOWN_SECONDS = env_int("REPLY_COOLDOWN_SECONDS", 200)
MIN_MESSAGES_BETWEEN_REPLIES = env_int("REPLY_MIN_MESSAGES", 20)
MAX_CONTEXT_MESSAGES = env_int("REPLY_CONTEXT_MESSAGES", 8)
MAX_MESSAGE_CHARS = env_int("REPLY_MAX_MESSAGE_CHARS", 120)
MAX_COMPLETION_TOKENS = env_int("REPLY_MAX_COMPLETION_TOKENS", 90)
DAILY_TOKEN_BUDGET = env_int("REPLY_DAILY_TOKEN_BUDGET", 1200)

USAGE_FILE = _clean_env(os.getenv("REPLY_USAGE_FILE")) or "reply_usage.json"


if not BOT_TOKEN:
    raise RuntimeError("Missing bot token: set REPLY_TOKEN or TOKEN in .env")
if not OPENAI_API_KEY:
    raise RuntimeError("Missing OPENAI_API_KEY in .env")


client_openai = AsyncOpenAI(api_key=OPENAI_API_KEY, organization=OPENAI_ORG_ID or None)

intents = discord.Intents.default()
intents.guilds = True
intents.messages = True
intents.message_content = True
intents.members = True
client = discord.Client(intents=intents)

# Channel state
recent_messages: dict[int, deque[dict]] = defaultdict(
    lambda: deque(maxlen=MAX_CONTEXT_MESSAGES)
)
messages_since_reply: dict[int, int] = defaultdict(int)
last_reply_at: dict[int, dt.datetime] = defaultdict(lambda: dt.datetime.min)
reply_lock = asyncio.Lock()


def load_usage() -> dict:
    try:
        with open(USAGE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                return data
    except FileNotFoundError:
        pass
    except json.JSONDecodeError:
        pass
    return {}


def save_usage(data: dict) -> None:
    with open(USAGE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


usage = load_usage()


def _today_key() -> str:
    return dt.date.today().isoformat()


def tokens_used_today() -> int:
    today = _today_key()
    entry = usage.get(today, {})
    if not isinstance(entry, dict):
        return 0
    value = entry.get("tokens", 0)
    return int(value) if isinstance(value, int) else 0


def add_tokens(used: int) -> None:
    today = _today_key()
    usage.setdefault(today, {"tokens": 0, "calls": 0})
    usage[today]["tokens"] = int(usage[today].get("tokens", 0)) + max(0, used)
    usage[today]["calls"] = int(usage[today].get("calls", 0)) + 1
    save_usage(usage)


def in_target_scope(message: discord.Message) -> bool:
    if message.guild is None:
        return False
    if TARGET_GUILD_ID and message.guild.id != TARGET_GUILD_ID:
        return False
    if TARGET_CHANNEL_IDS and message.channel.id not in TARGET_CHANNEL_IDS:
        return False
    return True


def normalize_text(message: discord.Message) -> str:
    if message.content and message.content.strip():
        return " ".join(message.content.split())[:MAX_MESSAGE_CHARS]
    if message.attachments:
        return "[添付ファイル]"
    return ""


def is_low_signal(text: str) -> bool:
    if not text:
        return True
    stripped = text.strip()
    if len(stripped) < 4:
        return True
    if stripped.startswith(("/", "!", ".")):
        return True
    return False


def should_try_reply(message: discord.Message, channel_id: int) -> bool:
    now = dt.datetime.now()
    last = last_reply_at[channel_id]
    if (now - last).total_seconds() < COOLDOWN_SECONDS:
        return False
    if messages_since_reply[channel_id] < MIN_MESSAGES_BETWEEN_REPLIES:
        return False
    if tokens_used_today() >= DAILY_TOKEN_BUDGET:
        return False

    context = recent_messages[channel_id]
    unique_authors = {item["author_id"] for item in context}
    if len(unique_authors) < 2:
        return False

    prob = REPLY_PROBABILITY
    if client.user and client.user in message.mentions:
        prob = min(0.75, prob * MENTION_BOOST)
    return random.random() < prob


def build_prompt(channel_name: str, context: deque[dict]) -> list[dict]:
    lines = [f"{m['author_name']}: {m['text']}" for m in context if m["text"]]
    transcript = "\n".join(lines[-MAX_CONTEXT_MESSAGES:])

    system_prompt = (
        "あなたはDiscordサーバーの参加者として、たまに自然に会話へ入ります。"
        "返答は日本語で1〜2文、簡潔に。"
        "断定しすぎず、攻撃的・説教口調・宣伝は避ける。"
        "わからない事実は推測で断言しない。"
    )
    user_prompt = (
        f"チャンネル: {channel_name}\n"
        "最近の会話:\n"
        f"{transcript}\n\n"
        "今の流れに自然に混ざる短い一言を返してください。"
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


async def generate_reply(channel_name: str, context: deque[dict]) -> tuple[str, int]:
    messages = build_prompt(channel_name, context)
    response = await client_openai.chat.completions.create(
        model=OPENAI_MODEL,
        messages=messages,
        temperature=0.9,
        max_completion_tokens=MAX_COMPLETION_TOKENS,
    )
    text = (response.choices[0].message.content or "").strip()
    used_tokens = int(getattr(response.usage, "total_tokens", 0) or 0)
    return text, used_tokens


@client.event
async def on_ready() -> None:
    print(f"[reply] Logged in as {client.user} ({client.user.id})")
    print(
        "[reply] Config: "
        f"guild={TARGET_GUILD_ID or 'ALL'} "
        f"channels={sorted(TARGET_CHANNEL_IDS) if TARGET_CHANNEL_IDS else 'ALL'} "
        f"cooldown={COOLDOWN_SECONDS}s "
        f"min_msgs={MIN_MESSAGES_BETWEEN_REPLIES} "
        f"daily_budget={DAILY_TOKEN_BUDGET}"
    )


@client.event
async def on_message(message: discord.Message) -> None:
    if message.author.bot:
        return
    if not in_target_scope(message):
        return

    text = normalize_text(message)
    if is_low_signal(text):
        return

    channel_id = message.channel.id
    recent_messages[channel_id].append(
        {
            "author_id": message.author.id,
            "author_name": message.author.display_name,
            "text": text,
        }
    )
    messages_since_reply[channel_id] += 1

    if not should_try_reply(message, channel_id):
        return
    if reply_lock.locked():
        return

    async with reply_lock:
        if not should_try_reply(message, channel_id):
            return

        try:
            reply_text, used_tokens = await generate_reply(
                getattr(message.channel, "name", "unknown"),
                recent_messages[channel_id],
            )
            if not reply_text:
                return

            await message.channel.send(reply_text[:300])
            add_tokens(used_tokens)
            last_reply_at[channel_id] = dt.datetime.now()
            messages_since_reply[channel_id] = 0
            print(
                f"[reply] sent to channel={channel_id} "
                f"used_tokens={used_tokens} "
                f"today={tokens_used_today()}/{DAILY_TOKEN_BUDGET}"
            )
        except Exception as e:
            print(f"[reply] failed: {e}")


if __name__ == "__main__":
    client.run(BOT_TOKEN)
