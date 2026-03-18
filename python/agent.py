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
import json
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from openai import OpenAI

# ── Config ────────────────────────────────────────────────────────────────────

OLLAMA_BASE_URL = "http://localhost:11434/v1"
OLLAMA_MODEL    = "kimi-k2.5:cloud"   # Change to qwen2.5vl:32b for better accuracy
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
   → call click_word_tile for each word IN ORDER, then call submit_answer.
   → IMPORTANT: click_word_tile only picks from the bottom bank — it will NOT deselect placed words.
   → If there are duplicate words (e.g. two 'i'), just call click_word_tile('i') twice — it handles it.
   → If you placed words in the wrong order, call clear_answer() to reset and start over.

7b. "SELEZIONA LA PAROLA ESATTA" — fill-in-the-blank with 2-3 word options at the bottom?
   → First check: is the blank already filled? (i.e. a word already appears inside the blank slot in the sentence)
     → YES: the word is placed, do NOT click any tile — call submit_answer() immediately.
     → NO: pick the correct word and call click_word_tile, then call submit_answer.

8. TEXT INPUT — a blank text field to type into?
   → call type_answer with the correct translation, then call submit_answer.

9. CONTROLLA button visible?
   → call submit_answer()

10. AVANTI button visible?
    → call click_text with "AVANTI"

11. Only icons, no text buttons?
    → call get_aria_labels() to discover clickable elements, then click_aria_label.

RULES:
- You MUST call get_screenshot() as the very first action of every step.
- Dismiss ALL popups immediately before doing anything else.
- ALWAYS skip audio and speaking exercises — never attempt them.
- After skip_audio_exercise or skip_speaking_exercise succeeds, the NEXT action must be click_text("AVANTI") or submit_answer() — never call a skip tool twice in a row.
- After click_option_number succeeds, the NEXT action must be submit_answer() — a highlighted card means selection is done, never click an option twice.
- After all word tiles are placed, call submit_answer() — never click the same tile twice.
- For word bank: figure out the correct Spanish/Italian translation before clicking tiles.
- After submitting an answer you will see AVANTI (correct) or a red correction — always click AVANTI to continue.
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


def build_vision_message(b64_png: str) -> dict:
    """Build a user message containing the screenshot for the vision model."""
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
                    "This is the current Duolingo screen. "
                    "Follow the decision flow and call the correct tool for this screen."
                ),
            },
        ],
    }


# ── Agent loop ────────────────────────────────────────────────────────────────

async def run_agent(session: ClientSession) -> None:
    ollama = OpenAI(base_url=OLLAMA_BASE_URL, api_key="ollama")

    # Load tools from MCP server and convert to OpenAI format
    tools_result = await session.list_tools()
    openai_tools = mcp_tools_to_openai(tools_result.tools)
    print(f"[agent] {len(openai_tools)} tools loaded: {[t['function']['name'] for t in openai_tools]}")

    step = 0
    consecutive_no_tool = 0  # Track if model keeps refusing to call tools
    last_tool_called: str | None = None  # Track last tool to detect stuck skip loops

    while step < MAX_STEPS:
        step += 1
        print(f"\n─── Step {step} ───────────────────────────────────────")

        # 1. Always take a fresh screenshot first
        screenshot_result = await session.call_tool("get_screenshot", {})
        b64 = screenshot_result.content[0].text

        # 2. Ask Ollama what to do (fresh context each step — keeps local models focused)
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            build_vision_message(b64),
        ]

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
            await asyncio.sleep(2)
            continue

        msg = response.choices[0].message

        # 3a. Model returned no tool call
        if not msg.tool_calls:
            print(f"[agent] No tool call. Model says: {msg.content}")
            consecutive_no_tool += 1
            if consecutive_no_tool >= 3:
                print("[agent] Model stuck — 3 steps without tool calls. Stopping.")
                break
            await asyncio.sleep(1)
            continue

        consecutive_no_tool = 0

        # 3b. Execute each tool call the model chose
        for tool_call in msg.tool_calls:
            name = tool_call.function.name
            try:
                args = json.loads(tool_call.function.arguments)
            except Exception:
                args = {}

            skip_tools = {"skip_audio_exercise", "skip_speaking_exercise"}
            # These tools should never be called twice in a row — force submit after
            single_shot_tools = skip_tools | {"click_option_number"}

            # If the model is repeating a single-shot tool, override with submit
            if name in single_shot_tools and last_tool_called == name:
                print(f"[agent] ! Repeat detected for '{name}' — forcing submit_answer instead")
                result = await session.call_tool("submit_answer", {})
                result_text = result.content[0].text if result.content else "ok"
                print(f"[agent]   ← (forced submit) {result_text[:200]}")
                last_tool_called = "submit_answer"
                continue

            print(f"[agent] → {name}({args})")
            result = await session.call_tool(name, args)
            result_text = result.content[0].text if result.content else "ok"
            print(f"[agent]   ← {result_text[:200]}")
            last_tool_called = name

            # Check for lesson completion: URL back on /learn after a lesson
            if name == "get_url" and "/learn" in result_text and step > 5:
                print("\n[agent] Back on /learn — lesson completed! Stopping.")
                return

            # After a successful skip or option selection, wait longer so the page settles
            if name in single_shot_tools and result_text.startswith("ok"):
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
