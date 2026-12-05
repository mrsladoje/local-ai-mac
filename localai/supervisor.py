#!/usr/bin/env python3
"""Local AI supervisor: starts Open WebUI, web search and the pi bridge. Models start only on request.

Control API on 127.0.0.1:<app.control_port>:
  GET  /                     loading page; forwards to Open WebUI when the core services are up
  GET  /status               JSON readiness of each service, plus "models": {key: {..., "state": ...}}
  POST /model/<key>/start    starts one model server   (needs header X-Local-AI: model)
  POST /model/<key>/stop     stops one model server    (needs header X-Local-AI: model)
  POST /stop                 stops every service and exits (needs header X-Local-AI: stop)
Model states: off, loading, ready, stopping, failed.

Standard library only (Python 3.11+).
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from localai import config as configmod  # noqa: E402

CFG = configmod.load()
WEB = Path(__file__).resolve().parent / "web"
ALLOWED_ORIGINS = {CFG.webui_url, f"http://localhost:{CFG.webui_port}", CFG.control_url}

SUGGESTIONS = [
    {"title": ["Explain a concept", "simply, with an example"],
     "content": "Explain how public-key cryptography works, with a real example."},
    {"title": ["Write code", "a small Python script"],
     "content": "Write a Python script that renames all photos in a folder by their capture date."},
    {"title": ["Brainstorm", "ideas for a side project"],
     "content": "Give me 10 side-project ideas that use a local LLM."},
    {"title": ["Summarize", "a long text"],
     "content": "Summarize the following text in 5 bullet points:\n\n"},
]


# ---------------------------------------------------------------------------------------------
# Services
# ---------------------------------------------------------------------------------------------

@dataclass
class Service:
    name: str
    cmd: list[str]
    health: str
    port: int
    ready_key: str | None = None
    cwd: Path | None = None
    env: dict | None = None


def webui_env() -> dict[str, str]:
    """Open WebUI settings. With ENABLE_PERSISTENT_CONFIG off, these win over values in its database."""
    urls = [m.api_url for m in CFG.models]
    if CFG.pi.get("enabled"):
        urls.append(f"http://127.0.0.1:{int(CFG.pi.get('port', 8090))}/v1")
    env = {
        "DATA_DIR": str(CFG.data_dir / "webui"),
        "WEBUI_AUTH": "False",                   # single user on localhost
        "ENABLE_PERSISTENT_CONFIG": "False",
        "ENABLE_OLLAMA_API": "False",
        "OPENAI_API_BASE_URLS": ";".join(urls),
        "OPENAI_API_KEYS": ";".join("local" for _ in urls),
        "DEFAULT_PROMPT_SUGGESTIONS": json.dumps(SUGGESTIONS),
        # Keep chats local: no telemetry, no update checks, no model downloads, no sharing.
        "OFFLINE_MODE": "True", "HF_HUB_OFFLINE": "1",
        "ANONYMIZED_TELEMETRY": "False", "DO_NOT_TRACK": "True", "SCARF_NO_ANALYTICS": "True",
        "ENABLE_VERSION_UPDATE_CHECK": "False",
        "ENABLE_COMMUNITY_SHARING": "False", "ENABLE_GOOGLE_DRIVE_INTEGRATION": "False",
        "ENABLE_ONEDRIVE_INTEGRATION": "False",
        # Less clutter in the interface.
        "ENABLE_EVALUATION_ARENA_MODELS": "False", "ENABLE_MESSAGE_RATING": "False",
        "ENABLE_CHANNELS": "False", "ENABLE_NOTES": "False", "ENABLE_CALENDAR": "False",
        "ENABLE_AUTOMATIONS": "False", "ENABLE_CODE_INTERPRETER": "False", "ENABLE_IMAGE_GENERATION": "False",
        # Fewer background calls to the model, so replies start sooner.
        "ENABLE_TAGS_GENERATION": "False", "ENABLE_FOLLOW_UP_GENERATION": "False",
        "ENABLE_AUTOCOMPLETE_GENERATION": "False",
        "USER_PERMISSIONS_CHAT_TEMPORARY": "True",
    }
    if CFG.task_model:
        model_id = CFG.model(CFG.task_model).model_id
        env["TASK_MODEL_EXTERNAL"] = model_id   # chat titles go to the small model, not the chat model
        env["DEFAULT_MODELS"] = model_id
    if CFG.search.get("enabled"):
        env.update({
            "ENABLE_WEB_SEARCH": "True", "WEB_SEARCH_ENGINE": "searxng", "WEB_SEARCH_RESULT_COUNT": "8",
            "SEARXNG_QUERY_URL": f"http://127.0.0.1:{int(CFG.search.get('port', 8888))}/search?q=<query>",
            # Give the model the result snippets directly. Chunk retrieval over fetched pages
            # picked the wrong passages in my tests; snippets were faster and correct.
            "BYPASS_WEB_SEARCH_WEB_LOADER": "True", "BYPASS_WEB_SEARCH_EMBEDDING_AND_RETRIEVAL": "True",
            "WEB_FETCH_MAX_CONTENT_LENGTH": "8000",
            "CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS": "6",
            "WEB_SEARCH_CONCURRENT_REQUESTS": "4", "WEB_LOADER_TIMEOUT": "10",
        })
    return env


def build_services() -> dict[str, Service]:
    services = {m.key: Service(m.key, m.cmd, m.health_url, m.port, m.ready_key) for m in CFG.models}
    if CFG.search.get("enabled"):
        port = int(CFG.search.get("port", 8888))
        services["search"] = Service(
            "search", [CFG.search["python"], "-m", "searx.webapp"], f"http://127.0.0.1:{port}/healthz", port,
            cwd=Path(CFG.search["source_dir"]),
            env={"SEARXNG_SETTINGS_PATH": CFG.search["settings"], "PYTHONPATH": CFG.search["source_dir"]})
    if CFG.pi.get("enabled"):
        port = int(CFG.pi.get("port", 8090))
        services["pibridge"] = Service(
            "pibridge", [CFG.python, str(Path(__file__).resolve().parent / "pi_bridge.py")],
            f"http://127.0.0.1:{port}/v1/models", port)
    services["webui"] = Service(
        "webui", [CFG.open_webui, "serve", "--host", "127.0.0.1", "--port", str(CFG.webui_port)],
        CFG.webui_url + "/health", CFG.webui_port, env=webui_env())
    return services


SERVICES = build_services()
MODEL_KEYS = [m.key for m in CFG.models]
CORE = [name for name in SERVICES if name not in MODEL_KEYS]   # started with the app

procs: dict[str, subprocess.Popen] = {}
procs_lock = threading.Lock()
stopping = threading.Event()
stopping_models: set[str] = set()
ui_installed = threading.Event()


# ---------------------------------------------------------------------------------------------
# Health and process control
# ---------------------------------------------------------------------------------------------

def up(url: str, ready_key: str | None = None) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=1.5) as r:
            if r.status != 200:
                return False
            return bool(json.loads(r.read()).get(ready_key)) if ready_key else True
    except Exception:
        return False


def service_up(name: str) -> bool:
    svc = SERVICES[name]
    return up(svc.health, svc.ready_key)


def listeners(port: int) -> list[int]:
    """PIDs that listen on a local TCP port. Used to stop a server that an earlier run left behind."""
    out = subprocess.run(["lsof", "-nP", "-t", f"-iTCP:{port}", "-sTCP:LISTEN"], capture_output=True, text=True)
    return [int(p) for p in out.stdout.split()]


def kill_tree(pid: int, sig: int):
    """Signal the process group when the process leads one, else only the process."""
    try:
        if os.getpgid(pid) == pid:
            os.killpg(pid, sig)
        else:
            os.kill(pid, sig)
    except (ProcessLookupError, PermissionError):
        # macOS answers EPERM for a group whose leader has already exited: nothing left to stop.
        pass


def spawn(name: str):
    """Start one service in its own process group, so it can be stopped as a whole tree."""
    svc = SERVICES[name]
    env = {**os.environ, **(svc.env or {})}
    CFG.logs.mkdir(parents=True, exist_ok=True)
    log = open(CFG.logs / f"{name}.log", "ab")
    procs[name] = subprocess.Popen(svc.cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                   env=env, cwd=svc.cwd or CFG.data_dir, start_new_session=True)


def stop_service(name: str, timeout: float = 15):
    """Stop our own process tree, then anything still listening on the service's port."""
    with procs_lock:
        p = procs.pop(name, None)
    if p is not None and p.poll() is None:
        kill_tree(p.pid, signal.SIGTERM)
        try:
            p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(p.pid, signal.SIGKILL)
    for pid in listeners(SERVICES[name].port):   # a copy from an earlier session
        kill_tree(pid, signal.SIGTERM)


