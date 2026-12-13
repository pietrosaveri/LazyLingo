"""
Duolingo MCP Server
-------------------
Exposes a real, logged-in Chrome (Playwright, persistent profile in session/)
as a small set of high-level tools.

How it works (learned by doing real lessons on duolingo.com):
  • Every exercise is rendered inside  [data-test="challenge challenge-<type>"].
    The React props of that element contain the full challenge object —
    including Duolingo's own answer key (correctTokens, correctSolutions,
    correctIndex, displayTokens with blanks, pairs …).  We read it and hand it
    to the agent as "APP DATA", so the model never has to guess.
  • Stable selectors: word-bank, *-challenge-tap-token, challenge-choice,
    challenge-translate-input, challenge-text-input, player-next (CHECK /
    CONTINUE), player-skip, blame-correct / blame-incorrect, stories-*,
    session-complete-slide, *no-thanks*.
  • Lesson/story/radio JSON is also captured from the network as a fallback.

Every action tool returns a description of the NEXT screen, so the agent
needs one call per exercise.

Run directly:  python mcp_server.py   (agent.py starts it automatically.)
"""

import asyncio
import base64
import json
import os
import re
import time
import unicodedata
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

from mcp.server.fastmcp import FastMCP
from playwright.async_api import async_playwright, BrowserContext, Page

SESSION_DIR     = str(Path(__file__).parent.parent / "session")
HEADLESS        = os.getenv("HEADLESS", "false").lower() == "true"
LESSONS_PER_RUN = int(os.getenv("LESSONS_PER_RUN", "1"))

mcp = FastMCP("duolingo")

# ── Singleton browser ─────────────────────────────────────────────────────────
_playwright = None
_context: BrowserContext | None = None
_page:    Page | None = None

# Recent lesson / story / radio payloads captured from the network (fallback
# answer source when the React props can't be read).
_captured: list[dict] = []

# Per-run bookkeeping
_run = {
    "lessons_completed": 0,
    "saw_end": False,          # a session-complete screen was seen in this lesson
    "answered": set(),         # ids of radio/story challenges already answered
    "exercises": 0,            # exercises answered in the current lesson
}

# Anything matching this is never clicked: gems, purchases, Super, Legendary.
_BLOCK_RE = re.compile(
    r"gem|gemm|lingot|ricarica|refill|legendar|leggendar|acquist|compra|\bbuy\b|"
    r"purchase|plus-continue|super|mese gratuito|free trial|prova gratis|abbonati|"
    r"subscribe|unlimited|illimitat",
    re.I,
)

# Texts that dismiss harmless popups on the /learn page.
_DISMISS_TEXTS = ["NO, GRAZIE", "NO GRAZIE", "NO THANKS", "NO, THANKS", "NON ORA",
                  "NOT NOW", "PIÙ TARDI", "MAYBE LATER", "NO, GRACIAS", "AHORA NO"]


async def _on_response(resp) -> None:
    try:
        url = resp.url.split("?")[0]
        is_session = resp.request.method == "POST" and re.search(r"duolingo\.com/[\d-]+/sessions$", url)
        is_story = "stories.duolingo.com/api2/stories/" in url
        if not (is_session or is_story):
            return
        data = await resp.json()
        if isinstance(data, dict):
            _captured.append(data)
            del _captured[:-15]
    except Exception:
        pass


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
                # Critical on Retina/HiDPI: keeps screenshot pixels == CSS pixels.
                "--force-device-scale-factor=1",
            ] + ([f"--remote-debugging-port={os.getenv('CDP_PORT')}"] if os.getenv("CDP_PORT") else []),
            ignore_default_args=["--enable-automation"],
            viewport=None,
            device_scale_factor=1,
        )
        await _context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
        )
        # Attach before the first navigation: Duolingo prefetches lessons on page load.
        _context.on("response", lambda r: asyncio.ensure_future(_on_response(r)))
        pages = _context.pages
        _page = pages[0] if pages else await _context.new_page()
        if _page.url in ("about:blank", "") or "duolingo.com" not in _page.url:
            await _page.goto("https://www.duolingo.com/learn")
        await _page.wait_for_load_state("domcontentloaded")
        await _page.wait_for_timeout(1500)

    return _page


# ── Browser-side helpers (JS) ─────────────────────────────────────────────────

# Tap tokens. Single words: data-test="<word>-challenge-tap-token". Multi-word
# tokens get space-separated data-test values ("giorno-challenge-tap-token ogni"
# for "ogni giorno"), which an ends-with selector alone misses.
TAP_SEL = '[data-test$="challenge-tap-token"], [data-test*="-challenge-tap-token "]'

# Walk up the React fiber tree from an exercise element and return the first
# prop object that looks like a challenge (has a type + an answer-key field).
JS_CHALLENGE = r"""
() => {
  const anchors = ['[data-test^="challenge challenge-"]', '[data-test="challenge-choice"]',
                   '__TAP__', '[data-test="stories-choice"]'];
  const KEYS = ['correctIndex','correctIndices','correctTokens','correctSolutions',
                'correctAnswerIndex','isTrue','pairs','phraseOrder','displayTokens'];
  const DROP = new Set(['grader','tts','slowTts','metadata','challengeResponseTrackingProperties',
    'trackingProperties','tokens','hintTable','audio','illustrations','character','speakGrader',
    'taggedKcIds','weakWordsRanges','weakWordPromptRanges','newWords','progressUpdates',
    'challengeGeneratorIdentifier','hints','hintMap','monolingualHints','audioUrl','image',
    'avatarUrl','svg','pdf','questionTokens','sentenceDiscussionId','soundId']);
  for (const sel of anchors) {
    const el = document.querySelector(sel);
    if (!el) continue;
    const fk = Object.keys(el).find(k => k.startsWith('__reactFiber'));
    let f = fk ? el[fk] : null;
    for (let i = 0; i < 60 && f; i++, f = f.return) {
      const p = f.memoizedProps;
      if (!p || typeof p !== 'object') continue;
      for (const k of Object.keys(p)) {
        const v = p[k];
        if (v && typeof v === 'object' && !Array.isArray(v)
            && (typeof v.type === 'string' || typeof v.challengeType === 'string')
            && KEYS.some(x => x in v)) {
          try { return JSON.parse(JSON.stringify(v, (kk, vv) => DROP.has(kk) ? undefined : vv)); }
          catch (e) { return null; }
        }
      }
    }
  }
  return null;
}
""".replace("__TAP__", TAP_SEL)

