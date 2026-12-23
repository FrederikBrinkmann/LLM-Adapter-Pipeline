"""SMTP: Antworten verschicken, nur nach ausdrücklicher Freigabe durch einen Menschen."""
from __future__ import annotations

import smtplib
from collections.abc import Callable
from email.message import EmailMessage
from typing import Any

from .base import ChannelError, ServerConfig
from .connect import open_smtp, tls_info

SMTP_FAILED = "Verbindung oder Anmeldung am SMTP-Server fehlgeschlagen"
SMTP_SEND_FAILED = "Versand fehlgeschlagen"
SMTP_ERRORS = (smtplib.SMTPException, OSError, ValueError, EOFError)


class SmtpSender:
    kind = "smtp"

    def __init__(self, config: ServerConfig, from_email: str,
                 connect: Callable[[ServerConfig], Any] | None = None) -> None:
        self.config = config
        self.from_email = from_email
        self._connect = connect or open_smtp
        self.last_tls: dict[str, str] | None = None

    def _open(self) -> Any:
        try:
            smtp = self._connect(self.config)
        except SMTP_ERRORS as exc:
            raise ChannelError(SMTP_FAILED) from exc
        self.last_tls = tls_info(smtp)
        try:
            if self.config.username:
                smtp.login(self.config.username, self.config.password)
        except smtplib.SMTPAuthenticationError as exc:
            _quit(smtp)
            raise ChannelError(SMTP_FAILED, kind="auth") from exc
        except SMTP_ERRORS as exc:
            _quit(smtp)
            raise ChannelError(SMTP_FAILED) from exc
        return smtp

    def send(self, message: EmailMessage, recipients: list[str]) -> None:
        if not recipients:
            raise ChannelError("Kein Empfänger", kind="config")
        smtp = self._open()
        try:
            # Empfänger ausdrücklich: Kopfzeilen bestimmen nicht, wohin die Mail geht
            refused = smtp.send_message(message, from_addr=self.from_email, to_addrs=list(recipients))
        except SMTP_ERRORS as exc:
            raise ChannelError(SMTP_SEND_FAILED) from exc
        finally:
            _quit(smtp)
        if refused:
            raise ChannelError(SMTP_SEND_FAILED)

    def check(self) -> dict[str, Any]:
        _quit(self._open())
        return {"ok": True, "tls": self.last_tls}


def _quit(smtp: Any) -> None:
    try:
        smtp.quit()
    except Exception:  # noqa: BLE001
        try:
            smtp.close()
        except Exception:  # noqa: BLE001
            pass


__all__ = ["SMTP_FAILED", "SMTP_SEND_FAILED", "SmtpSender"]