# ---------------------------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------------------------

def model_state(name: str, is_up: bool) -> str:
    if name in stopping_models:
        return "stopping"
    if is_up:
        return "ready"
    p = procs.get(name)
    if p is None:
        return "off"
    return "loading" if p.poll() is None else "failed"


def start_model(name: str) -> str:
    with procs_lock:
        if name in stopping_models:
            return "stopping"
        if service_up(name):
            return "ready"  # already running, maybe from an earlier session
        p = procs.get(name)
        if p is not None and p.poll() is None:
            return "loading"
        spawn(name)
        return "loading"


def stop_model(name: str):
    stopping_models.add(name)
    try:
        stop_service(name)
        for _ in range(30):  # wait until the port is free, so a quick restart works
            if not listeners(SERVICES[name].port):
                break
            time.sleep(0.5)
    finally:
        stopping_models.discard(name)


def status() -> dict:
    s: dict = {name: service_up(name) for name in SERVICES}
    s["ready"] = all(s[name] for name in CORE) and ui_installed.is_set()
    s["models"] = {m.key: {"name": m.name, "tag": m.tag, "ram": m.ram_gb, "description": m.description,
                           "state": model_state(m.key, s[m.key])} for m in CFG.models}
    s["ram"] = {"total": CFG.total_ram_gb, "safe": CFG.safe_ram_gb}
    s["features"] = {"search": bool(CFG.search.get("enabled")), "pi": bool(CFG.pi.get("enabled"))}
    return s


