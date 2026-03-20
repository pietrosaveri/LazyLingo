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

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from openai import OpenAI

# ── Config ────────────────────────────────────────────────────────────────────

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
OLLAMA_MODEL    = os.getenv("OLLAMA_MODEL",    "qwen3.5:latest")
OLLAMA_API_KEY  = os.getenv("OLLAMA_API_KEY",  "ollama")
MAX_STEPS       = 150               # Hard safety limit to prevent infinite loops

MCP_SERVER = Path(__file__).parent / "mcp_server.py"

# ── System prompt ─────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are an autonomous agent playing Duolingo.
The interface is in Italian. You are completing Spanish lessons.

STRICT DECISION FLOW — check in this exact order every step:

1. POPUP visible (CHIUDI or CONGRATULATI button)?
   → call click_text with "CHIUDI" or "CONGRATULATI"

2. TREASURE CHEST visible on the path?
   → call open_chest()

3. INIZIA button visible?
   → call click_text with "INIZIA"

4. AUDIO EXERCISE — blue speaker icon buttons are the main content?
   → call skip_audio_exercise() immediately. Never attempt audio.

5. SPEAKING EXERCISE — microphone prompt or 'ADESSO POSSO PARLARE' button visible?
   → call skip_speaking_exercise() immediately. Never attempt speaking.

6. MULTIPLE CHOICE with numbered cards (1, 2, 3)?
   → call click_option_number(n) with the correct answer number.
   → IMPORTANT: if the card is already highlighted with a blue/green border, it is ALREADY selected — do NOT click again, call submit_answer() instead.

7. WORD BANK — tiles at the bottom to build a sentence?
   → Decide the FULL correct sentence BEFORE touching any tile.
   → call click_word_tile for each word IN ORDER, then call submit_answer.
   → click_word_tile returns "ok (N 'word' remaining in bank)".
     - N > 0 means that word still has copies in the bank — you may click it again if your sentence needs another copy.
     - N = 0 means all copies are placed — do NOT call click_word_tile for that word again.
   → IMPORTANT: click_word_tile only picks from the bottom bank — it will NOT touch already-placed words.
     Clicking a word that is already in the answer area would REMOVE it — the tool prevents this, but do not try.
   → If you placed words in the wrong order, call clear_answer() ONCE to reset, then re-place ALL words in the correct order, then call submit_answer immediately.
   → NEVER call clear_answer more than once between submits.
   → After placing the last word (N = 0 for all needed words), the very next call MUST be submit_answer.

7b. "SELEZIONA LA PAROLA ESATTA" — fill-in-the-blank with 2-3 word options at the bottom?
   → First check: is the blank already filled? (i.e. a word already appears inside the blank slot in the sentence)
     → YES: the word is placed, do NOT click any tile — call submit_answer() immediately.
     → NO: pick the correct word and call click_word_tile, then call submit_answer.

8. TEXT INPUT — a blank text field to type into?
   → call type_answer with the correct translation, then call submit_answer.

9. CONTROLLA button visible?
   → call submit_answer()

10. AVANTI or CONTINUA button visible?
    → call click_text with "AVANTI" or "CONTINUA" (whichever is shown)

11. Only icons, no text buttons?
    → call get_aria_labels() to discover clickable elements, then click_aria_label.

RULES:
- A screenshot of the current screen is provided automatically at each step — do NOT call get_screenshot(). Focus directly on the correct action.
- You have conversation history covering the current exercise. Use it to know what you have already done and avoid repeating work.
- Dismiss ALL popups immediately before doing anything else.
- ALWAYS skip audio and speaking exercises — never attempt them.
- After skip_audio_exercise or skip_speaking_exercise succeeds, the NEXT action must be click_text("AVANTI") or click_text("CONTINUA") or submit_answer() — never call a skip tool twice in a row.
- After click_option_number succeeds, the NEXT action must be submit_answer() — a highlighted card means selection is done, never click an option twice.
- After all word tiles are placed, call submit_answer() — never click the same tile twice.
- For word bank: figure out the correct Spanish/Italian translation before clicking tiles.
- After submitting an answer you will see AVANTI or CONTINUA (correct) or a red correction — always click whichever advance button is shown to continue.
- When the lesson ends (XP celebration screen appears), call get_url(). If URL contains /learn, the task is complete — stop.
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
    """First screenshot of a new exercise — ask the model to analyse and plan."""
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
                    "then call the correct tool to begin."
                ),
            },
        ],
    }


def build_vision_message_update(b64_png: str) -> dict:
    """Screen changed mid-exercise — continue executing the plan."""
    return {
        "role": "user",
        "content": [
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{b64_png}"},
            },
            {
                "type": "text",
                "text": "Screen updated. Continue executing your plan — call the next tool.",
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
    ollama = OpenAI(base_url=OLLAMA_BASE_URL, api_key=OLLAMA_API_KEY)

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

    while step < MAX_STEPS:
        step += 1
        print(f"\n─── Step {step} ───────────────────────────────────────")

        # 1. Take a screenshot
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
            # Screen unchanged — skip the image to save tokens & avoid re-solving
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
            response = ollama.chat.completions.create(
                model=OLLAMA_MODEL,
                messages=messages,
                tools=openai_tools,
                tool_choice="auto",
                temperature=0.1,
            )
        except Exception as e:
            print(f"[agent] Ollama error: {e}")
            exercise_messages.pop()  # Remove uncommitted user message
            await asyncio.sleep(2)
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

        # 5a. No tool call
        if not msg.tool_calls:
            print(f"[agent] No tool call. Model says: {msg.content}")
            consecutive_no_tool += 1
            if consecutive_no_tool >= 3:
                print("[agent] Model stuck — 3 steps without tool calls. Stopping.")
                break
            await asyncio.sleep(1)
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

            # Record tool result in exercise history
            tool_content = result_text
            if actual_name != name:
                tool_content = f"(overridden to submit_answer) {result_text}"
            exercise_messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": tool_content,
            })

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

            # Lesson completion check
            if actual_name == "get_url" and "/learn" in result_text and step > 5:
                print("\n[agent] Back on /learn — lesson completed! Stopping.")
                return

            # Reset exercise context when AVANTI or CONTINUA is clicked — new question begins
            _advance_text = actual_args.get("text", "").lower()
            if (
                actual_name == "click_text"
                and ("avanti" in _advance_text or "continua" in _advance_text)
                and result_text.startswith("ok")
            ):
                exercise_messages = []
                last_screenshot_hash = None
                print("[agent] [exercise context reset — new question]")

            if actual_name in single_shot_tools and result_text.startswith("ok"):
                await asyncio.sleep(1.5)

        # Small pause between steps so the page can animate/settle
        await asyncio.sleep(0.8)

    print(f"\n[agent] Reached max steps ({MAX_STEPS}). Stopping.")


# ── Entry point ───────────────────────────────────────────────────────────────

async def main() -> None:
    print(f"[agent] Duolingo Vision Agent")
    print(f"[agent] Model : {OLLAMA_MODEL}")
    print(f"[agent] Server: {MCP_SERVER}\n")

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
