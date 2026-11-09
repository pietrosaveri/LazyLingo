"""
Discord Notifier
----------------
Sends lesson outcome notifications to a Discord channel via webhook.

Set DISCORD_WEBHOOK_URL in your .env file to enable.
If the variable is missing or empty, all calls are silent no-ops.
"""

import json
import os
import urllib.request
import urllib.error
from datetime import datetime

from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).parent / ".env")

WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL", "")

# Emoji + colour mapping per event type
_EVENTS = {
    "success":    {"emoji": "✅", "color": 0x57F287, "title": "Lesson completed"},
    "listening":  {"emoji": "🎧", "color": 0xFEE75C, "title": "Human intervention needed"},
    "max_steps":  {"emoji": "⚠️",  "color": 0xED4245, "title": "Max steps reached"},
    "crash":      {"emoji": "💥", "color": 0xED4245, "title": "Agent crashed"},
    "aborted":    {"emoji": "🛑", "color": 0xFEE75C, "title": "Agent stopped — needs a look"},
    "started":    {"emoji": "🚀", "color": 0x5865F2, "title": "Session started"},
}


def _post(payload: dict) -> None:
    if not WEBHOOK_URL:
        return
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        WEBHOOK_URL,
        data=data,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "DiscordBot (https://github.com/pietrosaveri/LazyLingo, 1.0)",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status not in (200, 204):
                print(f"[notifier] Discord returned HTTP {resp.status}")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        print(f"[notifier] Discord HTTP {e.code}: {body}")
    except urllib.error.URLError as e:
        print(f"[notifier] Could not send Discord notification: {e}")


def notify(event: str, detail: str = "") -> None:
    """
    Send a Discord embed notification.

    event  : one of "success", "listening", "max_steps", "crash", "started"
    detail : optional extra text shown below the title
    """
    cfg = _EVENTS.get(event, {"emoji": "ℹ️", "color": 0x99AAB5, "title": event})
    timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")

    description = detail if detail else timestamp
    if detail:
        description = f"{detail}\n{timestamp}"

    embed = {
        "title": f"{cfg['emoji']} Duolingo — {cfg['title']}",
        "description": description,
        "color": cfg["color"],
    }
    _post({"embeds": [embed]})
