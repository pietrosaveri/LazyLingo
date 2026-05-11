"""Discord incoming webhook transport."""

from __future__ import annotations

import os

from notifier.http_post import post_json
from notifier.render import Notification


def send(n: Notification) -> None:
    url = os.getenv("DISCORD_WEBHOOK_URL", "")
    if not url:
        return
    embed = {
        "title": n.headline,
        "description": n.body,
        "color": n.discord_color,
    }
    post_json(
        url,
        {"embeds": [embed]},
        channel="Discord",
        ok_statuses=(200, 204),
        extra_headers={
            "User-Agent": "DiscordBot (https://github.com/pietrosaveri/LazyLingo, 1.0)",
        },
    )
