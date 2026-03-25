"""
Duolingo MCP Server
-------------------
Exposes all browser control tools the agent needs to play Duolingo.
Reuses the Chrome session saved by login.js (session/ folder).

Run directly:  python mcp_server.py
(The agent.py starts this automatically as a subprocess.)
"""

import asyncio
import base64
import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from playwright.async_api import async_playwright, BrowserContext, Page

# Points at the session/ folder saved by login.js
SESSION_DIR = str(Path(__file__).parent.parent / "session")

# Set HEADLESS=true in CI / GitHub Actions
HEADLESS = os.getenv("HEADLESS", "false").lower() == "true"

mcp = FastMCP("duolingo")

# ── Singleton browser ─────────────────────────────────────────────────────────
_playwright = None
_context: BrowserContext | None = None
_page: Page | None = None


async def get_page() -> Page:
    """Return the active Playwright page, launching the browser if needed."""
    global _playwright, _context, _page

    if _page is None or _page.is_closed():
        _playwright = await async_playwright().start()
        _context = await _playwright.chromium.launch_persistent_context(
            SESSION_DIR,
            headless=HEADLESS,
            channel="chrome",
            args=[
                "--start-maximized",
                "--disable-blink-features=AutomationControlled",
                "--disable-infobars",
                "--no-first-run",
                "--no-default-browser-check",
            ],
            ignore_default_args=["--enable-automation"],
            viewport=None,
        )
        # Hide webdriver flag so Google doesn't block us
        await _context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
        )
        # Reuse existing page or open a new one
        pages = _context.pages
        _page = pages[0] if pages else await _context.new_page()
        if _page.url in ("about:blank", ""):
            await _page.goto("https://www.duolingo.com/learn")
        await _page.wait_for_load_state("domcontentloaded")
        await _dismiss_chrome_cmp(_page)

    return _page


_CMP_SELECTORS = [
    '[aria-label="Dismiss privacy and legal settings display"]',
    "button.ft-reg-bubble-close",
    '[aria-controls="ft-reg-bubble"]',
]


async def _dismiss_chrome_cmp(page: Page) -> None:
    """Called once on startup — waits up to 6s for the async CMP bubble to appear."""
    await page.wait_for_timeout(1500)
    for _ in range(5):
        if await _try_dismiss_cmp(page):
            return
        await page.wait_for_timeout(800)


async def _try_dismiss_cmp(page: Page) -> bool:
    """Fast non-blocking CMP check. Returns True if the bubble was found and closed."""
    for selector in _CMP_SELECTORS:
        try:
            btn = page.locator(selector).first
            if await btn.is_visible(timeout=300):
                await btn.click()
                await page.wait_for_timeout(300)
                return True
        except Exception:
            pass
    return False


# ── Core tools ────────────────────────────────────────────────────────────────

@mcp.tool()
async def get_screenshot() -> str:
    """
    Take a screenshot of the current Duolingo screen and return it as a base64 PNG.
    MUST be called before every single decision. Never act without seeing the screen first.
    """
    page = await get_page()
    # Silently dismiss the CMP bubble every time before screenshotting
    await _try_dismiss_cmp(page)
    data = await page.screenshot(type="png")
    return base64.b64encode(data).decode()


@mcp.tool()
async def get_url() -> str:
    """
    Return the current page URL.
    Use to check if we are on /learn (home), inside a lesson, or unexpectedly redirected.
    """
    page = await get_page()
    return page.url


@mcp.tool()
async def get_aria_labels() -> str:
    """
    Return all visible clickable aria-labels on the page as a comma-separated string.
    Fallback tool for icon-only buttons (dumbbell, chest, star, trophy) that have no visible text.
    After calling this, use click_aria_label() with the right label.
    """
    page = await get_page()
    elements = await page.locator("[aria-label]").all()
    labels = []
    for el in elements:
        try:
            if await el.is_visible():
                label = await el.get_attribute("aria-label")
                if label and label.strip():
                    labels.append(label.strip())
        except Exception:
            pass
    return ", ".join(labels) if labels else "none found"


# ── Navigation & popup tools ──────────────────────────────────────────────────

@mcp.tool()
async def click_text(text: str) -> str:
    """
    Click the first visible element containing this text (case-insensitive).
    This is the main tool — use it for all text buttons.

    Common values:
    - "CHIUDI"                   dismiss a popup
    - "CONGRATULATI"             acknowledge streak/milestone popup
    - "INIZIA"                   start chest reward or lesson
    - "INIZIA +10 XP"            start a lesson from the lesson card
    - "CONTROLLA"                submit an answer
    - "AVANTI"                   continue after a correct answer
    - "ORA NON POSSO ASCOLTARE"  skip an audio exercise
    - "ADESSO NON POSSO PARLARE"    skip a speaking exercise
    """
    page = await get_page()
    locator = page.get_by_text(text, exact=False).first
    try:
        await locator.wait_for(state="visible", timeout=5000)
        await locator.click()
        await page.wait_for_load_state("domcontentloaded", timeout=3000)
        return "ok"
    except Exception as e:
        return f"not_found: {e}"


