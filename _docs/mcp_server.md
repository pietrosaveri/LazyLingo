# Duolingo MCP Server — Documentation

> **Learning resource**: this file explains every design decision in `python/mcp_server.py`
> so you can understand how a real-world MCP server is built and use it as a template.

---

## Table of Contents

1. [What is an MCP server?](#1-what-is-an-mcp-server)
2. [Project overview](#2-project-overview)
3. [Dependencies](#3-dependencies)
4. [Server bootstrap (`FastMCP`)](#4-server-bootstrap-fastmcp)
5. [Singleton browser pattern](#5-singleton-browser-pattern)
6. [CMP / cookie-banner dismissal](#6-cmp--cookie-banner-dismissal)
7. [Tool reference](#7-tool-reference)
   - [get_screenshot](#get_screenshot)
   - [get_url](#get_url)
   - [get_aria_labels](#get_aria_labels)
   - [click_text](#click_text)
   - [click_aria_label](#click_aria_label)
   - [press_key](#press_key)
   - [click_option_number](#click_option_number)
   - [clear_answer](#clear_answer)
   - [click_word_tile](#click_word_tile)
   - [type_answer](#type_answer)
   - [submit_answer](#submit_answer)
   - [open_chest](#open_chest)
   - [skip_audio_exercise](#skip_audio_exercise)
   - [skip_speaking_exercise](#skip_speaking_exercise)
8. [How tools are grouped by responsibility](#8-how-tools-are-grouped-by-responsibility)
9. [Running the server](#9-running-the-server)
10. [Key patterns & lessons learned](#10-key-patterns--lessons-learned)

---

## 1. What is an MCP server?

**MCP (Model Context Protocol)** is an open protocol that lets an AI agent call *tools* — Python functions that interact with the real world (browsers, databases, APIs, file systems, etc.).

```
AI Agent  ──────────►  MCP Server  ──────────►  Browser / OS / API
           tool calls               executes
           (JSON-RPC)               the action
```

The agent sends a JSON-RPC message naming a tool and its arguments. The MCP server executes the function, then returns the result (a string, image, etc.) back to the agent. The agent uses that result to decide its next action.

---

## 2. Project overview

This server drives a **Chrome browser** to play Duolingo lessons automatically.

| File | Role |
|---|---|
| `python/mcp_server.py` | The MCP server — exposes 14 browser-control tools |
| `python/agent.py` | The AI agent — calls the tools to make decisions |
| `python/scheduler.py` | Schedules when the agent runs |
| `login.js` | Logs in once and saves the Chrome session to `session/` |
| `session/` | Persistent Chrome profile reused by the server |

The key idea: **log in once** with `login.js`, then the MCP server reuses the saved cookies so it never has to log in again.

---

## 3. Dependencies

```python
from mcp.server.fastmcp import FastMCP          # MCP framework
from playwright.async_api import async_playwright, BrowserContext, Page
```

- **`mcp`** — the Model Context Protocol Python SDK. `FastMCP` is its high-level wrapper that turns decorated functions into tools automatically.
- **`playwright`** — Microsoft's browser automation library. We use the `async_api` variant so every browser action is non-blocking.

Install them with:
```bash
pip install mcp playwright
playwright install chrome
```

---

## 4. Server bootstrap (`FastMCP`)

```python
mcp = FastMCP("duolingo")
```

`FastMCP("duolingo")` creates a named MCP server instance. The name is sent to the agent so it knows which server it is talking to.

### Registering a tool

Any `async def` decorated with `@mcp.tool()` becomes a callable tool:

```python
@mcp.tool()
async def my_tool(arg: str) -> str:
    """One-line summary the agent reads to decide whether to call this tool."""
    ...
    return "result"
```

- The **docstring** is the tool description the agent sees — write it like an instruction.
- The **type annotations** define the JSON schema the agent uses to build its call.
- The **return value** must be a string (or base64 data) — it goes back to the agent as-is.

### Entry point

```python
if __name__ == "__main__":
    mcp.run(transport="stdio")
```

`transport="stdio"` means the agent communicates with this process over standard input/output (the simplest and most common transport). `agent.py` starts this as a subprocess, pipes its stdin/stdout, and sends JSON-RPC messages through that pipe.

---

## 5. Singleton browser pattern

Opening a browser is expensive (~1–2 s). The server keeps **one shared browser instance** across all tool calls using module-level globals:

```python
_playwright = None
_context: BrowserContext | None = None
_page: Page | None = None
```

### `get_page()` — the lazy initialiser

Every tool calls `await get_page()` to get the active `Page`. On the first call it:

1. Starts Playwright.
2. Opens a **persistent context** pointed at `session/` — this loads all saved cookies, local storage, and login state.
3. Launches a real (non-headless) Chrome window so you can watch what is happening.
4. Reuses whatever tab is already open, or opens `https://www.duolingo.com/learn`.

On subsequent calls it simply returns the already-open page.

Key launch arguments:
| Argument | Purpose |
|---|---|
| `--disable-blink-features=AutomationControlled` | Prevents sites from detecting Playwright via JS flags |
| `--disable-infobars` | Removes the "Chrome is being controlled" banner |
| `ignore_default_args=["--enable-automation"]` | Removes another automation detection signal |
| `viewport=None` | Lets Chrome use its real window size |

The **init script** (`navigator.webdriver = undefined`) is injected on every new page to further hide automation.

---

## 6. CMP / cookie-banner dismissal

Duolingo shows a privacy/cookie consent bubble (`CMP = Consent Management Platform`) that blocks interaction. Two helpers deal with it:

### `_dismiss_chrome_cmp(page)` — called once at startup

Polls up to 5 times with 800 ms gaps (total ≤ 6 s) because the CMP bubble is injected asynchronously — it often appears *after* the page is "loaded".

### `_try_dismiss_cmp(page)` — called before every screenshot

```python
_CMP_SELECTORS = [
    '[aria-label="Dismiss privacy and legal settings display"]',
    "button.ft-reg-bubble-close",
    '[aria-controls="ft-reg-bubble"]',
]
```

Tries three selectors and clicks whichever is visible. Returns `True` if it found and closed the bubble.

**Lesson**: always handle consent banners explicitly — they are invisible to the agent but block all further clicks.

---

## 7. Tool reference

Each tool is documented with: purpose, when to use it, parameters, return value, and implementation notes.

---

### `get_screenshot`

```python
async def get_screenshot() -> str
```

**Purpose**: capture what is currently on screen.

**When to use**: the agent must call this *before every decision*. It is the agent's only "eyes".

**Returns**: a base64-encoded PNG string. The agent decodes it and sees the image.

**Implementation note**: also calls `_try_dismiss_cmp` silently on every invocation — so even if a consent bubble appears mid-lesson, it gets dismissed before the agent sees a blocked screen.

---

### `get_url`

```python
async def get_url() -> str
```

**Purpose**: return the current page URL.

**When to use**: check whether we are on `/learn` (home), inside a lesson (`/lesson`), or unexpectedly redirected elsewhere.

**Returns**: the full URL string, e.g. `https://www.duolingo.com/learn`.

---

### `get_aria_labels`

```python
async def get_aria_labels() -> str
```

**Purpose**: discover clickable elements that have no visible text (icon-only buttons like the dumbbell, chest, or home icon).

**When to use**: fallback when `click_text` cannot find an element. Call this first to see what labels exist, then call `click_aria_label` with the right label.

**Returns**: a comma-separated string of all visible `aria-label` values, or `"none found"`.

**Implementation note**: iterates all `[aria-label]` elements and filters with `is_visible()` to avoid returning labels for hidden elements.

---

### `click_text`

```python
async def click_text(text: str) -> str
```

**Purpose**: click the first visible element that *contains* `text` (case-insensitive).

**When to use**: the primary click tool. Use for any button or link with readable text.

**Parameters**:
| Name | Type | Description |
|---|---|---|
| `text` | `str` | Partial or full text of the element to click |

**Common values**:
- `"CHIUDI"` — dismiss a popup
- `"INIZIA"` — start a lesson or chest
- `"CONTROLLA"` — submit an answer
- `"AVANTI"` — continue after a correct answer

**Returns**: `"ok"` on success, `"not_found: <error>"` on failure.

**Implementation note**: uses `get_by_text(exact=False)` which does a substring match, making it resilient to small UI label changes.

---

### `click_aria_label`

```python
async def click_aria_label(label: str) -> str
```

**Purpose**: click an element by its exact `aria-label` attribute.

**When to use**: after `get_aria_labels()` reveals an icon-only button you need to click.

**Parameters**:
| Name | Type | Description |
|---|---|---|
| `label` | `str` | Exact aria-label value |

**Returns**: `"ok"` on success, `"not_found: <error>"` on failure.

---

### `press_key`

```python
async def press_key(key: str) -> str
```

**Purpose**: send a single keyboard key to the focused element or the page.

**When to use**: faster than clicking for numeric answer selection or submitting with Enter.

**Parameters**:
| Name | Type | Description |
|---|---|---|
| `key` | `str` | Key name (Playwright format) |

**Common values**: `"Enter"`, `"Space"`, `"1"`, `"2"`, `"3"`.

**Returns**: always `"ok"`.

**Implementation note**: includes a 400 ms `wait_for_timeout` after pressing to let the UI react before the agent takes a screenshot.

---

### `click_option_number`

```python
async def click_option_number(n: int) -> str
```

**Purpose**: select a numbered answer card in multiple-choice questions by pressing its number key.

**When to use**: when the question shows cards with number badges (1 / 2 / 3).

**Parameters**:
| Name | Type | Description |
|---|---|---|
| `n` | `int` | Card number (1, 2, or 3) |

**Returns**: `"ok: pressed <n>"`.

**Implementation note**: internally just calls `page.keyboard.press(str(n))` — Duolingo maps number keys to card selection natively.

---

### `clear_answer`

```python
async def clear_answer() -> str
```

**Purpose**: remove all words currently placed in the answer area and return them to the word bank.

**When to use**: recovery tool when the agent has placed words in the wrong order or got confused mid-exercise.

**Returns**: `"ok: answer area cleared"`.

**Implementation note**:
- Uses the viewport midpoint (`mid_y = viewport_height * 0.55`) as a heuristic boundary: placed tiles are *above* this line, bank tiles are *below*.
- Clicks any short-text button found above `mid_y`, then rescans. Loops up to 20 times.
- This heuristic works because Duolingo animates placed tiles to the top half of the screen.

---

### `click_word_tile`

```python
async def click_word_tile(word: str) -> str
```

**Purpose**: click a word tile from the **bottom word bank** in sentence-building exercises.

**When to use**: whenever you need to pick a word from the bank to place it into the answer. Do **not** click already-placed words (that would remove them).

**Parameters**:
| Name | Type | Description |
|---|---|---|
| `word` | `str` | Exact text of the word tile (case-insensitive) |

**Returns**: `"ok (N '<word>' remaining in bank)"` — tells the agent how many copies of that tile are still in the bank after clicking. If N = 0, do not call this tool for that word again.

**Implementation note** (most complex tool in the server):

The challenge is that placed tiles and bank tiles can share the same DOM container. The `mid_y` heuristic (viewport height × 0.55) is the only reliable way to tell them apart: bank tiles stay in the bottom half, placed tiles animate to the top half.

Two strategies are tried in order:
1. **Container-scoped search**: look inside known word-bank CSS selectors (`[data-test="word-bank"]`, `[class*="wordBank"]`, etc.), then filter by Y-position.
2. **Y-position fallback**: search all `<button>` elements on the page and click the first one whose center is below `mid_y`.

`_count_remaining_in_bank()` rescans after clicking to report remaining copies, using the same Y-position guard.

Uses `re.compile` for exact-match filtering to avoid selecting `"il"` when you asked for `"i"`.

---

### `type_answer`

```python
async def type_answer(text: str) -> str
```

**Purpose**: clear a text input and type a free-text answer.

**When to use**: translation exercises that show a blank text field instead of a word bank.

**Parameters**:
| Name | Type | Description |
|---|---|---|
| `text` | `str` | The answer to type |

**Returns**: `"ok"` on success, `"error: <message>"` on failure.

**Implementation note**: uses `fill()` instead of `type()`. `fill()` clears the field first and sets its value directly — more reliable than simulating keystrokes. After typing, call `submit_answer()` to confirm.

---

### `submit_answer`

```python
async def submit_answer() -> str
```

**Purpose**: submit the current answer (after word-bank selection or typing).

**When to use**: always call this after `click_word_tile` or `type_answer`.

**Returns**: `"ok: clicked CONTROLLA"` or `"ok: pressed Enter"`.

**Implementation note**: tries the "CONTROLLA" button first (2 s timeout). Falls back to `Enter` if the button is not visible. Two-step fallback makes it resilient to UI layout variations.

---

### `open_chest`

```python
async def open_chest() -> str
```

**Purpose**: open the treasure chest reward on the Duolingo learning path.

**When to use**: when the agent sees a treasure chest on the path. This handles the multi-step animated reward sequence automatically.

**Returns**: `"ok: chest reward claimed after N clicks"` or `"ok: chest sequence done"`.

**Implementation note**: retries up to 5 times. Each iteration:
1. Checks for "AVANTI", "CONGRATULATI", or "CONTINUA" buttons (reward animation frames) and clicks them.
2. If none found, clicks "INIZIA" to start or advance the chest opening.

This loop handles the fact that the chest animation has a variable number of screens.

---

### `skip_audio_exercise`

```python
async def skip_audio_exercise() -> str
```

**Purpose**: skip a listening/audio exercise.

**When to use**: immediately when the agent sees a blue speaker button as the main question. Audio exercises cannot be solved without actual audio playback capability.

**Returns**: `"ok"` on success, `"not_found: <error>"` on failure.

**Implementation note**: clicks the Italian-language "ORA NON POSSO ASCOLTARE" ("I can't listen right now") link that Duolingo provides as a built-in skip for accessibility reasons.

---

### `skip_speaking_exercise`

```python
async def skip_speaking_exercise() -> str
```

**Purpose**: skip a microphone/speaking exercise.

**When to use**: immediately when the agent sees a microphone prompt. Speaking exercises require real audio input.

**Returns**: `"ok"` on success, `"not_found: <error>"` on failure.

**Implementation note**: clicks "ADESSO NON POSSO PARLARE" ("I can't speak right now") — the Duolingo accessibility skip for speaking exercises.

---

## 8. How tools are grouped by responsibility

```
Observation tools          → get_screenshot, get_url, get_aria_labels
Navigation / click tools   → click_text, click_aria_label, press_key
Lesson interaction tools   → click_option_number, clear_answer,
                             click_word_tile, type_answer, submit_answer
Reward tools               → open_chest
Skip / escape tools        → skip_audio_exercise, skip_speaking_exercise
```

A well-designed MCP server groups tools by what they do, not by how they work. The agent reads the docstrings to choose the right tool; clear grouping helps it build mental categories.

---

## 9. Running the server

The server is started automatically by `agent.py` as a subprocess. To run it manually for testing:

```bash
cd python
python mcp_server.py
```

It will wait on stdin for JSON-RPC messages. You can inspect the protocol by piping messages manually, or just let `agent.py` drive it.

---

## 10. Key patterns & lessons learned

| Pattern | Where used | Why |
|---|---|---|
| **Singleton browser** | `get_page()` globals | Avoids re-launching Chrome on every tool call (~1–2 s saved each time) |
| **Persistent context** | `launch_persistent_context(SESSION_DIR)` | Reuses saved login cookies so the agent never needs to authenticate |
| **Automation masking** | `--disable-blink-features`, `webdriver=undefined` | Prevents bot-detection scripts from blocking the session |
| **Graceful fallback** | `submit_answer`, `click_word_tile` | Always have a backup strategy (button + keyboard; container search + Y-position) |
| **Y-position heuristic** | `click_word_tile`, `clear_answer` | When the DOM structure is ambiguous, screen geometry can disambiguate element state |
| **Remaining-count feedback** | `click_word_tile` return value | Giving the agent structured feedback (N remaining) prevents repeated erroneous clicks |
| **Docstrings as instructions** | Every `@mcp.tool()` | The agent reads docstrings verbatim — write them as imperative instructions, not API docs |
| **CMP polling** | `_dismiss_chrome_cmp` | Async banners appear after load — must poll, not just check once |
| **`fill()` over `type()`** | `type_answer` | `fill()` is atomic and clears first; `type()` appends character by character and can leave stale text |
