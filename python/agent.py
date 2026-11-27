"""
Duolingo Autonomous Agent
-------------------------
Drives a real Chrome (via mcp_server.py) through Duolingo lessons.

Every MCP tool returns a parsed description of the NEXT screen. When Duolingo's
own answer key is available, the server adds a `SUGGESTED_CALL:` line.

  AUTOPILOT=true  (default) → suggested calls are executed directly; the LLM is
                              only consulted for screens without one (unknown
                              exercise types, popups, errors).
  AUTOPILOT=false           → the LLM decides every step (it still sees the
                              APP DATA answer key in each screen description).

Usage:
    python agent.py
"""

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
import notifier

# ── Config ────────────────────────────────────────────────────────────────────

PROVIDER          = os.getenv("PROVIDER",          "ollama")   # "ollama" | "openai" | "lmstudio" | "openrouter"

OLLAMA_BASE_URL   = os.getenv("OLLAMA_BASE_URL",   "http://localhost:11434/v1")
OLLAMA_MODEL      = os.getenv("OLLAMA_MODEL",      "gemma4:31b-cloud")
OLLAMA_API_KEY    = os.getenv("OLLAMA_API_KEY",    "ollama")

OPENAI_API_KEY    = os.getenv("OPENAI_API_KEY",    "")
OPENAI_MODEL      = os.getenv("OPENAI_MODEL",      "gpt-4o")

LMSTUDIO_BASE_URL = os.getenv("LMSTUDIO_BASE_URL", "http://localhost:1234/v1")
LMSTUDIO_MODEL    = os.getenv("LMSTUDIO_MODEL",    "local-model")

OPENROUTER_BASE_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
OPENROUTER_API_KEY  = os.getenv("OPENROUTER_API_KEY",  "")
OPENROUTER_MODEL    = os.getenv("OPENROUTER_MODEL",    "google/gemma-4-31b-it:free")

AUTOPILOT         = os.getenv("AUTOPILOT", "true").lower() == "true"
LESSONS_PER_RUN   = int(os.getenv("LESSONS_PER_RUN", "1"))
MAX_STEPS         = int(os.getenv("MAX_STEPS",     "120"))   # total tool calls (autopilot + LLM)
MAX_IMAGES_IN_CTX = int(os.getenv("MAX_IMAGES",    "1"))

MCP_SERVER = Path(__file__).parent / "mcp_server.py"

# ── System prompt ─────────────────────────────────────────────────────────────

SYSTEM_PROMPT = f"""You control a real Chrome browser logged into Duolingo. Goal: complete {LESSONS_PER_RUN} lesson(s), then call done().

Every tool returns a description of the NEXT screen, so you never need to "look" separately.

TOOLS
- start_lesson()   on the home path: opens the current lesson and returns its first exercise.
- get_exercise()   describes the current screen (it auto-skips narration, intro, reward and offer screens).
- answer(...)      fills in the answer, presses CHECK, reads the verdict, presses CONTINUE and returns the next screen.
                   Give exactly ONE of:
                     tiles=["w1","w2",...]   word-bank / tap tokens, in order
                     text="..."              typed answer (several blanks: "a|b")
                     choice=N                1-based option (true/false: 1 = true, 2 = false)
                     choices=[N,M]           several options ("select the 2 words you hear")
                     pairs=[["es","it"],...] matching pairs
- skip_exercise()  speaking/microphone exercises (or listening ones you cannot solve).
- screenshot(), click_text(text), press_key(key)   only for unexpected screens.
- done()           when the lesson target is reached and you are back on the home path.
- abort(reason)    only if truly stuck (e.g. out of hearts).

HOW TO ANSWER
1. If the screen contains "APP DATA", that is Duolingo's own answer key for this exact exercise: make exactly that call.
2. Otherwise solve it yourself. Use only words from WORD BANK / TOKENS when they are shown. Keep accents and ¿ ¡.
3. One tool call per turn. No explanations.

NEVER spend gems, never start Super / free trials, never use Legendary, never buy anything. Decline every offer."""

# ── Helpers ───────────────────────────────────────────────────────────────────

_SUGGEST_RE = re.compile(r"^SUGGESTED_CALL: (\{.*\})\s*$", re.M)


def _suggested_call(result_text: str) -> tuple[str, dict] | None:
    m = _SUGGEST_RE.search(result_text or "")
    if not m:
        return None
    try:
        d = json.loads(m.group(1))
        return d["name"], d.get("args") or {}
    except Exception:
        return None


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