@mcp.tool()
async def click_aria_label(label: str) -> str:
    """
    Click an element by its aria-label attribute.
    Use for icon-only buttons after calling get_aria_labels() to discover available labels.

    Examples: "Practice", "Close", "Chest", "Home"
    """
    page = await get_page()
    locator = page.locator(f'[aria-label="{label}"]').first
    try:
        await locator.wait_for(state="visible", timeout=5000)
        await locator.click()
        return "ok"
    except Exception as e:
        return f"not_found: {e}"


@mcp.tool()
async def press_key(key: str) -> str:
    """
    Send a keyboard key press to the page.

    Examples:
    - "Enter"   submit answer or continue
    - "1"/"2"/"3"   select a numbered answer card (faster than clicking)
    - "Space"   interact with focused element
    """
    page = await get_page()
    await page.keyboard.press(key)
    await page.wait_for_timeout(400)
    return "ok"


# ── Lesson interaction tools ──────────────────────────────────────────────────

@mcp.tool()
async def click_option_number(n: int) -> str:
    """
    Select a numbered answer card (1, 2, or 3) in multiple-choice questions.
    Prefer this over click_text for card questions that show number badges.

    Example: question with 3 cards labeled 1, 2, 3 — call click_option_number(3)
    to select the third card.
    """
    page = await get_page()
    await page.keyboard.press(str(n))
    await page.wait_for_timeout(400)
    return f"ok: pressed {n}"


@mcp.tool()
async def clear_answer() -> str:
    """
    Clears the current answer area by clicking all placed words to return them to the bank.
    Use this as a recovery tool when you have placed words in the wrong order or got confused.
    After clearing, start placing words again from scratch.
    """
    page = await get_page()
    viewport = page.viewport_size or {"height": 800}
    mid_y = viewport["height"] * 0.55

    for _ in range(20):  # max 20 words
        all_buttons = await page.locator("button").all()
        clicked_any = False
        for btn in all_buttons:
            try:
                if not await btn.is_visible(timeout=200):
                    continue
                text = (await btn.inner_text()).strip()
                if not text or len(text) > 30:
                    continue
                box = await btn.bounding_box()
                if box and (box["y"] + box["height"] / 2) < mid_y:
                    await btn.click()
                    await page.wait_for_timeout(200)
                    clicked_any = True
                    break  # restart scan after each click
            except Exception:
                pass
        if not clicked_any:
            break

    return "ok: answer area cleared"


@mcp.tool()
async def click_word_tile(word: str) -> str:
    """
    Click a word tile from the BOTTOM WORD BANK in sentence-building exercises.
    Only clicks tiles that are still in the bank — never touches already-placed words
    in the answer area (clicking those would REMOVE them).

    Returns "ok (N remaining)" so you know how many copies of that word are still
    available in the bank after this click.
    - If N > 0 the word appears again in the bank and you may click it once more.
    - If N = 0 all copies are placed — do NOT call click_word_tile for this word again.

    Example: to build "i capelli" → click_word_tile("i"), then click_word_tile("capelli")
    """
    import re as _re

    page = await get_page()
    viewport = page.viewport_size or {"height": 800}
    mid_y = viewport["height"] * 0.55  # word-bank tiles should be below this line
    target = " ".join(word.split()).casefold()

    try:
        timeout_s = float(os.getenv("CLICK_WORD_TILE_TIMEOUT_SECONDS", "3.0"))
    except ValueError:
        timeout_s = 3.0
    timeout_s = max(0.5, min(timeout_s, 10.0))

    def _norm(text: str) -> str:
        return " ".join(text.split()).casefold()

    async def _snapshot_buttons() -> list[dict]:
        """Single DOM snapshot of visible button-like elements with center coordinates."""
        try:
            return await page.locator("button, [role='button']").evaluate_all(
                """(els) => {
                    const out = [];
                    for (const el of els) {
                        try {
                            const rect = el.getBoundingClientRect();
                            if (!rect || rect.width < 2 || rect.height < 2) continue;
                            const style = window.getComputedStyle(el);
                            if (style.display === "none" || style.visibility === "hidden") continue;
                            if (style.opacity === "0") continue;
                            const txt = (el.innerText || el.textContent || "")
                                .replace(/\\s+/g, " ")
                                .trim();
                            if (!txt) continue;
                            out.push({
                                text: txt,
                                x: rect.left + rect.width / 2,
                                y: rect.top + rect.height / 2,
                            });
                        } catch (_) {}
                    }
                    return out;
                }"""
            )
        except Exception:
            return []

    async def _count_remaining_in_bank() -> int:
        entries = await _snapshot_buttons()
        return sum(1 for e in entries if _norm(e["text"]) == target and e["y"] >= mid_y)

    async def _run_fast() -> str:
        # Fast path: choose exact matching tile from snapshot (bottom-most copy in bank).
        for _ in range(4):
            entries = await _snapshot_buttons()
            matches = [e for e in entries if _norm(e["text"]) == target and e["y"] >= mid_y]
            if matches:
                tile = max(matches, key=lambda e: e["y"])
                await page.mouse.click(tile["x"], tile["y"])
                await page.wait_for_timeout(80)
                remaining = await _count_remaining_in_bank()
                return f"ok ({remaining} '{word}' remaining in bank)"
            await page.wait_for_timeout(90)

        # Lightweight fallback: role-based search with tiny per-node timeouts.
        exact_pattern = _re.compile(rf"^{_re.escape(word)}$", _re.IGNORECASE)
        locator = page.get_by_role("button", name=exact_pattern)
        count = await locator.count()
        for i in range(count - 1, -1, -1):
            tile = locator.nth(i)
            try:
                if not await tile.is_visible(timeout=80):
                    continue
                box = await tile.bounding_box()
                if box is None:
                    continue
                center_y = box["y"] + box["height"] / 2
                if center_y < mid_y:
                    continue
                await tile.click(timeout=250)
                await page.wait_for_timeout(80)
                remaining = await _count_remaining_in_bank()
                return f"ok ({remaining} '{word}' remaining in bank)"
            except Exception:
                continue

        return f"not_found: no tile with exact text '{word}' found in the word bank"

    try:
        return await asyncio.wait_for(_run_fast(), timeout=timeout_s)
    except asyncio.TimeoutError:
        return (
            f"not_found: timed out after {timeout_s:.1f}s while searching "
            f"for '{word}' in the word bank"
        )


