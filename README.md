<div align="center">

<img src="assets/banner.svg" alt="Local AI — on-demand local LLM inference for Apple silicon" width="100%" />


## **⚡ On-demand local LLM inference for Apple silicon ⚡**<br>


Heterogeneous runtimes (MLX, llama.cpp, MTPLX) behind one OpenAI-compatible chat surface,<br>
with weights resident in unified memory only while a model is in use.

Reference deployment: MacBook Pro M3 Max · 40-core GPU · 128 GB unified memory

[![license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![platform](https://img.shields.io/badge/platform-macOS%20·%20Apple%20silicon-lightgrey)](#%EF%B8%8F-limits)
[![python](https://img.shields.io/badge/python-%E2%89%A53.11%20·%20stdlib%20only-3776ab)](localai)
[![inference](https://img.shields.io/badge/inference-100%25%20on--device-success)](#-highlights)

</div>

---

## ✨ Highlights

<table>
<tr>
<td width="50%" valign="top">

💾 **Memory-aware model lifecycle**<br>
<sub>models load on Start and release unified memory on Stop · per-model footprint and a configurable memory budget</sub>

</td>
<td width="50%" valign="top">

⚡ **Bandwidth-bound decode, measured**<br>
<sub>Qwen4 35B-A3B (MoE, ~3B active) at 51 tok/s · 0.5 s to first token through the full UI path</sub>

</td>
</tr>
<tr>
<td width="50%" valign="top">

🧩 **Runtime-agnostic**<br>
<sub>any OpenAI-compatible server is a model · MLX, GGUF and MTP speculative decoding side by side</sub>

</td>
<td width="50%" valign="top">

🔒 **Fully on-device**<br>
<sub>no telemetry · no cloud APIs · only search queries leave the machine, through a local SearXNG</sub>

</td>
</tr>
</table>

<div align="center"><img src="assets/models-panel.jpg" alt="The Models panel inside Open WebUI" width="80%" /></div>

---

## 📚 Contents

[🚀 Quickstart](#-quickstart) · [🧩 Bring your own models](#-bring-your-own-models) · [🧰 Components](#-components) · [🏗️ Architecture](#%EF%B8%8F-architecture) · [📊 Throughput](#-measured-throughput) · [🗂️ Layout](#%EF%B8%8F-project-layout) · [⚠️ Limits](#%EF%B8%8F-limits)

## 🚀 Quickstart

- **Requires:** macOS on Apple silicon · Python 3.11+ · [Open WebUI](https://github.com/open-webui/open-webui) · one or more model servers
- **Model weights are not included.** See [Bring your own models](#-bring-your-own-models).

```bash
uv tool install open-webui                 # chat surface
uv tool install mlx-lm                     # MLX inference server

cp config.example.toml config.toml         # declare your models (see below)
scripts/doctor.sh                          # validates every binary, weight path and port

macos/build-app.sh                         # builds "Local AI.app" into ~/Applications
```

Open the app, then **Models → Start** on the model you need.

<details>
<summary><b>CLI</b></summary>

<br/>

```bash
python3 localai/ctl.py open                # start the stack, open the chat
python3 localai/ctl.py model start qwen4   # load one model, block until healthy
python3 localai/ctl.py status              # service health and model states
python3 localai/ctl.py stop                # stop every model and service
scripts/pi-local                           # pi coding agent on a local model; tears down what it started
```

</details>

<details>
<summary><b>Optional: web search and agent mode</b></summary>

<br/>

- **Web search:** clone [SearXNG](https://github.com/searxng/searxng) into a venv, copy
  `examples/searxng.example.yml` to the `[search].settings` path and set a random `secret_key`.
- **Agent mode:** install [pi](https://github.com/badlogic/pi-mono) and register the local servers as
  providers (`examples/pi-models.example.json`). Models with a `pi_model` are then also exposed as
  "*model* + pi agent".
- Disable either with `enabled = false`.

</details>

## 🧩 Bring your own models

The repository ships orchestration only. Each model is an OpenAI-compatible server declared in
`config.toml`; the example file is my own model set and serves as a template.

**1. Get weights** in a format your runtime reads:

```bash
# MLX: a pre-quantized build, or quantize from the original checkpoint
hf download mlx-community/Qwen3-8B-4bit --local-dir ~/models/Qwen3-8B-4bit
mlx_lm.convert --hf-path Qwen/Qwen3-8B -q --q-bits 4 --mlx-path ~/models/Qwen3-8B-4bit

# GGUF for llama.cpp (brew install llama.cpp)
hf download <org>/<model>-GGUF --include "*Q4_K_M*" --local-dir ~/models/<model>-GGUF
```

**2. Declare the server** as a `[[models]]` entry:

```toml
[[models]]
key = "qwen3-8b"                 # id for the control API and CLI
name = "Qwen3 8B"                # shown in the Models panel
tag = "fast"
ram_gb = 6                       # weights + KV cache; counts toward safe_ram_gb
port = 8087                      # unique; Open WebUI reads http://127.0.0.1:8087/v1
health = "/v1/models"            # llama.cpp: "/health"
description = "General chat. ~4.5 GB at 4-bit."
cmd = ["~/.local/bin/mlx_lm.server", "--model", "~/models/Qwen3-8B-4bit",
       "--host", "127.0.0.1", "--port", "{port}",
       "--max-tokens", "32768",                         # mlx_lm.server stops at 512 by default
       "--temp", "0.7", "--top-p", "0.8", "--top-k", "20"]  # its default is greedy decoding
```

**3. Validate and reload:** run `scripts/doctor.sh`, then **Quit** and reopen the app. The config is
read at start-up, and Open WebUI picks the new endpoint up automatically.

<details>
<summary><b>Field reference and sizing notes</b></summary>

<br/>

| Field | Required | Meaning |
|---|:---:|---|
| `key`, `port`, `cmd` | ✅ | Identity, listen port, server command. `{port}` and `~` are expanded. |
| `name`, `tag`, `description`, `ram_gb` | | Shown in the Models panel and help. |
| `health` | | Path that returns 200 once weights are loaded. Default `/v1/models`. |
| `ready_key` | | JSON field in the health response that must be true (MTPLX answers `/health` before load). |
| `model_id` | | The id the server reports; required for the model named in `app.task_model`. |
| `pi_model` | | `<provider>/<model id>` from pi's `models.json`, to expose the model in agent mode. |

- **Decode speed is memory-bandwidth bound.** Tokens/s ≈ bandwidth ÷ bytes read per token, so a
  mixture-of-experts model with few active parameters (35B total, ~3B active) decodes several times
  faster than a dense model of the same size.
- **Budget for the KV cache**, not only the weights: long contexts add gigabytes on top of `ram_gb`.
- **Large models:** macOS caps GPU-wired memory below physical RAM. Raise it with
  `sudo sysctl iogpu.wired_limit_mb=<MB>` if a model fails to load.

</details>

## 🧰 Components

| | |
|---|---|
| 💾 **Model lifecycle** | Start/stop per model from inside the chat; off / loading / running / failed states, live memory total, warning past `safe_ram_gb`. |
| 🔎 **Web search** | Local SearXNG fans out to several engines, so one rate-limited engine does not break retrieval. Snippets go straight into context; no embedding pass. |
| 🤖 **Agent mode** | [pi](https://github.com/badlogic/pi-mono) runs per request behind an OpenAI-style bridge; reasoning and 🔧 tool steps stream into the chat. |
| 🕶️ **Ephemeral chats** | One click to a temporary chat that is never persisted. |
| 🛑 **Clean teardown** | Quit stops every process tree the app started, plus orphans from an earlier run found by port. |
| 🧪 **Tooling** | `doctor.sh` config validation · `bench.py` prefill/decode benchmark · `merge_lora_inplace.py` merges a LoRA into a 20 GB safetensors checkpoint in place on an APFS clone (no data copy). |

## 🏗️ Architecture

```mermaid
flowchart LR
    app["Local AI.app"] --> sup
    browser["Browser"] <--> webui["Open WebUI :3000"]
    browser -- "Models panel" --> sup["supervisor.py :3001"]
    sup -- "spawn / SIGTERM<br/>process groups" --> models["Model servers :8081–8086<br/>mlx-lm · llama.cpp · MTPLX"]
    sup --> webui & bridge & search
    webui -- "OpenAI API" --> models & bridge["pi_bridge.py :8090"]
    bridge --> pi["pi agent"] --> models
    webui & pi --> search["SearXNG :8888"]
```

- **Supervisor:** one process group per server, so Stop terminates the full tree (MTPLX forks a
  worker). Readiness is a health probe, optionally gated on a JSON field.
- **Control API hardening:** `POST` requires a custom `X-Local-AI` header and an allow-listed
  `Origin`. The header forces a CORS preflight, so a third-party page cannot start or stop models.
- **UI injection:** the dock is written into Open WebUI's static folder after start-up, since Open
  WebUI regenerates that folder on boot. All model metadata comes from `GET /status`.
- **pi bridge:** translates pi's JSON event stream into chat-completion chunks, mapping thinking to
  `reasoning_content` and tool calls to inline 🔧 lines.
- **Zero dependencies:** `localai/` is Python standard library only.

## 📊 Measured throughput

<sub>M3 Max · 40-core GPU · 400 GB/s · 128 GB · thinking off · reproduce with <code>scripts/bench.py</code></sub>

| Model | Runtime | Weights | Decode | Notes |
|---|---|---:|---:|---|
| Qwen4 35B-A3B (MoE, ~3B active), 4.9 bpw | mlx-lm | 34 GB | **51 tok/s** | 45 tok/s at 11k context · prefill 1,240 tok/s |
| Inkling 2 Mini, MTP speculative decoding | MTPLX | 23 GB | **49 tok/s** | turbo profile · 0.3 s to first token |
| Qwen3.8 9B, 4-bit | mlx-lm | 5 GB | **69 tok/s** | 59 tok/s at 11k context · also the background task model |

## 🗂️ Project layout

```
config.example.toml      model and service declarations (reference deployment)
localai/
  supervisor.py          process supervisor + control API
  pi_bridge.py           pi agent as an OpenAI-compatible endpoint
  ctl.py                 CLI used by the app and scripts
  config.py              config loading and validation (unique keys and ports)
  web/                   Models dock, ephemeral-chat toggle, help, loading page
macos/                   app bundle builder and icon
scripts/                 doctor.sh, pi-local, bench.py
tools/                   merge_lora_inplace.py
examples/                SearXNG settings, pi provider definitions
```

## ⚠️ Limits

- **macOS only:** the app bundle, `lsof`-based orphan cleanup and APFS clones are platform-specific.
- **Single-user, loopback only:** Open WebUI runs with authentication off on `127.0.0.1`. Do not bind it to a network interface.
- **Qwen4 on MLX** depends on the unmerged [mlx-lm#2140](https://github.com/ml-explore/mlx-lm/pull/2140) and runs from a dedicated venv.

## 🙏 Built on

<sub>[Open WebUI](https://github.com/open-webui/open-webui) · [MLX](https://github.com/ml-explore/mlx) & [mlx-lm](https://github.com/ml-explore/mlx-lm) · [llama.cpp](https://github.com/ggml-org/llama.cpp) · [MTPLX](https://github.com/youssofal/MTPLX) · [SearXNG](https://github.com/searxng/searxng) · [pi](https://github.com/badlogic/pi-mono) · the Qwen and Inkling model releases</sub>

## 📄 License

[MIT](LICENSE) © Marko Sladojević