# Compact, structured description of what is on screen.
JS_SCREEN = r"""
() => {
  const vis = e => { if (!e) return false; const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const one = s => { const e = document.querySelector(s); return vis(e) ? e : null; };
  const all = (s, root) => Array.from((root || document).querySelectorAll(s)).filter(vis);
  const txt = e => (e ? (e.innerText || '') : '').replace(/\s+/g, ' ').trim();
  const lines = e => (e ? (e.innerText || '') : '').split('\n').map(x => x.trim()).filter(x => x.length > 1 && !/^\d+$/.test(x));
  const lbl = e => (e.innerText || '').split('\n').map(x => x.trim()).filter(x => x && !/^\d+$/.test(x)).join(' ');
  const enabled = e => e && !e.disabled && e.getAttribute('aria-disabled') !== 'true';
  const s = { path: location.pathname };
  const ch = document.querySelector('[data-test^="challenge challenge-"]');
  s.challenge = ch ? ch.getAttribute('data-test').replace('challenge challenge-', '') : null;
  s.header = txt(one('[data-test=challenge-header]'));
  const bank = one('[data-test=word-bank]');
  s.bank = bank ? Array.from(bank.querySelectorAll('button')).filter(b => vis(b) && enabled(b)).map(lbl) : null;
  s.choices = all('[data-test=challenge-choice]').map(b => lbl(b) || '[icon]');
  s.storyChoices = all('[data-test=stories-choice]').filter(enabled).map(b => txt(b.parentElement));
  s.tokens = all('__TAP__').filter(b => !(bank && bank.contains(b)) && enabled(b)).map(b => lbl(b) || '[audio]');
  s.inputs = ch ? all('textarea, input[type=text], input:not([type])', ch).length : 0;
  const nx = one('[data-test=player-next]');
  s.next = nx ? { text: txt(nx), enabled: enabled(nx) } : null;
  const sk = one('[data-test=player-skip]'); s.skip = sk ? txt(sk) : null;
  s.toggleKeyboard = !!one('[data-test=player-toggle-keyboard]');
  const sc = one('[data-test=stories-player-continue]'); s.storyContinue = sc ? enabled(sc) : null;
  s.storyDone = !!one('[data-test=stories-player-done]');
  s.complete = !!document.querySelector('[data-test=session-complete-slide]');
  const bl = document.querySelector('[data-test^="blame"]');
  s.blame = bl ? { kind: bl.getAttribute('data-test'), text: lines(bl).join(' / ') } : null;
  s.noThanks = !!one('[data-test*="no-thanks"]');
  s.inSession = !!document.querySelector('[data-test=quit-button], [data-test=close-button-stories]');
  s.text = (ch ? lines(ch) : lines(document.body)).join(' / ').slice(0, 500);
  s.tail = lines(document.body).slice(-25).join(' / ').slice(-1500);
  s.skillPath = !!document.querySelector('[data-test=skill-path]');
  const t0 = document.querySelector('__TAP__');
  s.tokDebug = t0 ? t0.outerHTML.slice(0, 400) : '';
  s.dts = [...new Set(all('[data-test]').map(e => e.getAttribute('data-test')))].slice(0, 40);
  s.buttons = all('button, a[href], [role=button]').map(b => ({ t: txt(b).slice(0, 50), d: b.getAttribute('data-test') || '' }))
                .filter(b => b.t && !/^(RIFIUTA TUTTO|ACCETTA COOKIE)$/.test(b.t)).slice(0, 25);
  return s;
}
""".replace("__TAP__", TAP_SEL)

JS_SIG = r"""
() => { const ch = document.querySelector('[data-test^="challenge challenge-"]');
        return ch ? ch.getAttribute('data-test') + '|' + (ch.innerText || '').slice(0, 300) : ''; }
"""

# Find the node under the "INIZIA"/"START" tooltip on the learning path.
JS_ACTIVE_NODE = r"""
() => {
  const path = document.querySelector('[data-test=skill-path]');
  if (!path) return { error: 'learning path not found (not on /learn?)' };
  const WORDS = ['INIZIA','START','EMPEZAR','COMENZAR','COMMENCER','BEGINNEN','INICIAR','COMEÇAR','BAŞLA'];
  const tip = Array.from(path.querySelectorAll('*')).find(e => e.childElementCount === 0
      && WORDS.includes((e.textContent || '').trim().toUpperCase()));
  if (!tip) return { error: 'current-lesson tooltip (INIZIA/START) not found on the path' };
  const tr = tip.getBoundingClientRect();
  const nodes = Array.from(path.querySelectorAll('[data-test^="skill-path-level-"]'))
      .filter(n => !(n.getAttribute('data-test') || '').includes('locked'));
  let best = null, bd = 1e9;
  for (const n of nodes) {
    const b = n.querySelector('button') || n;
    const r = b.getBoundingClientRect();
    if (r.top < tr.top) continue;
    const d = Math.hypot(r.left + r.width / 2 - (tr.left + tr.width / 2), r.top - tr.bottom);
    if (d < bd) { bd = d; best = n; }
  }
  if (!best) return { error: 'tooltip found but no lesson node under it' };
  // Mark the exact element: Duolingo re-renders the path after load, so an index
  // into a re-queried node list can point at a different node.
  document.querySelectorAll('[data-lazylingo-target]').forEach(e => e.removeAttribute('data-lazylingo-target'));
  (best.querySelector('button') || best).setAttribute('data-lazylingo-target', '1');
  (best.querySelector('button') || best).scrollIntoView({ block: 'center' });
  const dt = best.getAttribute('data-test');
  return { index: nodes.indexOf(best), kind: (dt.match(/skill-path-level-([a-z_]+)$/) || [])[1] || dt,
           label: (best.querySelector('button') || best).getAttribute('aria-label') || '' };
}
"""