@mcp.tool()
async def type_answer(text: str) -> str:
    """
    Clear the active text input field and type the given answer.
    ONLY use this when there is a visible <textarea> or text box on screen AND
    there are NO word tile buttons at the bottom of the screen.
    If word tiles are visible at the bottom, use click_word_tile() instead — do NOT call this.
    After this, call submit_answer() to confirm.
    """
    page = await get_page()
    input_locator = page.locator("textarea, input[type='text']").first
    try:
        await input_locator.wait_for(state="visible", timeout=5000)
        await input_locator.click()
        await input_locator.fill(text)
        return "ok"
    except Exception as e:
        return f"error: {e}"


@mcp.tool()
async def submit_answer() -> str:
    """
    Submit the current answer. Tries to click CONTROLLA first, falls back to Enter.
    Call this after click_word_tile (word bank) or type_answer (text input).
    """
    page = await get_page()
    controlla = page.get_by_text("CONTROLLA", exact=False).first
    try:
        if await controlla.is_visible(timeout=1200):
            await controlla.click()
            return "ok: clicked CONTROLLA"
    except Exception:
        pass
    # Use low-level key events to avoid Playwright action auto-waiting on navigation.
    await page.keyboard.down("Enter")
    await page.keyboard.up("Enter")
    await page.wait_for_timeout(80)
    return "ok: pressed Enter"


# ── Chest tool ────────────────────────────────────────────────────────────────

@mcp.tool()
async def open_chest() -> str:
    """
    Open the treasure chest on the learning path.
    Clicks INIZIA (the bubble next to the chest) and handles the multi-step
    reward animation — retries until the chest sequence completes.
    Call this when you see the treasure chest on the path.
    """
    page = await get_page()
    for attempt in range(5):
        # If AVANTI or CONGRATULATI appears, we're in the reward animation
        for btn_text in ["AVANTI", "CONGRATULATI", "CONTINUA"]:
            try:
                btn = page.get_by_text(btn_text, exact=False).first
                if await btn.is_visible(timeout=800):
                    await btn.click()
                    await page.wait_for_timeout(700)
                    return f"ok: chest reward claimed after {attempt + 1} clicks"
            except Exception:
                pass

        # Click INIZIA to start/progress the chest opening
        try:
            inizia = page.get_by_text("INIZIA", exact=False).first
            if await inizia.is_visible(timeout=1000):
                await inizia.click()
                await page.wait_for_timeout(800)
        except Exception:
            await page.wait_for_timeout(800)

    return "ok: chest sequence done"


# ── Skip tools ────────────────────────────────────────────────────────────────

@mcp.tool()
async def skip_audio_exercise() -> str:
    """
    Skip a listening/audio exercise by clicking 'ORA NON POSSO ASCOLTARE'.
    Call this IMMEDIATELY whenever you see blue speaker buttons as the main question type.
    Never attempt to answer audio exercises.
    """
    page = await get_page()
    locator = page.get_by_text("ORA NON POSSO ASCOLTARE", exact=False).first
    try:
        await locator.wait_for(state="visible", timeout=5000)
        await locator.click()
        return "ok"
    except Exception as e:
        return f"not_found: {e}"


@mcp.tool()
async def skip_speaking_exercise() -> str:
    """
    Skip a microphone/speaking exercise by clicking 'ADESSO NON POSSO PARLARE'.
    Call this IMMEDIATELY whenever you see a microphone prompt or speaking exercise.
    Never attempt to answer speaking exercises.
    """
    page = await get_page()
    locator = page.get_by_text("ADESSO NON POSSO PARLARE", exact=False).first
    try:
        await locator.wait_for(state="visible", timeout=5000)
        await locator.click()
        return "ok"
    except Exception as e:
        return f"not_found: {e}"


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    mcp.run(transport="stdio")
