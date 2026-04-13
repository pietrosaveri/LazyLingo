"""
ui_memory.py
------------
Persistent UI observations memory for the Duolingo agent.
Stores empirical findings about the live Duolingo UI across runs so the agent
can skip rediscovering quirks every time.

File format: python/ui_memory.json
"""

import json
import time
from pathlib import Path

MEMORY_FILE = Path(__file__).parent / "ui_memory.json"
MAX_AGE_DAYS = 30


def _load() -> dict:
    """Load the memory file, returning a default structure if missing/corrupt."""
    try:
        return json.loads(MEMORY_FILE.read_text())
    except Exception:
        return {"ui_observations": [], "failed_approaches": []}


def _save(data: dict) -> None:
    """Write memory back to disk."""
    try:
        MEMORY_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    except Exception:
        pass


def load_observations(top_n: int = 10) -> str:
    """Return a formatted string of the top-N highest-confidence UI observations
    suitable for injection into the system prompt."""
    data = _load()
    obs = data.get("ui_observations", [])
    # Sort by confidence descending
    obs_sorted = sorted(obs, key=lambda o: o.get("confidence", 0), reverse=True)[:top_n]
    if not obs_sorted and not data.get("failed_approaches"):
        return ""

    lines = ["\n\nUI OBSERVATIONS FROM PREVIOUS RUNS (use these to avoid repeating mistakes):"]
    for o in obs_sorted:
        lines.append(f"  • [{o.get('context', '?')}] {o.get('finding', '?')} (confidence: {o.get('confidence', 0)})")

    failed = data.get("failed_approaches", [])
    if failed:
        lines.append("\nFAILED APPROACHES (avoid these):")
        for f in failed[:5]:
            lines.append(f"  • [{f.get('context', '?')}] Tried: {f.get('approach', '?')} → {f.get('result', '?')}")
            if f.get("better_approach"):
                lines.append(f"    Better: {f['better_approach']}")

    return "\n".join(lines)


def write_observation(context: str, finding: str, confidence: int = 1) -> None:
    """Append or update an observation. If one with the same context+finding exists,
    increment its confidence instead."""
    data = _load()
    obs = data.get("ui_observations", [])
    today = time.strftime("%Y-%m-%d")
    # Check for existing match
    for o in obs:
        if o.get("context") == context and o.get("finding") == finding:
            o["confidence"] = o.get("confidence", 0) + 1
            o["observed"] = today
            _save(data)
            return
    obs.append({
        "context": context,
        "observed": today,
        "finding": finding,
        "confidence": confidence,
    })
    data["ui_observations"] = obs
    _save(data)


def write_failed_approach(context: str, approach: str, result: str, better_approach: str = "") -> None:
    """Record an approach that failed."""
    data = _load()
    failed = data.get("failed_approaches", [])
    # Avoid exact duplicates
    for f in failed:
        if f.get("context") == context and f.get("approach") == approach:
            return
    failed.append({
        "context": context,
        "approach": approach,
        "result": result,
        "better_approach": better_approach,
    })
    data["failed_approaches"] = failed
    _save(data)


def increment_confidence(context: str) -> None:
    """Bump confidence +1 for all observations matching this context."""
    data = _load()
    for o in data.get("ui_observations", []):
        if o.get("context") == context:
            o["confidence"] = o.get("confidence", 0) + 1
    _save(data)


def decrement_confidence(context: str) -> None:
    """Reduce confidence -2 for all observations matching this context."""
    data = _load()
    for o in data.get("ui_observations", []):
        if o.get("context") == context:
            o["confidence"] = o.get("confidence", 0) - 2
    _save(data)


def decay_old_entries() -> None:
    """Remove entries older than MAX_AGE_DAYS or with confidence < 0."""
    data = _load()
    import datetime
    cutoff = (datetime.datetime.now() - datetime.timedelta(days=MAX_AGE_DAYS)).strftime("%Y-%m-%d")

    data["ui_observations"] = [
        o for o in data.get("ui_observations", [])
        if o.get("confidence", 0) >= 0 and o.get("observed", "9999") >= cutoff
    ]
    data["failed_approaches"] = [
        f for f in data.get("failed_approaches", [])
        if f.get("observed", "9999") >= cutoff
    ]
    _save(data)
