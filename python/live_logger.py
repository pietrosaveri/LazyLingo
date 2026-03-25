"""
live_logger.py
--------------
Tiny event writer used by agent.py to feed the live dashboard.
Events are appended as JSONL to agent_live.jsonl.
The dashboard.py server tails that file and streams events to the browser via SSE.

Never raises — silently swallows all errors so it never crashes the agent.
"""

import json
import time
from pathlib import Path

LOG_FILE = Path(__file__).parent / "agent_live.jsonl"


def log(type_: str, **data) -> None:
    """Append one event to the live log."""
    entry = {"ts": round(time.time(), 3), "type": type_, **data}
    try:
        with open(LOG_FILE, "a", buffering=1) as f:  # line-buffered → visible immediately
            f.write(json.dumps(entry) + "\n")
    except Exception:
        pass


def clear() -> None:
    """Truncate the log file (call once at agent startup)."""
    try:
        LOG_FILE.write_text("")
    except Exception:
        pass
