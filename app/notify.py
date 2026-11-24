"""Alerts to you when something needs attention.

Email uses your SMTP settings (ALERT_EMAIL, or CONTACT_TO). Telegram is optional and free:
create a bot with @BotFather, then set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.
Alerts are best effort: a failed alert never breaks the page that triggered it.
"""
import logging
import os

import httpx

from app.mailer import MailNotConfigured, send_alert_email

logger = logging.getLogger("techyamacraw")


def alert(text: str, email: bool = True) -> None:
    if email:
        try:
            send_alert_email("Techyamacraw alert", text)
        except MailNotConfigured:
            pass
        except Exception:
            logger.exception("Alert email failed")

    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if token and chat_id:
        try:
            httpx.post(f"https://api.telegram.org/bot{token}/sendMessage",
                       json={"chat_id": chat_id, "text": text[:3900]}, timeout=8).raise_for_status()
        except Exception:
            # Do not log the exception: its text contains the URL, and the URL contains the bot token.
            logger.error("Telegram alert failed")
