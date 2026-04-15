"""
Duolingo MCP Server — Computer-Use Edition
------------------------------------------
7 primitive browser-control tools.  The LLM decides what to look at and
where to click — no hardcoded exercise logic, no hardcoded UI strings.

Run directly:  python mcp_server.py
(agent.py starts this automatically as a subprocess.)
"""

import asyncio
import base64
import os
import re
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

from mcp.server.fastmcp import FastMCP
from playwright.async_api import async_playwright, BrowserContext, Page

SESSION_DIR = str(Path(__file__).parent.parent / "session")
HEADLESS    = os.getenv("HEADLESS", "false").lower() == "true"

mcp = FastMCP("duolingo")

# Mapping from integer ID → {selector, x, y} for click_by_id.
# Rebuilt on every page_state() call.
_element_map: dict[int, dict] = {}

# ── Singleton browser ─────────────────────────────────────────────────────────
_playwright = None
_context: BrowserContext | None = None
_page:    Page | None = None


async def get_page() -> Page:
    """Return the active Playwright page, launching Chrome with the saved session if needed."""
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
                # Force DPR=1 at the browser level so screenshot pixels and
                # CSS pixels are always 1:1.  Without this, viewport=None
                # disables Playwright's deviceScaleFactor emulation, causing
                # screenshots at 2x on Retina displays while mouse.click()
                # still uses CSS (1x) coordinates — placing every click at
                # the wrong position.
                "--force-device-scale-factor=1",
            ],
            ignore_default_args=["--enable-automation"],
            viewport=None,
            # Force 1x device pixel ratio so screenshot pixel coordinates
            # exactly match the CSS pixel coordinates used by mouse.click().
            # Without this, on a Retina/HiDPI display the screenshot is 2x
            # the CSS coordinate space and all LLM-derived clicks land at
            # half the intended position.
            device_scale_factor=1,
        )
        await _context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
        )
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

# Duolingo interstitial modals that should always be skipped automatically.
# These are fullscreen overlays (legendary challenge, streak repair, etc.)
# that appear after lessons. We look for the dismiss/decline button by its
# visible text. The bot should never have to guess coordinates for these.
_INTERSTITIAL_DISMISS_TEXTS = [
    "NON ORA",       # legendary challenge (Italian)
    "NOT NOW",       # legendary challenge (English)
    "NO THANKS",     # streak repair / offers
    "NO, GRAZIE",    # streak repair (Italian)
    "MAYBE LATER",
    "PIÙ TARDI",
]


async def _dismiss_interstitials(page: Page) -> bool:
    """Click the decline/dismiss button on any known Duolingo interstitial modal.
    Returns True if something was dismissed."""
    for text in _INTERSTITIAL_DISMISS_TEXTS:
        try:
            btn = page.get_by_text(text, exact=True).first
            if await btn.is_visible(timeout=300):
                await btn.click()
                await page.wait_for_timeout(500)
                return True
        except Exception:
            pass
    return False


async def _dismiss_chrome_cmp(page: Page) -> None:
    await page.wait_for_timeout(1500)
    for _ in range(5):
        if await _try_dismiss_cmp(page):
            return
        await page.wait_for_timeout(800)


async def _try_dismiss_cmp(page: Page) -> bool:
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


# ── Tools ─────────────────────────────────────────────────────────────────────

@mcp.tool()
async def scroll(direction: str, pixels: int = 400) -> str:
    """Scroll the page. direction: 'down' | 'up'"""
    page = await get_page()
    delta = pixels if direction == "down" else -pixels
    await page.mouse.wheel(0, delta)
    await asyncio.sleep(0.4)
    return f"Scrolled {direction} {pixels}px"


@mcp.tool()
async def screenshot() -> str:
    """
    Capture the full browser screen and return it as a base64-encoded PNG.
    Call this whenever you need to see the visual state: word tiles, images,
    question layouts, or anything not covered by page_state().
    """
    page = await get_page()
    await _dismiss_interstitials(page)
    await _try_dismiss_cmp(page)
    data = await page.screenshot(type="png")
    return base64.b64encode(data).decode()


