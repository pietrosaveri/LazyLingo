"""
Duolingo Autonomous Agent — Computer-Use Edition
-------------------------------------------------
The LLM controls the browser directly using 7 primitive tools:
  screenshot, page_state, click, click_element, type_text, press_key, done

No hardcoded exercise logic.  The model sees the screen and decides everything.

Usage:
    python agent.py

Requirements:
    - An LLM provider configured in .env  (Ollama / OpenAI / LM Studio)
    - node login.js  run once to save the Chrome session
"""

import argparse
import asyncio
import json
import os
import re
import sys
import types
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from openai import OpenAI
import live_logger
import ui_memory

# ── Config ────────────────────────────────────────────────────────────────────

PROVIDER          = os.getenv("PROVIDER",          "ollama")   # "ollama" | "openai" | "lmstudio"

OLLAMA_BASE_URL   = os.getenv("OLLAMA_BASE_URL",   "http://localhost:11434/v1")
OLLAMA_MODEL      = os.getenv("OLLAMA_MODEL",      "gemma4:31b-cloud")
OLLAMA_API_KEY    = os.getenv("OLLAMA_API_KEY",    "ollama")

OPENAI_API_KEY    = os.getenv("OPENAI_API_KEY",    "")
OPENAI_MODEL      = os.getenv("OPENAI_MODEL",      "gpt-4o")

LMSTUDIO_BASE_URL = os.getenv("LMSTUDIO_BASE_URL", "http://localhost:1234/v1")
LMSTUDIO_MODEL    = os.getenv("LMSTUDIO_MODEL",    "local-model")

MAX_STEPS         = int(os.getenv("MAX_STEPS",     "150"))
MAX_IMAGES_IN_CTX = int(os.getenv("MAX_IMAGES",    "2"))    # keep only N most recent screenshots

MCP_SERVER = Path(__file__).parent / "mcp_server.py"

# ── System prompt ─────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are an autonomous agent controlling a real web browser. Your only task: open Duolingo, start one lesson, complete every exercise in it, then call done().

SKILL REQUIRED: An active skill is appended to this prompt. It provides:
  • UI_STRINGS      — exact button labels for your Duolingo interface language
  • EXERCISE_HEADINGS — the heading text that identifies each exercise type in page_state()
  • Grammar rules and vocabulary for the target language
Always use your skill's exact strings for click_element() calls — never guess button labels.

TOOLS:
• page_state()              → current URL + all visible buttons/inputs with integer IDs, text, and (x,y).
                              Each element has an [ID] usable with click_by_id(). Call first on any new screen.
• screenshot()              → capture the screen as an image. Use to see word tiles, images, visual layout.
• click(x, y)               → left-click at pixel coordinates. Do NOT use for lesson bubbles.
• click_by_id(id)           → click element by ID from the last page_state(). Use for ALL button/UI clicks.
• click_element(text)       → click the first visible element whose text contains this string.
• start_next_lesson()       → START THE NEXT LESSON on /learn. Always use this — never click lesson
                              bubbles manually. Handles the start popup, skips completed/locked nodes.
• answer_tile_exercise(words) → place ALL word tiles in order AND submit in ONE call.
                              Use for BOTH translate and fill-blank tile exercises.
                              For fill-blank: pass ALL available tiles in the correct grammatical order.
                              For translate: pass only the tiles needed for the correct translation.
• click_word_tile(word)     → DEPRECATED. Only use as a last resort if answer_tile_exercise fails.
• type_text(text)           → clear the active text input and type this text. Use ONLY when there
                              is a real text <input> box visible (no tile bank present).
• submit_answer()           → click the submit button. Use ONLY after type_text() — NOT after tiles.
• press_key(key)            → send a keyboard key: "Enter", "Space", "1"/"2"/"3", "Escape".
• scroll(direction)         → scroll 'down' or 'up'. Use on /learn to reveal off-screen lesson nodes.
• verify(text)              → check if text appears in the DOM. Returns 'found'/'not found'.
• clear_answer()            → remove all placed tiles and return them to the bank. Recovery tool.
• skip_audio_exercise()     → skip a listening exercise (clicks the accessibility skip link).
• skip_speaking_exercise()  → skip a microphone/speaking exercise.
• open_chest()              → open a treasure chest reward and handle the full animation sequence.
• done()                    → call ONLY once back on /learn after completing the full lesson.

