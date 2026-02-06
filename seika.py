import asyncio
import datetime as dt
import json
import os
import random
import re
from collections import defaultdict, deque
from typing import Optional

import discord
from dotenv import load_dotenv
from openai import AsyncOpenAI

load_dotenv()


# =========================
# Environment Helpers
# =========================
def _clean_env(raw: Optional[str]) -> str:
    if raw is None:
        return ""
    return raw.strip().strip("'").strip('"')


def first_env(*names: str, default: str = "") -> str:
    """最初に見つかった非空の環境変数を返す。"""
    for name in names:
        value = _clean_env(os.getenv(name))
        if value:
            return value
    return default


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


def parse_csv_ints(raw: str) -> set[int]:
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


def env_csv_ints(name: str) -> set[int]:
    raw = _clean_env(os.getenv(name))
    if not raw:
        return set()
    return parse_csv_ints(raw)


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


# =========================
# Config
# =========================
BOT_TOKEN = first_env("JOIN_TOKEN", "TOKEN")
OPENAI_API_KEY = first_env("OPENAI_API_KEY")
OPENAI_ORG_ID = first_env("OPENAI_ORG_ID")

OPENAI_MODEL = first_env("JOIN_OPENAI_MODEL", default="gpt-4.1-mini-2025-04-14")

# Scope (join/starter共通)
TARGET_GUILD_ID = env_int("JOIN_TARGET_GUILD_ID", 0)
JOIN_STARTER_COMMON_CHANNEL_ID = env_int("JOIN_TARGET_CHANNEL_ID", 0)
JOIN_STARTER_FALLBACK_CHANNEL_ID = env_int(
    "JOIN_STARTER_FALLBACK_CHANNEL_ID",
    JOIN_STARTER_COMMON_CHANNEL_ID,
)
TARGET_CHANNEL_IDS = set()
if JOIN_STARTER_COMMON_CHANNEL_ID:
    TARGET_CHANNEL_IDS.add(JOIN_STARTER_COMMON_CHANNEL_ID)
TARGET_CHANNEL_IDS.update(env_csv_ints("JOIN_TARGET_CHANNEL_IDS"))
if not TARGET_CHANNEL_IDS and JOIN_STARTER_FALLBACK_CHANNEL_ID:
    TARGET_CHANNEL_IDS.add(JOIN_STARTER_FALLBACK_CHANNEL_ID)

# join機能の設定
JOIN_PROBABILITY = env_float("JOIN_PROBABILITY", 0.07)
JOIN_MENTION_BOOST = env_float("JOIN_MENTION_BOOST", 2.5)
JOIN_COOLDOWN_SECONDS = env_int("JOIN_COOLDOWN_SECONDS", 200)
JOIN_MIN_MESSAGES = env_int("JOIN_MIN_MESSAGES", 20)
JOIN_CONTEXT_MESSAGES = env_int("JOIN_CONTEXT_MESSAGES", 8)
JOIN_MAX_MESSAGE_CHARS = env_int("JOIN_MAX_MESSAGE_CHARS", 120)
JOIN_MAX_COMPLETION_TOKENS = env_int("JOIN_MAX_COMPLETION_TOKENS", 90)
JOIN_DAILY_TOKEN_BUDGET = env_int("JOIN_DAILY_TOKEN_BUDGET", 1200)
USAGE_FILE = first_env("JOIN_USAGE_FILE", default="reply_usage.json")

# starter機能の設定
STARTER_IDLE_START_DEFAULT_SECONDS = 2 * 60 * 60
STARTER_IDLE_MAX_DEFAULT_SECONDS = 6 * 60 * 60
STARTER_IDLE_START_SECONDS = max(
    STARTER_IDLE_START_DEFAULT_SECONDS,
    env_int("STARTER_IDLE_START_SECONDS", STARTER_IDLE_START_DEFAULT_SECONDS),
)
STARTER_IDLE_MAX_SECONDS = max(
    STARTER_IDLE_MAX_DEFAULT_SECONDS,
    env_int("STARTER_IDLE_MAX_SECONDS", STARTER_IDLE_MAX_DEFAULT_SECONDS),
)
if STARTER_IDLE_MAX_SECONDS <= STARTER_IDLE_START_SECONDS:
    STARTER_IDLE_MAX_SECONDS = STARTER_IDLE_START_SECONDS + 60