@mcp.tool()
async def start_next_lesson() -> str:
    """
    Start the next available (non-completed) lesson on the /learn page.

    Use this INSTEAD of manually clicking lesson bubbles with click(x, y).
    It handles all cases automatically:
      1. If Duolingo already shows an INIZIA/START popup next to a lesson, clicks it.
      2. Otherwise scans all skill-path buttons, skips completed ones (checkmark icon),
         skips locked ones (greyed/low-opacity), and clicks the first available node.
    Returns "started" on success, or an error description if nothing was found.
    """
    page = await get_page()
    await _dismiss_interstitials(page)

    # Strategy 1: Duolingo pre-selects the next lesson and shows an INIZIA popup.
    # Just click it directly — no need to identify lesson bubbles at all.
    for label in ["INIZIA", "START", "COMMENCER", "INICIAR"]:
        try:
            btn = page.get_by_text(label, exact=True).first
            if await btn.is_visible(timeout=800):
                await btn.click()
                await page.wait_for_timeout(600)
                # If a lesson-detail card appeared (INIZIA +XP button), click that too
                for xp_label in ["INIZIA", "START"]:
                    try:
                        xp_btn = page.get_by_text(xp_label, exact=False).first
                        if await xp_btn.is_visible(timeout=1000):
                            await xp_btn.click()
                            await page.wait_for_timeout(600)
                            break
                    except Exception:
                        pass
                return f"started: clicked existing {label} button"
        except Exception:
            pass

    # Strategy 2: No pre-selected popup — scan the skill-path buttons ourselves.
    # A button is considered COMPLETED if it contains a checkmark SVG (title "Done",
    # aria-label with "complete", or data-test with "complete").
    # A button is LOCKED if its opacity is very low or it has aria-disabled.
    result = await page.evaluate(
        """() => {
            // Get all buttons on the page
            const buttons = Array.from(document.querySelectorAll('button, [role="button"]'));
            for (const btn of buttons) {
                const rect = btn.getBoundingClientRect();
                if (rect.width < 30 || rect.height < 30) continue;
                // Skip off-screen elements
                if (rect.bottom < 0 || rect.top > window.innerHeight) continue;

                // Skip disabled/locked
                if (btn.disabled || btn.getAttribute('aria-disabled') === 'true') continue;
                const style = window.getComputedStyle(btn);
                if (parseFloat(style.opacity) < 0.4) continue;

                // Skip completed — look for checkmark inside the button
                // Duolingo checkmarks are either SVG with specific title or aria-label on the button
                const al = (btn.getAttribute('aria-label') || '').toLowerCase();
                if (al.includes('complete') || al.includes('done') || al.includes('fatto')) continue;
                const dt = (btn.getAttribute('data-test') || '').toLowerCase();
                if (dt.includes('complete')) continue;

                // Check inner SVG titles / text for checkmark indicators
                const inner = (btn.textContent || btn.innerText || '').trim();
                // Completed bubbles on Duolingo contain no readable text (just an SVG icon)
                // but ALSO some valid lesson bubbles have no text — so text alone is not reliable.

                // Look for SVG <title> saying "checkmark" or similar inside this button
                let hasCheckmark = false;
                for (const title of btn.querySelectorAll('title')) {
                    const t = (title.textContent || '').toLowerCase();
                    if (t.includes('check') || t.includes('done') || t.includes('complete')
                        || t.includes('fatto') || t.includes('tick')) {
                        hasCheckmark = true;
                        break;
                    }
                }
                if (hasCheckmark) continue;

                // This button looks like a valid, non-completed skill node — click it
                const cx = rect.left + rect.width / 2;
                const cy = rect.top + rect.height / 2;
                return { found: true, x: cx, y: cy };
            }
            return { found: false };
        }"""
    )

    if not result.get("found"):
        return "error: no available lesson found on screen. Try scroll('down') then start_next_lesson() again."

    x, y = result["x"], result["y"]
    await page.mouse.click(x, y)
    await page.wait_for_timeout(700)

    # Click the INIZIA popup that should appear after clicking the node
    for label in ["INIZIA", "START"]:
        try:
            btn = page.get_by_text(label, exact=False).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                await page.wait_for_timeout(600)
                return f"started: clicked node at ({int(x)},{int(y)}) then {label} popup"
        except Exception:
            pass

    return f"started: clicked node at ({int(x)},{int(y)}) — no popup appeared yet"


