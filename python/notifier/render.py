"""Shared message text / styling for all notification transports."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

# Emoji + colour mapping per event type (colour is Discord-only)
EVENTS = {
    "success":    {"emoji": "✅", "color": 0x57F287, "title": "Lesson completed"},
    "listening":  {"emoji": "🎧", "color": 0xFEE75C, "title": "Human intervention needed"},
    "max_steps":  {"emoji": "⚠️",  "color": 0xED4245, "title": "Max steps reached"},
    "crash":      {"emoji": "💥", "color": 0xED4245, "title": "Agent crashed"},
    "started":    {"emoji": "🚀", "color": 0x5865F2, "title": "Session started"},
}


@dataclass(frozen=True)
class Notification:
    headline: str
    body: str
    discord_color: int


def render(event: str, detail: str) -> Notification:
    cfg = EVENTS.get(event, {"emoji": "ℹ️", "color": 0x99AAB5, "title": event})
    timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    if detail:
        body = f"{detail}\n{timestamp}"
    else:
        body = timestamp
    headline = f"{cfg['emoji']} Duolingo — {cfg['title']}"
    return Notification(
        headline=headline,
        body=body,
        discord_color=cfg["color"],
    )
