"""Отправка писем через SMTP (Mailpit в docker-compose)."""
from __future__ import annotations

import smtplib
from email.message import EmailMessage

from app import config


class EmailDeliveryError(RuntimeError):
    pass


def send_email(to: str, subject: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = config.SMTP_FROM
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    try:
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=10) as client:
            client.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        raise EmailDeliveryError("Не удалось отправить письмо") from exc