@mcp.tool()
async def page_state() -> str:
    """
    Return the current URL plus every visible interactive element on the page
    (buttons, inputs, links, tabs, options) with its display text and center
    pixel coordinates (x, y).

    Use this as your primary orientation tool on any new screen.  It is much
    faster than screenshot() for text-based navigation — reserve screenshot()
    for visual content like word-tile banks or images.
    """
    page = await get_page()
    await _dismiss_interstitials(page)
    url = page.url

    data: dict = await page.evaluate(
        """() => {
            const interactive = [];
            const sel = 'button, [role="button"], input, textarea, a[href], '
                      + '[role="tab"], [role="option"], [role="radio"], [role="checkbox"]';
            for (const el of document.querySelectorAll(sel)) {
                try {
                    const rect = el.getBoundingClientRect();
                    if (rect.width < 2 || rect.height < 2) continue;
                    const style = window.getComputedStyle(el);
                    if (style.display === 'none' || style.visibility === 'hidden') continue;
                    if (parseFloat(style.opacity) < 0.05) continue;
                    const raw = (
                        el.innerText ||
                        el.textContent ||
                        el.placeholder ||
                        el.getAttribute('aria-label') ||
                        el.getAttribute('title') || ''
                    ).replace(/\\s+/g, ' ').trim();
                    if (!raw || raw.length > 120) continue;
                    const disabled = el.disabled === true
                        || el.getAttribute('disabled') !== null
                        || el.getAttribute('aria-disabled') === 'true'
                        || style.pointerEvents === 'none'
                        || parseFloat(style.opacity) < 0.5;
                    interactive.push({
                        type: el.getAttribute('role') || el.tagName.toLowerCase(),
                        text: raw,
                        x: Math.round(rect.left + rect.width  / 2),
                        y: Math.round(rect.top  + rect.height / 2),
                        disabled: disabled,
                    });
                } catch (_) {}
            }

            // Also collect visible non-interactive text (headings, paragraphs, spans)
            // so the model can read the exercise question without needing a screenshot.
            const textContent = [];
            const textSel = 'h1, h2, h3, [data-test], p, span, label';
            const seen = new Set();
            for (const el of document.querySelectorAll(textSel)) {
                try {
                    if (interactive.length && interactive.some(
                        e => Math.abs(e.x - (el.getBoundingClientRect().left + el.getBoundingClientRect().width/2)) < 5
                          && Math.abs(e.y - (el.getBoundingClientRect().top  + el.getBoundingClientRect().height/2)) < 5
                    )) continue;
                    const rect = el.getBoundingClientRect();
                    if (rect.width < 2 || rect.height < 2) continue;
                    const style = window.getComputedStyle(el);
                    if (style.display === 'none' || style.visibility === 'hidden') continue;
                    if (parseFloat(style.opacity) < 0.1) continue;
                    const raw = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
                    if (!raw || raw.length < 3 || raw.length > 200 || seen.has(raw)) continue;
                    // Skip purely numeric or single-word nav items already in interactive
                    seen.add(raw);
                    textContent.push(raw);
                } catch (_) {}
            }

            return { interactive, textContent };
        }"""
    )

    elements = data["interactive"]
    text_nodes = data["textContent"]

    # ── Merge Playwright accessibility tree ───────────────────────────────────
    # The accessibility snapshot catches ARIA roles/labels that the JS scraper
    # might miss (especially on React SPAs).  We add any element from the a11y
    # tree that isn't already covered by our JS scraper.
    try:
        a11y = await page.accessibility.snapshot() or {}
        def _walk(node, collected):
            role = node.get("role", "")
            name = (node.get("name") or "").strip()
            if role in ("button", "link", "textbox", "radio", "checkbox", "tab", "option") and name:
                collected.append({"role": role, "name": name})
            for child in node.get("children", []):
                _walk(child, collected)
        a11y_elements: list[dict] = []
        _walk(a11y, a11y_elements)
        # Add elements from a11y tree not already captured (by matching name text)
        existing_texts = {el["text"].lower() for el in elements}
        for ae in a11y_elements:
            if ae["name"].lower() not in existing_texts:
                text_nodes.append(f'[a11y {ae["role"]}] {ae["name"]}')
    except Exception:
        pass  # accessibility snapshot can fail on some pages — non-critical

    # ── Build element ID map ──────────────────────────────────────────────────
    global _element_map
    _element_map = {}
    for idx, el in enumerate(elements):
        _element_map[idx] = {"x": el["x"], "y": el["y"], "text": el["text"]}

    # Detect fill-in-the-blank: find visible text inputs and report the
    # surrounding sentence so the model knows exactly what is already printed
    # and only needs to type the missing word(s).
    blank_context: list[str] = await page.evaluate(
        """() => {
            const results = [];
            for (const inp of document.querySelectorAll('input[type="text"], input:not([type])')) {
                const rect = inp.getBoundingClientRect();
                if (rect.width < 2 || rect.height < 2) continue;
                const style = window.getComputedStyle(inp);
                if (style.display === 'none' || style.visibility === 'hidden') continue;
                // Walk up to find the sentence container (first ancestor with siblings)
                let container = inp.parentElement;
                for (let i = 0; i < 6 && container && container !== document.body; i++) {
                    if (container.children.length > 1) break;
                    container = container.parentElement;
                }
                if (!container || container === document.body) {
                    results.push('[blank] (no surrounding text found)');
                    continue;
                }
                // Collect text of all children, replacing the input with [BLANK]
                let sentence = '';
                for (const child of container.childNodes) {
                    if (child === inp || (child.contains && child.contains(inp))) {
                        sentence += '[BLANK]';
                    } else {
                        const t = (child.textContent || '').replace(/\\s+/g, ' ').trim();
                        if (t) sentence += t + ' ';
                    }
                }
                sentence = sentence.replace(/\\s+/g, ' ').trim();
                if (sentence) results.push('Fill-in-the-blank: ' + sentence + '  ← type ONLY what goes in [BLANK]');
            }
            return results;
        }"""
    )

    lines = [f"URL: {url}", ""]

    if blank_context:
        for b in blank_context:
            lines.append(b)
        lines.append("")

    if text_nodes:
        lines.append("Page text (question / instructions):")
        for t in text_nodes[:20]:  # cap to avoid flooding context
            lines.append(f"  {t}")
        lines.append("")

    if elements:
        lines.append(f"Interactive elements ({len(elements)} found):")
        for idx, el in enumerate(elements):
            state = " [DISABLED]" if el.get("disabled") else ""
            lines.append(f'  [{idx}] [{el["type"]}]{state} "{el["text"]}" @ ({el["x"]}, {el["y"]})')
    else:
        lines.append("No interactive elements detected.")

    return "\n".join(lines)