# 新仕様: カウント開始時は0%、上限時は100%
STARTER_PROBABILITY_MIN = 0.0
STARTER_PROBABILITY_MAX = 1.0
STARTER_CHECK_INTERVAL_SECONDS = env_int("STARTER_CHECK_INTERVAL_SECONDS", 60)
STARTER_RECENT_HISTORY_SIZE = max(1, env_int("STARTER_RECENT_HISTORY_SIZE", 4))
STARTER_SIMILARITY_THRESHOLD = clamp(
    env_float("STARTER_SIMILARITY_THRESHOLD", 0.60), 0.0, 1.0
)
STARTER_GENERATION_ATTEMPTS = max(1, env_int("STARTER_GENERATION_ATTEMPTS", 3))


if not BOT_TOKEN:
    raise RuntimeError("Missing bot token: set JOIN_TOKEN or TOKEN in .env")
if not OPENAI_API_KEY:
    raise RuntimeError("Missing OPENAI_API_KEY in .env")


# =========================
# Discord / OpenAI Clients
# =========================
client_openai = AsyncOpenAI(api_key=OPENAI_API_KEY, organization=OPENAI_ORG_ID or None)

intents = discord.Intents.default()
intents.guilds = True
intents.messages = True
intents.message_content = True
intents.members = True
client = discord.Client(intents=intents)


# =========================
# Runtime State
# =========================
# 各チャンネルの直近メッセージ（LLMに渡す簡易コンテキスト）
recent_messages: dict[int, deque[dict]] = defaultdict(
    lambda: deque(maxlen=JOIN_CONTEXT_MESSAGES)
)

# join判定用: 直近bot投稿から何件の人間メッセージが積まれたか
messages_since_join: dict[int, int] = defaultdict(int)

# join/starter共通クールダウン判定に使う最終bot投稿時刻
last_bot_activity_at: dict[int, dt.datetime] = defaultdict(
    lambda: dt.datetime.min.replace(tzinfo=dt.timezone.utc)
)

# starter判定用: 最終人間投稿時刻
last_human_message_at: dict[int, dt.datetime] = {}

# starter判定用: botが最後に話題開始した時刻（無言カウントリセット用）
starter_last_activity_at: dict[int, dt.datetime] = {}

# starter判定用: 直近に自分が出した話題（連続同テーマ防止）
starter_recent_topics: dict[int, deque[str]] = defaultdict(
    lambda: deque(maxlen=STARTER_RECENT_HISTORY_SIZE)
)

# OpenAI呼び出しの同時実行を防ぐ（コスト制御）
generation_lock = asyncio.Lock()
starter_loop_task: Optional[asyncio.Task] = None


# =========================
# Usage Tracking (daily tokens)
# =========================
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


def today_key() -> str:
    return utc_now().date().isoformat()


def tokens_used_today() -> int:
    entry = usage.get(today_key(), {})
    if not isinstance(entry, dict):
        return 0
    value = entry.get("tokens", 0)
    return int(value) if isinstance(value, int) else 0


def add_tokens(used: int) -> None:
    key = today_key()
    usage.setdefault(key, {"tokens": 0, "calls": 0})
    usage[key]["tokens"] = int(usage[key].get("tokens", 0)) + max(0, used)
    usage[key]["calls"] = int(usage[key].get("calls", 0)) + 1
    save_usage(usage)


# =========================
# Shared Checks
# =========================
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
        return " ".join(message.content.split())[:JOIN_MAX_MESSAGE_CHARS]
    if message.attachments:
        return "[添付ファイル]"
    return ""