def _trim_context(messages: list[dict], keep_tool_results: int = 4) -> None:
    """Keep only the newest screenshots and tool results in full; each screen is self-contained."""
    img_idx = [
        i for i, m in enumerate(messages)
        if m.get("role") == "user" and isinstance(m.get("content"), list)
        and any(c.get("type") == "image_url" for c in m["content"])
    ]
    for idx in img_idx[:-MAX_IMAGES_IN_CTX]:
        messages[idx] = {"role": "user", "content": "[old screenshot removed]"}

    tool_idx = [i for i, m in enumerate(messages) if m.get("role") in ("tool", "user") and i > 1
                and isinstance(m.get("content"), str) and len(m["content"]) > 200]
    for idx in tool_idx[:-keep_tool_results]:
        messages[idx]["content"] = messages[idx]["content"][:120] + " …[old screen trimmed]"


class Stop(Exception):
    pass


# ── Agent loop ────────────────────────────────────────────────────────────────

async def run_agent(session: ClientSession) -> None:
    if PROVIDER == "openai":
        client, model = OpenAI(api_key=OPENAI_API_KEY), OPENAI_MODEL
    elif PROVIDER == "lmstudio":
        client, model = OpenAI(base_url=LMSTUDIO_BASE_URL, api_key="lm-studio"), LMSTUDIO_MODEL
    elif PROVIDER == "openrouter":
        client, model = OpenAI(base_url=OPENROUTER_BASE_URL, api_key=OPENROUTER_API_KEY), OPENROUTER_MODEL
    else:
        client, model = OpenAI(base_url=OLLAMA_BASE_URL, api_key=OLLAMA_API_KEY), OLLAMA_MODEL

    tools_result = await session.list_tools()
    openai_tools = _to_openai_tools(tools_result.tools)
    tool_names = [t["function"]["name"] for t in openai_tools]
    print(f"[agent] Tools: {tool_names}")

    live_logger.clear()
    live_logger.log("tools_available", names=tool_names)
    live_logger.log("step", n=0, note=f"agent started (autopilot={'on' if AUTOPILOT else 'off'})")
    notifier.notify("started")

    state = {"steps": 0, "llm_calls": 0, "auto_calls": 0}

    async def call_tool(name: str, args: dict, source: str) -> str:
        state["steps"] += 1
        if state["steps"] > MAX_STEPS:
            raise Stop("max_steps")
        tag = "⚙ auto" if source == "auto" else "→"
        print(f"[agent] {tag} {name}({json.dumps(args, ensure_ascii=False)})")
        live_logger.log("step", n=state["steps"], note=source)
        live_logger.log("tool_call", name=name, args=args)
        try:
            result = await session.call_tool(name, args)
            text = result.content[0].text if result.content else "ok"
        except Exception as e:
            text = f"error: {e}"
            live_logger.log("error", text=f"tool error [{name}]: {e}")
        live_logger.log("tool_result", name=name, text=text[:600])
        if name != "screenshot":
            print(f"[agent] ← {text[:400]}")

        first = text.strip().splitlines()[0] if text.strip() else ""
        if first == "LESSON_COMPLETE":
            raise Stop("success")
        if first.startswith("ABORTED"):
            raise Stop("aborted:" + first)
        return text

    async def autopilot(text: str) -> str:
        """Follow SUGGESTED_CALLs until a screen has none (or one keeps failing)."""
        if not AUTOPILOT:
            return text
        last, repeats = None, 0
        while True:
            sug = _suggested_call(text)
            if not sug:
                return text
            key = json.dumps(sug, sort_keys=True, ensure_ascii=False)
            repeats = repeats + 1 if key == last else 0
            last = key
            if repeats >= 2:                       # same call failing → let the LLM look
                return text + "\n\n(Autopilot: this suggested call did not work twice. Decide yourself.)"
            state["auto_calls"] += 1
            text = await call_tool(sug[0], sug[1], "auto")

    messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]

    try:
        # Kick-off: open the current lesson.
        first = await call_tool("start_lesson", {}, "auto" if AUTOPILOT else "boot")
        first = await autopilot(first)
        messages.append({"role": "user", "content": "Current screen:\n" + first})

        consecutive_no_tool = 0
        while True:
            # ── LLM step ──────────────────────────────────────────────────────
            state["llm_calls"] += 1
            print(f"\n─── LLM call {state['llm_calls']} (tool calls so far: {state['steps']}) ───")
            tool_calls_acc: dict[int, dict] = {}
            content_parts: list[str] = []
            try:
                live_logger.log("thinking_start")
                stream = client.chat.completions.create(
                    model=model, messages=messages, tools=openai_tools, tool_choice="auto",
                    temperature=0.0, max_tokens=2048, stream=True,
                )
                for chunk in stream:
                    c = chunk.choices[0] if chunk.choices else None
                    if not c:
                        continue
                    d = c.delta
                    rc = (getattr(d, "reasoning_content", None)
                          or (getattr(d, "model_extra", None) or {}).get("reasoning_content", ""))
                    if rc:
                        live_logger.log("thinking_chunk", text=rc)
                    if d.content:
                        content_parts.append(d.content)
                    for tcd in d.tool_calls or []:
                        acc = tool_calls_acc.setdefault(tcd.index, {"id": "", "name": "", "arguments": ""})
                        if tcd.id:
                            acc["id"] += tcd.id
                        if tcd.function:
                            acc["name"] += tcd.function.name or ""
                            acc["arguments"] += tcd.function.arguments or ""
            except Exception as e:
                print(f"[agent] LLM error: {e}")
                live_logger.log("error", text=f"LLM error: {e}")
                # Auth / billing / unknown-model errors won't fix themselves by retrying.
                if getattr(e, "status_code", None) in (400, 401, 402, 403, 404):
                    raise Stop(f"aborted:LLM provider error {e.status_code}: {e}")
                await asyncio.sleep(2)
                if state["llm_calls"] > MAX_STEPS:
                    raise Stop("max_steps")
                continue

            content_text = "".join(content_parts)
            calls = [types.SimpleNamespace(id=v["id"] or f"call_{state['llm_calls']}_{i}",
                                           name=v["name"], arguments=v["arguments"])
                     for i, v in sorted(tool_calls_acc.items())]
            if not calls and content_text:   # Mistral/LM-Studio inline format
                for i, (fn, fa) in enumerate(re.findall(r'\[TOOL_CALLS\]\s*(\w+)\s*\[ARGS\]\s*(\{.*?\}|\[\])', content_text)):
                    calls.append(types.SimpleNamespace(id=f"inline_{state['llm_calls']}_{i}", name=fn, arguments=fa))
            calls = calls[:1]                 # one action per turn — every action changes the screen

            entry: dict = {"role": "assistant", "content": content_text}
            if calls:
                entry["tool_calls"] = [{"id": tc.id, "type": "function",
                                        "function": {"name": tc.name, "arguments": tc.arguments}} for tc in calls]
            messages.append(entry)
            if content_text:
                print(f"[agent] LLM: {content_text[:200]}")

            if not calls:
                consecutive_no_tool += 1
                messages.append({"role": "user", "content": "You must call exactly one tool now."})
                if consecutive_no_tool >= 3:
                    text = await call_tool("get_exercise", {}, "auto")
                    messages.append({"role": "user", "content": "Current screen:\n" + text})
                    consecutive_no_tool = 0
                continue
            consecutive_no_tool = 0

            tc = calls[0]
            try:
                args = json.loads(tc.arguments) if (tc.arguments or "").strip() else {}
            except json.JSONDecodeError:
                args = {}
            text = await call_tool(tc.name, args, "llm")

            if tc.name == "screenshot" and len(text) > 100 and not text.startswith("error"):
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": "Screenshot captured (see image)."})
                messages.append({"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{text}"}},
                    {"type": "text", "text": "This is the current screen. Next action?"},
                ]})
            else:
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": text})
                after = await autopilot(text)
                if after is not text:
                    messages.append({"role": "user", "content": "Autopilot continued. Current screen:\n" + after})
                else:
                    messages.append({"role": "user", "content": "Next action?"})
            _trim_context(messages)

    except Stop as s:
        reason = str(s)
        summary = (f"{state['steps']} tool calls ({state['auto_calls']} autopilot, "
                   f"{state['llm_calls']} LLM decisions)")
        if reason == "success":
            print(f"\n[agent] ✓ Done — {summary}.")
            live_logger.log("step", n=state["steps"], note="lesson complete")
            notifier.notify("success", f"Completed in {summary}.")
        elif reason == "max_steps":
            print(f"\n[agent] Max steps reached — {summary}.")
            live_logger.log("step", n=state["steps"], note="max steps reached")
            notifier.notify("max_steps", f"Not finished after {summary}.")
        else:
            print(f"\n[agent] Stopped: {reason}")
            live_logger.log("step", n=state["steps"], note=reason)
            notifier.notify("aborted", reason.split(":", 1)[-1])


# ── Entry point ───────────────────────────────────────────────────────────────

async def main() -> None:
    model_display = {"openai": OPENAI_MODEL, "lmstudio": LMSTUDIO_MODEL,
                     "openrouter": OPENROUTER_MODEL}.get(PROVIDER, OLLAMA_MODEL)
    print("[agent] Duolingo Autonomous Agent")
    print(f"[agent] Provider : {PROVIDER}")
    print(f"[agent] Model    : {model_display}")
    print(f"[agent] Autopilot: {'on' if AUTOPILOT else 'off'}")
    print(f"[agent] Lessons  : {LESSONS_PER_RUN}")
    print(f"[agent] Max steps: {MAX_STEPS}\n")

    # MCP stdio_client uses a minimal default env (HOME, PATH, …) unless `env` is set.
    # That omits DISPLAY / XAUTHORITY (headed Playwright on Linux fails without an X server)
    # and our own settings such as DEBUG.
    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(MCP_SERVER)],
        env=dict(os.environ),
    )
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await run_agent(session)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except BaseException as exc:
        if not isinstance(exc, KeyboardInterrupt):
            notifier.notify("crash", str(exc))
        raise