# ---------------------------------------------------------------------------------------------
# Open WebUI customisation
# ---------------------------------------------------------------------------------------------

def webui_static_dir() -> Path | None:
    """Find Open WebUI's static folder through the Python in the open-webui script's shebang."""
    try:
        first = Path(CFG.open_webui).read_text(errors="ignore").splitlines()[0]
    except (OSError, IndexError):
        return None
    if not first.startswith("#!"):
        return None
    out = subprocess.run([first[2:].strip(), "-c", "import open_webui, os; print(os.path.dirname(open_webui.__file__))"],
                         capture_output=True, text=True)
    path = Path(out.stdout.strip()) / "static"
    return path if out.returncode == 0 and path.is_dir() else None


def install_dock():
    """Open WebUI loads static/loader.js and static/custom.css on every page, and rewrites its static
    folder at startup, so copy the dock in after it is up. The supervisor fills in its own address."""
    static = webui_static_dir()
    if static is None:
        print("Open WebUI static folder not found: the Models dock is not installed.", file=sys.stderr)
    else:
        shutil.copyfile(WEB / "dock.css", static / "custom.css")
        js = (WEB / "dock.js").read_text().replace("__LOCAL_AI_CONTROL__", CFG.control_url)
        (static / "loader.js").write_text(js)
    ui_installed.set()


# ---------------------------------------------------------------------------------------------
# Start and stop everything
# ---------------------------------------------------------------------------------------------

def start_all():
    CFG.data_dir.mkdir(parents=True, exist_ok=True)
    with procs_lock:
        for name in CORE:
            if not service_up(name):  # skip a copy left running from an earlier session
                spawn(name)
    for _ in range(300):
        if stopping.is_set():
            return
        if service_up("webui"):
            install_dock()
            return
        time.sleep(1)


def stop_all():
    stopping.set()
    threads = [threading.Thread(target=stop_service, args=(name, 10)) for name in SERVICES]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


# ---------------------------------------------------------------------------------------------
# Control API
# ---------------------------------------------------------------------------------------------

LOADING_PAGE = ((WEB / "loading.html").read_text()
                .replace("__WEBUI_URL__", CFG.webui_url).replace("__CORE__", json.dumps(CORE)))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # keep the log quiet
        pass

    def _cors(self):
        origin = self.headers.get("Origin")
        if origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "X-Local-AI")
            self.send_header("Access-Control-Allow-Methods", "GET, POST")

    def _send(self, code, body, ctype="application/json"):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        if self.path == "/status":
            self._send(200, json.dumps(status()))
        elif self.path == "/":
            self._send(200, LOADING_PAGE, "text/html; charset=utf-8")
        else:
            self._send(404, "{}")

    def do_POST(self):
        # The custom header forces a CORS preflight, so other websites cannot trigger these actions.
        origin = self.headers.get("Origin")
        if origin is not None and origin not in ALLOWED_ORIGINS:
            return self._send(403, '{"error":"forbidden"}')
        parts = self.path.strip("/").split("/")
        if len(parts) == 3 and parts[0] == "model" and parts[1] in MODEL_KEYS and parts[2] in ("start", "stop"):
            if self.headers.get("X-Local-AI") != "model" or stopping.is_set():
                return self._send(403, '{"error":"forbidden"}')
            name = parts[1]
            if parts[2] == "start":
                return self._send(200, json.dumps({"model": name, "state": start_model(name)}))
            threading.Thread(target=stop_model, args=(name,), daemon=True).start()
            return self._send(200, json.dumps({"model": name, "state": "stopping"}))
        if self.path != "/stop" or self.headers.get("X-Local-AI") != "stop":
            return self._send(403, '{"error":"forbidden"}')
        self._send(200, '{"stopping":true}')
        threading.Thread(target=shutdown, daemon=True).start()


server: ThreadingHTTPServer | None = None


def shutdown():
    try:
        stop_all()
    finally:
        if server:
            server.shutdown()


def main():
    global server
    if up(f"{CFG.control_url}/status"):
        print("already running")
        return
    server = ThreadingHTTPServer(("127.0.0.1", CFG.control_port), Handler)
    signal.signal(signal.SIGTERM, lambda *a: threading.Thread(target=shutdown, daemon=True).start())
    threading.Thread(target=start_all, daemon=True).start()
    print(f"Local AI supervisor on {CFG.control_url}", flush=True)
    server.serve_forever()
    os._exit(0)  # do not wait for the start thread


if __name__ == "__main__":
    sys.exit(main())
