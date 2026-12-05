#!/bin/zsh
# Check that everything config.toml points at exists. Prints one line per check; exits 1 on a failure.
REPO="${0:A:h:h}"
PY="${PYTHON:-/opt/homebrew/bin/python3}"
fail=0
ok()   { print -P "%F{green}ok%f    $1"; }
bad()  { print -P "%F{red}miss%f  $1"; fail=1; }
warn() { print -P "%F{yellow}warn%f  $1"; }

[[ "$(uname -s)" == Darwin ]] && ok "macOS" || bad "macOS (Local AI is built for Apple silicon Macs)"
[[ "$(uname -m)" == arm64 ]] && ok "Apple silicon" || warn "not Apple silicon: MLX servers will not run"
"$PY" -c 'import sys; assert sys.version_info >= (3, 11)' 2>/dev/null && ok "Python 3.11+ ($PY)" || bad "Python 3.11+ at $PY (set PYTHON=...)"
[[ -f "$REPO/config.toml" || -n "$LOCAL_AI_CONFIG" ]] && ok "config.toml" || { bad "config.toml (cp config.example.toml config.toml)"; exit 1; }

# Every path the config uses: tools, model server binaries, model folders and files.
"$PY" - "$REPO" <<'PYCODE' || fail=1
import os, socket, sys
sys.path.insert(0, sys.argv[1])
from localai import config
cfg = config.load()
bad = 0
def check(label, path, kind="exists"):
    global bad
    good = os.access(path, os.X_OK) if kind == "exec" else os.path.exists(path)
    print(("ok    " if good else "miss  ") + f"{label}: {path}")
    bad |= not good
def port_free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0
check("open-webui", cfg.open_webui, "exec")
if cfg.search.get("enabled"):
    check("SearXNG python", cfg.search["python"], "exec")
    check("SearXNG source", cfg.search["source_dir"])
    check("SearXNG settings", cfg.search["settings"])
if cfg.pi.get("enabled"):
    check("pi", cfg.pi.get("binary", "/opt/homebrew/bin/pi"), "exec")
for m in cfg.models:
    check(f"[{m.key}] server", m.cmd[0], "exec")
    for flag in ("--model", "-m"):
        if flag in m.cmd:
            check(f"[{m.key}] weights", m.cmd[m.cmd.index(flag) + 1])
    if not port_free(m.port):
        print(f"warn  [{m.key}] port {m.port} is in use (fine if Local AI is running)")
sys.exit(1 if bad else 0)
PYCODE
exit $fail