# Click tiles/tokens in order by their visible label. Done in a single JS call
# (tracking used buttons) because React re-renders asynchronously.
JS_TAP_TILES = r"""
([words, scope]) => {
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const enabled = e => !e.disabled && e.getAttribute('aria-disabled') !== 'true';
  const lbl = e => (e.innerText || '').split('\n').map(x => x.trim()).filter(x => x && !/^\d+$/.test(x)).join(' ');
  const norm1 = x => x.normalize('NFC').trim();
  const norm2 = x => norm1(x).toLowerCase();
  const norm3 = x => norm2(x).replace(/[.,!?¿¡;:"'«»]/g, '').trim();
  let root = document;
  if (scope === 'bank') root = document.querySelector('[data-test=word-bank]') || document;
  const pool = Array.from(root.querySelectorAll('__TAP__, button'))
      .filter(b => vis(b) && enabled(b) && (b.matches('__TAP__') || scope === 'bank'));
  const used = new Set(); const out = [];
  for (const w of words) {
    let hit = null;
    for (const n of [norm1, norm2, norm3]) {
      hit = pool.find(b => !used.has(b) && n(lbl(b)) === n(w));
      if (hit) break;
    }
    if (hit) { used.add(hit); hit.click(); out.push('ok: ' + w); }
    else out.push('NOT FOUND: ' + w);
  }
  return out;
}
""".replace("__TAP__", TAP_SEL)

# Remove tiles already placed in the answer area (outside the word bank).
JS_CLEAR_PLACED = r"""
() => {
  const ch = document.querySelector('[data-test^="challenge challenge-"]');
  const bank = document.querySelector('[data-test=word-bank]');
  if (!ch || !bank) return 0;
  const placed = Array.from(ch.querySelectorAll('__TAP__'))
      .filter(b => !bank.contains(b) && !b.disabled && b.getAttribute('aria-disabled') !== 'true'
                   && b.getBoundingClientRect().width > 0);
  placed.reverse().forEach(b => b.click());
  return placed.length;
}
""".replace("__TAP__", TAP_SEL)

# Click one side of a match pair. Audio tokens have no label; their data-test
# carries the partner word ("<translation>-challenge-tap-token"; multi-word:
# "<w2>-challenge-tap-token <w1>").
JS_TAP_PAIR_ITEM = r"""
([word, partner]) => {
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const enabled = e => !e.disabled && e.getAttribute('aria-disabled') !== 'true';
  const lbl = e => (e.innerText || '').split('\n').map(x => x.trim()).filter(x => x && !/^\d+$/.test(x)).join(' ');
  const n = x => (x || '').normalize('NFC').trim().toLowerCase();
  // Multi-word tokens get e.g. "giorno-challenge-tap-token ogni" (words sorted,
  // suffix on one of them), so compare as sorted word lists.
  const words = x => n(x).split(/\s+/).filter(Boolean).sort().join(' ');
  const key = e => words((e.getAttribute('data-test') || '').split(/\s+/)
                        .map(p => p.replace(/-?challenge-tap-token$/, '')).join(' '));
  const toks = Array.from(document.querySelectorAll('__TAP__')).filter(b => vis(b) && enabled(b));
  let hit = toks.find(b => n(lbl(b)) === n(word))
         || toks.find(b => !lbl(b) && (key(b) === words(word) || key(b) === words(partner)));
  if (!hit) return false;
  hit.click();
  return true;
}
""".replace("__TAP__", TAP_SEL)


# ── Python helpers ────────────────────────────────────────────────────────────

DEBUG = os.getenv("DEBUG", "").lower() in ("1", "true", "yes")


def _debug(msg: str, data: dict | None = None) -> None:
    """Screen-transition trace on stderr (ends up in agent_logs.txt). Enable with DEBUG=1."""
    if DEBUG:
        import sys
        extra = (" " + json.dumps(data, ensure_ascii=False, default=str)) if data else ""
        print(f"[server] {msg}{extra}", file=sys.stderr, flush=True)


def _norm(x: str) -> str:
    return unicodedata.normalize("NFC", str(x)).strip().lower()


def _blocked(text: str) -> bool:
    return bool(text) and bool(_BLOCK_RE.search(text))


def _ctext(choice) -> str:
    """Text of a choice entry (string or {text|phrase|...})."""
    if isinstance(choice, dict):
        return str(choice.get("text") or choice.get("phrase") or choice.get("character") or "")
    return str(choice)


def _display_tokens(c: dict) -> tuple[str, list[str]]:
    """Render displayTokens as a sentence with ___ blanks, and return the blanks."""
    toks = c.get("displayTokens")
    if not isinstance(toks, list):
        return "", []
    sentence, blanks = "", []
    for t in toks:
        if isinstance(t, dict):
            if t.get("isBlank"):
                sentence += "___"
                blanks.append(t.get("text", ""))
            else:
                sentence += t.get("text", "")
    return sentence, blanks


def _pairs(c: dict) -> list[list[str]]:
    out = []
    for p in c.get("pairs") or []:
        left = p.get("learningWord") or p.get("learningToken") or p.get("character") or p.get("phrase")
        right = p.get("translation") or p.get("fromToken") or p.get("transliteration")
        if left and right:
            out.append([left, right])
    return out


def _story_pairs(c: dict) -> list[list[str]]:
    out = []
    for h in c.get("fallbackHints") or c.get("matches") or []:
        if isinstance(h, dict):
            a, b = h.get("phrase"), h.get("translation")
            if a and b:
                out.append([a, b])
    return out


def _dom_choice_index(c: dict, idx: int, dom_choices: list[str]) -> int:
    """Map the app's correct choice index onto the on-screen order (by text)."""
    ch = c.get("choices") or c.get("answers") or []
    if 0 <= idx < len(ch):
        want = _norm(_ctext(ch[idx]))
        if want:
            for i, d in enumerate(dom_choices):
                if _norm(d) == want:
                    return i
            for i, d in enumerate(dom_choices):
                if want in _norm(d):
                    return i
    return idx


def _classify(s: dict) -> str:
    in_session = s["inSession"] or s["path"].startswith("/lesson") or s["path"].startswith("/practice")
    if not in_session:
        return "learn" if s["skillPath"] else "other"
    if s["complete"] or s["storyDone"]:
        return "end"
    if s["challenge"]:
        return "feedback" if s["blame"] else "exercise"
    if s["storyContinue"] is not None:
        if (s["storyChoices"] or s["tokens"] or s["bank"]) and not s["storyContinue"]:
            return "story_challenge"
        return "story_line" if s["storyContinue"] else "story_wait"
    if s["choices"] or s["tokens"]:
        return "radio_challenge"
    if s["noThanks"]:
        return "promo"
    if s["next"] and s["next"]["enabled"]:
        return "interstitial"
    return "wait"