@mcp.tool()
async def click_by_id(element_id: int) -> str:
    """
    Click the interactive element with this ID from the most recent page_state() call.
    Prefer this over click(x, y) for buttons and UI controls — it is immune to
    coordinate drift from scrolling or layout shifts.
    """
    entry = _element_map.get(element_id)
    if entry is None:
        return f"error: no element with id {element_id}. Call page_state() first to refresh the element list."
    page = await get_page()
    await page.mouse.click(entry["x"], entry["y"])
    await page.wait_for_timeout(250)
    return f'ok: clicked [{element_id}] "{entry["text"]}" @ ({entry["x"]}, {entry["y"]})'


@mcp.tool()
async def verify(expected_text: str) -> str:
    """
    Check if expected_text appears anywhere in the current page DOM.
    Use after submitting an answer to confirm the UI updated as expected
    (e.g. verify("CONTROLLA") or verify("CONTINUA")).
    Returns 'found' or 'not found: <current_url>'.
    """
    page = await get_page()
    content = await page.content()
    if expected_text.lower() in content.lower():
        return "found"
    return f"not found — current URL: {page.url}"


@mcp.tool()
async def click(x: float, y: float) -> str:
    """
    Left-click at pixel coordinates (x, y).
    Use coordinates from the most recent screenshot() or page_state() call.
    Best for word tiles, images, or any element that lacks a readable text label.
    """
    page = await get_page()

    # Before clicking, check whether the element at these coordinates is a
    # story-type skill node on the Duolingo path (data-test contains
    # 'skill-path-level-story'). These lessons have mandatory listening
    # exercises that cannot be skipped. We detect this HERE — before the popup
    # opens — using the reliable data-test attribute on the path button itself.
    is_story = await page.evaluate(
        """([cx, cy]) => {
            const el = document.elementFromPoint(cx, cy);
            if (!el) return false;
            let node = el;
            while (node && node !== document.body) {
                const dt = node.getAttribute('data-test') || '';
                if (dt.includes('skill-path-level-story')) return true;
                node = node.parentElement;
            }
            return false;
        }""",
        [x, y],
    )
    if is_story:
        return "LISTENING_LESSON"

    # Guard: refuse to click a completed lesson node (one that shows a checkmark/tick).
    # Duolingo marks completed units with aria-label containing "complete" or
    # data-test "skill-path-level-complete", or by having a child <path> element
    # with the accessible name "Done" / "Completato". We detect these patterns
    # before the popup ever opens so the agent can't accidentally redo a done lesson.
    is_completed = await page.evaluate(
        """([cx, cy]) => {
            const el = document.elementFromPoint(cx, cy);
            if (!el) return false;
            let node = el;
            while (node && node !== document.body) {
                const dt = (node.getAttribute('data-test') || '').toLowerCase();
                if (dt.includes('complete')) return true;
                // aria-label containing 'complete' or 'fatto' (Italian for done)
                const al = (node.getAttribute('aria-label') || '').toLowerCase();
                if (al.includes('complete') || al.includes('fatto') || al.includes('done')) return true;
                node = node.parentElement;
            }
            // Also look for a checkmark SVG path inside the clicked region — Duolingo
            // renders a tick inside completed unit bubbles.
            const nearby = document.elementsFromPoint(cx, cy);
            for (const n of nearby) {
                const dt = (n.getAttribute('data-test') || '').toLowerCase();
                if (dt.includes('complete')) return true;
            }
            return false;
        }""",
        [x, y],
    )
    if is_completed:
        return "COMPLETED_LESSON: this node is already done (shows a checkmark). Do NOT click it. Find and click a non-completed node instead."

    await page.mouse.click(x, y)
    await page.wait_for_timeout(250)
    return f"ok: clicked ({int(x)}, {int(y)})"


