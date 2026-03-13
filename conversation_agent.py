from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Awaitable, Callable, Protocol

from codex_exec import CodexExecConfig, CodexExecResult, run_codex_exec


_THREAD_PART_RE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class ConversationAgentRequest:
    messages: Sequence[Mapping[str, str]]
    channel_id: int
    feature_name: str
    thread_variant: str = "default"


@dataclass(frozen=True)
class ConversationAgentResponse:
    text: str
    used_tokens: int = 0
    thread_key: str = ""
    run_id: str = ""


class ConversationAgentPort(Protocol):
    async def generate(self, request: ConversationAgentRequest) -> ConversationAgentResponse: ...


ConversationExecRunner = Callable[..., Awaitable[CodexExecResult]]


class CodexConversationAgent:
    def __init__(
        self,
        *,
        config: CodexExecConfig,
        exec_runner: ConversationExecRunner = run_codex_exec,
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config
        self.exec_runner = exec_runner
        self.logger = logger or logging.getLogger(__name__)

    async def generate(self, request: ConversationAgentRequest) -> ConversationAgentResponse:
        thread_key = build_conversation_thread_key(
            feature_name=request.feature_name,
            channel_id=request.channel_id,
            thread_variant=request.thread_variant,
        )
        result = await self.exec_runner(
            prompt=render_conversation_prompt(request.messages),
            config=self.config,
            thread_key=thread_key,
            logger=self.logger,
        )
        if not result.ok:
            detail = (result.final_message or "").strip() or "Codex conversation generation failed"
            raise RuntimeError(detail)
        return ConversationAgentResponse(
            text=(result.final_message or "").strip(),
            used_tokens=0,
            thread_key=thread_key,
            run_id=result.run_id,
        )


def build_conversation_thread_key(
    *,
    feature_name: str,
    channel_id: int,
    thread_variant: str = "default",
) -> str:
    feature_part = _normalize_thread_part(feature_name, fallback="feature")
    variant_part = _normalize_thread_part(thread_variant, fallback="default")
    return f"conversation:{feature_part}:{variant_part}:{channel_id}"


def render_conversation_prompt(messages: Sequence[Mapping[str, str]]) -> str:
    lines = [
        "あなたはDiscord向けの会話文生成エンジンです。",
        "以下に chat-completions 形式の messages を渡します。",
        "assistant として送る最終本文だけを日本語で返してください。",
        "前置き、説明、role 名、コードブロックは禁止です。",
        "",
        "messages:",
    ]
    for item in messages:
        role = str(item.get("role", "user") or "user").strip() or "user"
        content = str(item.get("content", "") or "").strip() or "(empty)"
        lines.append(f"[{role}]")
        lines.append(content)
        lines.append("")
    lines.append("出力ルール: Discord にそのまま投稿する本文のみ。")
    return "\n".join(lines).strip()


def _normalize_thread_part(value: str, *, fallback: str) -> str:
    normalized = _THREAD_PART_RE.sub("-", str(value).strip().lower()).strip("-")
    return normalized or fallback
