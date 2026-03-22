"""
Duolingo Vision Agent
---------------------
Connects to the MCP server, takes a screenshot before every decision,
and asks a local Ollama vision model which tool to call next.

Usage:
    python agent.py

Requirements:
    - Ollama running:  ollama serve
    - Vision model:    ollama pull qwen2.5vl:7b
    - Saved session/   from login.js (run once)
"""

import asyncio
import hashlib
import json
import os
import sys
from collections import deque
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from openai import OpenAI

# ── Config ────────────────────────────────────────────────────────────────────

PROVIDER        = os.getenv("PROVIDER", "ollama")  # "ollama", "openai", or "lmstudio"

# Ollama settings (used when PROVIDER=ollama)
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
OLLAMA_MODEL    = os.getenv("OLLAMA_MODEL",    "kimi-k2.5:cloud")
OLLAMA_API_KEY  = os.getenv("OLLAMA_API_KEY",  "ollama")

# OpenAI settings (used when PROVIDER=openai)
OPENAI_API_KEY  = os.getenv("OPENAI_API_KEY",  "")
OPENAI_MODEL    = os.getenv("OPENAI_MODEL",    "gpt-4o")

# LM Studio settings (used when PROVIDER=lmstudio)
LMSTUDIO_BASE_URL = os.getenv("LMSTUDIO_BASE_URL", "http://localhost:1234/v1")
LMSTUDIO_MODEL    = os.getenv("LMSTUDIO_MODEL",    "local-model")

MAX_STEPS       = 300               # Hard safety limit to prevent infinite loops

MCP_SERVER = Path(__file__).parent / "mcp_server.py"

# ── System prompt ─────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are an autonomous agent completing Duolingo lessons. UI language: Italian. Target language: Spanish.

ALWAYS CHECK FIRST (in order):
1. Popup (CHIUDI / CONGRATULATI button)? → click_text() to dismiss.
2. Audio exercise (speaker buttons as main content)? → skip_audio_exercise().
3. Speaking/mic exercise? → skip_speaking_exercise().
4. Treasure chest on learning path? → open_chest().
5. INIZIA button? → click_text("INIZIA").

ANSWERING: Look at the screen, decide the correct answer, call the right tools.
Key visual rule: word tiles at the bottom = word-bank → use click_word_tile(). Text box visible, no tiles = free text → use type_answer(). A grayed CONTROLLA with tiles present means you must click tiles first — do NOT call type_answer().

BATCH ALL CALLS IN ONE RESPONSE — never one tile at a time:
- Word-bank: decide full sentence, return ALL click_word_tile calls + submit_answer() together.
- Multiple-choice: click_option_number(n) + submit_answer() together.
- Free text: type_answer(text) + submit_answer() together.
- CONTROLLA active: submit_answer(). CONTINUA visible: click_text("CONTINUA").
- Unknown buttons: get_aria_labels() then click_aria_label().