@mcp.tool()
async def click_element(text: str) -> str:
    """
    Find the first visible element whose text contains the given string
    (case-insensitive) and click it.
    Best for buttons and links where you know the exact label.
    For word tiles or anything positional, use click(x, y) instead.
    """
    page = await get_page()

    # Primary strategy: use JS to find the nearest interactive ancestor that
    # contains the text.  This is critical for React SPAs like Duolingo where
    # the React onClick is on a parent card/button, not on the inner text span.
    # Clicking the span directly returns "ok" but the React handler never fires.
    result = await page.evaluate(
        """(searchText) => {
            const lower = searchText.toLowerCase().trim();
            const vpW = window.innerWidth;
            const vpH = window.innerHeight;
            const inViewport = (rect) =>
                rect.right > 0 && rect.bottom > 0
                && rect.left < vpW && rect.top < vpH;
            const isDisabled = (el) =>
                el.disabled === true
                || el.getAttribute('disabled') !== null
                || el.getAttribute('aria-disabled') === 'true';
            // Prefer elements that ARE themselves interactive
            const interactive = [
                'button', '[role="button"]', '[role="option"]',
                '[role="radio"]', '[role="checkbox"]', 'a[href]', '[tabindex]',
            ];
            for (const sel of interactive) {
                for (const el of document.querySelectorAll(sel)) {
                    const t = (el.innerText || el.textContent || '').toLowerCase().trim();
                    if (!t.includes(lower)) continue;
                    const rect = el.getBoundingClientRect();
                    if (rect.width < 2 || rect.height < 2) continue;
                    if (!inViewport(rect)) continue;
                    const style = window.getComputedStyle(el);
                    if (style.display === 'none' || style.visibility === 'hidden') continue;
                    if (isDisabled(el)) {
                        return { found: true, disabled: true,
                                 label: (el.innerText || el.textContent || '').trim().slice(0, 40) };
                    }
                    // Return coordinates only — Python will do the real mouse click.
                    return { found: true, disabled: false,
                             x: rect.left + rect.width / 2,
                             y: rect.top  + rect.height / 2 };
                }
            }
            // Fallback: find any VISIBLE, IN-VIEWPORT text node and walk up to a sized ancestor
            const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
            let node;
            while ((node = walker.nextNode())) {
                if (!node.nodeValue.toLowerCase().includes(lower)) continue;
                let el = node.parentElement;
                while (el && el !== document.body) {
                    const rect = el.getBoundingClientRect();
                    if (rect.width > 10 && rect.height > 10 && inViewport(rect)) {
                        const style = window.getComputedStyle(el);
                        if (style.display === 'none' || style.visibility === 'hidden') {
                            el = el.parentElement; continue;
                        }
                        if (isDisabled(el)) {
                            return { found: true, disabled: true,
                                     label: (el.innerText || el.textContent || '').trim().slice(0, 40) };
                        }
                        return { found: true, disabled: false,
                                 x: rect.left + rect.width / 2,
                                 y: rect.top  + rect.height / 2 };
                    }
                    el = el.parentElement;
                }
            }
            return { found: false };
        }""",
        text,
    )

    if result.get("disabled"):
        label = result.get("label", text)
        return (
            f"disabled: '{label}' is currently disabled. "
            "You must complete the exercise (select an answer / type text) before this button becomes active."
        )

    if result.get("found"):
        # Also fire a real pointer-event click so React pointer listeners fire.
        await page.mouse.click(result["x"], result["y"])
        await page.wait_for_timeout(300)
        return "ok"

    # Last resort: Playwright text locator
    locator = page.get_by_text(text, exact=False).first
    try:
        await locator.wait_for(state="visible", timeout=5000)
        box = await locator.bounding_box()
        if box:
            await page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        else:
            await locator.click()
        await page.wait_for_timeout(300)
        return "ok"
    except Exception as e:
        return f"not_found: {e}"


