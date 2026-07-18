from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
import subprocess
from dataclasses import dataclass
from email.message import EmailMessage

from external_command_limits import KEYCHAIN_READ_TIMEOUT_SECONDS
from kintai_automation import describe_kintai_screenshot
from sensitive_masking import mask_sensitive_ids


@dataclass(frozen=True)
class FailureEmailConfig:
    enabled: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    from_address: str = ""
    to_address: str = ""
    use_starttls: bool = True
    timeout_seconds: int = 20
    keychain_service: str = "seika-icloud-smtp"
    keychain_account: str = "smtp_password"
    subject_prefix: str = "[seika]"

    def is_configured(self) -> bool:
        return bool(
            self.enabled
            and self.smtp_host.strip()
            and self.smtp_username.strip()
            and self.from_address.strip()
            and self.to_address.strip()
            and self.keychain_service.strip()
            and self.keychain_account.strip()
        )


def read_keychain_generic_password(*, service: str, account: str) -> str:
    try:
        completed = subprocess.run(
            [
                "security",
                "find-generic-password",
                "-a",
                account,
                "-s",
                service,
                "-w",
            ],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=KEYCHAIN_READ_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return ""
    return completed.stdout.strip()


class FailureEmailNotifier:
    def __init__(
        self,
        config: FailureEmailConfig,
        *,
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config
        self.logger = logger or logging.getLogger(__name__)

    async def send_kintai_failure(
        self,
        *,
        run_date: str,
        status: str,
        reason: str,
        scheduled_for: str,
        target_date: str,
        target_work_dates: tuple[str, ...],
        screenshot_path: str,
    ) -> bool:
        subject = f"{self.config.subject_prefix}[kintai_auto_run] failure {run_date}"
        body = "\n".join(
            [
                "[kintai_auto_run failure]",
                f"status={status}",
                f"run_date={run_date}",
                f"target_date={target_date or '-'}",
                f"target_work_dates={','.join(target_work_dates) if target_work_dates else '-'}",
                f"scheduled_for={scheduled_for or '-'}",
                f"reason={mask_sensitive_ids(reason)}",
                f"screenshot={describe_kintai_screenshot(screenshot_path)}",
            ]
        )
        return await self.send_text_email(subject=subject, body=body)

    async def send_text_email(self, *, subject: str, body: str) -> bool:
        if not self.config.is_configured():
            self.logger.info("[failure_email] skipped because config is incomplete")
            return False
        if not self.config.use_starttls:
            self.logger.error("[failure_email] skipped because STARTTLS is required")
            return False
        password = read_keychain_generic_password(
            service=self.config.keychain_service,
            account=self.config.keychain_account,
        )
        if not password:
            self.logger.warning("[failure_email] skipped because keychain password is missing")
            return False
        await asyncio.to_thread(self._send_blocking, subject, body, password)
        return True

    def _send_blocking(self, subject: str, body: str, password: str) -> None:
        if not self.config.use_starttls:
            raise RuntimeError("SMTP authentication requires STARTTLS")
        message = EmailMessage()
        message["From"] = self.config.from_address.strip()
        message["To"] = self.config.to_address.strip()
        message["Subject"] = subject
        message.set_content(body)

        timeout = max(1, int(self.config.timeout_seconds))
        with smtplib.SMTP(self.config.smtp_host.strip(), int(self.config.smtp_port), timeout=timeout) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(self.config.smtp_username.strip(), password)
            smtp.send_message(message)
