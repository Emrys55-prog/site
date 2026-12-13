"""Sends email through your own SMTP account.

Settings come from environment variables (see .env.example):
SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, CONTACT_TO, ALERT_EMAIL
"""
import os
import smtplib
import ssl
from email.message import EmailMessage


class MailNotConfigured(Exception):
    """Raised when the SMTP settings are missing."""


def _one_line(text: str, limit: int) -> str:
    return " ".join(text.split())[:limit]


def _settings():
    host = os.getenv("SMTP_HOST")
    user = os.getenv("SMTP_USER")
    password = os.getenv("SMTP_PASSWORD")
    if not (host and user and password):
        raise MailNotConfigured
    return host, int(os.getenv("SMTP_PORT", "587")), user, password


def _deliver(msg: EmailMessage) -> None:
    host, port, user, password = _settings()
    context = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=context, timeout=15) as server:
            server.login(user, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=15) as server:
            server.starttls(context=context)
            server.login(user, password)
            server.send_message(msg)


def send_contact_email(name: str, email: str, message: str) -> None:
    host, port, user, password = _settings()
    to = os.getenv("CONTACT_TO") or user
    clean_name = _one_line(name, 80)
    msg = EmailMessage()
    msg["Subject"] = f"Website enquiry from {clean_name}"
    msg["From"] = user          # always your own mailbox (good for SPF/DKIM)
    msg["To"] = to
    msg["Reply-To"] = email     # so you can just hit Reply
    msg.set_content(f"Name: {clean_name}\nEmail: {email}\n\n{message}")
    _deliver(msg)


def send_alert_email(subject: str, body: str) -> None:
    """A short notice to yourself (new review, payment received...)."""
    host, port, user, password = _settings()
    to = os.getenv("ALERT_EMAIL") or os.getenv("CONTACT_TO") or user
    msg = EmailMessage()
    msg["Subject"] = _one_line(subject, 120)
    msg["From"] = user
    msg["To"] = to
    msg.set_content(body)
    _deliver(msg)

