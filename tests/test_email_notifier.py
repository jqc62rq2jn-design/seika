from __future__ import annotations

import subprocess
import unittest
from unittest.mock import MagicMock, patch

from email_notifier import FailureEmailConfig, FailureEmailNotifier, read_keychain_generic_password


class KeychainPasswordTests(unittest.TestCase):
    def test_read_keychain_generic_password_returns_empty_on_failure(self) -> None:
        with patch(
            "email_notifier.subprocess.run",
            side_effect=subprocess.CalledProcessError(1, ["security"]),
        ):
            self.assertEqual(
                read_keychain_generic_password(
                    service="svc",
                    account="acct",
                ),
                "",
            )

    def test_read_keychain_generic_password_returns_empty_on_timeout(self) -> None:
        with patch(
            "email_notifier.subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd=["security"], timeout=3),
        ):
            self.assertEqual(
                read_keychain_generic_password(
                    service="svc",
                    account="acct",
                ),
                "",
            )

    def test_read_keychain_generic_password_returns_stripped_password(self) -> None:
        completed = subprocess.CompletedProcess(
            args=["security"],
            returncode=0,
            stdout="app-password\n",
        )
        with patch("email_notifier.subprocess.run", return_value=completed):
            self.assertEqual(
                read_keychain_generic_password(
                    service="svc",
                    account="acct",
                ),
                "app-password",
            )


class FailureEmailNotifierTests(unittest.IsolatedAsyncioTestCase):
    def _config(self) -> FailureEmailConfig:
        return FailureEmailConfig(
            enabled=True,
            smtp_host="smtp.mail.me.com",
            smtp_port=587,
            smtp_username="notify@icloud.com",
            from_address="notify@icloud.com",
            to_address="owner@example.com",
            use_starttls=True,
            timeout_seconds=20,
            keychain_service="svc",
            keychain_account="acct",
            subject_prefix="[seika]",
        )

    async def test_send_text_email_skips_when_config_is_incomplete(self) -> None:
        notifier = FailureEmailNotifier(FailureEmailConfig(enabled=True))

        sent = await notifier.send_text_email(subject="subject", body="body")

        self.assertFalse(sent)

    async def test_send_text_email_skips_when_keychain_password_is_missing(self) -> None:
        notifier = FailureEmailNotifier(self._config())

        with patch("email_notifier.read_keychain_generic_password", return_value=""):
            sent = await notifier.send_text_email(subject="subject", body="body")

        self.assertFalse(sent)

    async def test_send_text_email_uses_smtp_starttls_and_login(self) -> None:
        notifier = FailureEmailNotifier(self._config())
        smtp = MagicMock()
        smtp_context = MagicMock()
        smtp_context.__enter__.return_value = smtp
        smtp_context.__exit__.return_value = False

        with patch("email_notifier.read_keychain_generic_password", return_value="app-password"):
            with patch("email_notifier.smtplib.SMTP", return_value=smtp_context) as smtp_ctor:
                sent = await notifier.send_text_email(subject="subject", body="body")

        self.assertTrue(sent)
        smtp_ctor.assert_called_once_with("smtp.mail.me.com", 587, timeout=20)
        smtp.starttls.assert_called_once()
        smtp.login.assert_called_once_with("notify@icloud.com", "app-password")
        smtp.send_message.assert_called_once()
        sent_message = smtp.send_message.call_args.args[0]
        self.assertEqual(sent_message["From"], "notify@icloud.com")
        self.assertEqual(sent_message["To"], "owner@example.com")
        self.assertEqual(sent_message["Subject"], "subject")

    async def test_send_text_email_refuses_authentication_without_starttls(self) -> None:
        config = FailureEmailConfig(**{**self._config().__dict__, "use_starttls": False})
        notifier = FailureEmailNotifier(config)

        with (
            patch("email_notifier.read_keychain_generic_password") as read_password,
            patch("email_notifier.smtplib.SMTP") as smtp_ctor,
        ):
            sent = await notifier.send_text_email(subject="subject", body="body")

        self.assertFalse(sent)
        read_password.assert_not_called()
        smtp_ctor.assert_not_called()

    async def test_starttls_failure_prevents_smtp_login(self) -> None:
        notifier = FailureEmailNotifier(self._config())
        smtp = MagicMock()
        smtp.starttls.side_effect = OSError("TLS negotiation failed")
        smtp_context = MagicMock()
        smtp_context.__enter__.return_value = smtp
        smtp_context.__exit__.return_value = False

        with (
            patch("email_notifier.read_keychain_generic_password", return_value="app-password"),
            patch("email_notifier.smtplib.SMTP", return_value=smtp_context),
        ):
            with self.assertRaisesRegex(OSError, "TLS negotiation failed"):
                await notifier.send_text_email(subject="subject", body="body")

        smtp.login.assert_not_called()
        smtp.send_message.assert_not_called()

    async def test_send_kintai_failure_builds_expected_subject(self) -> None:
        notifier = FailureEmailNotifier(self._config())

        with patch.object(notifier, "send_text_email", return_value=True) as send_text_email:
            sent = await notifier.send_kintai_failure(
                run_date="2026-05-18",
                status="failure",
                reason="login failed",
                scheduled_for="2026-05-18T08:30:00+09:00",
                target_date="2026-05-17",
                target_work_dates=("2026-05-01", "2026-05-02"),
                screenshot_path="",
            )

        self.assertTrue(sent)
        send_text_email.assert_awaited_once()
        self.assertEqual(
            send_text_email.await_args.kwargs["subject"],
            "[seika][kintai_auto_run] failure 2026-05-18",
        )
        self.assertIn(
            "target_work_dates=2026-05-01,2026-05-02",
            send_text_email.await_args.kwargs["body"],
        )


if __name__ == "__main__":
    unittest.main()
