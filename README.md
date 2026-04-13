<p align="center">
  <img src="LazyLingoLogo.png" alt="LazyLingo Logo" width="320"/>
</p>

<h1 align="center">🦉 LazyLingo</h1>
<h3 align="center">An autonomous AI agent that does your Duolingo for you. Every. Single. Day.</h3>

<p align="center">
  <img src="https://img.shields.io/badge/powered%20by-MCP-blueviolet?style=for-the-badge"/>
  <img src="https://img.shields.io/badge/AI%20agent-computer%20use-ff69b4?style=for-the-badge"/>
  <img src="https://img.shields.io/badge/streak-never%20broken-58cc02?style=for-the-badge"/>
  <img src="https://img.shields.io/badge/duolingo%20owl-controlled-orange?style=for-the-badge"/>
</p>

---

> *"You didn't miss a day. You just delegated."*

LazyLingo is a **fully autonomous AI agent** that fires up a real Chrome browser, navigates to Duolingo, and solves your daily lesson — no hardcoded logic, no brittle CSS selectors, no hand-holding. The agent **sees the screen**, **thinks**, and **acts** using a custom **MCP (Model Context Protocol) server** as its hands. It works with Ollama, OpenAI, or LM Studio out of the box.

Control the owl. Don't let the owl control you.

---

## ✨ Features

- 🤖 **Fully autonomous AI agent** — the LLM decides every click, every typed word, every submitted answer by looking at live screenshots and DOM state
- 🔌 **Custom MCP server** — a purpose-built [Model Context Protocol](https://modelcontextprotocol.io) server exposes browser primitives as tools the AI can call natively
- 🧠 **UI memory** — the agent learns where buttons live and reuses that knowledge across runs, getting faster over time
- 📅 **Daily scheduler** — configure it once, forget about it; lessons run automatically at your preferred time every morning
- 📡 **Live dashboard** — watch the agent's reasoning, tool calls, and actions stream in real-time at `localhost:7700`
- 🕵️ **Anti-detection** — persistent Chrome session (no re-login), stealth flags to bypass automation detection
- 🔄 **Provider-agnostic** — plug in Ollama (local!), OpenAI GPT-4o, or any LM Studio model via `.env`

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────┐
│                    scheduler.py                     │
│          (cron-style daily trigger @ 08:00)         │
└────────────────────┬────────────────────────────────┘
                     │ spawns
                     ▼
┌─────────────────────────────────────────────────────┐
│                     agent.py                        │
│   ┌─────────────────────────────────────────────┐   │
│   │           LLM (Ollama / GPT-4o)             │   │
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
              🌐 Real Chrome Browser
                  (Duolingo.com)
```

The agent loop is beautifully simple:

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
- An LLM provider (Ollama recommended for local runs, or OpenAI API key)

### 1. Install dependencies

```bash
# Python side (agent + MCP server)
pip install -r python/requirements.txt
playwright install chromium

# Node side (session login helper)
npm install
```

### 2. Configure your provider

Create `python/.env`:

```env
# Choose your provider: ollama | openai | lmstudio
PROVIDER=ollama

# Ollama (local — recommended)
OLLAMA_MODEL=gemma4:31b-cloud
OLLAMA_BASE_URL=http://localhost:11434/v1

# OpenAI
# PROVIDER=openai
# OPENAI_API_KEY=sk-...
# OPENAI_MODEL=gpt-4o

# LM Studio
# PROVIDER=lmstudio
# LMSTUDIO_BASE_URL=http://localhost:1234/v1
# LMSTUDIO_MODEL=your-local-model
```

### 3. Login once (saves your session)

```bash
node login.js
```

Log in manually in the browser that opens. Your session is saved to `session/` — you'll never need to log in again.

### 4. Run the agent

```bash
# Run once right now
python python/scheduler.py --now

# Or start the daily scheduler (runs every day at 08:00)
python python/scheduler.py
```

### 5. Watch the magic (optional)

Open a second terminal and launch the live dashboard:

```bash
python python/dashboard.py
```

Then open [http://localhost:7700](http://localhost:7700) to watch the agent's thoughts and tool calls stream live.

---

## 🔌 The MCP Server

`mcp_server.py` is a [FastMCP](https://github.com/jlowin/fastmcp) server that exposes a browser as a set of AI-callable tools. The agent connects to it via stdio — exactly how Cursor, Claude Desktop, and other MCP-compatible clients do.

| Tool | What it does |
|------|--------------|
| `screenshot()` | Capture the current screen as an image |
| `page_state()` | Return all visible UI elements with integer IDs and coordinates |
| `click_by_id(id)` | Click a UI element by its ID from the last `page_state()` |
| `start_next_lesson()` | Intelligently start the next available lesson |
| `answer_tile_exercise(words)` | Place word tiles in order **and** submit in one atomic call |
| `type_text(text)` | Type into the active input field |
| `submit_answer()` | Click CONTROLLA / CHECK |
| `skip_audio_exercise()` | Skip listening exercises |
| `skip_speaking_exercise()` | Skip microphone exercises |
| `scroll(direction)` | Scroll the page up or down |
| `verify(text)` | Assert text appears in the DOM |
| `done()` | Signal lesson completion |

The MCP server is **reusable** — you can point any MCP-compatible agent at it to automate any website, not just Duolingo.

---

## 📁 Project Structure

```
LazyLingo/
├── bot.js              # Simple Playwright entrypoint (for manual testing)
├── login.js            # One-time session saver
├── package.json
├── session/            # Persistent Chrome profile (gitignored)
└── python/
    ├── agent.py        # Autonomous AI agent loop
    ├── mcp_server.py   # Custom MCP server (browser tools)
    ├── scheduler.py    # Daily cron-style runner
    ├── dashboard.py    # Live monitoring dashboard (localhost:7700)
    ├── live_logger.py  # Streams agent events to the dashboard
    ├── ui_memory.py    # Caches UI element positions across runs
    └── requirements.txt
```

---

## ⚙️ Configuration

| Variable | Default | Description |
|---|---|---|
| `PROVIDER` | `ollama` | LLM provider: `ollama`, `openai`, `lmstudio` |
| `OLLAMA_MODEL` | `gemma4:31b-cloud` | Ollama model tag |
| `OPENAI_MODEL` | `gpt-4o` | OpenAI model |
| `MAX_STEPS` | `150` | Max agent actions per session (safety cap) |
| `MAX_IMAGES` | `2` | Screenshots kept in context window |
| `HEADLESS` | `false` | Run Chrome headlessly (`true`/`false`) |

---

## 🧪 Tech Stack

| Layer | Technology |
|---|---|
| Browser automation | [Playwright](https://playwright.dev) |
| Agent protocol | [Model Context Protocol (MCP)](https://modelcontextprotocol.io) |
| MCP server framework | [FastMCP](https://github.com/jlowin/fastmcp) |
| LLM inference | Ollama / OpenAI / LM Studio |
| Scheduler | [schedule](https://github.com/dbader/schedule) |
| Live dashboard | Python stdlib HTTP + SSE |

---

## 🤝 Contributing

PRs welcome! Some ideas if you want to contribute:

- Support for more Duolingo exercise types
- macOS / Windows background service wrappers (launchd / Task Scheduler)
- Streak recovery mode
- Multi-account support
- Docker container for fully headless cloud runs

---

## ⚠️ Disclaimer

This project is for educational purposes — demonstrating autonomous AI agents with MCP. Using bots may violate Duolingo's Terms of Service. Use responsibly. The owl is watching... or are you?

---
