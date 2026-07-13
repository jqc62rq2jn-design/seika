from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass
from typing import Any, Literal

import discord

from codex_mention import extract_mention_or_reply_codex_prompt
from codex_request import run_codex_request, validate_codex_prompt
from discord_output import send_discord_text
from sensitive_masking import mask_sensitive_ids
from codex_exec import reset_saved_thread_id
from conversation_images import prepare_conversation_images
from features.common import is_reply_to_user_id, resolve_referenced_message


@dataclass(frozen=True)
class SeikaCodexHandlerDeps:
    client: discord.Client
    config: Any
    logger: logging.Logger
    join_feature: Any
    codex_exec_config: Any
    codex_exec_locks: Any
    codex_restart_notifier: Any
    codex_job_queue: Any
    codex_worker_enabled: bool
    is_operator: Any
    resolve_codex_output_mode: Any
    resolve_codex_thread_key: Any
    split_discord_message: Any
    record_audit: Any
    enqueue_codex_job: Any
    codex_inflight_set: Any
    codex_inflight_clear: Any
    codex_inflight_get: Any
    allow_talk_direct_mention: Any | None = None


class SeikaCodexHandlers:
    _IMAGE_EXTENSIONS = (
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".bmp",
        ".tif",
        ".tiff",
        ".heic",
        ".heif",
        ".avif",
    )

    def __init__(self, deps: SeikaCodexHandlerDeps) -> None:
        self.deps = deps

    async def handle_dm_message(self, message: discord.Message) -> None:
        if not self.deps.is_operator(message.author.id):
            self.deps.logger.warning("[dm_codex] denied user_id=%s", message.author.id)
            await message.channel.send("このDMでのcodex実行は運用者ユーザーのみ利用できます。")
            return

        if not self.deps.config.codex_exec_enabled:
            await message.channel.send("codex実行は無効化されています。")
            return

        prompt, error = validate_codex_prompt(
            prompt_raw=message.content,
            max_prompt_chars=self.deps.config.codex_exec_max_prompt_chars,
            empty_message="指示が空です。Codexへ渡す内容をテキストで送ってください。",
        )
        if error:
            await message.channel.send(error)
            return

        thread_key = f"user:{message.author.id}"
        if self.deps.codex_worker_enabled:
            await self._enqueue_worker_request(
                source="dm_codex",
                restart_source="dm_codex",
                user_id=message.author.id,
                channel_id=message.channel.id,
                prompt=prompt or "",
                thread_key=thread_key,
                output_mode=self.deps.resolve_codex_output_mode(
                    channel_id=None,
                    override_mode=None,
                ),
                destination="dm",
                restart_channel_id=None,
                send_text=message.channel.send,
            )
            return

        await self._run_direct_request(
            log_key="dm_codex",
            source="dm",
            restart_source="dm_codex",
            user_id=message.author.id,
            prompt=prompt or "",
            thread_key=thread_key,
            lock_busy_message="このDMでは現在codexジョブを実行中です。完了後に再実行してください。",
            send_text=lambda text: send_discord_text(message.channel.send, text),
            output_mode=self.deps.resolve_codex_output_mode(
                channel_id=None,
                override_mode=None,
            ),
            typing_cm=message.channel.typing(),
            destination="dm",
            channel_id=None,
            task_name=f"seika-codex-dm-{message.author.id}",
        )

    async def handle_mention_message(self, message: discord.Message) -> bool:
        if not getattr(self.deps.config, "direct_mention_enabled", False):
            return False
        has_reference = getattr(message, "reference", None) is not None
        prompt = await self._extract_mention_prompt(message)
        is_operator = self.deps.is_operator(message.author.id)
        referenced_message = await resolve_referenced_message(message) if has_reference else None
        if has_reference:
            if self.deps.join_feature.is_reference_task_target(referenced_message):
                if prompt is None:
                    prompt = ""
                self.deps.logger.info(
                    "[mention] reply_reference_task user_id=%s",
                    message.author.id,
                )
                handled = await self.deps.join_feature.handle_reference_task_mention(
                    message,
                    prompt_text=prompt or "",
                )
                if not handled:
                    await message.channel.send(
                        "ごめん、返信先をうまく拾えなかった。もう一度そのメッセージにリプライして頼んでくれ。"
                    )
                return True

        if prompt is None:
            if not await self._has_image_only_direct_address(message):
                return False
            if is_operator:
                return False
            prompt = ""

        if not is_operator:
            if (
                self.deps.allow_talk_direct_mention is not None
                and not self.deps.allow_talk_direct_mention(message)
            ):
                self.deps.logger.info(
                    "[mention] natural_reply_skipped_by_guard user_id=%s channel_id=%s",
                    message.author.id,
                    getattr(message.channel, "id", None),
                )
                return False
            self.deps.logger.info(
                "[mention] non_operator_natural_reply user_id=%s",
                message.author.id,
            )
            handled = await self.deps.join_feature.handle_direct_mention_reply(
                message,
                prompt_text=prompt or "",
            )
            if not handled:
                await message.channel.send(
                    "ごめん、今ちょっと反応できないかも。また少ししてから話しかけて。"
                )
            return True

        prepared_images = await prepare_conversation_images(message, logger=self.deps.logger)
        try:
            if prompt is None and not prepared_images.has_context():
                return False

            if not self.deps.config.codex_exec_enabled:
                await message.channel.send("codex実行は無効化されています。")
                return True

            operator_prompt = (prompt or "").strip()
            if prepared_images.has_context():
                if not operator_prompt:
                    operator_prompt = "添付画像や返信先画像を見て、内容に触れながら自然に返答してください。"
                if prepared_images.image_inputs:
                    operator_prompt = f"{operator_prompt}\n\n添付画像も参照してください。"
                if prepared_images.notes:
                    operator_prompt = (
                        f"{operator_prompt}\n\n画像補足:\n- " + "\n- ".join(prepared_images.notes)
                    )

            validated_prompt, error = validate_codex_prompt(
                prompt_raw=operator_prompt,
                max_prompt_chars=self.deps.config.codex_exec_max_prompt_chars,
                empty_message="prompt が空です。",
            )
            if error:
                await message.channel.send(error)
                return True

            channel_id = getattr(message.channel, "id", None)
            thread_key = self.deps.resolve_codex_thread_key(
                channel_id=channel_id,
                user_id=getattr(message.author, "id", None),
            )
            image_paths = tuple(
                item.local_path
                for item in prepared_images.image_inputs
                if str(item.local_path or "").strip()
            )

            if self.deps.codex_worker_enabled and not image_paths and not prepared_images.notes:
                await self._enqueue_worker_request(
                    source="mention",
                    restart_source="mention",
                    user_id=message.author.id,
                    channel_id=message.channel.id,
                    prompt=validated_prompt or "",
                    thread_key=thread_key,
                    output_mode=self.deps.resolve_codex_output_mode(
                        channel_id=channel_id,
                        override_mode=None,
                    ),
                    destination="channel",
                    restart_channel_id=channel_id,
                    send_text=message.channel.send,
                )
                return True

            await self._run_direct_request(
                log_key="mention",
                source="mention",
                restart_source="mention",
                user_id=message.author.id,
                prompt=validated_prompt or "",
                thread_key=thread_key,
                lock_busy_message="このチャンネルでは現在codexジョブを実行中です。完了後に再実行してください。",
                send_text=lambda text: send_discord_text(message.channel.send, text),
                output_mode=self.deps.resolve_codex_output_mode(
                    channel_id=channel_id,
                    override_mode=None,
                ),
                typing_cm=message.channel.typing(),
                destination="channel",
                channel_id=channel_id,
                task_name=f"seika-codex-mention-{thread_key or 'unknown'}",
                image_paths=image_paths,
            )
            return True
        finally:
            prepared_images.cleanup()

    async def handle_slash_command(
        self,
        interaction: discord.Interaction,
        *,
        prompt: str,
        mode: Literal["stream", "final-only"] | None = None,
    ) -> None:
        ephemeral = False
        if not self.deps.config.codex_exec_enabled:
            await interaction.response.send_message(
                "codex実行は無効化されています。",
                ephemeral=ephemeral,
            )
            return

        validated_prompt, error = validate_codex_prompt(
            prompt_raw=prompt,
            max_prompt_chars=self.deps.config.codex_exec_max_prompt_chars,
            empty_message="prompt が空です。",
        )
        if error:
            await interaction.response.send_message(error, ephemeral=ephemeral)
            return

        thread_key = self.deps.resolve_codex_thread_key(
            channel_id=interaction.channel_id,
            user_id=getattr(interaction.user, "id", None),
        )
        destination = "channel"
        channel_id = interaction.channel_id
        if ephemeral or not channel_id:
            destination = "dm"
            channel_id = None
        output_mode = self.deps.resolve_codex_output_mode(
            channel_id=interaction.channel_id,
            override_mode=mode,
        )

        if self.deps.codex_worker_enabled and interaction.channel_id is not None:
            accepted, status, job_id = await self._enqueue_worker_request(
                source="command",
                restart_source="command",
                user_id=interaction.user.id,
                channel_id=interaction.channel_id,
                prompt=validated_prompt or "",
                thread_key=thread_key,
                output_mode=output_mode,
                destination=destination,
                restart_channel_id=channel_id,
                send_text=lambda text: interaction.response.send_message(text, ephemeral=ephemeral),
            )
            audit_result = "accepted" if accepted else "busy"
            detail = f"thread_key={thread_key} output_mode={output_mode} queue_status={status}"
            if job_id:
                detail += f" job_id={job_id}"
            self.deps.record_audit(
                user_id=interaction.user.id,
                command="/seika codex",
                result=audit_result,
                detail=detail,
            )
            return

        await interaction.response.defer(ephemeral=ephemeral, thinking=True)
        self.deps.record_audit(
            user_id=interaction.user.id,
            command="/seika codex",
            result="accepted",
            detail=f"thread_key={thread_key} output_mode={output_mode}",
        )
        await self._run_direct_request(
            log_key="command",
            source="command",
            restart_source="command",
            user_id=interaction.user.id,
            prompt=validated_prompt or "",
            thread_key=thread_key,
            lock_busy_message="このチャンネルでは現在codexジョブを実行中です。完了後に再実行してください。",
            send_text=lambda text: send_discord_text(
                interaction.followup.send,
                text,
                ephemeral=ephemeral,
            ),
            output_mode=output_mode,
            typing_cm=None,
            destination=destination,
            channel_id=channel_id,
            task_name=f"seika-codex-command-{thread_key or 'unknown'}",
        )

    async def handle_reset(self, interaction: discord.Interaction) -> None:
        ephemeral = False
        thread_key = self.deps.resolve_codex_thread_key(
            channel_id=interaction.channel_id,
            user_id=getattr(interaction.user, "id", None),
        )
        channel_id = interaction.channel_id

        if not thread_key:
            await interaction.response.send_message(
                "thread_key を特定できませんでした。",
                ephemeral=ephemeral,
            )
            return

        self.deps.logger.info(
            "[command] codex_reset requested user_id=%s channel_id=%s thread_key=%s",
            interaction.user.id,
            channel_id,
            mask_sensitive_ids(thread_key),
        )
        await interaction.response.send_message(
            "このチャンネルのCodex文脈を初期化します。実行状況を確認しています。",
            ephemeral=ephemeral,
        )

        inflight = await self.deps.codex_inflight_get(thread_key=thread_key)
        if inflight is not None and not inflight.task.done():
            self.deps.logger.info(
                "[command] codex_reset blocked_inflight user_id=%s channel_id=%s thread_key=%s source=%s job_id=%s",
                interaction.user.id,
                channel_id,
                mask_sensitive_ids(thread_key),
                inflight.source,
                inflight.job_id,
            )
            await interaction.followup.send(
                "このチャンネルでは現在codexジョブを実行中です。完了を待つか `/seika codex_kill` を使ってください。",
                ephemeral=ephemeral,
            )
            return

        queued_count = await asyncio.to_thread(
            self.deps.codex_job_queue.count_queued_by_thread_key,
            thread_key=thread_key,
        )
        if queued_count > 0:
            self.deps.logger.info(
                "[command] codex_reset blocked_queued user_id=%s channel_id=%s thread_key=%s queued=%s",
                interaction.user.id,
                channel_id,
                mask_sensitive_ids(thread_key),
                queued_count,
            )
            await interaction.followup.send(
                "このチャンネルには未実行のcodexジョブが残っています。先に処理するか `/seika codex_kill` で整理してください。",
                ephemeral=ephemeral,
            )
            return

        removed_thread_id = await asyncio.to_thread(
            reset_saved_thread_id,
            thread_state_path=self.deps.codex_exec_config.thread_state_path,
            thread_key=thread_key,
        )
        self.deps.logger.info(
            "[command] codex_reset completed user_id=%s channel_id=%s thread_key=%s had_thread=%s",
            interaction.user.id,
            channel_id,
            mask_sensitive_ids(thread_key),
            bool(removed_thread_id),
        )
        self.deps.record_audit(
            user_id=interaction.user.id,
            command="/seika codex_reset",
            result="ok",
            detail=f"thread_key={thread_key} removed={bool(removed_thread_id)}",
        )
        if removed_thread_id:
            await interaction.followup.send(
                "このチャンネルのCodex文脈を初期化しました。次回の `/seika codex` と `@seika` は新規threadで開始されます。",
                ephemeral=ephemeral,
            )
            return

        await interaction.followup.send(
            "このチャンネルに保存済みのCodex文脈はありませんでした。次回の `/seika codex` と `@seika` は現在の保存状態に従って実行されます。",
            ephemeral=ephemeral,
        )

    async def handle_kill(self, interaction: discord.Interaction) -> None:
        ephemeral = False
        thread_key = self.deps.resolve_codex_thread_key(
            channel_id=interaction.channel_id,
            user_id=getattr(interaction.user, "id", None),
        )

        await interaction.response.defer(ephemeral=ephemeral, thinking=True)
        if not thread_key:
            await interaction.followup.send(
                "thread_key を特定できませんでした。",
                ephemeral=ephemeral,
            )
            return

        inflight = await self.deps.codex_inflight_get(thread_key=thread_key)
        cancelled = False
        inflight_source = ""
        inflight_job_id: str | None = None
        if inflight is not None and not inflight.task.done():
            inflight.task.cancel()
            cancelled = True
            inflight_source = inflight.source
            inflight_job_id = inflight.job_id
            with contextlib.suppress(asyncio.CancelledError, asyncio.TimeoutError, Exception):
                await asyncio.wait_for(inflight.task, timeout=5.0)

        purged_job_ids = await asyncio.to_thread(
            self.deps.codex_job_queue.purge_queued_job_ids_by_thread_key,
            thread_key=thread_key,
        )
        purged = len(purged_job_ids)

        async def clear_restart_notice(job_id: str) -> None:
            try:
                await self.deps.codex_restart_notifier.mark_finished(job_id)
            except Exception:
                self.deps.logger.exception(
                    "[codex_kill] lifecycle finish failed job_id=%s",
                    job_id,
                )

        if inflight_job_id:
            await clear_restart_notice(inflight_job_id)
        for job_id in purged_job_ids:
            await clear_restart_notice(job_id)

        details = []
        if cancelled:
            details.append(
                f"inflight=cancelled(source={inflight_source}{', job_id=' + inflight_job_id if inflight_job_id else ''})"
            )
        else:
            details.append("inflight=none")
        details.append(f"queued_purged={purged}")
        await interaction.followup.send(
            "codexジョブの強制終了を要求しました。\n" + "\n".join(details),
            ephemeral=ephemeral,
        )
        self.deps.record_audit(
            user_id=interaction.user.id,
            command="/seika codex_kill",
            result="ok",
            detail=f"thread_key={thread_key} cancelled={cancelled} purged={purged}",
        )

    async def _enqueue_worker_request(
        self,
        *,
        source: str,
        restart_source: str,
        user_id: int,
        channel_id: int,
        prompt: str,
        thread_key: str,
        output_mode: str,
        destination: str,
        restart_channel_id: int | None,
        send_text,
    ) -> tuple[bool, str, str]:
        result = await self.deps.enqueue_codex_job(
            source=source,
            user_id=user_id,
            channel_id=channel_id,
            prompt=prompt,
            thread_key=thread_key,
            output_mode=output_mode,
        )
        if not result.accepted:
            await send_text(f"[受付] {self._worker_busy_message(destination=destination, status=result.status)}")
            return False, result.status, result.job_id

        try:
            await self.deps.codex_restart_notifier.mark_started(
                request_id=result.job_id,
                source=restart_source,
                user_id=user_id,
                destination=destination,
                channel_id=restart_channel_id,
            )
        except Exception:
            self.deps.logger.exception(
                "[%s] worker lifecycle start failed user_id=%s job_id=%s",
                source,
                user_id,
                result.job_id,
            )
        await send_text("[受付] codexジョブを受け付けました。完了までお待ちください。")
        return True, result.status, result.job_id

    def _worker_busy_message(self, *, destination: str, status: str) -> str:
        scope = "このDMでは" if destination == "dm" else "このチャンネルでは"
        if status == "queued":
            return f"{scope} 既にcodexジョブを受け付けています。完了後に再実行してください。"
        return f"{scope} 現在codexジョブを実行中です。完了後に再実行してください。"

    async def _extract_mention_prompt(self, message: discord.Message) -> str | None:
        client_user = self.deps.client.user
        if client_user is None:
            return None

        is_reply_to_bot = await is_reply_to_user_id(message, user_id=client_user.id)
        return extract_mention_or_reply_codex_prompt(
            message.content or "",
            client_user.id,
            is_reply_to_bot=is_reply_to_bot,
        )

    async def _has_image_only_direct_address(self, message: discord.Message) -> bool:
        client_user = self.deps.client.user
        if client_user is None:
            return False

        mentioned = any(
            mention is client_user or getattr(mention, "id", None) == getattr(client_user, "id", None)
            for mention in (getattr(message, "mentions", None) or [])
        )
        is_reply = await is_reply_to_user_id(message, user_id=getattr(client_user, "id", None))
        if not mentioned and not is_reply:
            return False

        if self._contains_image_attachment(getattr(message, "attachments", None) or ()):
            return True

        referenced_message = await resolve_referenced_message(message)
        return self._contains_image_attachment(getattr(referenced_message, "attachments", None) or ())

    @classmethod
    def _contains_image_attachment(cls, attachments: Any) -> bool:
        for attachment in attachments or ():
            content_type = str(getattr(attachment, "content_type", "") or "").lower()
            if content_type.startswith("image/"):
                return True
            filename = str(getattr(attachment, "filename", "") or "").lower()
            if filename.endswith(cls._IMAGE_EXTENSIONS):
                return True
        return False

    async def _run_direct_request(
        self,
        *,
        log_key: str,
        source: str,
        restart_source: str,
        user_id: int,
        prompt: str,
        thread_key: str,
        lock_busy_message: str,
        send_text,
        output_mode: str,
        typing_cm,
        destination: str,
        channel_id: int | None,
        task_name: str,
        image_paths: tuple[str, ...] = (),
    ) -> None:
        async def on_started(request_id: str) -> None:
            await self.deps.codex_restart_notifier.mark_started(
                request_id=request_id,
                source=restart_source,
                user_id=user_id,
                destination=destination,
                channel_id=channel_id,
            )

        async def on_finished(request_id: str) -> None:
            await self.deps.codex_restart_notifier.mark_finished(request_id)

        codex_task = asyncio.create_task(
            run_codex_request(
                log_key=log_key,
                user_id=user_id,
                prompt=prompt,
                thread_key=thread_key,
                lock_busy_message=lock_busy_message,
                send_text=send_text,
                split_message=self.deps.split_discord_message,
                max_reply_chars=self.deps.config.codex_exec_max_reply_chars,
                output_mode=output_mode,
                lock_try_acquire=self.deps.codex_exec_locks.try_acquire,
                lock_release=self.deps.codex_exec_locks.release,
                exec_config=self.deps.codex_exec_config,
                logger=self.deps.logger,
                typing_cm=typing_cm,
                on_started=on_started,
                on_finished=on_finished,
                image_paths=image_paths,
            ),
            name=task_name,
        )
        if thread_key:
            await self.deps.codex_inflight_set(
                thread_key=thread_key,
                task=codex_task,
                source=source,
                job_id=None,
            )
        try:
            await codex_task
        finally:
            if thread_key:
                await self.deps.codex_inflight_clear(
                    thread_key=thread_key,
                    task=codex_task,
                )