def is_low_signal(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    if len(stripped) < 4:
        return True
    if stripped.startswith(("/", "!", ".")):
        return True
    return False


def can_call_openai(channel_id: int) -> bool:
    """join/starter共通のコスト制御（予算 + クールダウン）。"""
    if tokens_used_today() >= JOIN_DAILY_TOKEN_BUDGET:
        return False
    last = last_bot_activity_at[channel_id]
    if (utc_now() - last).total_seconds() < JOIN_COOLDOWN_SECONDS:
        return False
    return True


# =========================
# join機能（会話参加）
# =========================
def should_try_join(message: discord.Message, channel_id: int) -> bool:
    if not can_call_openai(channel_id):
        return False
    if messages_since_join[channel_id] < JOIN_MIN_MESSAGES:
        return False

    # 1人だけの独り言には入りすぎないようにする
    context = recent_messages[channel_id]
    unique_authors = {item["author_id"] for item in context}
    if len(unique_authors) < 2:
        return False

    probability = JOIN_PROBABILITY
    if client.user and client.user in message.mentions:
        probability = min(0.75, probability * JOIN_MENTION_BOOST)
    return random.random() < probability


def build_join_prompt(channel_name: str, context: deque[dict]) -> list[dict]:
    lines = [f"{m['author_name']}: {m['text']}" for m in context if m["text"]]
    transcript = "\n".join(lines[-JOIN_CONTEXT_MESSAGES:])

    system_prompt = (
        "あなたはDiscordサーバーの参加者として、たまに自然に会話へ参加します。"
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


async def generate_join(channel_name: str, context: deque[dict]) -> tuple[str, int]:
    response = await client_openai.chat.completions.create(
        model=OPENAI_MODEL,
        messages=build_join_prompt(channel_name, context),
        temperature=0.9,
        max_completion_tokens=JOIN_MAX_COMPLETION_TOKENS,
    )
    text = (response.choices[0].message.content or "").strip()
    used_tokens = int(getattr(response.usage, "total_tokens", 0) or 0)
    return text, used_tokens


# =========================
# starter機能（話題開始）
# =========================
TOPIC_SPACE_RE = re.compile(r"[\s\u3000]+")
TOPIC_PUNCT_RE = re.compile(
    r"[!！?？。、，．,.\-ー~〜:：;；\"'`´「」『』（）()\[\]{}【】<>〈〉《》・…]"
)


def normalize_topic_text(text: str) -> str:
    lowered = text.lower()
    no_punct = TOPIC_PUNCT_RE.sub("", lowered)
    return TOPIC_SPACE_RE.sub("", no_punct)


def topic_similarity(text_a: str, text_b: str) -> float:
    if not text_a or not text_b:
        return 0.0
    if text_a == text_b:
        return 1.0

    grams_a = {text_a[i : i + 2] for i in range(max(1, len(text_a) - 1))}
    grams_b = {text_b[i : i + 2] for i in range(max(1, len(text_b) - 1))}
    union = grams_a | grams_b
    if not union:
        return 0.0
    return len(grams_a & grams_b) / len(union)


def is_similar_to_recent_topic(candidate: str, recent_topics: deque[str]) -> bool:
    candidate_norm = normalize_topic_text(candidate)
    if not candidate_norm:
        return False

    for prev in recent_topics:
        prev_norm = normalize_topic_text(prev)
        if not prev_norm:
            continue
        if candidate_norm in prev_norm or prev_norm in candidate_norm:
            return True
        similarity = topic_similarity(candidate_norm, prev_norm)
        if similarity >= STARTER_SIMILARITY_THRESHOLD:
            return True
    return False


def starter_count_anchor(channel_id: int) -> Optional[dt.datetime]:
    last_human = last_human_message_at.get(channel_id)
    last_starter = starter_last_activity_at.get(channel_id)
    if last_human is None:
        return last_starter
    if last_starter is None:
        return last_human
    return max(last_human, last_starter)


def starter_probability(silence_seconds: float) -> float:
    min_p = STARTER_PROBABILITY_MIN
    max_p = STARTER_PROBABILITY_MAX
    if max_p < min_p:
        max_p = min_p

    if silence_seconds < STARTER_IDLE_START_SECONDS:
        return 0.0

    ramp = STARTER_IDLE_MAX_SECONDS - STARTER_IDLE_START_SECONDS
    if ramp <= 0:
        return max_p

    progress = clamp((silence_seconds - STARTER_IDLE_START_SECONDS) / ramp, 0.0, 1.0)
    return min_p + (max_p - min_p) * progress


def build_starter_prompt(
    channel_name: str,
    context: deque[dict],
    silence_seconds: float,
    recent_topics: list[str],
) -> list[dict]:
    lines = [f"{m['author_name']}: {m['text']}" for m in context if m["text"]]
    transcript = "\n".join(lines[-JOIN_CONTEXT_MESSAGES:])
    idle_minutes = int(silence_seconds // 60)
    topic_lines = [f"- {topic}" for topic in recent_topics if topic.strip()]
    topic_block = "\n".join(topic_lines) if topic_lines else "(なし)"

    system_prompt = (
        "あなたはDiscordサーバーの参加者です。"
        "会話のきっかけになる短い話題を、自然に1〜2文で投稿してください。"
        "質問や軽いネタ振りは可。"
        "特定ユーザーへのメンションや指示口調は避けてください。"
    )
    user_prompt = (
        f"チャンネル: {channel_name}\n"
        f"無言時間(分): {idle_minutes}\n"
        "最近の会話:\n"
        f"{transcript if transcript else '(最近の会話なし)'}\n\n"
        "直近にあなたが投稿した話題:\n"
        f"{topic_block}\n\n"
        "上の話題と同じテーマの繰り返しは避けてください。\n"
        "会話を始める一言を作ってください。"
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


async def generate_starter(
    channel_name: str,
    context: deque[dict],
    silence_seconds: float,
    recent_topics: list[str],
) -> tuple[str, int]:
    response = await client_openai.chat.completions.create(
        model=OPENAI_MODEL,
        messages=build_starter_prompt(channel_name, context, silence_seconds, recent_topics),
        temperature=0.9,
        max_completion_tokens=JOIN_MAX_COMPLETION_TOKENS,
    )
    text = (response.choices[0].message.content or "").strip()
    used_tokens = int(getattr(response.usage, "total_tokens", 0) or 0)
    return text, used_tokens


async def seed_last_human_activity() -> None:
    """起動直後に過去ログを見て、無言時間の初期値を推定する。"""
    now = utc_now()
    for channel_id in sorted(TARGET_CHANNEL_IDS):
        channel = client.get_channel(channel_id)
        if channel is None:
            try:
                channel = await client.fetch_channel(channel_id)
            except Exception:
                last_human_message_at[channel_id] = now
                continue

        if not hasattr(channel, "history"):
            last_human_message_at[channel_id] = now
            continue

        last_seen = now
        try:
            async for msg in channel.history(limit=20):
                if not msg.author.bot:
                    last_seen = msg.created_at
                    break
        except Exception:
            pass

        last_human_message_at[channel_id] = last_seen


async def maybe_start_starter(channel_id: int) -> None:
    """無言時間に応じてstarter投稿を試行する。"""
    anchor = starter_count_anchor(channel_id)
    if anchor is None:
        return

    now = utc_now()
    silence_seconds = (now - anchor).total_seconds()
    probability = starter_probability(silence_seconds)
    if probability <= 0:
        return
    if random.random() >= probability:
        return
    if not can_call_openai(channel_id):
        return
    if generation_lock.locked():
        return

    async with generation_lock:
        # lock取得後に再評価して二重投稿を防ぐ
        anchor = starter_count_anchor(channel_id)
        if anchor is None:
            return

        now = utc_now()
        silence_seconds = (now - anchor).total_seconds()
        probability = starter_probability(silence_seconds)
        if probability <= 0 or random.random() >= probability:
            return
        if not can_call_openai(channel_id):
            return

        channel = client.get_channel(channel_id)
        if channel is None:
            try:
                channel = await client.fetch_channel(channel_id)
            except Exception:
                return
        if not hasattr(channel, "send"):
            return

        try:
            used_tokens_total = 0
            starter_text = ""
            for attempt in range(1, STARTER_GENERATION_ATTEMPTS + 1):
                candidate_text, used_tokens = await generate_starter(
                    getattr(channel, "name", "unknown"),
                    recent_messages[channel_id],
                    silence_seconds,
                    list(starter_recent_topics[channel_id]),
                )
                used_tokens_total += used_tokens
                if not candidate_text:
                    continue
                if is_similar_to_recent_topic(candidate_text, starter_recent_topics[channel_id]):
                    print(
                        f"[starter] similar topic skipped channel={channel_id} "
                        f"attempt={attempt}/{STARTER_GENERATION_ATTEMPTS}"
                    )
                    continue
                starter_text = candidate_text
                break

            if not starter_text:
                if used_tokens_total > 0:
                    add_tokens(used_tokens_total)
                return

            await channel.send(starter_text[:300])
            if used_tokens_total > 0:
                add_tokens(used_tokens_total)
            now_sent = utc_now()
            last_bot_activity_at[channel_id] = now_sent
            starter_last_activity_at[channel_id] = now_sent
            starter_recent_topics[channel_id].append(starter_text)
            messages_since_join[channel_id] = 0
            print(
                f"[starter] sent to channel={channel_id} "
                f"silence={int(silence_seconds)}s "
                f"p={probability:.3f} "
                f"used_tokens={used_tokens_total} "
                f"today={tokens_used_today()}/{JOIN_DAILY_TOKEN_BUDGET}"
            )
        except Exception as e:
            print(f"[starter] failed: {e}")


async def starter_loop() -> None:
    await client.wait_until_ready()
    while not client.is_closed():
        try:
            for channel_id in sorted(TARGET_CHANNEL_IDS):
                await maybe_start_starter(channel_id)
        except Exception as e:
            print(f"[starter] loop error: {e}")
        await asyncio.sleep(max(10, STARTER_CHECK_INTERVAL_SECONDS))


# =========================
# Discord Events
# =========================
@client.event
async def on_ready() -> None:
    global starter_loop_task
    print(f"[boot] Logged in as {client.user} ({client.user.id})")
    print(
        "[join] Config: "
        f"guild={TARGET_GUILD_ID or 'ALL'} "
        f"channels={sorted(TARGET_CHANNEL_IDS) if TARGET_CHANNEL_IDS else 'ALL'} "
        f"cooldown={JOIN_COOLDOWN_SECONDS}s "
        f"min_msgs={JOIN_MIN_MESSAGES} "
        f"daily_budget={JOIN_DAILY_TOKEN_BUDGET}"
    )
    print(
        "[starter] Config: "
        f"idle_start={STARTER_IDLE_START_SECONDS}s "
        f"idle_max={STARTER_IDLE_MAX_SECONDS}s "
        f"p_min={STARTER_PROBABILITY_MIN} "
        f"p_max={STARTER_PROBABILITY_MAX} "
        f"similarity={STARTER_SIMILARITY_THRESHOLD} "
        f"attempts={STARTER_GENERATION_ATTEMPTS} "
        f"check={STARTER_CHECK_INTERVAL_SECONDS}s"
    )

    await seed_last_human_activity()
    if starter_loop_task is None or starter_loop_task.done():
        starter_loop_task = asyncio.create_task(starter_loop())


@client.event
async def on_message(message: discord.Message) -> None:
    if message.author.bot:
        return
    if not in_target_scope(message):
        return

    channel_id = message.channel.id

    # starter判定に必要なので、低シグナルでも「人間投稿時刻」は更新する
    last_human_message_at[channel_id] = message.created_at

    text = normalize_text(message)
    if is_low_signal(text):
        return

    recent_messages[channel_id].append(
        {
            "author_id": message.author.id,
            "author_name": message.author.display_name,
            "text": text,
        }
    )
    messages_since_join[channel_id] += 1

    if not should_try_join(message, channel_id):
        return
    if generation_lock.locked():
        return

    async with generation_lock:
        if not should_try_join(message, channel_id):
            return

        try:
            join_text, used_tokens = await generate_join(
                getattr(message.channel, "name", "unknown"),
                recent_messages[channel_id],
            )
            if not join_text:
                return

            await message.channel.send(join_text[:300])
            add_tokens(used_tokens)
            now_sent = utc_now()
            last_bot_activity_at[channel_id] = now_sent
            starter_last_activity_at[channel_id] = now_sent
            messages_since_join[channel_id] = 0
            print(
                f"[join] sent to channel={channel_id} "
                f"used_tokens={used_tokens} "
                f"today={tokens_used_today()}/{JOIN_DAILY_TOKEN_BUDGET}"
            )
        except Exception as e:
            print(f"[join] failed: {e}")


if __name__ == "__main__":
    client.run(BOT_TOKEN)