@mcp.tool()
async def type_text(text: str) -> str:
    """
    Clear the active text input field and type the given text.
    Use for free-text answer exercises (when a <textarea> or text box is visible
    and there are no word-tile buttons at the bottom).
    Follow with press_key("Enter") to submit.
    """
    page = await get_page()
    input_loc = page.locator("textarea, input[type='text'], input:not([type])").first
    try:
        await input_loc.wait_for(state="visible", timeout=5000)
        await input_loc.click()
        await input_loc.fill(text)
        return "ok"
    except Exception as e:
        return f"error: {e}"


@mcp.tool()
async def press_key(key: str) -> str:
    """
    Send a keyboard key press to the page.
    Useful values:
      "Enter"       — submit the current answer or advance
      "Space"       — toggle / interact with focused element
      "1" / "2" / "3" — select a numbered multiple-choice card
      "Escape"      — dismiss a focused overlay
    """
    page = await get_page()
    await page.keyboard.press(key)
    await page.wait_for_timeout(300)
    return f"ok: pressed {key}"


@mcp.tool()
async def clear_answer() -> str:
    """
    Remove all words currently placed in the answer area and return them to
    the word bank.  Use as a recovery tool when tiles are placed in the wrong
    order or the answer needs to be restarted.
    """
    page = await get_page()
    vp = page.viewport_size or {"width": 1280, "height": 800}
    mid_y = vp["height"] * 0.55

    for _ in range(20):
        removed = False
        buttons = await page.query_selector_all("button")
        for btn in buttons:
            try:
                box = await btn.bounding_box()
                if not box or box["y"] + box["height"] / 2 >= mid_y:
                    continue
                text = (await btn.inner_text()).strip()
                if not text or len(text) > 30:
                    continue
                style = await btn.get_attribute("style") or ""
                if "display: none" in style or "visibility: hidden" in style:
                    continue
                await btn.click()
                await page.wait_for_timeout(150)
                removed = True
                break
            except Exception:
                pass
        if not removed:
            break

    return "ok: answer area cleared"


async def _count_remaining_in_bank(page, word: str) -> int:
    """Count how many copies of `word` remain in the bottom word bank."""
    vp = page.viewport_size or {"width": 1280, "height": 800}
    mid_y = vp["height"] * 0.55
    pattern = re.compile(r"^" + re.escape(word) + r"$", re.IGNORECASE)
    count = 0
    buttons = await page.query_selector_all("button")
    for btn in buttons:
        try:
            box = await btn.bounding_box()
            if not box or box["y"] + box["height"] / 2 < mid_y:
                continue
            text = (await btn.inner_text()).strip()
            if pattern.match(text):
                count += 1
        except Exception:
            pass
    return count


