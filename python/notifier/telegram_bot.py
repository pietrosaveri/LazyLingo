"""Telegram Bot API (sendMessage) transport."""

from __future__ import annotations

import os

from notifier.http_post import post_json
from notifier.render import Notification


def send(n: Notification) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    text = f"{n.headline}\n\n{n.body}"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": True,
    }
    post_json(
        url,
        payload,
        channel="Telegram",
        ok_statuses=(200,),
        extra_headers={"User-Agent": "LazyLingoNotifier/1.0"},
    )