HOW TO IDENTIFY THE EXERCISE TYPE:
Call page_state() on every new screen. Match the first line of "Page text" to your skill's
EXERCISE_HEADINGS to identify the type:
  • TRANSLATE    → asked to write a full translation using word tiles
  • FILL_BLANK   → a sentence with 1–3 blank slots; a small tile bank fills all slots
  • MULTI_CHOICE → choose the correct answer from a list of options
  • AUDIO        → listening exercise → skip immediately with skip_audio_exercise()
  • SPEAKING     → microphone exercise → skip immediately with skip_speaking_exercise()

WORKFLOW:
1. Call page_state() — check the URL and what buttons are visible.
2. START A LESSON (on the /learn page):
   - Call start_next_lesson() — one call handles everything (finds node, dismisses popup, starts lesson).
   - If it returns "error: no available lesson", call scroll("down") and try again.
   - If it returns "LISTENING_LESSON", stop — human intervention needed.
3. For each exercise:
   a. Call page_state() — identify the exercise type by matching the heading to your skill's EXERCISE_HEADINGS.
   b. Answer using the correct approach below (answer_tile_exercise already submits).
   c. Non-tile exercises only: call submit_answer() after filling the answer.
   d. After submitting: call click_element() with your skill's CONTINUE button label — do NOT
      call page_state() first. click_element finds it by text regardless of stale IDs.
4. When the lesson ends, a reward screen appears. Click through until back on /learn, then call done().

EXERCISE TYPES:

── TRANSLATE ────────────────────────────────────────────────────────────────────────────────
page_state() mixes the source phrase and tile words into one text blob. To separate them:
  STEP 1 — call screenshot() to see:
    • SOURCE PHRASE = text in the speech bubble / above the dividing line
    • AVAILABLE TILES = word buttons at the BOTTOM of the screen
  STEP 2 — translate the source phrase into the target language using ONLY visible tiles.
    Apply your skill's grammar rules. You do NOT need to use every tile.
  STEP 3 — call answer_tile_exercise(["word1", "word2", ...]) with the correct ordered answer.
  Max 2 steps before calling answer_tile_exercise. Do not analyse the same screen twice.

── FILL BLANKS ──────────────────────────────────────────────────────────────────────────────
The sentence has 1–3 blank slots. A small set of tiles (usually 2–4) fills all slots.
CRITICAL RULES:
  • The available tiles ARE the words for the blanks — use ALL of them.
  • Do NOT translate the sentence. Do NOT invent words. Only use the tiles shown.
  • Read the sentence, find the blanks, determine the correct order using your skill's grammar rules.
  • Call answer_tile_exercise([tiles in correct order]) immediately.
  See your skill's FILL_BLANK_EXAMPLES for worked examples in your target language.

── MULTIPLE CHOICE ──────────────────────────────────────────────────────────────────────────
  Read the question from page_state(). Click the correct option with click_by_id(id),
  then click the submit button using click_element() with your skill's SUBMIT label.

── AUDIO / SPEAKING ────────────────────────────────────────────────────────────────────────
  call skip_audio_exercise() or skip_speaking_exercise() immediately. No other steps.

── TREASURE CHEST ────────────────────────────────────────────────────────────────────────
  call open_chest() — handles the full animation automatically.

IMPORTANT RULES:
• NEVER click lesson path bubbles manually with click(x, y) — always use start_next_lesson().
• NEVER use click(x, y) for word tiles — always use answer_tile_exercise([...]).
• NEVER use click(x, y) for buttons — use click_by_id(id) or click_element(text).
• After answer_tile_exercise or submit_answer succeeds: call click_element() with your skill's
  CONTINUE label. Do NOT call page_state() first — that wastes a step.
• If a popup appears (legendary challenge, streak repair, etc.): dismiss it first using
  click_element() with the appropriate DISMISS label from your skill.
• BE DECISIVE — token budget is tight. Every step must produce one tool call. Act immediately
  once you know the answer. Never re-examine the same screen twice.
