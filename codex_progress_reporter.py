from __future__ import annotations

from collections.abc import Awaitable, Callable

from sensitive_masking import mask_sensitive_output

SendProgressFn = Callable[[str], Awaitable[None]]
SendCommandFn = Callable[[str], Awaitable[None]]


class CodexProgressReporter:
    def __init__(
        self,
        *,
        send_progress: SendProgressFn,
        send_command: SendCommandFn,
    ) -> None:
        self._send_progress = send_progress
        self._send_command = send_command
        self._pending_progress: str | None = None
        self._last_sent_progress: str | None = None
        self._queued_commands: list[str] = []

    async def flush_pending_progress(self, *, final_text: str | None = None) -> None:
        await self._resolve_pending_progress(final_text=final_text)

    async def handle_agent_message(self, agent_message: str, *, output_mode: str) -> None:
        if output_mode != "stream":
            return

        masked = mask_sensitive_output(agent_message)
        if masked.startswith("[command] "):
            command = self._normalize(masked[len("[command] ") :])
            if not command:
                return
            if self._pending_progress is not None:
                self._queued_commands.append(command)
                return
            await self._send_command(command)
            return

        progress_text = masked
        if masked.startswith("[handoff] "):
            progress_text = masked[len("[handoff] ") :]
        await self._buffer_progress(progress_text)

    async def _buffer_progress(self, progress_text: str) -> None:
        normalized = self._normalize(progress_text)
        if not normalized:
            return
        if normalized == self._pending_progress:
            return
        if self._pending_progress is not None:
            await self._resolve_pending_progress()
        if normalized == self._last_sent_progress:
            return
        self._pending_progress = normalized

    async def _resolve_pending_progress(self, *, final_text: str | None = None) -> None:
        pending = self._normalize(self._pending_progress)
        self._pending_progress = None

        if pending and pending != self._normalize(final_text) and pending != self._last_sent_progress:
            await self._send_progress(pending)
            self._last_sent_progress = pending

        if self._queued_commands:
            queued_commands = self._queued_commands
            self._queued_commands = []
            for command in queued_commands:
                await self._send_command(command)

    @staticmethod
    def _normalize(text: str | None) -> str:
        return (text or "").strip()