RULES:
- Never call get_screenshot().
- CONTINUA after submit is auto-clicked — do NOT call it yourself.
- Never repeat skip_audio_exercise or skip_speaking_exercise twice in a row.
- XP celebration screen: call get_url(); if /learn → stop.
"""

# ── Helpers ───────────────────────────────────────────────────────────────────

def mcp_tools_to_openai(tools) -> list[dict]:
    """Convert MCP tool list to OpenAI function-calling format."""
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description or "",
                "parameters": t.inputSchema
                    if t.inputSchema
                    else {"type": "object", "properties": {}},
            },
        }
        for t in tools
    ]


def build_vision_message_first(b64_png: str) -> dict:
    """First screenshot of a new exercise — ask the model to analyse, plan, and batch all calls."""
    return {
        "role": "user",
        "content": [
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{b64_png}"},
            },
            {
                "type": "text",
                "text": (
                    "New screen. Identify the exercise type, decide your full answer, "
                    "then return ALL required tool calls for this exercise in this single response. "
                    "Do not wait for intermediate results."
                ),
            },
        ],
    }


def build_vision_message_update(b64_png: str) -> dict:
    """Screen changed mid-exercise — re-evaluate and batch remaining calls."""
    return {
        "role": "user",
        "content": [
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{b64_png}"},
            },
            {
                "type": "text",
                "text": (
                    "Screen updated. Re-evaluate and return ALL remaining tool calls "
                    "for this exercise in this single response."
                ),
            },
        ],
    }


def _is_repeating(d: deque, period: int) -> bool:
    """Detect if the last `period` items repeat the `period` items before them."""
    lst = list(d)
    return len(lst) >= period * 2 and lst[-period:] == lst[-2 * period:-period]


def _strip_historical_images(messages: list[dict]) -> list[dict]:
    """Remove base64 image blobs from all but the most recent user message.

    Old screenshots are redundant once the agent has acted on them — keeping
    them grows the context quadratically and is the primary cause of slowness.
    Text context (what was clicked, tool results) is preserved in full.
    """
    result = []
    for i, msg in enumerate(messages):
        if msg.get("role") == "user" and isinstance(msg.get("content"), list):
            is_last = (i == len(messages) - 1)
            if is_last:
                result.append(msg)
            else:
                # Drop image_url parts; keep text parts as a plain string
                text_parts = [p["text"] for p in msg["content"] if p.get("type") == "text"]
                text = " | ".join(text_parts).strip()
                result.append({"role": "user", "content": text or "[screenshot]"})
        elif msg.get("role") == "tool":
            content = msg.get("content", "")
            # Strip raw base64 image data that ends up in tool results when the
            # model calls get_screenshot manually (shouldn't happen, but belt+braces).
            if isinstance(content, str) and len(content) > 200 and content[:8].replace("+", "").replace("/", "").isalnum():
                msg = {**msg, "content": "[screenshot data omitted]"}
            result.append(msg)
        else:
            result.append(msg)
    return result


def _log_exercise_memory(messages: list[dict]) -> None:
    """Print a compact summary of what the agent remembers about the current exercise."""
    # Count only previous turns (exclude the one just appended for this step)
    prior = messages[:-1]
    if not prior:
        print("[memory] (empty — first turn of this exercise)")
        return

    print(f"[memory] {len(prior)} prior turn(s) in exercise context:")
    for i, m in enumerate(prior):
        role = m.get("role", "?")
        if role == "user":
            content = m.get("content", "")
            if isinstance(content, list):
                # Vision message — show the text part only, not the image blob
                text_parts = [p["text"] for p in content if p.get("type") == "text"]
                summary = " | ".join(text_parts) or "[image only]"
            else:
                summary = str(content)
            print(f"[memory]   [{i}] user: {summary[:120]}")
        elif role == "assistant":
            tool_calls = m.get("tool_calls", [])
            if tool_calls:
                calls = ", ".join(
                    f"{tc['function']['name']}({tc['function']['arguments']})"
                    for tc in tool_calls
                )
                print(f"[memory]   [{i}] assistant → {calls[:160]}")
            else:
                text = (m.get("content") or "")[:120]
                print(f"[memory]   [{i}] assistant: {text}")
        elif role == "tool":
            result = str(m.get("content", ""))[:100]
            print(f"[memory]   [{i}] tool result: {result}")


# ── Agent loop ────────────────────────────────────────────────────────────────

async def run_agent(session: ClientSession) -> None:
    if PROVIDER == "openai":
        client = OpenAI(api_key=OPENAI_API_KEY)
        model  = OPENAI_MODEL
    elif PROVIDER == "lmstudio":
        client = OpenAI(base_url=LMSTUDIO_BASE_URL, api_key="lm-studio")
        model  = LMSTUDIO_MODEL
    else:
        client = OpenAI(base_url=OLLAMA_BASE_URL, api_key=OLLAMA_API_KEY)
        model  = OLLAMA_MODEL

    # Load tools from MCP server and convert to OpenAI format
    tools_result = await session.list_tools()
    # Exclude tools the agent manages internally — the model must never call these
    _agent_internal = {"get_screenshot", "get_url"}
    openai_tools = [
        t for t in mcp_tools_to_openai(tools_result.tools)
        if t["function"]["name"] not in _agent_internal
    ]
    print(f"[agent] {len(openai_tools)} tools loaded: {[t['function']['name'] for t in openai_tools]}")

    step = 0
    consecutive_no_tool = 0
    last_tool_called: str | None = None

    # Word-bank loop detection
    recent_tools: deque[str] = deque(maxlen=8)
    word_bank_ops = 0

    # ── Per-exercise rolling context ──────────────────────────────────────────
    # Accumulates the full conversation for the current exercise (question).
    # Resets to [] when AVANTI or CONTINUA is clicked (new question begins).
    # This lets the model remember its plan and what it has already placed/clicked.
    exercise_messages: list[dict] = []
    last_screenshot_hash: str | None = None  # Detect unchanged screens
    _skip_next_image: bool = False  # True after tile-only ops — no re-screenshot needed

    while step < MAX_STEPS:
        step += 1
        print(f"\n─── Step {step} ───────────────────────────────────────")

        # 1. Take a screenshot — suppressed mid-tile-placement to save tokens & keep focus
        if _skip_next_image and exercise_messages:
            screenshot_flag = "⏭️  SKIPPED (mid tile-placement — no new image)"
            user_msg = {
                "role": "user",
                "content": (
                    "A tile was just placed. "
                    "Return ALL remaining click_word_tile calls for the complete answer, "
                    "then submit_answer — ALL in this ONE response."
                ),
            }
            _skip_next_image = False
        else:
            _skip_next_image = False
            screenshot_result = await session.call_tool("get_screenshot", {})
            b64 = screenshot_result.content[0].text
            current_hash = hashlib.md5(b64.encode()).hexdigest()

            # 2. Build user turn — only send a new image when the screen actually changed
            if current_hash != last_screenshot_hash:
                screenshot_flag = "📸 NEW screenshot"
                if not exercise_messages:
                    user_msg = build_vision_message_first(b64)
                    print("[agent] [new exercise context started]")
                else:
                    user_msg = build_vision_message_update(b64)
                last_screenshot_hash = current_hash
            else:
                screenshot_flag = "♻️  CACHED screenshot (no image sent)"
                user_msg = {
                    "role": "user",
                    "content": "Screen is unchanged. Continue executing your plan — call the next tool.",
                }

        exercise_messages.append(user_msg)

        # Log screenshot status and the memory the agent carries into this step
        print(f"[agent] {screenshot_flag}")
        _log_exercise_memory(exercise_messages)

        # 3. Call the model with the full exercise context.
        # Images are stripped from all but the latest turn — old screenshots
        # waste tokens and are the primary cause of slow inference.
        messages = [{"role": "system", "content": SYSTEM_PROMPT}] + _strip_historical_images(exercise_messages)

        try:
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                tools=openai_tools,
                tool_choice="auto",
                temperature=0.1,
            )
        except Exception as e:
            print(f"[agent] LLM error: {e}")
            exercise_messages.pop()  # Remove uncommitted user message
            await asyncio.sleep(1)
            continue

        msg = response.choices[0].message

        # 4. Record the assistant turn in the exercise history
        assistant_entry: dict = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            assistant_entry["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    },
                }
                for tc in msg.tool_calls
            ]
        exercise_messages.append(assistant_entry)

        # 5a. No tool call — but check for Mistral-style inline format:
        #   [TOOL_CALLS]func_name[ARGS]{...}   (emitted by many LM Studio models)
        if not msg.tool_calls:
            import re as _re
            _content = msg.content or ""
            # Match one or more: [TOOL_CALLS]name[ARGS]{...}
            _inline_calls = _re.findall(
                r'\[TOOL_CALLS\]\s*(\w+)\s*\[ARGS\]\s*(\{[^}]*\}|\[\])',
                _content,
            )
            if _inline_calls:
                print(f"[agent] Detected inline tool-call format (Mistral-style): {_inline_calls}")
                # Synthesise fake tool_calls list so the execution branch below can run
                import types as _types
                _fake_calls = []
                for _idx, (_fn, _fa) in enumerate(_inline_calls):
                    _tc = _types.SimpleNamespace(
                        id=f"inline_{step}_{_idx}",
                        function=_types.SimpleNamespace(name=_fn, arguments=_fa),
                    )
                    _fake_calls.append(_tc)
                msg = _types.SimpleNamespace(
                    content=_content,
                    tool_calls=_fake_calls,
                )
            else:
                print(f"[agent] No tool call. Model says: {_content}")
                consecutive_no_tool += 1
                if consecutive_no_tool >= 3:
                    # Reset exercise context so the model gets a clean fresh look
                    print("[agent] Model stuck — resetting exercise context and retrying")
                    exercise_messages = []
                    last_screenshot_hash = None
                    _skip_next_image = False
                    consecutive_no_tool = 0
                await asyncio.sleep(0.3)
                continue

        consecutive_no_tool = 0

        # 5b. Execute each tool call the model chose
        for tool_call in msg.tool_calls:
            name = tool_call.function.name
            try:
                args = json.loads(tool_call.function.arguments)
            except Exception:
                args = {}

            skip_tools = {"skip_audio_exercise", "skip_speaking_exercise"}
            single_shot_tools = skip_tools | {"click_option_number"}

            # Determine the actual tool to run (override repeating single-shot tools)
            actual_name, actual_args = name, args
            if name in single_shot_tools and last_tool_called == name:
                print(f"[agent] ! Repeat detected for '{name}' — forcing submit_answer instead")
                actual_name, actual_args = "submit_answer", {}

            print(f"[agent] → {actual_name}({actual_args})")
            result = await session.call_tool(actual_name, actual_args)
            result_text = result.content[0].text if result.content else "ok"
            print(f"[agent]   ← {result_text[:200]}")
            last_tool_called = actual_name

            # Track whether to skip the next screenshot (tile-only ops don't need re-analysis)
            _TILE_OPS   = {"click_word_tile", "clear_answer"}
            _RESET_SKIP = {"submit_answer", "click_text", "click_aria_label", "press_key",
                           "type_answer", "click_option_number",
                           "open_chest", "skip_audio_exercise", "skip_speaking_exercise"}
            if actual_name in _TILE_OPS:
                _skip_next_image = True
            elif actual_name in _RESET_SKIP:
                _skip_next_image = False
            # get_aria_labels and similar read-only tools leave the flag unchanged

            # Record tool result in exercise history
            tool_content = result_text
            if actual_name != name:
                tool_content = f"(overridden to submit_answer) {result_text}"
            exercise_messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": tool_content,
            })

            # ── Auto-advance after skip tools ─────────────────────────────────
            # Skipping audio/speaking always requires AVANTI/CONTINUA next.
            # Doing it here avoids an entire LLM round-trip + screenshot call.
            if actual_name in skip_tools and result_text.startswith("ok"):
                await asyncio.sleep(0.4)
                for adv_text in ("CONTINUA", "submit_answer"):
                    if adv_text == "submit_answer":
                        adv_result = await session.call_tool("submit_answer", {})
                    else:
                        adv_result = await session.call_tool("click_text", {"text": adv_text})
                    adv_out = adv_result.content[0].text if adv_result.content else ""
                    print(f"[agent] [auto-advance] {adv_text} ← {adv_out[:100]}")
                    if adv_out.startswith("ok"):
                        last_tool_called = "click_text"
                        exercise_messages = []
                        last_screenshot_hash = None
                        print("[agent] [exercise context reset — new question]")
                        break
            # ─────────────────────────────────────────────────────────────────

            # ── Word-bank loop detection ──────────────────────────────────────
            # Include the word argument for click_word_tile so clicking different
            # words in sequence doesn't look like a repeated pattern.
            _tool_key = (
                f"click_word_tile:{actual_args.get('word', '')}"
                if actual_name == "click_word_tile"
                else actual_name
            )
            recent_tools.append(_tool_key)
            if actual_name == "submit_answer":
                word_bank_ops = 0
            elif actual_name in ("click_word_tile", "clear_answer"):
                word_bank_ops += 1

            word_bank_stuck = (
                word_bank_ops >= 10
                or any(_is_repeating(recent_tools, p) for p in (2, 3, 4))
            )
            if word_bank_stuck and actual_name != "submit_answer":
                print(
                    f"[agent] ! Word-bank loop detected "
                    f"(ops={word_bank_ops}, recent={list(recent_tools)}) "
                    "— forcing submit_answer"
                )
                forced = await session.call_tool("submit_answer", {})
                forced_text = forced.content[0].text if forced.content else "ok"
                print(f"[agent]   ← (forced submit) {forced_text[:200]}")
                last_tool_called = "submit_answer"
                recent_tools.append("submit_answer")
                word_bank_ops = 0
            # ─────────────────────────────────────────────────────────────────

            # ── Auto-advance after submit_answer ──────────────────────────────
            # After CONTROLLA the page always shows CONTINUA (or AVANTI).
            # Try clicking it immediately without a full LLM round-trip.
            # If neither button is found we do NOT reset context — the agent
            # will pick up on the next step normally (safe fallback).
            if actual_name == "submit_answer" and result_text.startswith("ok"):
                await asyncio.sleep(0.4)
                _auto_advanced = False
                for adv_text in ("CONTINUA",):
                    adv_result = await session.call_tool("click_text", {"text": adv_text})
                    adv_out = adv_result.content[0].text if adv_result.content else ""
                    print(f"[agent] [auto-advance] {adv_text} ← {adv_out[:100]}")
                    if adv_out.startswith("ok"):
                        last_tool_called = "click_text"
                        exercise_messages = []
                        last_screenshot_hash = None
                        print("[agent] [exercise context reset — new question]")
                        _auto_advanced = True
                        break
                if not _auto_advanced:
                    print("[agent] [auto-advance] no button found — falling back to agent")
            # ─────────────────────────────────────────────────────────────────

            # Lesson completion check
            if actual_name == "get_url" and "/learn" in result_text and step > 5:
                print("\n[agent] Back on /learn — lesson completed! Stopping.")
                return

            # Reset exercise context when AVANTI or CONTINUA is clicked — new question begins
            _advance_text = actual_args.get("text", "").lower()
            if (
                actual_name == "click_text"
                and "continua" in _advance_text
                and result_text.startswith("ok")
            ):
                exercise_messages = []
                last_screenshot_hash = None
                print("[agent] [exercise context reset — new question]")

            if actual_name in single_shot_tools and result_text.startswith("ok") and actual_name not in skip_tools:
                await asyncio.sleep(0.4)

        # Small pause between steps so the page can animate/settle
        await asyncio.sleep(0.15)

    print(f"\n[agent] Reached max steps ({MAX_STEPS}). Stopping.")


# ── Entry point ───────────────────────────────────────────────────────────────

async def main() -> None:
    print(f"[agent] Duolingo Vision Agent")
    print(f"[agent] Provider: {PROVIDER}")
    _model_display = {"openai": OPENAI_MODEL, "lmstudio": LMSTUDIO_MODEL}.get(PROVIDER, OLLAMA_MODEL)
    print(f"[agent] Model   : {_model_display}")
    print(f"[agent] Server  : {MCP_SERVER}\n")

    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(MCP_SERVER)],
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await run_agent(session)


if __name__ == "__main__":
    asyncio.run(main())
