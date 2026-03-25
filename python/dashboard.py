"""
dashboard.py
------------
Live dashboard for the Duolingo agent.

Run in a separate terminal:
    python python/dashboard.py

Then open: http://localhost:7700

The agent writes events to agent_live.jsonl; this server tails that file
and streams them to the browser via Server-Sent Events (SSE).
No extra dependencies — stdlib only.
"""

import json
import os
import time
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 7700
LOG_FILE = Path(__file__).parent / "agent_live.jsonl"

# ── HTML ───────────────────────────────────────────────────────────────────────

HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Duolingo Agent Live</title>
<style>
  *{box-sizing:border-box;margin:0;padding:0}
  body{background:#0d1117;color:#e6edf3;font-family:'Courier New',monospace;font-size:13px;display:flex;flex-direction:column;height:100vh;overflow:hidden}

  /* ── header ── */
  #hdr{background:#161b22;border-bottom:1px solid #30363d;padding:10px 16px;display:flex;align-items:center;gap:12px;flex-shrink:0}
  #hdr h1{font-size:15px;font-weight:700;color:#f0f6fc}
  #step-badge{background:#21262d;color:#58a6ff;padding:3px 10px;border-radius:12px;font-size:12px;min-width:70px;text-align:center}
  #dot{width:9px;height:9px;border-radius:50%;background:#f85149;box-shadow:0 0 6px #f85149;margin-left:auto;transition:all .3s}
  #dot.live{background:#3fb950;box-shadow:0 0 7px #3fb950}
  #clear-btn{background:#21262d;color:#8b949e;border:1px solid #30363d;border-radius:6px;padding:3px 10px;font-size:12px;cursor:pointer;font-family:inherit}
  #clear-btn:hover{background:#30363d;color:#e6edf3}

  /* ── body: sidebar + tools + feed ── */
  #body{display:flex;flex:1;overflow:hidden}

  /* ── sidebar: model reasoning ── */
  #sidebar{width:360px;min-width:360px;background:#161b22;border-right:1px solid #30363d;display:flex;flex-direction:column;overflow:hidden}
  #sidebar h2{padding:10px 14px;font-size:12px;font-weight:600;color:#d2a8ff;border-bottom:1px solid #30363d;letter-spacing:.05em;text-transform:uppercase;flex-shrink:0}
  #thinking{flex:1;overflow-y:auto;padding:12px 14px;white-space:pre-wrap;color:#c5b1ff;line-height:1.6;font-size:11.5px}
  #thinking em{color:#6e7681}

  /* ── tools column ── */
  #tools-col{width:210px;min-width:210px;background:#0d1117;border-right:1px solid #30363d;display:flex;flex-direction:column;overflow:hidden}
  #tools-col h2{padding:10px 14px;font-size:12px;font-weight:600;color:#ffa657;border-bottom:1px solid #30363d;letter-spacing:.05em;text-transform:uppercase;flex-shrink:0}
  #tools-list{flex:1;overflow-y:auto;padding:10px 10px;display:flex;flex-direction:column;gap:5px}
  .tool-item{padding:5px 10px;border-radius:6px;border:1px solid #21262d;background:#161b22;color:#6e7681;font-size:11.5px;transition:all .25s;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .tool-item.used{border-color:#e3b341;background:#1a1100;color:#ffa657;font-weight:700;box-shadow:0 0 6px #e3b34155}
  .tool-item .tool-args{display:block;font-size:10px;color:#6e7681;font-weight:400;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:2px}
  .tool-item.used .tool-args{color:#c9a227}
  #tools-list em{color:#484f58;font-size:11px;padding:4px 2px}

  /* ── event feed ── */
  #feed{flex:1;overflow-y:auto;padding:8px 10px}

  .ev{padding:5px 10px;margin-bottom:3px;border-radius:6px;border-left:3px solid transparent;line-height:1.5}
  .ts{font-size:10px;color:#484f58;margin-right:7px}

  .ev-step      {border-color:#1f6feb;background:#051222}
  .ev-step      .lbl{color:#58a6ff;font-weight:700}

  .ev-screenshot{border-color:#30363d;background:#161b22}
  .ev-screenshot .lbl{color:#6e7681}

  .ev-thinking  {border-color:#8957e5;background:#160d2a}
  .ev-thinking  .lbl{color:#d2a8ff;font-weight:600}
  .ev-thinking  .pre{color:#b392d4;font-style:italic;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:500px;display:inline-block;vertical-align:middle}

  .ev-tool_call {border-color:#e3b341;background:#1a1100}
  .ev-tool_call .lbl{color:#ffa657;font-weight:600}
  .ev-tool_call .fn{color:#79c0ff}
  .ev-tool_call .ag{color:#6e7681}

  .ev-tool_result{border-color:#2ea043;background:#08160a}
  .ev-tool_result .lbl{color:#3fb950}
  .ev-tool_result .val{color:#aff5b4}

  .ev-error     {border-color:#da3633;background:#200909}
  .ev-error     .lbl{color:#f85149;font-weight:700}
  .ev-error     .val{color:#ffa198}

  .ev-reset     {border-color:#388bfd;background:#060f1a}
  .ev-reset     .lbl{color:#79c0ff;font-style:italic}

  .ev-autoskip  {border-color:#56d364;background:#041308}
  .ev-autoskip  .lbl{color:#56d364;font-weight:700}

  .ev-stuck     {border-color:#ff7b72;background:#1a0500}
  .ev-stuck     .lbl{color:#ffa198;font-weight:700}

  ::-webkit-scrollbar{width:5px}
  ::-webkit-scrollbar-track{background:transparent}
  ::-webkit-scrollbar-thumb{background:#30363d;border-radius:3px}
</style>
</head>
<body>
<div id="hdr">
  <h1>🦜 Duolingo Agent Live</h1>
  <span id="step-badge">Step —</span>
  <button id="clear-btn" onclick="clearFeed()">Clear</button>
  <span id="dot"></span>
</div>
<div id="body">
  <div id="sidebar">
    <h2>🧠 Model Reasoning</h2>
    <div id="thinking"><em>Waiting for model…</em></div>
  </div>
  <div id="tools-col">
    <h2>🔧 Tools</h2>
    <div id="tools-list"><em>Waiting for agent…</em></div>
  </div>
  <div id="feed"></div>
</div>

<script>
const feed      = document.getElementById('feed');
const thinking  = document.getElementById('thinking');
const toolsList = document.getElementById('tools-list');
const badge     = document.getElementById('step-badge');
const dot       = document.getElementById('dot');
let autoScroll  = true;

// ── Tools panel state ────────────────────────────────────────────────────────
let allTools    = [];   // [{name}] populated by tools_available event
let stepUsed    = {};   // {name: [args_str, ...]} reset on each step

function renderTools() {
  if (!allTools.length) return;
  toolsList.innerHTML = '';
  for (const name of allTools) {
    const el = document.createElement('div');
    el.className = 'tool-item' + (stepUsed[name] ? ' used' : '');
    el.id = 'tool-' + name;
    let inner = esc(name);
    if (stepUsed[name] && stepUsed[name].length) {
      inner += `<span class="tool-args">${esc(stepUsed[name].join(' | '))}</span>`;
    }
    el.innerHTML = inner;
    toolsList.appendChild(el);
  }
}

feed.addEventListener('scroll', () => {
  autoScroll = feed.scrollTop + feed.clientHeight >= feed.scrollHeight - 50;
});

function ts(epoch) {
  return new Date(epoch * 1000).toTimeString().slice(0,8);
}
function esc(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

function appendEvent(ev) {
  const el = document.createElement('div');
  const t  = `<span class="ts">${ts(ev.ts)}</span>`;

  if (ev.type === 'tools_available') {
    allTools = ev.names || [];
    stepUsed = {};
    renderTools();
    return; // no feed row

  } else if (ev.type === 'step') {
    stepUsed = {};
    renderTools();
    badge.textContent = `Step ${ev.n}`;
    el.className = 'ev ev-step';
    el.innerHTML = `${t}<span class="lbl">── STEP ${ev.n} ─────────────────────────────────</span>`;

  } else if (ev.type === 'screenshot') {
    el.className = 'ev ev-screenshot';
    el.innerHTML = `${t}<span class="lbl">${esc(ev.status)}</span>`;

  } else if (ev.type === 'thinking_start') {
    thinking.textContent = '';
    // Add a "Thinking…" row in the feed
    el.className = 'ev ev-thinking';
    el.id = 'thinking-feed-row';
    el.innerHTML = `${t}<span class="lbl">🧠 THINKING</span>  <span class="pre" id="thinking-preview"></span>`;

  } else if (ev.type === 'thinking_chunk') {
    // Append to sidebar panel — live streaming
    thinking.textContent += ev.text || '';
    thinking.scrollTop = thinking.scrollHeight;
    // Also update the one-line preview in the feed row
    const prev = document.getElementById('thinking-preview');
    if (prev) {
      const full = thinking.textContent;
      prev.textContent = full.slice(0, 140) + (full.length > 140 ? '…' : '');
    }
    return; // no new feed row per chunk

  } else if (ev.type === 'thinking') {
    // Legacy single-shot event (kept for backward compat)
    const preview = esc((ev.text||'').slice(0,130));
    el.className = 'ev ev-thinking';
    el.innerHTML = `${t}<span class="lbl">🧠 THINKING</span>  <span class="pre">${preview}…</span>`;
    thinking.textContent = ev.text || '';
    thinking.scrollTop = thinking.scrollHeight;

  } else if (ev.type === 'tool_call') {
    // Highlight in tools panel
    const argStr = Object.keys(ev.args||{}).length
      ? JSON.stringify(ev.args)
      : '';
    if (!stepUsed[ev.name]) stepUsed[ev.name] = [];
    if (argStr) stepUsed[ev.name].push(argStr);
    renderTools();
    const a = esc(JSON.stringify(ev.args||{}));
    el.className = 'ev ev-tool_call';
    el.innerHTML = `${t}<span class="lbl">→</span> <span class="fn">${esc(ev.name)}</span><span class="ag">(${a})</span>`;

  } else if (ev.type === 'tool_result') {
    el.className = 'ev ev-tool_result';
    el.innerHTML = `${t}<span class="lbl">←</span> <span class="val">${esc(ev.text||'')}</span>`;

  } else if (ev.type === 'error') {
    el.className = 'ev ev-error';
    el.innerHTML = `${t}<span class="lbl">⚠ ERROR</span>  <span class="val">${esc(ev.text||'')}</span>`;

  } else if (ev.type === 'reset') {
    el.className = 'ev ev-reset';
    el.innerHTML = `${t}<span class="lbl">↺ new question — exercise context reset</span>`;

  } else if (ev.type === 'autoskip') {
    el.className = 'ev ev-autoskip';
    el.innerHTML = `${t}<span class="lbl">⚡ AUTO-SKIP</span>  ${esc(ev.btn||'')}`;

  } else if (ev.type === 'stuck') {
    el.className = 'ev ev-stuck';
    el.innerHTML = `${t}<span class="lbl">⟳ STUCK — ${esc(ev.reason||'')}</span>`;

  } else {
    el.className = 'ev';
    el.innerHTML = `${t}<span style="color:#6e7681">${esc(ev.type)}</span>  ${esc(JSON.stringify(ev))}`;
  }

  feed.appendChild(el);
  if (autoScroll) feed.scrollTop = feed.scrollHeight;
}

function clearFeed() {
  feed.innerHTML     = '';
  thinking.innerHTML = '<em>Cleared.</em>';
  badge.textContent  = 'Step —';
  stepUsed           = {};
  renderTools();
}

// ── SSE connection ────────────────────────────────────────────────────────────
function connect() {
  const es = new EventSource('/stream');

  es.onopen = () => {
    dot.className = 'live';
  };
  es.onerror = () => {
    dot.className = '';
    es.close();
    setTimeout(connect, 2000);  // auto-reconnect
  };
  es.onmessage = (e) => {
    try { appendEvent(JSON.parse(e.data)); } catch {}
  };
}
connect();
</script>
</body>
</html>
"""


# ── HTTP handler ───────────────────────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):

    def log_message(self, fmt, *args):
        pass  # silence default request log spam

    def handle_error(self):
        pass  # silence noisy socket errors on this handler

    def handle(self):
        try:
            super().handle()
        except (ConnectionResetError, BrokenPipeError):
            pass  # browser closed connection early — completely normal

    def do_GET(self):
        if self.path == "/":
            body = HTML.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        elif self.path == "/stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()

            # Make sure the log file exists
            LOG_FILE.touch(exist_ok=True)

            pos = 0
            # Start from the beginning so the browser sees all events from the last run
            try:
                pos = 0
                while True:
                    with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
                        f.seek(pos)
                        lines = f.readlines()
                        pos = f.tell()
                    for line in lines:
                        line = line.strip()
                        if not line:
                            continue
                        payload = f"data: {line}\n\n".encode()
                        try:
                            self.wfile.write(payload)
                            self.wfile.flush()
                        except (BrokenPipeError, ConnectionResetError):
                            return
                    time.sleep(0.1)
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception:
                time.sleep(0.5)

        else:
            self.send_response(404)
            self.end_headers()


# ── Entry point ────────────────────────────────────────────────────────────────

class _QuietServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        import sys
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, BrokenPipeError)):
            return  # browser dropped connection — not an error
        super().handle_error(request, client_address)


if __name__ == "__main__":
    LOG_FILE.touch(exist_ok=True)
    server = _QuietServer(("0.0.0.0", PORT), Handler)
    print(f"[dashboard] Live agent dashboard running at  http://localhost:{PORT}")
    print(f"[dashboard] Watching: {LOG_FILE}")
    print(f"[dashboard] Press Ctrl+C to stop.\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[dashboard] Stopped.")