async def _js_click(page: Page, selector: str) -> bool:
    return await page.evaluate(
        "(s) => { const e = document.querySelector(s); if (!e) return false; e.click(); return true; }",
        selector,
    )


async def _dismiss_learn_popups(page: Page) -> int:
    n = 0
    for _ in range(4):
        clicked = await page.evaluate(
            """(texts) => {
                const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
                for (const b of document.querySelectorAll('button, [role=button], a')) {
                    if (!vis(b)) continue;
                    const t = (b.innerText || '').trim().toUpperCase();
                    const d = b.getAttribute('data-test') || '';
                    if (texts.includes(t) || d.includes('no-thanks')) { b.click(); return true; }
                }
                return false;
            }""",
            _DISMISS_TEXTS,
        )
        if not clicked:
            break
        n += 1
        await page.wait_for_timeout(700)
    return n


async def _wait_path_settled(page: Page, max_ms: int = 6000) -> None:
    """Wait until the learning path stops re-rendering/auto-scrolling
    (node count, page height and scroll position unchanged for ~750ms)."""
    probe = """() => [document.querySelectorAll('[data-test^="skill-path-level-"]').length,
                      document.documentElement.scrollHeight, Math.round(scrollY)].join('|')"""
    last, stable = None, 0
    for _ in range(max_ms // 250):
        cur = await page.evaluate(probe)
        stable = stable + 1 if cur == last else 0
        if stable >= 3:
            return
        last = cur
        await page.wait_for_timeout(250)


_CONTINUE_TEXTS = ["CONTINUA", "CONTINUE", "AVANTI", "CONTINUAR", "NEXT"]


async def _safe_advance(page: Page) -> str:
    """Get past an unrecognised in-lesson screen (e.g. the end-of-lesson Legendary
    offer): prefer a decline button, else a plain CONTINUE. Never a blocked one."""
    return await page.evaluate(
        """([declines, conts, block]) => {
            const re = new RegExp(block, 'i');
            const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
            const els = Array.from(document.querySelectorAll('button, [role=button], a')).filter(vis)
                .map(e => ({ e, t: (e.innerText || '').trim().toUpperCase(), d: e.getAttribute('data-test') || '' }))
                .filter(x => !re.test(x.t + ' ' + x.d) && !x.e.disabled && x.e.getAttribute('aria-disabled') !== 'true');
            const pick = els.find(x => declines.includes(x.t) || /no-thanks|decline|dismiss/i.test(x.d))
                      || els.find(x => conts.includes(x.t));
            if (!pick) return '';
            pick.e.click();
            return pick.t || pick.d;
        }""",
        [_DISMISS_TEXTS, _CONTINUE_TEXTS, _BLOCK_RE.pattern],
    )


async def _screen(page: Page) -> dict:
    return await page.evaluate(JS_SCREEN)


def _sig(kind: str, s: dict) -> str:
    """Identity of the exercise on screen (to detect 'still the old one')."""
    return json.dumps([kind, s["challenge"], s["text"], s["choices"], s["tokens"], s["storyChoices"]],
                      ensure_ascii=False)


async def _settle(page: Page, max_wait: float = 120.0, prev_sig: str | None = None) -> tuple[str, dict]:
    """Auto-advance through screens that need no decision (story lines, splash,
    reward/end screens, promos, audio waits) until something needs the agent."""
    start = time.monotonic()
    last_progress = start
    last_kind = None
    navigated_home = False
    while True:
        s = await _screen(page)
        kind = _classify(s)
        elapsed = time.monotonic() - start
        if (kind, tuple(s.get("dts") or [])) != last_kind:
            if kind != (last_kind or (None,))[0]:
                last_progress = time.monotonic()
            last_kind = (kind, tuple(s.get("dts") or []))
            _debug(f"screen={kind}", {k: s.get(k) for k in (
                "path", "challenge", "next", "storyContinue", "tokens", "storyChoices", "choices",
                "bank", "inputs", "blame", "dts", "tokDebug")} | {"tail": s.get("tail", "")[-160:]})

        if kind == "end":
            _run["saw_end"] = True
            if not (await _js_click(page, "[data-test=stories-player-done]")
                    or await _js_click(page, "[data-test=player-next]")
                    or (s["storyContinue"] and await _js_click(page, "[data-test=stories-player-continue]"))
                    or (time.monotonic() - last_progress > 3 and await _safe_advance(page))):
                if elapsed > max_wait:
                    return kind, s
            await asyncio.sleep(1.5)
            continue

        if kind == "feedback":                      # result banner still up → CONTINUE
            await _js_click(page, "[data-test=player-next]")
            await asyncio.sleep(1.0)
            continue

        if kind == "interstitial":
            if _blocked(s["next"]["text"]):
                return "unknown", s
            await _js_click(page, "[data-test=player-next]")
            await asyncio.sleep(1.2)
            continue

        if kind == "promo":
            await _js_click(page, '[data-test*="no-thanks"]')
            await asyncio.sleep(1.0)
            continue

        if kind == "story_line":
            await _js_click(page, "[data-test=stories-player-continue]")
            await asyncio.sleep(0.6)
            continue

        if kind in ("wait", "story_wait"):
            if elapsed > max_wait:
                return kind, s
            # Idle in-lesson screen we don't recognise (Legendary offer, etc.):
            # after a short grace period, decline / continue past it.
            idle = time.monotonic() - last_progress
            if kind == "wait" and idle > 3.0:
                clicked = await _safe_advance(page)
                if clicked:
                    last_progress = time.monotonic()
                    await asyncio.sleep(1.2)
                    continue
            await asyncio.sleep(0.6)
            continue

        if kind in ("exercise", "radio_challenge", "story_challenge") and prev_sig and elapsed < 5:
            if _sig(kind, s) == prev_sig:               # previous exercise still fading out
                await asyncio.sleep(0.3)
                continue

        if kind == "other" and not navigated_home:
            # Duolingo sometimes lands on /shop, /quests, … after a lesson. Go home
            # (just a navigation — nothing on those pages is ever clicked).
            navigated_home = True
            await page.goto("https://www.duolingo.com/learn")
            await page.wait_for_load_state("domcontentloaded")
            await asyncio.sleep(1.5)
            continue

        if kind == "learn":
            if _run["saw_end"] or _run["exercises"] > 0:
                _run["lessons_completed"] += 1
                _run["saw_end"] = False
                _run["exercises"] = 0
            await _dismiss_learn_popups(page)

        return kind, s


def _match_captured(kind: str, s: dict) -> dict | None:
    """Fallback: find the on-screen radio/story challenge in captured network data."""
    tail = _norm(s.get("tail", ""))
    tokens = {_norm(t) for t in (s.get("tokens") or []) + (s.get("bank") or [])}
    choices = {_norm(t) for t in (s.get("choices") or []) + (s.get("storyChoices") or [])}
    for data in reversed(_captured):
        elements = data.get("elements")
        if not isinstance(elements, list):
            continue
        for i, e in enumerate(elements):
            if not isinstance(e, dict):
                continue
            cid = e.get("challengeID") or f"{data.get('id') or data.get('scriptUuid') or id(data)}#{i}"
            if cid in _run["answered"]:
                continue
            t = e.get("challengeType") or e.get("type")
            ok = False
            if kind == "radio_challenge" and e.get("type") == "challenge":
                if e.get("pairs"):
                    ok = all(_norm(p.get("translation", "")) in tokens for p in e["pairs"])
                elif e.get("choices"):
                    ok = all(_norm(_ctext(c)) in choices for c in e["choices"])
                elif e.get("prompt"):
                    ok = _norm(e["prompt"]) in tail
            elif kind == "story_challenge":
                if t in ("MULTIPLE_CHOICE", "SELECT_PHRASE"):
                    ok = all(_norm(_ctext(a)) in choices for a in e.get("answers") or []) and bool(e.get("answers"))
                elif t == "POINT_TO_PHRASE":
                    sel = [p["text"] for p in e.get("transcriptParts", []) if p.get("selectable")]
                    ok = bool(sel) and all(_norm(x) in tokens for x in sel)
                elif t == "GAP_FILL":
                    ok = bool(e.get("choices")) and all(_norm(_ctext(x)) in tokens for x in e["choices"])
                elif t == "ARRANGE":
                    ok = bool(e.get("selectablePhrases")) and all(_norm(x) in tokens for x in e["selectablePhrases"])
                elif t == "MATCH":
                    ok = any(_norm(a) in tokens for a, _ in _story_pairs(e))
            if ok:
                e = dict(e)
                e["_cid"] = cid
                return e
    return None


async def _reference(page: Page, kind: str, s: dict) -> dict | None:
    c = None
    try:
        c = await page.evaluate(JS_CHALLENGE)
    except Exception:
        c = None
    if kind in ("radio_challenge", "story_challenge"):
        if not c or not any(k in c for k in ("correctIndex", "correctIndices", "correctAnswerIndex",
                                              "isTrue", "pairs", "phraseOrder", "fallbackHints")):
            c = _match_captured(kind, s) or c
    return c


def _suggest(kind: str, c: dict | None, s: dict) -> tuple[str, dict] | None:
    """Turn Duolingo's answer key into a concrete tool call for the current UI."""
    if not c:
        return None
    t = c.get("type") or c.get("challengeType") or ""

    if kind == "exercise":
        if t in ("speak", "listenSpeak", "speakSelect", "listenSpeakSelect") or (
                s["skip"] and not s["bank"] and not s["choices"] and not s["inputs"] and not s["tokens"]):
            return ("skip_exercise", {})
        if c.get("pairs") and s["tokens"]:
            return ("answer", {"pairs": _pairs(c)})
        sentence, blanks = _display_tokens(c)
        if s["bank"] is not None:
            if c.get("correctTokens"):
                return ("answer", {"tiles": list(c["correctTokens"])})
            if c.get("correctIndices") and c.get("choices"):
                return ("answer", {"tiles": [_ctext(c["choices"][i]) for i in c["correctIndices"]]})
            if blanks:
                return ("answer", {"tiles": blanks})
        if s["inputs"]:
            if blanks:
                return ("answer", {"text": "|".join(blanks)})
            if t.startswith("listen") and c.get("prompt"):
                return ("answer", {"text": c["prompt"]})
            if c.get("correctSolutions"):
                return ("answer", {"text": c["correctSolutions"][0]})
        if s["choices"]:
            if isinstance(c.get("correctIndex"), int):
                return ("answer", {"choice": _dom_choice_index(c, c["correctIndex"], s["choices"]) + 1})
            if c.get("correctIndices"):
                return ("answer", {"choices": [_dom_choice_index(c, i, s["choices"]) + 1 for i in c["correctIndices"]]})
        return None

    if kind == "radio_challenge":
        if "isTrue" in c:
            return ("answer", {"choice": 1 if c["isTrue"] else 2})
        if c.get("pairs"):
            return ("answer", {"pairs": _pairs(c)})
        if c.get("correctIndices"):
            return ("answer", {"choices": [_dom_choice_index(c, i, s["choices"]) + 1 for i in c["correctIndices"]]})
        if isinstance(c.get("correctIndex"), int):
            return ("answer", {"choice": _dom_choice_index(c, c["correctIndex"], s["choices"]) + 1})
        return None

    if kind == "story_challenge":
        if t in ("MULTIPLE_CHOICE", "SELECT_PHRASE") and isinstance(c.get("correctAnswerIndex"), int):
            return ("answer", {"choice": _dom_choice_index(c, c["correctAnswerIndex"], s["storyChoices"]) + 1})
        if t == "POINT_TO_PHRASE":
            sel = [p["text"] for p in c.get("transcriptParts", []) if p.get("selectable")]
            i = c.get("correctAnswerIndex")
            if isinstance(i, int) and 0 <= i < len(sel):
                return ("answer", {"tiles": [sel[i]]})
        if t == "GAP_FILL" and c.get("correctIndices") and c.get("choices"):
            return ("answer", {"tiles": [_ctext(c["choices"][i]) for i in c["correctIndices"]]})
        if t == "ARRANGE" and c.get("phraseOrder") and c.get("selectablePhrases"):
            return ("answer", {"tiles": [c["selectablePhrases"][i] for i in c["phraseOrder"]]})
        if t == "MATCH" and _story_pairs(c):
            return ("answer", {"pairs": _story_pairs(c)})
    return None


def _describe(kind: str, s: dict, c: dict | None = None, note: str = "") -> str:
    lines: list[str] = []
    if note:
        lines += [note, ""]

    if kind == "learn":
        done_n = _run["lessons_completed"]
        lines.append(f"SCREEN: home learning path (/learn). Lessons completed this run: {done_n}/{LESSONS_PER_RUN}.")
        if done_n >= LESSONS_PER_RUN:
            lines.append("Target reached → call done().")
            lines.append('SUGGESTED_CALL: {"name": "done", "args": {}}')
        else:
            lines.append("Call start_lesson() to open the current lesson.")
            lines.append('SUGGESTED_CALL: {"name": "start_lesson", "args": {}}')
        return "\n".join(lines)

    if kind in ("exercise", "radio_challenge", "story_challenge"):
        label = {"exercise": "lesson exercise", "radio_challenge": "Duo Radio question",
                 "story_challenge": "story question"}[kind]
        t = (c or {}).get("type") or (c or {}).get("challengeType") or s.get("challenge") or "?"
        lines.append(f"SCREEN: {label} #{_run['exercises'] + 1}  type={t}")
        if s.get("header"):
            lines.append(f"INSTRUCTION: {s['header']}")
        if c:
            q = c.get("prompt")
            if isinstance(q, dict):
                q = q.get("text")
            if q:
                lines.append(f"PROMPT: {q}")
            if isinstance(c.get("question"), (str, dict)):
                qq = c["question"]["text"] if isinstance(c["question"], dict) else c["question"]
                lines.append(f"QUESTION: {qq}")
            sentence, _ = _display_tokens(c)
            if sentence:
                lines.append(f"SENTENCE: {sentence}")
        if kind == "story_challenge" or not c:
            lines.append(f"ON SCREEN: {(s['tail'] if kind != 'exercise' else s['text'])[-600:]}")
        if s.get("bank") is not None:
            lines.append("WORD BANK: " + " | ".join(s["bank"]))
        if s.get("choices"):
            lines.append("OPTIONS: " + "  ".join(f"{i + 1}) {x}" for i, x in enumerate(s["choices"])))
            if kind == "radio_challenge" and all(x == "[icon]" for x in s["choices"]):
                lines.append("  (true/false question: 1 = true ✓, 2 = false ✗)")
        if s.get("storyChoices"):
            lines.append("OPTIONS: " + "  ".join(f"{i + 1}) {x}" for i, x in enumerate(s["storyChoices"])))
        if s.get("tokens"):
            lines.append("TOKENS: " + " | ".join(s["tokens"]))
        if s.get("inputs"):
            lines.append(f"TEXT INPUTS: {s['inputs']} (answer with text=...)")
        if s.get("skip"):
            lines.append(f"SKIP BUTTON: {s['skip']}")

        sug = _suggest(kind, c, s)
        if sug:
            name, args = sug
            lines.append("")
            pretty = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in args.items())
            lines.append(f"APP DATA (Duolingo's own answer key): {name}({pretty})")
            lines.append("SUGGESTED_CALL: " + json.dumps({"name": name, "args": args}, ensure_ascii=False))
        else:
            lines.append("")
            lines.append("No app answer key available — solve it yourself.")
        return "\n".join(lines)

    # anything else
    lines.append(f"SCREEN: {kind}  (url {s['path']})")
    lines.append(f"TEXT: {s['tail'][-700:]}")
    btns = [f"{b['t']}" + (f" [{b['d']}]" if b['d'] else "") for b in s.get("buttons", [])]
    if btns:
        lines.append("BUTTONS: " + " | ".join(btns))
    if kind in ("wait", "story_wait"):
        lines.append("Audio/animation still running. Call get_exercise() again.")
    else:
        lines.append("Unexpected screen. Use screenshot() and click_text(...) to get past it "
                     "(never anything that costs gems). If impossible, call abort(reason).")
    return "\n".join(lines)


