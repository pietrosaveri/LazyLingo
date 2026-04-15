<p align="center">
  <img src="imgs/LazyLingoLogo.png" alt="LazyLingo Logo" width="320"/>
</p>

<h1 align="center">LazyLingo</h1>
<h3 align="center">An autonomous AI agent that does your Duolingo for you. Every. Single. Day.</h3>



---

> *"You didn't miss a day. You just delegated."*

LazyLingo is a **fully autonomous AI agent** that fires up a real Chrome browser, navigates to Duolingo, and solves your daily lesson — no hardcoded logic, no brittle CSS selectors, no hand-holding. The agent **sees the screen**, **thinks**, and **acts** using a custom **MCP (Model Context Protocol) server** as its hands.

It works with any provider: Ollama, OpenAI, LM Studio, or OpenRouter — just set `PROVIDER` in your `.env`.

---

## ✨ Features

- **Fully autonomous AI agent** — the LLM decides every click, every typed word, every submitted answer by looking at live screenshots and DOM state
- **Custom MCP server** — a purpose-built [Model Context Protocol](https://modelcontextprotocol.io) server exposes browser primitives as tools the AI can call natively
- **Live dashboard** — watch the agent's reasoning, tool calls, and actions stream in real-time at `localhost:7700`
- **Discord notifications** — get a message in your phone the moment a lesson finishes, fails, or needs your attention
- **Anti-detection** — persistent Chrome session (no re-login), stealth flags to bypass automation detection
- **Provider-agnostic** — plug in Ollama (local), OpenAI, LM Studio, or OpenRouter via `.env`

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────┐
│                     agent.py                        │
│   ┌─────────────────────────────────────────────┐   │
│   │        LLM (any supported provider)         │   │
│   │   sees screenshot → reasons → calls tool    │   │
│   └──────────────────┬──────────────────────────┘   │
│                      │ MCP tool calls               │
│   ┌──────────────────▼──────────────────────────┐   │
│   │              mcp_server.py                  │   │
│   │     screenshot · click · type · scroll      │   │
│   │     start_next_lesson · answer_tiles · …    │   │
│   └──────────────────┬──────────────────────────┘   │
│                      │ Playwright                   │
└──────────────────────┼──────────────────────────────┘
                       ▼
              Real Chrome Browser
                  (Duolingo.com)
```

The agent loop:

1. **Observe** — call `screenshot()` / `page_state()` to see what's on screen
2. **Reason** — the LLM thinks about which exercise type it's facing
3. **Act** — call an MCP tool (`answer_tile_exercise`, `type_text`, `click_by_id`, …)
4. **Verify** — confirm the UI updated before moving on
5. **Repeat** — until `done()` is called after the lesson completes

Zero hardcoded exercise logic. The intelligence lives entirely in the model.

---

## 🚀 Quick Start

### Prerequisites

- Python 3.11+
- Node.js 18+
- Chrome installed
- An LLM provider (Ollama for local runs, or an API key for OpenAI / OpenRouter)

### 1. Install dependencies

```bash
# Python side (agent + MCP server)
pip install -r python/requirements.txt
playwright install chromium

# Node side (session login helper)
npm install
```

### 2. Configure your provider

Copy `python/.env.example` to `python/.env` and fill in the values for your chosen provider:

```env
# Choose your provider: ollama | openai | lmstudio | openrouter
PROVIDER=ollama

# Ollama (local — recommended)
OLLAMA_MODEL=gemma3:27b
OLLAMA_BASE_URL=http://localhost:11434/v1

# OpenAI
# PROVIDER=openai
# OPENAI_API_KEY=sk-...
# OPENAI_MODEL=gpt-4o

# LM Studio
# PROVIDER=lmstudio
# LMSTUDIO_BASE_URL=http://localhost:1234/v1
# LMSTUDIO_MODEL=your-local-model

# OpenRouter
# PROVIDER=openrouter
# OPENROUTER_API_KEY=sk-or-...
# OPENROUTER_MODEL=google/gemma-3-27b-it
```

All four providers are supported out of the box. Only the section matching your `PROVIDER` value needs to be filled in. See `python/.env.example` for the full list of available options, including headless mode and Discord notifications.

### 3. Log in once (saves your session)

```bash
npm run login
```

This opens a real Chrome window pointed at Duolingo. Sign in manually (including Google OAuth if needed). Once you close the browser, the entire session — cookies, local storage, auth tokens — is saved to `session/`. The agent will reuse this profile on every future run, so you never have to log in again.

### 4. Test the browser setup (optional)

```bash
npm run bot
```

This runs `bot.js`, a minimal Playwright script that opens your saved session and navigates to Duolingo. Use it to verify the session was saved correctly and that the browser launches as expected before running the full agent.

### 5. Run the agent

```bash
python python/agent.py
```

### 6. Watch the live dashboard (optional)

Open a second terminal and launch the dashboard:

```bash
python python/dashboard.py
```

Then open [http://localhost:7700](http://localhost:7700) to watch the agent's tool calls and actions stream live.

> **Note:** The dashboard works with all providers, but shows the richest output when using **LM Studio** — because LM Studio streams the model's internal reasoning tokens in real time, so you can watch the agent think step-by-step before it acts.

---

## 🔔 Discord Notifications

LazyLingo can send you a Discord message after every run — so you know the owl was handled without having to check the terminal yourself.

Set `DISCORD_WEBHOOK_URL` in your `python/.env` to enable it. All other notification behaviour is automatic.

### Setting up a webhook

1. Open the Discord channel you want notifications in
2. Go to **Edit Channel → Integrations → Webhooks → New Webhook**
3. Copy the webhook URL and paste it in your `.env`:

```env
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/YOUR_ID/YOUR_TOKEN
```

That's it. No bot token, no OAuth, no server permissions needed.

### What gets sent

Every notification arrives as a Discord embed with a colour and timestamp.

| Event | Colour | When it fires |
|---|---|---|
| Session started | Blue | The agent launches and the browser opens |
| Lesson completed | Green | `done()` is called — streak is safe |
| Human intervention needed | Yellow | An audio/speaking exercise couldn't be skipped automatically |
| Max steps reached | Red | The agent hit the safety cap without finishing the lesson |
| Agent crashed | Red | An unhandled exception terminated the run |

The yellow and red notifications are the ones that matter — they mean something went wrong and the streak may be at risk. With notifications enabled, you're the one keeping an eye on the owl.

If `DISCORD_WEBHOOK_URL` is empty or not set, the notifier is a silent no-op — nothing breaks, nothing is sent.

---

## ⚡ Shortcut

### `run_agent.sh` — the smart launcher

Instead of running `python python/agent.py` directly, you can use `run_agent.sh` as a wrapper that handles the full Ollama lifecycle for you:

```bash
bash run_agent.sh
```

What it does:

1. **Checks whether Ollama is already running** — if not, it starts `ollama serve` in the background and waits for it to initialise.
2. **Clears `agent_logs.txt`** before each run, then pipes all agent output into it unbuffered so you can follow the session live in a second terminal:
   ```bash
   tail -f agent_logs.txt
   ```
3. **Runs `python/agent.py`** and captures its exit code.
4. **Stops Ollama when the agent finishes** — but only if the script was the one that started it, so it never kills an Ollama instance you were already using.

### Reading `agent_logs.txt`

`agent_logs.txt` is overwritten on every run. Each entry shows the step number, the MCP tool the agent called, its arguments, and the result the server returned:

```
[agent] → page_state({})
[agent] ← page_state: URL: https://www.duolingo.com/lesson
  Page text: Scrivi in spagnolo ...

[agent] → answer_tile_exercise({"words": ["Me", "baño", "antes", "de", "la", "cena"]})
[agent] ← answer_tile_exercise: ok: 'Me'
  ok: 'baño'
  ...
  submitted (CONTROLLA)
```

This is your ground truth for debugging — if the agent makes a wrong move, the log tells you exactly which tool call caused it.

> **Tip — headless mode:** Set `HEADLESS=true` in `python/.env` to run Chrome invisibly in the background. This is ideal for scheduled or unattended runs. Leave it as `false` (the default) to watch the agent control the browser in real time — useful during setup and debugging.

### One-click macOS Shortcut

If you want to trigger the agent from anywhere on your Mac — Spotlight, the menu bar, or even your phone via iCloud — wrap `run_agent.sh` in a macOS Shortcut:

<p align="center">
  <img src="imgs/shortcut.png" alt="LazyLingo shortcut in the Shortcuts app" width="640"/>
</p>

1. Open the **Shortcuts** app and click **+** to create a new shortcut.
2. Search for **Run Shell Script** in the action library and drag it in.
3. Set the command to the absolute path of the script:
   ```
   bash /path/to/LazyLingo/run_agent.sh
   ```
4. Set **Shell** to `zsh`, **Input** to `None`, and **Pass Input** to `to stdin`.
5. Name the shortcut (e.g. *LazyLingo*) and optionally pin it to the **Menu Bar** for one-click access.

<p align="center">
  <img src="imgs/shortcut_detail.png" alt="LazyLingo shortcut detail" width="640"/>
</p>

Once created, triggering the shortcut is equivalent to running `bash run_agent.sh` in a terminal — Ollama starts if needed, the agent runs, and everything is logged to `agent_logs.txt`.

---

## 🔌 The MCP Server

`mcp_server.py` is a [FastMCP](https://github.com/jlowin/fastmcp) server that exposes a browser as a set of AI-callable tools. The agent connects to it via stdio — exactly how Cursor, Claude Desktop, and other MCP-compatible clients do.

| Tool | What it does |
|------|--------------|
| `screenshot()` | Capture the current screen as a base64-encoded PNG |
| `page_state()` | Return all visible UI elements with integer IDs and coordinates |
| `click_by_id(element_id)` | Click a UI element by its ID from the last `page_state()` call |
| `click(x, y)` | Click at absolute screen coordinates |
| `click_element(text)` | Click the first visible element matching the given text |
| `start_next_lesson()` | Intelligently start the next available lesson on `/learn` |
| `answer_tile_exercise(words)` | Place word tiles in order and submit in one atomic call |
| `click_word_tile(word)` | Click a single word tile from the bottom word bank |
| `clear_answer()` | Remove all placed tiles and return them to the word bank |
| `type_text(text)` | Clear the active input field and type the given text |
| `press_key(key)` | Send a keyboard key press (e.g. `Enter`, `Space`, `Escape`) |
| `submit_answer()` | Click CONTROLLA / CHECK (falls back to Enter) |
| `skip_audio_exercise()` | Skip a listening exercise |
| `skip_speaking_exercise()` | Skip a microphone exercise |
| `open_chest()` | Handle the treasure chest reward sequence on the learning path |
| `scroll(direction, pixels)` | Scroll the page up or down |
| `verify(expected_text)` | Assert that a given text string appears in the DOM |
| `done()` | Signal lesson completion and close the browser |

The MCP server is **reusable** — you can point any MCP-compatible agent at it to automate any website, not just Duolingo.

---

## ⚙️ Configuration

All configuration is done via `python/.env`. See `python/.env.example` for the full reference.

| Variable | Default | Description |
|---|---|---|
| `PROVIDER` | `ollama` | LLM provider: `ollama`, `openai`, `lmstudio`, `openrouter` |
| `HEADLESS` | `false` | Run Chrome headlessly (`true`/`false`). Set to `true` for unattended/scheduled runs (no visible browser window). Set to `false` to watch the agent control the browser live — useful for setup and debugging. |
| `SCREENSHOT_SETTLE_SECONDS` | `2.0` | Wait time after navigation before taking a screenshot |
| `DISCORD_WEBHOOK_URL` | _(empty)_ | Discord webhook for lesson outcome notifications |

---

## 🧪 Tech Stack

| Layer | Technology |
|---|---|
| Browser automation | [Playwright](https://playwright.dev) |
| Agent protocol | [Model Context Protocol (MCP)](https://modelcontextprotocol.io) |
| MCP server framework | [FastMCP](https://github.com/jlowin/fastmcp) |
| LLM inference | Ollama / OpenAI / LM Studio / OpenRouter |
| Live dashboard | Python stdlib HTTP + SSE |


---

## 🟡 Status

Lessons are currently run **manually** by triggering the agent directly. I'm actively looking for the best free LLM provider to enable fully automated daily runs via the scheduler — contributions and suggestions welcome.
