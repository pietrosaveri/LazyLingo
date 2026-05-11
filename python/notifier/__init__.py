"""
Lesson notifications
--------------------
Optional transports (enable via .env):

- Discord: DISCORD_WEBHOOK_URL
- Telegram: TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID

Missing or empty vars → that transport is skipped (no-op).
"""

from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from notifier.discord_webhook import send as _send_discord
from notifier.render import render
from notifier.telegram_bot import send as _send_telegram


def notify(event: str, detail: str = "") -> None:
    """
    Send notifications to enabled channels (Discord and/or Telegram).

    event  : one of "success", "listening", "max_steps", "crash", "started"
    detail : optional extra text shown below the title
    """
    n = render(event, detail)
    _send_discord(n)
    _send_telegram(n)


__all__ = ["notify"]
