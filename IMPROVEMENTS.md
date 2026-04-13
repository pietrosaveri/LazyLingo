# Agent Improvements — Priority Ordered

---

## 1. Add `scroll` tool to `mcp_server.py`
**Why:** The Duolingo lesson path is a vertically scrollable canvas. Nodes below the fold are invisible to both `page_state` and `screenshot`. This is the most common root cause of "can't find an unlocked lesson."

**What to add:**
```python
@mcp.tool()
async def scroll(direction: str, pixels: int = 400) -> str:
    """Scroll the page. direction: 'down' | 'up'"""
    page = await get_page()
    await page.mouse.wheel(0, pixels if direction == "down" else -pixels)
    await asyncio.sleep(0.4)
    return f"Scrolled {direction} {pixels}px"
```

---

## 2. Give elements stable integer IDs in `page_state` + add `click_by_id` tool
**Why:** `click(x, y)` breaks the moment the viewport shifts, page scrolls, or a modal bumps layout. A coordinate from a screenshot taken 2 steps ago is wrong. An index into the current DOM is always correct.

**What to change in `page_state()`:**
- Assign a sequential integer ID to every button, input, and interactive element in the output.
- Format output as: `[0] Button: "INIZIA"  [1] Button: "CONTINUA"  [2] Input: ""`
- Store the last ID→selector mapping in a module-level dict so `click_by_id` can look it up.

**New tool to add:**
```python
@mcp.tool()
async def click_by_id(element_id: int) -> str:
    """Click the element with this ID from the most recent page_state() call."""
    ...
```

**Update system prompt** to instruct the model to prefer `click_by_id(n)` over `click(x, y)` for all non-tile interactions.

---

## 3. Trim old `page_state` text results from context (not just images)
**Why:** `_trim_old_images()` only removes screenshots. Every `page_state()` dump, tool result, and nudge message accumulates. By step 50 the model holds 50 full DOM snapshots. It will confuse elements from exercise 3 with the current exercise 10.

**What to add in `agent.py` alongside `_trim_old_images()`:**
```python
def _trim_old_page_states(messages: list[dict], keep: int = 3) -> None:
    """Replace old page_state tool results with a placeholder, keeping only the last `keep`."""
    ...
```
Call this at the same point `_trim_old_images` is called. Keep last 3 `page_state` results; replace older ones with `"[page_state removed]"`.

---

## 4. Add a lightweight `verify` tool
**Why:** If an answer click silently fails (tile click misses, button was disabled), the agent proceeds as if it succeeded. A validator step is the single biggest reliability improvement documented in the field (Skyvern: 45% → 85% with planner+validator). Even a simple DOM check catches most silent failures.

**What to add:**
```python
@mcp.tool()
async def verify(expected_text: str) -> str:
    """Check if expected_text appears anywhere in the current page DOM.
    Returns 'found' or 'not found: <current_url>'."""
    page = await get_page()
    content = await page.content()
    if expected_text.lower() in content.lower():
        return "found"
    return f"not found — current URL: {page.url}"
```

**Update system prompt** to instruct: after submitting any answer, call `verify("CONTROLLA")` or `verify("CONTINUA")` to confirm the button appeared before clicking it.

---

## 5. Merge `page.accessibility.snapshot()` into `page_state`
**Why:** Your current `page_state()` is hand-rolled JS that scrapes the DOM. Playwright's native accessibility tree catches semantic ARIA roles and labels that your JS scraper might miss (especially on React SPAs). Combining both gives wider coverage.

**What to change in `page_state()`:**
1. Run your existing custom JS extraction (keeps React onClick detection).
2. Also call `await page.accessibility.snapshot()`.
3. Merge: include ARIA roles/labels from the snapshot for any element not already captured by the JS scraper.
4. Fall back gracefully if the snapshot is empty (Duolingo sometimes has sparse ARIA trees).


---

## 7. Add persistent UI observations memory (cross-run learning)
**Why:** Duolingo already prevents replaying completed lessons, so tracking lesson URLs is unnecessary. The real problem on GitHub Actions is that every cron run starts with zero accumulated knowledge. Any UI quirk — a button text change, a new modal type, a layout shift — gets rediscovered from scratch every single run, burning steps and causing failures. A memory file persisted between runs lets the agent skip the exploration phase and apply what it already learned.

**What to store:** Not exercise strategy (already in the system prompt). Only empirical observations about the live Duolingo UI that the prompt cannot anticipate:
- Confirmed working button texts / selectors discovered during past runs
- Interstitial modal types encountered and how they were dismissed
- Approaches that failed and what worked instead
- Coordinate hints (e.g. "tile bank tiles always have y > 650 on 1080p")

**File format — `python/ui_memory.json`:**
```json
{
  "ui_observations": [
    {
      "context": "post-lesson interstitial modal",
      "observed": "2026-03-28",
      "finding": "Dismiss button text is 'NON ORA', not 'NOT NOW'",
      "confidence": 3
    },
    {
      "context": "tile bank exercises",
      "observed": "2026-03-29",
      "finding": "Tiles always have y-coordinate > 650 on 1080p viewport",
      "confidence": 5
    }
  ],
  "failed_approaches": [
    {
      "context": "clicking CONTROLLA after placing tiles",
      "approach": "click_element('CONTROLLA')",
      "result": "button not found — element uses data-test attribute",
      "better_approach": "click(x, y) from screenshot"
    }
  ]
}
```

**What to add (new file `python/ui_memory.py`):**
```python
# load_observations() → inject top-N into system prompt at agent startup
# write_observation(context, finding, confidence) → append/update after each run
# decay_old_entries(max_age_days=30) → remove stale entries (Duolingo ships UI changes)
# increment_confidence(context) / decrement_confidence(context) → reward/punish on reconfirm
```

**Integration in `agent.py`:**
1. At startup: load top 10 highest-confidence observations, append as extra section to `SYSTEM_PROMPT`.
2. At end of run (after `done()` returns): call an LLM summary step — ask the model to output any new UI observations worth saving, then write them to `ui_memory.json`.
3. Confidence rules: reconfirmed observation → +1. Contradicted by a successful run → -2. Entries below 0 are deleted. Entries older than 30 days are deleted.

**On GitHub Actions:** commit `ui_memory.json` back to the repo after each run (or store as a persistent Actions cache artifact). This is what makes knowledge compound day over day.

---

## Summary Table

| # | Change | File | Impact | Effort |
|---|---|---|---|---|
| 1 | `scroll` tool | `mcp_server.py` | High — fixes lesson discovery | ~10 lines |
| 2 | Indexed elements + `click_by_id` | `mcp_server.py`, `agent.py` | High — eliminates coordinate drift | ~40 lines |
| 3 | Trim old `page_state` from context | `agent.py` | Medium — reduces context confusion | ~20 lines |
| 4 | `verify` tool | `mcp_server.py`, system prompt | High — catches silent failures | ~15 lines |
| 5 | Merge accessibility tree | `mcp_server.py` | Medium — wider element coverage | ~30 lines |
| 6 | Upgrade model | `.env` | Very High — biggest single lever | config only |
| 7 | UI observations memory (cross-run) | new `ui_memory.py`, `agent.py` | High — compounds value daily on GH Actions | ~80 lines |
