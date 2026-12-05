"""Load and check config.toml. Standard library only (tomllib needs Python 3.11+)."""
from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


def expand(value: str) -> str:
    """Expand "~" at the start of a value and after "/" (as in "provider/~/path")."""
    home = str(Path.home())
    if value.startswith("~"):
        value = home + value[1:]
    return value.replace("/~/", "/" + home + "/")


@dataclass
class Model:
    key: str
    name: str
    port: int
    cmd: list[str]
    tag: str = ""
    ram_gb: float = 0
    health: str = "/v1/models"
    ready_key: str | None = None
    description: str = ""
    pi_model: str | None = None
    model_id: str | None = None   # the id the server reports in /v1/models

    @property
    def health_url(self) -> str:
        return f"http://127.0.0.1:{self.port}{self.health}"

    @property
    def api_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"


@dataclass
class Config:
    control_port: int = 3001
    webui_port: int = 3000
    data_dir: Path = Path(expand("~/.local-ai"))
    total_ram_gb: float = 0
    safe_ram_gb: float = 0
    task_model: str | None = None
    open_webui: str = expand("~/.local/bin/open-webui")
    python: str = "/opt/homebrew/bin/python3"
    search: dict = field(default_factory=dict)
    pi: dict = field(default_factory=dict)
    models: list[Model] = field(default_factory=list)

    @property
    def webui_url(self) -> str:
        return f"http://127.0.0.1:{self.webui_port}"

    @property
    def control_url(self) -> str:
        return f"http://127.0.0.1:{self.control_port}"

    @property
    def logs(self) -> Path:
        return self.data_dir / "logs"

    def model(self, key: str) -> Model | None:
        return next((m for m in self.models if m.key == key), None)


def config_path() -> Path:
    """LOCAL_AI_CONFIG wins; otherwise config.toml next to this repository's README."""
    return Path(os.environ.get("LOCAL_AI_CONFIG") or ROOT / "config.toml")


def load(path: Path | None = None) -> Config:
    path = path or config_path()
    if not path.exists():
        raise SystemExit(f"No config at {path}. Copy config.example.toml to config.toml first.")
    raw = tomllib.loads(path.read_text())
    app, tools = raw.get("app", {}), raw.get("tools", {})
    cfg = Config(
        control_port=int(app.get("control_port", 3001)),
        webui_port=int(app.get("webui_port", 3000)),
        data_dir=Path(expand(app.get("data_dir", "~/.local-ai"))),
        total_ram_gb=float(app.get("total_ram_gb", 0)),
        safe_ram_gb=float(app.get("safe_ram_gb", 0)),
        task_model=app.get("task_model"),
        open_webui=expand(tools.get("open_webui", "~/.local/bin/open-webui")),
        python=expand(tools.get("python", "/opt/homebrew/bin/python3")),
        search={k: expand(v) if isinstance(v, str) else v for k, v in raw.get("search", {}).items()},
        pi={k: expand(v) if isinstance(v, str) else v for k, v in raw.get("pi", {}).items()},
    )
    seen_ports = {cfg.control_port: "app.control_port", cfg.webui_port: "app.webui_port"}
    if cfg.search.get("enabled"):
        seen_ports[int(cfg.search.get("port", 8888))] = "search.port"
    if cfg.pi.get("enabled"):
        seen_ports[int(cfg.pi.get("port", 8090))] = "pi.port"
    for m in raw.get("models", []):
        key = m.get("key", "")
        if not KEY_RE.match(key):
            raise SystemExit(f"Model key {key!r} must be 1-32 characters: a-z, 0-9, '-' or '_'.")
        if cfg.model(key):
            raise SystemExit(f"Model key {key!r} is used twice.")
        port = int(m["port"])
        if port in seen_ports:
            raise SystemExit(f"Port {port} of model {key!r} is already used by {seen_ports[port]}.")
        seen_ports[port] = f"model {key!r}"
        cmd = [expand(str(a)).replace("{port}", str(port)) for a in m["cmd"]]
        cfg.models.append(Model(
            key=key, name=m.get("name", key), port=port, cmd=cmd, tag=m.get("tag", ""),
            ram_gb=float(m.get("ram_gb", 0)), health=m.get("health", "/v1/models"),
            ready_key=m.get("ready_key") or None, description=m.get("description", ""),
            pi_model=expand(m["pi_model"]) if m.get("pi_model") else None,
            model_id=expand(m["model_id"]) if m.get("model_id") else None))
    if cfg.task_model:
        tm = cfg.model(cfg.task_model)
        if not tm:
            raise SystemExit(f"app.task_model {cfg.task_model!r} is not a model key.")
        if not tm.model_id:
            raise SystemExit(f"Model {tm.key!r} is app.task_model, so it needs model_id.")
    return cfg