@mcp.tool()
async def click_word_tile(word: str) -> str:
    """
    Click a word tile from the BOTTOM word bank in sentence-building exercises.
    Only clicks tiles in the lower half of the screen (the bank), never placed tiles.
    Returns how many copies of that word remain in the bank after clicking.
    Do NOT use this to click already-placed tiles — that would remove them.
    """
    page = await get_page()
    vp = page.viewport_size or {"width": 1280, "height": 800}
    mid_y = vp["height"] * 0.55
    pattern = re.compile(r"^" + re.escape(word) + r"$", re.IGNORECASE)

    # Strategy 1: search inside known word-bank containers
    for sel in ('[data-test="word-bank"]', '[class*="wordBank"]', '[class*="word-bank"]',
                '[class*="tokenBank"]', '[class*="token-bank"]'):
        containers = await page.query_selector_all(sel)
        for container in containers:
            buttons = await container.query_selector_all("button")
            for btn in buttons:
                try:
                    box = await btn.bounding_box()
                    if not box:
                        continue
                    cy = box["y"] + box["height"] / 2
                    if cy < mid_y:
                        continue
                    text = (await btn.inner_text()).strip()
                    if not pattern.match(text):
                        continue
                    await btn.click()
                    await page.wait_for_timeout(250)
                    remaining = await _count_remaining_in_bank(page, word)
                    return f"ok ({remaining} '{word}' remaining in bank)"
                except Exception:
                    pass

    # Strategy 2: Y-position fallback — any button below mid_y
    buttons = await page.query_selector_all("button")
    for btn in buttons:
        try:
            box = await btn.bounding_box()
            if not box:
                continue
            cy = box["y"] + box["height"] / 2
            if cy < mid_y:
                continue
            text = (await btn.inner_text()).strip()
            if not pattern.match(text):
                continue
            await btn.click()
            await page.wait_for_timeout(250)
            remaining = await _count_remaining_in_bank(page, word)
            return f"ok ({remaining} '{word}' remaining in bank)"
        except Exception:
            pass

    return f"not_found: tile '{word}' not found in word bank"


@mcp.tool()
async def answer_tile_exercise(words: list[str]) -> str:
    """
    Place ALL word tiles for a sentence-building exercise in order, then submit.
    Pass the complete ordered list of words you want to place (e.g. ["Io", "mangio", "mele"]).
    This replaces multiple click_word_tile() + submit_answer() calls with a single tool call.
    Returns a summary of what was placed and the submit result.
    """
    page = await get_page()
    vp = page.viewport_size or {"width": 1280, "height": 800}
    mid_y = vp["height"] * 0.55
    results: list[str] = []

    for word in words:
        pattern = re.compile(r"^" + re.escape(word) + r"$", re.IGNORECASE)
        clicked = False

        # Strategy 1: known word-bank containers
        for sel in ('[data-test="word-bank"]', '[class*="wordBank"]', '[class*="word-bank"]',
                    '[class*="tokenBank"]', '[class*="token-bank"]'):
            if clicked:
                break
            containers = await page.query_selector_all(sel)
            for container in containers:
                if clicked:
                    break
                buttons = await container.query_selector_all("button")
                for btn in buttons:
                    try:
                        box = await btn.bounding_box()
                        if not box:
                            continue
                        cy = box["y"] + box["height"] / 2
                        if cy < mid_y:
                            continue
                        text = (await btn.inner_text()).strip()
                        if not pattern.match(text):
                            continue
                        await btn.click()
                        await page.wait_for_timeout(200)
                        clicked = True
                        break
                    except Exception:
                        pass

        # Strategy 2: Y-position fallback
        if not clicked:
            buttons = await page.query_selector_all("button")
            for btn in buttons:
                try:
                    box = await btn.bounding_box()
                    if not box:
                        continue
                    cy = box["y"] + box["height"] / 2
                    if cy < mid_y:
                        continue
                    text = (await btn.inner_text()).strip()
                    if not pattern.match(text):
                        continue
                    await btn.click()
                    await page.wait_for_timeout(200)
                    clicked = True
                    break
                except Exception:
                    pass

        results.append(f"{'ok' if clicked else 'NOT FOUND'}: '{word}'")

    # Submit
    submit_result = "submit failed"
    for label in ["CONTROLLA", "VERIFICA", "CHECK", "CONFIRMAR"]:
        try:
            btn = page.get_by_text(label, exact=False).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                await page.wait_for_timeout(400)
                submit_result = f"submitted ({label})"
                break
        except Exception:
            pass
    else:
        await page.keyboard.press("Enter")
        await page.wait_for_timeout(400)
        submit_result = "submitted (Enter fallback)"

    return "\n".join(results) + f"\n{submit_result}"


