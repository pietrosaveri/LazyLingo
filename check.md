**1. Pixel coordinates are fragile — you should use element ref IDs.**

This is the most impactful architectural gap. Your `click(x, y)` is fine for word tiles but your `click_element(text)` returns coordinates and then does a mouse click. Playwright MCP uses accessibility tree snapshots of 2-5KB of structured text instead of screenshots at 500KB-2MB, and each element gets a deterministic ref ID — so the model says "click e5" rather than "click (423, 291)". A coordinate becomes wrong the moment the viewport shifts, the page scrolls, or a modal bumps something down. An element ref is stable. The fix: your `page_state()` could assign stable IDs to each element (a simple integer index is fine) so the model calls `click_element_by_id(42)` instead of using coordinates from a stale screenshot.

**2. No validator step — the model can't confirm actions landed.**

The biggest reliability jump in the field came from this. Skyvern's planner-actor-validator loop improved success from 45% (single-prompt) to 68.7% (with planner) to 85.85% (with validator checking if actions actually worked). Right now if a tile click silently fails, your agent just moves on. A simple validator tool — `verify_state(expected_text)` that checks whether the page DOM reflects the expected outcome after each action — would dramatically improve success rate.

**3. The text context grows unbounded while you only trim images.**

You trim old screenshots (`MAX_IMAGES_IN_CTX = 2`) but every `page_state()` result, every tool result, every injected nudge message — all of those accumulate. With MCP, each step returns a full accessibility tree and they pile up in context. By step 10, the model holds 10 page snapshots, most no longer relevant. The agent can confuse elements from page 3 with the current page 7. The same applies to your `page_state()` text dumps. At step 50 of a 150-step max, the model's context is enormous. You should trim old non-image tool results too — keep only the last N `page_state()` outputs.


**5. No accessibility tree — you're using custom JS when Playwright has this natively.**

Your `page_state()` is a manually written DOM scraper. Playwright exposes `page.accessibility.snapshot()` natively, which returns a structured ARIA tree. For Duolingo (a React SPA), the ARIA tree may be sparse — which is probably why you wrote your own — but it's worth combining both. Your custom JS catches React onClick handlers well; the accessibility tree catches semantic roles and labels your JS might miss.

---

## Concrete things to actually change

In priority order:

1. **Swap default model to `gpt-4o` or `claude-sonnet-4-6`** — this will have the highest immediate impact on success rate.
2. **Add a `trim_old_text_results()` function** alongside `_trim_old_images` — keep only the last 3 `page_state()` results in history.
3. **Give elements stable IDs** in `page_state()` output so the model can say `click_by_id(12)` instead of pixel coordinates. Add a `click_by_id()` tool.
4. **Add a lightweight `verify()` tool** — takes an expected text fragment, does a quick DOM check, returns "found" or "not found". Use it after every answer submission to confirm the CONTROLLA/CONTINUA button appeared.
5. **Consider using `page.accessibility.snapshot()`** and merging it with your custom JS extraction — you get ARIA roles for free on elements that expose them.