async def _observe(page: Page, max_wait: float = 120.0, prev_sig: str | None = None, note: str = "") -> str:
    kind, s = await _settle(page, max_wait=max_wait, prev_sig=prev_sig)
    c = await _reference(page, kind, s) if kind in ("exercise", "radio_challenge", "story_challenge") else None
    return _describe(kind, s, c, note)


# ── Answer mechanics ──────────────────────────────────────────────────────────

async def _type_into_inputs(page: Page, text: str) -> list[str]:
    sel = ('[data-test^="challenge challenge-"] textarea, '
           '[data-test^="challenge challenge-"] input[type=text], '
           '[data-test^="challenge challenge-"] input:not([type])')
    handles = [h for h in await page.query_selector_all(sel) if await h.is_visible()]
    if not handles and await page.query_selector("[data-test=player-toggle-keyboard]"):
        await _js_click(page, "[data-test=player-toggle-keyboard]")      # switch tiles → keyboard
        await page.wait_for_timeout(500)
        handles = [h for h in await page.query_selector_all(sel) if await h.is_visible()]
    if not handles:
        return ["NOT FOUND: no text input on screen"]
    parts = [p.strip() for p in text.split("|")] if len(handles) > 1 else [text]
    out = []
    for h, part in zip(handles, parts):
        await h.click()
        await h.fill("")
        await page.keyboard.type(part)
        out.append(f"typed: {part}")
    return out


