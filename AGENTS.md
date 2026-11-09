# LazyLingo — Agent Instructions

Autonomous AI agent that completes a Duolingo lesson daily using a custom MCP server + Playwright-controlled Chrome.

## Architecture

```
agent.py  →  mcp_server.py  →  Playwright  →  Chrome (session/)
```

| File | Role |
|---|---|
| `python/agent.py` | Agent loop: autopilot on Duolingo's answer key, LLM for everything else |
| `python/mcp_server.py` | MCP server: parses each screen, exposes start_lesson / get_exercise / answer / … |
| `python/dashboard.py` | SSE live dashboard at `localhost:7700` |
| `python/live_logger.py` | Writes structured events to `agent_live.jsonl` |
| `python/notifier.py` | Discord webhook notifications (silent no-op if unconfigured) |
| `python/scheduler.py` | Daily cron runner via `schedule` library |
| `login.js` / `bot.js` | Node: one-time login helper / session smoke-test |
| `session/` | Persisted Chrome profile — **never delete, never commit** |

## Setup

```bash
# Python
pip install -r python/requirements.txt
playwright install chromium

# Node
npm install

# First-time login (saves session to session/)
npm run login
```

Create `python/.env` from `python/.env.example` and set your provider.

## Run Commands

| Command | Purpose |
|---|---|
| `python python/agent.py` | Run agent once |
| `bash run_agent.sh` | Smart launcher — manages Ollama lifecycle, logs to `agent_logs.txt` |
| `python python/dashboard.py` | Live dashboard at `localhost:7700` |
| `python python/scheduler.py` | Start daily scheduler (runs at `RUN_AT` in scheduler.py) |
| `python python/scheduler.py --now` | Trigger scheduler immediately (test) |
| `npm run bot` | Verify saved session without running the agent |

`run_agent.sh` uses `.venv/bin/python` — create a venv at `.venv/` when setting up locally.

## Key Conventions

- **Duolingo's own answer key drives the answers.** `mcp_server.py` reads the current challenge object from the
  React props of `[data-test="challenge challenge-<type>"]` (fallback: lesson / story / radio JSON captured from the
  network) and returns it as `APP DATA` plus a `SUGGESTED_CALL:` line. Don't add LLM-side guessing for exercise types
  that already have an answer key; extend `_suggest()` in `mcp_server.py` for new challenge types instead.
- **Every action tool returns the next screen.** `answer()` does fill → CHECK → read verdict → CONTINUE → settle, so
  one call per exercise. Screens that need no decision (narration, splash, rewards, streak/quests, `*no-thanks*`
  offers) are auto-advanced in `_settle()`.
- **Use `data-test` selectors, not text.** The UI is Italian and texts change; stable ones are `word-bank`,
  `*-challenge-tap-token`, `challenge-choice`, `challenge-translate-input`, `challenge-text-input`, `player-next`,
  `player-skip`, `blame blame-correct|incorrect`, `stories-player-continue`, `stories-choice`,
  `stories-player-done`, `session-complete-slide`, `skill-path-level-<kind>`, `skill-path-state-active`.
- **Never spend gems.** `_BLOCK_RE` in `mcp_server.py` blocks Legendary, refills, Super/free trial and purchases in
  every click path. Keep it that way when adding tools. Note the sidebar has "INIZIA IL MESE GRATUITO", so never
  match start buttons by the text "INIZIA".
- **MCP tools are the only interface** between the agent and the browser. New browser capabilities go in `mcp_server.py`.
- **`--force-device-scale-factor=1`** in `mcp_server.py` is critical on Retina/HiDPI displays. Do not remove it.
- **Provider config** lives entirely in `python/.env`. Supported: `ollama` | `openai` | `lmstudio` | `openrouter`
  (all through the OpenAI-compatible SDK). `AUTOPILOT`, `LESSONS_PER_RUN`, `MAX_STEPS` are also set there.
- **`session/`** contains the full Chrome profile (cookies, auth tokens). Deleting it requires re-running `npm run login`. Never commit it.
- **`agent_live.jsonl`** is the IPC channel between `agent.py` and `dashboard.py`.

## Providers

Set `PROVIDER` in `python/.env`. Only the matching section needs to be filled in:

```
PROVIDER=ollama          # local, recommended
PROVIDER=openai          # OPENAI_API_KEY required
PROVIDER=lmstudio        # local, streams reasoning tokens
PROVIDER=openrouter      # OPENROUTER_API_KEY required
```

See [README.md](README.md) for the full `.env` reference and Discord notification setup.
