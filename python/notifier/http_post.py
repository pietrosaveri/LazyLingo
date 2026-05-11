"""Minimal JSON POST helper shared by webhook-style transports."""

from __future__ import annotations

import json
import urllib.error
import urllib.request


def post_json(
    url: str,
    payload: dict,
    *,
    channel: str,
    ok_statuses: tuple[int, ...],
    extra_headers: dict[str, str] | None = None,
) -> None:
    headers = {"Content-Type": "application/json"}
    if extra_headers:
        headers.update(extra_headers)
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status not in ok_statuses:
                print(f"[notifier] {channel} returned HTTP {resp.status}")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        print(f"[notifier] {channel} HTTP {e.code}: {body}")
    except urllib.error.URLError as e:
        print(f"[notifier] Could not send {channel} notification: {e}")