async def _submit_and_read(page: Page) -> tuple[str, str]:
    """Press CHECK, read the verdict, return (result_text, signature)."""
    s = await _screen(page)
    if not s["blame"]:
        if not (s["next"] and s["next"]["enabled"]):
            return "NOT SUBMITTED: the CHECK button is disabled — the answer is incomplete.", ""
        await _js_click(page, "[data-test=player-next]")
        for _ in range(20):
            await page.wait_for_timeout(150)
            s = await _screen(page)
            if s["blame"]:
                break
    sig = _sig("exercise", s)
    if not s["blame"]:
        return "submitted (no verdict banner seen)", sig
    if "incorrect" in s["blame"]["kind"]:
        return f"INCORRECT ✗  — Duolingo says: {s['blame']['text']}", sig
    return f"CORRECT ✓  ({s['blame']['text'].split(' / ')[0]})", sig


# ── Tools ─────────────────────────────────────────────────────────────────────

@mcp.tool()
async def start_lesson() -> str:
    """
    On the home learning path (/learn): open the CURRENT lesson (the node with the
    INIZIA/START tooltip — lesson, practice, story, radio or review) and return the
    first exercise. If a lesson is already open, just returns the current screen.
    Never starts Legendary or anything that costs gems.
    """
    page = await get_page()
    _run["answered"].clear()
    _run["exercises"] = 0

    s = await _screen(page)
    if _classify(s) not in ("learn", "other"):
        return await _observe(page, note="A lesson is already open.")

    if "/learn" not in page.url:
        await page.goto("https://www.duolingo.com/learn")
        await page.wait_for_load_state("domcontentloaded")
    try:
        await page.wait_for_selector("[data-test=skill-path]", timeout=15000)
    except Exception:
        return "error: learning path did not load.\n\n" + await _observe(page, max_wait=3)
    await page.wait_for_timeout(800)
    await _dismiss_learn_popups(page)

    label, node = "", {}
    for attempt in range(3):          # the page / popups may still be settling
        if attempt:
            await page.keyboard.press("Escape")
            await _dismiss_learn_popups(page)
            await page.wait_for_timeout(1500)
        await _wait_path_settled(page)
        node = await page.evaluate(JS_ACTIVE_NODE)
        if node.get("error"):
            return f"error: {node['error']}. Use screenshot() to look at the path."
        await page.wait_for_timeout(500)

        btn = await page.query_selector("[data-lazylingo-target]")
        if not btn:
            _debug("start_lesson: marked node vanished (path re-rendered), retrying")
            continue
        try:
            await btn.click(timeout=3000)
        except Exception:
            try:
                await btn.evaluate("e => e.click()")
            except Exception:
                continue                  # detached by a re-render → next attempt

        # The node popup's start button: data-test "skill-path-state-active ..." (lessons,
        # practice); fall back to any "... +N XP" button that isn't Legendary/gems.
        start_sel = '[data-test*="skill-path-state-active"]'
        label = ""
        for _ in range(16):
            await page.wait_for_timeout(250)
            label = await page.evaluate(
                """([sel, block]) => {
                    const re = new RegExp(block, 'i');
                    const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
                    let e = document.querySelector(sel);
                    if (!e || !vis(e)) {
                        e = Array.from(document.querySelectorAll('[data-test=skill-path] a, [data-test=skill-path] button'))
                            .find(b => vis(b) && /\\+\\s*\\d+\\s*XP/i.test(b.innerText || '')
                                       && !re.test((b.innerText || '') + ' ' + (b.getAttribute('data-test') || '')));
                    }
                    if (!e) return '';
                    const t = (e.innerText || '').trim();
                    if (re.test(t + ' ' + (e.getAttribute('data-test') || ''))) return 'BLOCKED:' + t;
                    e.click();
                    return t;
                }""",
                [start_sel, _BLOCK_RE.pattern],
            )
            if label:
                break
        if label:
            break
    if not label:
        return (f"error: clicked the current node ({node['kind']}) but no start button appeared. "
                "Use screenshot() to check (if it only offers gems/Super/Legendary, call abort).")
    if label.startswith("BLOCKED:"):
        return f"error: the only start option is '{label[8:]}', which costs gems/Super. Call abort()."

    for _ in range(40):
        await page.wait_for_timeout(250)
        if "/learn" not in page.url:
            break
    await page.wait_for_timeout(1000)
    return await _observe(page, note=f"Started: {node['kind']} node ({node['label']}).")


