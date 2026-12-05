#!/usr/bin/env python3
"""OpenAI-compatible bridge that runs the pi agent for each chat request.

Open WebUI sees "<model> + pi agent" as normal chat models. Each request starts
`pi --mode json` with the web search extension, and the bridge streams pi's text,
thinking and tool activity back as chat-completion chunks.

Every model in config.toml with a "pi_model" gets two entries: one with thinking off and a
"-think" twin. An entry is listed only while its model server answers, because models start
on demand. Standard library only.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from localai import config as configmod  # noqa: E402

CFG = configmod.load()
PI = CFG.pi.get("binary", "/opt/homebrew/bin/pi")
WORKDIR = Path(CFG.pi.get("workdir") or CFG.data_dir / "pi-workdir")  # pi has no file tools here
PORT = int(CFG.pi.get("port", 8090))

# id -> (display name, pi model ref, thinking level, backing model)
MODELS: dict[str, tuple[str, str, str, configmod.Model]] = {}
for _m in CFG.models:
    if _m.pi_model:
        MODELS[f"pi-{_m.key}"] = (f"{_m.name} + pi agent", _m.pi_model, "off", _m)
        # With Qwen-style chat templates pi's level only switches thinking on or off,
        # so any level above "off" gives the same result.
        MODELS[f"pi-{_m.key}-think"] = (f"{_m.name} + pi agent · thinks", _m.pi_model, "high", _m)


def backend_up(model: configmod.Model) -> bool:
    try:
        with urllib.request.urlopen(model.health_url, timeout=1) as r:
            if r.status != 200:
                return False
            return bool(json.loads(r.read()).get(model.ready_key)) if model.ready_key else True
    except Exception:
        return False


def text_of(content) -> str:
    """Open WebUI sends content as a string or as a list of typed parts."""
    if isinstance(content, str):
        return content
    return "\n".join(p.get("text", "") for p in content or [] if isinstance(p, dict) and p.get("type") == "text")


def build_prompt(messages: list) -> str:
    """pi runs without a saved session, so earlier turns go into the prompt as a transcript."""
    turns = [m for m in messages if m.get("role") in ("user", "assistant")]
    if not turns:
        return ""
    last = text_of(turns[-1].get("content"))
    if len(turns) == 1:
        return last
    history = "\n\n".join(f"{m['role'].capitalize()}: {text_of(m.get('content'))}" for m in turns[:-1])
    return f"Conversation so far:\n\n{history}\n\n---\nNew message from the user:\n{last}"


def tool_line(event: dict) -> str:
    """A short, readable note for each tool call, shown in the chat as a quote line."""
    name, args = event.get("toolName", "tool"), event.get("args") or {}
    detail = args.get("query") or args.get("url") or args.get("q") or ""
    if isinstance(detail, list):
        detail = ", ".join(map(str, detail))
    return f"\n> 🔧 **{name}** {str(detail)[:160]}\n\n"


def run_pi(model_ref: str, thinking: str, prompt: str):
    """Yield (kind, text) pieces from one pi run; kind is "reasoning" or "content"."""
    WORKDIR.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PATH"] = "/opt/homebrew/bin:/usr/bin:/bin:" + env.get("PATH", "")
    # summarize_url_content makes an extra model call over a whole page; reading and
    # searching inside the page gives the same facts for much less compute.
    cmd = [PI, "--mode", "json", "--no-session", "--no-builtin-tools", "--thinking", thinking,
           "--exclude-tools", "summarize_url_content", "--model", model_ref, prompt]
    # stdin must be empty: pi reads piped stdin as extra prompt text and would wait for it forever.
    proc = subprocess.Popen(cmd, cwd=WORKDIR, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        for raw in proc.stdout:  # pi frames records with LF only
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            kind = ev.get("type")
            if kind == "message_update":
                sub = ev.get("assistantMessageEvent") or {}
                if sub.get("type") == "text_delta" and sub.get("delta"):
                    yield "content", sub["delta"]
                elif sub.get("type") == "thinking_delta" and sub.get("delta"):
                    yield "reasoning", sub["delta"]
            elif kind == "tool_execution_start":
                yield "content", tool_line(ev)
            elif kind == "tool_execution_end" and ev.get("isError"):
                yield "content", "\n> ⚠️ tool error\n\n"
            elif kind == "agent_settled":
                break
    finally:
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, 15)
            except (ProcessLookupError, PermissionError):
                pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.rstrip("/") in ("/v1/models", "/models"):
            now = int(time.time())
            return self._json(200, {"object": "list", "data": [
                {"id": mid, "object": "model", "created": now, "owned_by": "pi", "name": name}
                for mid, (name, _, _, m) in MODELS.items() if backend_up(m)]})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self.path.rstrip("/").endswith("/chat/completions"):
            return self._json(404, {"error": "not found"})
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        model = body.get("model")
        if model not in MODELS:
            return self._json(404, {"error": f"unknown model {model}"})
        prompt = build_prompt(body.get("messages") or [])
        cid, created = f"chatcmpl-{uuid.uuid4().hex}", int(time.time())
        _, model_ref, thinking, _ = MODELS[model]
        pieces = run_pi(model_ref, thinking, prompt)

        if not body.get("stream"):
            text = "".join(t for k, t in pieces if k == "content")
            return self._json(200, {"id": cid, "object": "chat.completion", "created": created, "model": model,
                                    "choices": [{"index": 0, "finish_reason": "stop",
                                                 "message": {"role": "assistant", "content": text}}]})

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

        def chunk(delta: dict, finish=None):
            obj = {"id": cid, "object": "chat.completion.chunk", "created": created, "model": model,
                   "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
            self.wfile.write(f"data: {json.dumps(obj)}\n\n".encode())
            self.wfile.flush()

        try:
            chunk({"role": "assistant"})
            # Open WebUI shows reasoning_content as a collapsible "Thought for …" block.
            for kind, piece in pieces:
                chunk({"reasoning_content" if kind == "reasoning" else "content": piece})
            chunk({}, "stop")
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pieces.close()  # the user pressed stop: end the pi run
        self.close_connection = True


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