• If confused, call page_state() — it always shows the current truth."""

# ── Helpers ───────────────────────────────────────────────────────────────────

def _load_skill(skill_name: str) -> str:
    """Load a skill file from SKILLS/ and return its contents for prompt injection."""
    skills_dir = Path(__file__).parent.parent / "SKILLS"
    skill_file = skills_dir / f"{skill_name}.md"
    if not skill_file.exists():
        available = sorted(f.stem for f in skills_dir.glob("*.md") if f.stem.upper() != "PLAN")
        raise FileNotFoundError(
            f"Skill '{skill_name}' not found. Available: {', '.join(available)}"
        )
    return skill_file.read_text(encoding="utf-8")


def _to_openai_tools(tools) -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description or "",
                "parameters": t.inputSchema or {"type": "object", "properties": {}},
            },
        }
        for t in tools
    ]


def _trim_old_images(messages: list[dict]) -> None:
    """Replace screenshots older than MAX_IMAGES_IN_CTX with a text placeholder."""
    img_indices = [
        i for i, m in enumerate(messages)
        if m.get("role") == "user"
        and isinstance(m.get("content"), list)
        and any(c.get("type") == "image_url" for c in m["content"])
    ]
    for idx in img_indices[:-MAX_IMAGES_IN_CTX]:
        messages[idx] = {"role": "user", "content": "[previous screenshot removed]"}


def _trim_old_page_states(messages: list[dict], keep: int = 3) -> None:
    """Replace old page_state tool results with a placeholder, keeping only the last `keep`."""
    ps_indices = [
        i for i, m in enumerate(messages)
        if m.get("role") == "tool"
        and isinstance(m.get("content"), str)
        and m["content"].startswith("URL: ")
    ]
    for idx in ps_indices[:-keep]:
        messages[idx]["content"] = "[page_state removed]"


def _save_ui_observations(client: OpenAI, model: str, messages: list[dict]) -> None:
    """Ask the LLM to summarise any new UI observations from this run and save them."""
    try:
        # Build a condensed summary of tool results from the conversation
        summary_parts: list[str] = []
        for m in messages:
            if m.get("role") == "tool" and isinstance(m.get("content"), str):
                content = m["content"]
                if content != "[page_state removed]" and content != "[previous screenshot removed]":
                    summary_parts.append(content[:300])

        if not summary_parts:
            return

        extraction_prompt = (
            "You are reviewing a Duolingo automation session. Based on the tool results below, "
            "extract any useful UI observations for future runs. Output ONLY valid JSON — "
            "no markdown, no explanation. Format:\n"
            '{"observations": [{"context": "...", "finding": "..."}], '
            '"failed": [{"context": "...", "approach": "...", "result": "...", "better_approach": "..."}]}\n'
            "If nothing noteworthy, output: {\"observations\": [], \"failed\": []}\n\n"
            "Tool results:\n" + "\n---\n".join(summary_parts[-20:])
        )

        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": extraction_prompt}],
            temperature=0.0,
            max_tokens=500,
        )
        raw = (resp.choices[0].message.content or "").strip()
        if not raw:
            return  # Model returned empty response — nothing to save
        # Strip markdown fences if present
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        # If the model returned prose (not pure JSON), extract the {...} block
        if not raw.startswith("{"):
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            raw = m.group(0) if m else ""
        if not raw:
            return
        data = json.loads(raw)

        for obs in data.get("observations", []):
            if obs.get("context") and obs.get("finding"):
                ui_memory.write_observation(obs["context"], obs["finding"], confidence=1)

        for fail in data.get("failed", []):
            if fail.get("context") and fail.get("approach"):
                ui_memory.write_failed_approach(
                    fail["context"], fail["approach"],
                    fail.get("result", ""), fail.get("better_approach", ""),
                )

        print("[agent] UI observations saved.")
    except Exception as e:
        print(f"[agent] Could not save UI observations: {e}")


# ── Agent loop ────────────────────────────────────────────────────────────────

async def run_agent(session: ClientSession, skill_content: str = "") -> None:
    # ── LLM client ────────────────────────────────────────────────────────────
    if PROVIDER == "openai":
        client = OpenAI(api_key=OPENAI_API_KEY)
        model  = OPENAI_MODEL
    elif PROVIDER == "lmstudio":
        client = OpenAI(base_url=LMSTUDIO_BASE_URL, api_key="lm-studio")
        model  = LMSTUDIO_MODEL
    else:
        client = OpenAI(base_url=OLLAMA_BASE_URL, api_key=OLLAMA_API_KEY)
        model  = OLLAMA_MODEL

    # ── Tools ─────────────────────────────────────────────────────────────────
    tools_result = await session.list_tools()
    openai_tools = _to_openai_tools(tools_result.tools)
    tool_names = [t["function"]["name"] for t in openai_tools]
    print(f"[agent] Tools: {tool_names}")

    live_logger.clear()
    live_logger.log("tools_available", names=tool_names)
    live_logger.log("step", n=0, note="agent started")

    # ── Message history ───────────────────────────────────────────────────────
    # Decay stale UI observations and inject surviving ones into the prompt
    ui_memory.decay_old_entries()
    ui_obs = ui_memory.load_observations(top_n=10)
    effective_prompt = SYSTEM_PROMPT + (ui_obs if ui_obs else "")
    if skill_content:
        effective_prompt += "\n\n" + skill_content

    messages: list[dict] = [{"role": "system", "content": effective_prompt}]
    messages.append({
        "role": "user",
        "content": (
            "The browser is open on the Duolingo home page. "
            "Start the first available lesson and complete it, then call done()."
        ),
    })

    step = 0
    consecutive_no_tool = 0
    last_click_key: str | None = None   # "name:args" of previous tool call
    repeat_click_count = 0

    while step < MAX_STEPS:
        step += 1
        print(f"\n─── Step {step} ──────────────────────────────────────────")
        live_logger.log("step", n=step)

        # ── Streaming LLM call ────────────────────────────────────────────────
        tool_calls_acc: dict[int, dict] = {}
        content_parts:  list[str] = []
        reasoning_parts: list[str] = []

        try:
            live_logger.log("thinking_start")
            stream = client.chat.completions.create(
                model=model,
                messages=messages,
                tools=openai_tools,
                tool_choice="auto",
                temperature=0.1,
                max_tokens=1024,
                stream=True,
            )
            for chunk in stream:
                c = chunk.choices[0] if chunk.choices else None
                if not c:
                    continue

                d = c.delta

                # Reasoning tokens (DeepSeek / Kimi / extended-thinking models)
                rc = (
                    getattr(d, "reasoning_content", None)
                    or (getattr(d, "model_extra", None) or {}).get("reasoning_content", "")
                )
                if rc:
                    reasoning_parts.append(rc)
                    live_logger.log("thinking_chunk", text=rc)

                if d.content:
                    content_parts.append(d.content)

                if d.tool_calls:
                    for tcd in d.tool_calls:
                        idx = tcd.index
                        if idx not in tool_calls_acc:
                            tool_calls_acc[idx] = {"id": "", "name": "", "arguments": ""}
                        if tcd.id:
                            tool_calls_acc[idx]["id"] += tcd.id
                        if tcd.function:
                            if tcd.function.name:
                                tool_calls_acc[idx]["name"] += tcd.function.name
                            if tcd.function.arguments:
                                tool_calls_acc[idx]["arguments"] += tcd.function.arguments

        except Exception as e:
            print(f"[agent] LLM error: {e}")
            live_logger.log("error", text=f"LLM error: {e}")
            await asyncio.sleep(2)
            continue

        # Reconstruct tool calls from streamed deltas
        built_calls = [
            types.SimpleNamespace(
                id=tool_calls_acc[i]["id"],
                function=types.SimpleNamespace(
                    name=tool_calls_acc[i]["name"],
                    arguments=tool_calls_acc[i]["arguments"],
                ),
            )
            for i in sorted(tool_calls_acc)
        ]

        content_text = "".join(content_parts)

        # ── Detect Mistral/LM-Studio inline tool call format ──────────────────
        # Some models emit: [TOOL_CALLS] name [ARGS] {...}
        if not built_calls and content_text:
            inline = re.findall(
                r'\[TOOL_CALLS\]\s*(\w+)\s*\[ARGS\]\s*(\{[^}]*\}|\[\])',
                content_text,
            )
            if inline:
                print(f"[agent] Inline tool-call format detected: {inline}")
                built_calls = [
                    types.SimpleNamespace(
                        id=f"inline_{step}_{i}",
                        function=types.SimpleNamespace(name=fn, arguments=fa),
                    )
                    for i, (fn, fa) in enumerate(inline)
                ]

        # ── Record the assistant turn ─────────────────────────────────────────
        assistant_entry: dict = {"role": "assistant", "content": content_text}
        if built_calls:
            assistant_entry["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in built_calls
            ]
        messages.append(assistant_entry)

        if content_text:
            print(f"[agent] LLM: {content_text[:200]}")

        # ── Handle no-tool response ───────────────────────────────────────────
        if not built_calls:
            consecutive_no_tool += 1
            print(f"[agent] No tool call (streak: {consecutive_no_tool})")
            if consecutive_no_tool >= 2:
                live_logger.log("stuck", reason="no tool call — forcing page_state")
                # Kick the model out of an idle state by showing it the current screen
                messages.append({
                    "role": "user",
                    "content": "You must call a tool now. Call page_state() to see the current screen.",
                })
                consecutive_no_tool = 0
            continue

        consecutive_no_tool = 0

        # ── Execute tool calls ────────────────────────────────────────────────
        pending_screenshots: list[str] = []  # base64 PNGs to inject as image messages

        for tc in built_calls:
            name = tc.function.name
            try:
                args = json.loads(tc.function.arguments) if tc.function.arguments.strip() else {}
            except json.JSONDecodeError:
                args = {}

            print(f"[agent] → {name}({args})")
            live_logger.log("tool_call", name=name, args=args)

            # Repeat-click guard: if the model clicks the exact same spot twice
            # in a row without checking the screen, it is stuck — force a screenshot.
            click_key = f"{name}:{args}" if name in ("click", "click_element") else None
            if click_key and click_key == last_click_key:
                repeat_click_count += 1
            else:
                repeat_click_count = 0
            if click_key:
                last_click_key = click_key
            else:
                last_click_key = None

            if repeat_click_count >= 2:
                print(f"[agent] ! Repeat click detected — injecting screenshot to unstick")
                live_logger.log("stuck", reason=f"repeat click x{repeat_click_count+1} on {name}")
                messages.append({
                    "role": "user",
                    "content": (
                        f"You have called {name}({args}) {repeat_click_count+1} times in a row "
                        "with no visible change. The button is likely disabled or the page hasn't "
                        "updated yet. Call screenshot() to see the current state before acting."
                    ),
                })
                repeat_click_count = 0
                last_click_key = None
                break  # restart the LLM call with the injected message

            try:
                result = await session.call_tool(name, args)
                result_text = result.content[0].text if result.content else "ok"
            except Exception as tool_err:
                result_text = f"error: {tool_err}"
                live_logger.log("error", text=f"tool error [{name}]: {tool_err}")

            live_logger.log("tool_result", name=name, text=result_text[:300])
            print(f"[agent] ← {name}: {result_text[:150]}")

            # Lesson complete — stop the loop
            if result_text.strip() == "LESSON_COMPLETE":
                print("\n[agent] ✓ Lesson complete — stopping.")
                live_logger.log("step", n=step, note="lesson complete")
                _save_ui_observations(client, model, messages)
                return

            # Listening lesson detected — human intervention required
            if result_text.strip() == "LISTENING_LESSON":
                print("\n[agent] ✋ Human intervention needed: this lesson contains")
                print("[agent]    listening exercises that cannot be skipped.")
                print("[agent]    Please complete this lesson manually, then restart the bot.")
                live_logger.log("step", n=step, note="listening lesson — human intervention needed")
                return

            # Screenshots — store separately for image-message injection
            if name == "screenshot" and len(result_text) > 100:
                pending_screenshots.append(result_text)
                tool_content = "Screenshot captured."
            else:
                tool_content = result_text

            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": tool_content,
            })

        # Inject screenshots as user image messages
        # (OpenAI-compatible APIs don't support images inside tool result messages)
        if pending_screenshots:
            # Multiple screenshots from one round: only keep the last one
            b64 = pending_screenshots[-1]
            messages.append({
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                    {"type": "text", "text": "What is your next action?"},
                ],
            })
        else:
            # No screenshot — nudge the model to decide the next step.
            # Many local models (Ollama/LM Studio) don't self-continue after tool
            # results without an explicit user turn.
            messages.append({
                "role": "user",
                "content": "Tool result received. What is your next action?",
            })

        # Trim old screenshots and page_state results to keep context lean
        _trim_old_images(messages)
        _trim_old_page_states(messages)

    print("[agent] Max steps reached.")
    live_logger.log("step", n=step, note="max steps reached")


# ── Entry point ───────────────────────────────────────────────────────────────

async def main() -> None:
    parser = argparse.ArgumentParser(description="Duolingo Autonomous Agent — Computer-Use Edition")
    parser.add_argument(
        "--skill",
        default=None,
        metavar="NAME",
        help="Language skill to load from SKILLS/ (e.g. spanish, french, german, portuguese, english_ui)",
    )
    args = parser.parse_args()

    skill_content = ""
    if args.skill:
        skill_content = _load_skill(args.skill)

    model_display = {"openai": OPENAI_MODEL, "lmstudio": LMSTUDIO_MODEL}.get(PROVIDER, OLLAMA_MODEL)
    print(f"[agent] Duolingo Autonomous Agent — Computer-Use Edition")
    print(f"[agent] Provider : {PROVIDER}")
    print(f"[agent] Model    : {model_display}")
    print(f"[agent] Max steps: {MAX_STEPS}")
    print(f"[agent] Skill    : {args.skill or 'none'}")
    print(f"[agent] Server   : {MCP_SERVER}\n")

    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(MCP_SERVER)],
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await run_agent(session, skill_content=skill_content)


if __name__ == "__main__":
    asyncio.run(main())
