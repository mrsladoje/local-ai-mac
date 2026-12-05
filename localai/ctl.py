#!/usr/bin/env python3
"""Command line for Local AI. The macOS app and the scripts call this.

  ctl.py open                start everything if needed, then open the chat in the browser
  ctl.py start               start everything if needed (no browser)
  ctl.py stop                stop all models and services
  ctl.py status              print service and model states
  ctl.py model start <key>   start one model and wait until it is ready
  ctl.py model stop <key>    stop one model
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from localai import config as configmod  # noqa: E402

CFG = configmod.load()
SUPERVISOR = Path(__file__).resolve().parent / "supervisor.py"


def get_status() -> dict | None:
    try:
        with urllib.request.urlopen(CFG.control_url + "/status", timeout=3) as r:
            return json.loads(r.read())
    except Exception:
        return None


def post(path: str, header: str) -> dict | None:
    req = urllib.request.Request(CFG.control_url + path, method="POST", headers={"X-Local-AI": header})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())
    except Exception:
        return None


def wait(cond, seconds: float, step: float = 0.5) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        s = get_status()
        if s and cond(s):
            return True
        time.sleep(step)
    return False


def start() -> bool:
    """Start the supervisor in the background. Returns True if this call started it."""
    if get_status():
        return False
    CFG.logs.mkdir(parents=True, exist_ok=True)
    log = open(CFG.logs / "supervisor.log", "ab")
    subprocess.Popen([sys.executable, str(SUPERVISOR)], stdin=subprocess.DEVNULL, stdout=log,
                     stderr=subprocess.STDOUT, start_new_session=True, env=os.environ.copy())
    if not wait(lambda s: True, 10, 0.25):
        sys.exit(f"The supervisor did not start. See {CFG.logs / 'supervisor.log'}.")
    return True


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "status"
    if cmd in ("open", "start"):
        start()
        if cmd == "open":
            subprocess.run(["open", CFG.control_url + "/"])  # the loading page forwards to the chat
        return 0
    if cmd == "stop":
        print("stopping…" if post("/stop", "stop") is not None else "not running")
        return 0
    if cmd == "status":
        s = get_status()
        if not s:
            print("not running")
            return 1
        core = [k for k in ("webui", "search", "pibridge") if k in s]
        print("ready" if s["ready"] else "starting", "|", ", ".join(f"{k}: {'up' if s[k] else 'down'}" for k in core))
        for key, m in s["models"].items():
            print(f"  {key:<10} {m['state']:<9} {m['name']}")
        return 0
    if cmd == "model" and len(argv) == 4 and argv[2] in ("start", "stop"):
        action, key = argv[2], argv[3]
        if not CFG.model(key):
            sys.exit(f"Unknown model {key!r}. Known: {', '.join(m.key for m in CFG.models)}")
        if post(f"/model/{key}/{action}", "model") is None:
            sys.exit("Local AI is not running. Run: ctl.py start")
        if action == "start":
            ok = wait(lambda s: s["models"][key]["state"] in ("ready", "failed"), 600, 1)
            state = (get_status() or {}).get("models", {}).get(key, {}).get("state")
            print(state)
            return 0 if ok and state == "ready" else 1
        print("stopping")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