@mcp.tool()
async def get_exercise() -> str:
    """
    Describe the current screen. Automatically clicks through screens that need no
    decision (story narration, lesson intro, reward/streak/quest screens, offers →
    'no thanks', waits for audio). Returns the exercise plus Duolingo's own answer
    key (APP DATA) when available.
    """
    page = await get_page()
    return await _observe(page)


@mcp.tool()
async def answer(
    tiles: list[str] | None = None,
    text: str | None = None,
    choice: int | None = None,
    choices: list[int] | None = None,
    pairs: list[list[str]] | None = None,
) -> str:
    """
    Answer the current exercise, press CHECK, read the verdict, press CONTINUE and
    return the NEXT screen. Give exactly one of:
      tiles   – words/tokens to tap in order (word-bank exercises, fill-the-gap
                tiles, story 'tap the phrase'). Text inputs get the words typed.
      text    – typed answer. Several blanks: separate with "|".
      choice  – 1-based option number (multiple choice; true/false: 1=true, 2=false).
      choices – several 1-based options (e.g. "select the 2 words you hear").
      pairs   – match pairs [[left, right], ...].
    """
    page = await get_page()
    kind, s = await _settle(page, max_wait=20)
    if kind not in ("exercise", "radio_challenge", "story_challenge"):
        return "No exercise to answer on this screen.\n\n" + _describe(kind, s)

    c = await _reference(page, kind, s)
    log: list[str] = []

    if tiles:
        if kind == "exercise" and s["bank"] is None and s["inputs"]:
            log += await _type_into_inputs(page, " ".join(tiles))
        else:
            if kind == "exercise":
                await page.evaluate(JS_CLEAR_PLACED)
                await page.wait_for_timeout(200)
            log += await page.evaluate(JS_TAP_TILES, [tiles, "bank" if s["bank"] is not None else "tokens"])
    elif text is not None:
        log += await _type_into_inputs(page, text)
    elif choice is not None or choices:
        nums = [choice] if choice is not None else list(choices or [])
        sel = "[data-test=stories-choice]" if kind == "story_challenge" else "[data-test=challenge-choice]"
        # Fix the option numbering BEFORE clicking: a selected option may become
        # aria-disabled, which must not shift the positions of the others.
        await page.evaluate(
            """([sel, onlyEnabled]) => {
                const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
                const enabled = e => !e.disabled && e.getAttribute('aria-disabled') !== 'true';
                document.querySelectorAll('[data-lazy-opt]').forEach(e => e.removeAttribute('data-lazy-opt'));
                Array.from(document.querySelectorAll(sel)).filter(e => vis(e) && (!onlyEnabled || enabled(e)))
                    .forEach((e, i) => e.setAttribute('data-lazy-opt', String(i + 1)));
            }""",
            [sel, kind == "story_challenge"],
        )
        for n in nums:
            ok = await _js_click(page, f'[data-lazy-opt="{int(n)}"]')
            log.append(f"{'ok' if ok else 'NOT FOUND'}: option {n}")
            await page.wait_for_timeout(250)
    elif pairs:
        for pair in pairs:
            if len(pair) != 2:
                log.append(f"bad pair {pair}")
                continue
            a, b = pair
            ok1 = await page.evaluate(JS_TAP_PAIR_ITEM, [a, b])
            await page.wait_for_timeout(250)
            ok2 = await page.evaluate(JS_TAP_PAIR_ITEM, [b, a])
            await page.wait_for_timeout(350)
            log.append(f"{'ok' if ok1 and ok2 else 'NOT FOUND'}: {a} = {b}")
    else:
        return "error: give one of tiles / text / choice / choices / pairs."

    if any(x.startswith("NOT FOUND") or x.startswith("bad") for x in log):
        return ("Answer NOT submitted — some items were not found:\n  " + "\n  ".join(log)
                + "\n\n" + _describe(kind, await _screen(page), c))

    await page.wait_for_timeout(300)
    sig = ""
    if kind == "exercise":
        result, sig = await _submit_and_read(page)
        if result.startswith("NOT SUBMITTED"):
            return result + "\n  " + "\n  ".join(log) + "\n\n" + _describe(kind, await _screen(page), c)
        await _js_click(page, "[data-test=player-next]")          # CONTINUE
    elif kind == "story_challenge":
        await page.wait_for_timeout(900)
        s2 = await _screen(page)
        if s2["storyContinue"] is False and _classify(s2) == "story_challenge":
            return ("INCORRECT ✗ — that option was not accepted; pick another.\n\n"
                    + _describe("story_challenge", s2, c))
        result = "CORRECT ✓"
    else:
        sig = _sig(kind, s)
        await page.wait_for_timeout(1000)
        result = "submitted (Duo Radio continues automatically)"

    if c and c.get("_cid"):
        _run["answered"].add(c["_cid"])
    _run["exercises"] += 1
    await page.wait_for_timeout(500)
    return await _observe(page, prev_sig=sig, note=f"RESULT: {result}")