@mcp.tool()
async def submit_answer() -> str:
    """
    Submit the current answer by clicking the CONTROLLA / CHECK button.
    Call this after placing all word tiles or typing a text answer.
    Falls back to pressing Enter if the button is not visible.
    """
    page = await get_page()
    # Try the CONTROLLA button first
    for label in ["CONTROLLA", "VERIFICA", "CHECK", "CONFIRMAR"]:
        try:
            btn = page.get_by_text(label, exact=False).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                await page.wait_for_timeout(400)
                return f"ok: clicked {label}"
        except Exception:
            pass
    # Fallback: Enter key
    await page.keyboard.press("Enter")
    await page.wait_for_timeout(400)
    return "ok: pressed Enter (fallback)"


@mcp.tool()
async def skip_audio_exercise() -> str:
    """
    Skip a listening/audio exercise by clicking the accessibility skip link.
    Call immediately when you see a speaker/audio exercise you cannot play.
    """
    page = await get_page()
    for label in ["ORA NON POSSO ASCOLTARE", "CAN'T LISTEN NOW", "NO PUEDO ESCUCHAR",
                  "non posso ascoltare", "can't listen"]:
        try:
            btn = page.get_by_text(label, exact=False).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                await page.wait_for_timeout(400)
                return "ok"
        except Exception:
            pass
    return "not_found: skip-audio link not visible"


@mcp.tool()
async def skip_speaking_exercise() -> str:
    """
    Skip a microphone/speaking exercise by clicking the accessibility skip link.
    Call immediately when you see a microphone prompt.
    """
    page = await get_page()
    for label in ["ADESSO NON POSSO PARLARE", "CAN'T SPEAK NOW", "NO PUEDO HABLAR",
                  "non posso parlare", "can't speak"]:
        try:
            btn = page.get_by_text(label, exact=False).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                await page.wait_for_timeout(400)
                return "ok"
        except Exception:
            pass
    return "not_found: skip-speaking link not visible"


@mcp.tool()
async def open_chest() -> str:
    """
    Open the treasure chest reward on the Duolingo learning path.
    Handles the multi-step animated reward sequence automatically.
    Call when you see a treasure chest on the path.
    """
    page = await get_page()
    clicks = 0
    for _ in range(5):
        advanced = False
        for label in ["AVANTI", "CONGRATULATI", "CONTINUA", "CONTINUE", "NEXT"]:
            try:
                btn = page.get_by_text(label, exact=False).first
                if await btn.is_visible(timeout=600):
                    await btn.click()
                    await page.wait_for_timeout(600)
                    clicks += 1
                    advanced = True
                    break
            except Exception:
                pass
        if not advanced:
            try:
                btn = page.get_by_text("INIZIA", exact=False).first
                if await btn.is_visible(timeout=600):
                    await btn.click()
                    await page.wait_for_timeout(600)
                    clicks += 1
            except Exception:
                pass
    if clicks:
        return f"ok: chest reward claimed after {clicks} clicks"
    return "ok: chest sequence done"


@mcp.tool()
async def done() -> str:
    """
    Signal that the lesson is complete and the browser has returned to /learn.
    Closes the browser and terminates the session.

    ONLY call this once you have fully navigated back to the /learn home page
    after completing all exercises.  Never call mid-lesson.
    """
    global _playwright, _context, _page

    # Safety guard: refuse to terminate if still inside a lesson.
    # This prevents the agent from calling done() mid-exercise.
    try:
        page = await get_page()
        current_url = page.url
        if "/lesson" in current_url:
            return (
                "ERROR: still on a lesson page — do NOT call done() yet. "
                "Complete all remaining exercises, navigate back to /learn, then call done()."
            )
    except Exception:
        pass  # If we can't get the page, proceed with cleanup

    if _context:
        try:
            await _context.close()
        except Exception:
            pass
    if _playwright:
        try:
            await _playwright.stop()
        except Exception:
            pass
    _context = None
    _page    = None
    _playwright = None
    return "LESSON_COMPLETE"


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    mcp.run(transport="stdio")