@mcp.tool()
async def skip_exercise() -> str:
    """
    Skip a speaking (microphone) or listening exercise using Duolingo's own
    "can't speak / can't listen now" button. Returns the next screen.
    """
    page = await get_page()
    s = await _screen(page)
    if not s["skip"]:
        return "error: no skip button on this screen.\n\n" + _describe(_classify(s), s)
    await _js_click(page, "[data-test=player-skip]")
    for _ in range(15):
        await page.wait_for_timeout(150)
        if (await _screen(page))["blame"]:
            break
    sig = _sig("exercise", await _screen(page))
    await _js_click(page, "[data-test=player-next]")
    _run["exercises"] += 1
    await page.wait_for_timeout(500)
    return await _observe(page, prev_sig=sig, note=f"Skipped ({s['skip']}).")


@mcp.tool()
async def screenshot() -> str:
    """Capture the browser viewport as a base64 PNG (for unexpected screens)."""
    page = await get_page()
    data = await page.screenshot(type="png")
    return base64.b64encode(data).decode()


@mcp.tool()
async def click_text(text: str) -> str:
    """
    Click the visible button/link whose text contains `text` (case-insensitive).
    Fallback for unexpected screens. Refuses anything that costs gems / Super / Legendary.
    """
    if _blocked(text):
        return f"refused: '{text}' looks like a gem/Super/purchase action. Never spend gems."
    page = await get_page()
    res = await page.evaluate(
        """(q) => {
            const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
            const lower = q.toLowerCase();
            const els = Array.from(document.querySelectorAll('button, a[href], [role=button], [role=radio], [data-test]'))
                .filter(e => vis(e) && (e.innerText || '').toLowerCase().includes(lower));
            els.sort((a, b) => (a.innerText || '').length - (b.innerText || '').length);
            const e = els[0];
            if (!e) return null;
            return { label: (e.innerText || '').trim().slice(0, 80), dt: e.getAttribute('data-test') || '',
                     disabled: e.disabled || e.getAttribute('aria-disabled') === 'true' };
        }""",
        text,
    )
    if not res:
        return f"not found: no visible element containing '{text}'"
    if _blocked(res["label"]) or _blocked(res["dt"]):
        return f"refused: '{res['label']}' costs gems / is a Super or Legendary offer."
    if res["disabled"]:
        return f"disabled: '{res['label']}' is disabled."
    await page.evaluate(
        """(q) => {
            const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
            const lower = q.toLowerCase();
            const els = Array.from(document.querySelectorAll('button, a[href], [role=button], [role=radio], [data-test]'))
                .filter(e => vis(e) && (e.innerText || '').toLowerCase().includes(lower));
            els.sort((a, b) => (a.innerText || '').length - (b.innerText || '').length);
            els[0].click();
        }""",
        text,
    )
    await page.wait_for_timeout(1000)
    return f"clicked '{res['label']}'.\n\n" + await _observe(page, max_wait=10)


@mcp.tool()
async def press_key(key: str) -> str:
    """Press a keyboard key ("Enter", "Escape", "1", ...). Fallback only."""
    page = await get_page()
    await page.keyboard.press(key)
    await page.wait_for_timeout(500)
    return f"pressed {key}"


@mcp.tool()
async def abort(reason: str) -> str:
    """Give up (e.g. out of hearts, or a screen that only offers gem purchases). Closes the browser."""
    await _close()
    return f"ABORTED: {reason}"


@mcp.tool()
async def done() -> str:
    """
    Finish the run once the target number of lessons is completed and the browser
    is back on the home path. Closes the browser.
    """
    try:
        page = await get_page()
        kind, _ = await _settle(page, max_wait=15)
        if kind not in ("learn", "other"):
            return ("ERROR: still inside a lesson — finish it first (get_exercise / answer), "
                    "then call done().")
    except Exception:
        pass
    await _close()
    return "LESSON_COMPLETE"


async def _close() -> None:
    global _playwright, _context, _page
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
    _context = _page = _playwright = None


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    mcp.run(transport="stdio")
