# ventuno-operator

**An MIT open-source, Freehand-hybrid AI operator for the Arduino VENTUNO Q**, built for local models on the board's Hexagon NPU by default (Gemma 4 E2B via LiteRT-LM), plus laptop-driven local (`qwen4` / `llama.cpp` / Ollama) and frontier APIs, with **zero external Python dependencies**.

> **Linux MPU (Dragonwing IQ-8275) · STM32H5 MCU · 40 TOPS Hexagon NPU · Arduino App Lab · ROS 2**

---

## Why this exists

Most coding/ops agents break on edge hardware + local models for one of two reasons:
1. **Heavy frameworks** ship 14k+ token system prompts and 20+ rigid tools — choking local model prefill before the first token.
2. **Zero-guidance loops** (pure Freehand) leave 9B–35B models guessing board-specific pinouts, `arduino-app-cli` flags, or ROS 2 DDS quirks.

`ventuno-operator` takes a **Freehand-hybrid** middle path:

- **One tool (`bash`)** — the model batches multi-step checks into single shell scripts instead of burning turns.
- **~1.7k-token initial prompt** — fast prefill on local unified memory / edge GPUs.
- **Surgical retrieval (`vq-docs`)** — deterministic Okapi BM25 search + exact line-range reads (`300` tokens instead of dumping a `25,000`-token manual).
- **Task-routed micro-skills (`skills/`)** — tiny, read-only playbooks (`ventuno-bringup`, `app-lab-deploy`, `npu-qnn`, `gpio-peripherals`, `edl-recovery`, and `ros2-*` edge triage) loaded only when relevant.
- **Editable context + auto stdout spill** — noisy `dmesg`/`colcon`/`journalctl` outputs (>120 lines) spill to a log file with head/tail previews. Spills of 20 KB or more are also summarised by a local ANE lane (`VENTUNO_ANE_URL`, model `gemma4-e2b-ane`), with a silent fallback to the head/tail preview. The model can prune `{transcript_path}` itself.
- **On-board NPU Gemma** — a LiteRT-LM build of Gemma 4 E2B runs on the VENTUNO Q's Hexagon NPU with no laptop, LAN, or cloud. See [`docs/gemma-4-e2b-on-board.md`](docs/gemma-4-e2b-on-board.md).
- **Pure Python 3.11+ stdlib** — no `pip` dependency tree; runs on your laptop over SSH or directly on the VENTUNO Q.

---

## Architecture

![ventuno-operator 4-layer architecture](docs/architecture.svg)

## Measured in the field

### On-board Gemma 4 E2B (Hexagon NPU, LiteRT-LM) — measured on a VENTUNO Q, 24 Dec 2026
- engine load 0.66 s · docs index 15,761 chunks / 4,745 docs in 3.1 s · peak RSS 942 MiB · text answer 0.55 s / +44 NPU interrupts
- live health audit (`uptime`, `free -m`, `df -h /`): 3.01 s, +242 IRQs, exact live numbers reported
- datasheet lookup via `vq_docs_search`: 2.48 s, +190 IRQs, correct answer (1.71 A; MP5077GG-Z)
- abstention (info not in docs): 1.65 s, +132 IRQs — said it cannot know, guessed nothing
- tool turns: one tool turn 1.82 s; combined kiosk + Bluetooth diagnostic 8.66 s (+722); blocked device-node read 1.94 s (+168); Bluetooth diagnostic 2.75 s (+210)
- 36-question board + ROS 2 bench: 44.9 s total, 0.92 s median, 1.25 s mean; recall 27/28; ROS 2 10/10; hardware datasheet 10/12; abstention 8/8; 30/36 auto-verified, 31/36 hand-verified
- vision: `parrot.jpg` 0.70 s load / 2.60 s gen / 1,217 MiB; live camera frame 0.76 s load / 3.73 s gen / 1,211 MiB, +272 IRQs

### Laptop-driven local qwen4-35B-A3B (comparison) — over SSH to VENTUNO Q
- **Board health audit:** 4 turns, ~48 s wall clock, 1,724 Turn-1 prompt tokens, **$0 API cost**.
- **ROS 2 graph triage:** 5 turns — isolated a `ROS_AUTOMATIC_DISCOVERY_RANGE` (`LOCALHOST` vs `SUBNET` daemon) mismatch, enumerated live nodes/topics, measured topic `hz` & JPEG frame freshness, and flagged a dead-input topic (`0` publishers / `1` subscriber) without touching state.

---

## Quick Start

1. Install the model on the board. Follow [`docs/gemma-4-e2b-on-board.md`](docs/gemma-4-e2b-on-board.md).

2. On the board, clone and run the operator directly on the NPU:

```bash
git clone https://github.com/BOTIQ-MACHINA/ventuno-operator.git ~/ventuno-operator
cd ~/ventuno-operator
PYTHONPATH=. ~/litert-hackathon/.venv-lm/bin/python -m ventuno_op.onboard \
  "Check OS, disk, memory, and active ROS 2 nodes/topics."
```

`--smoke` runs two quick checks. `--model PATH` sets the model file. `--timeout N` sets the bash tool timeout (default 10 s, 12 s hard cap).

### Driving the board from a laptop

Use this path when you do not want to run the model on the board. Clone and run with Python `>=3.11` (no `pip install` required):

```bash
git clone https://github.com/BOTIQ-MACHINA/ventuno-operator.git
cd ventuno-operator

# 1) Search built-in VENTUNO Q & ROS 2 docs
python3 -m ventuno_op.docs search "Hexagon NPU Q4_0"
python3 -m ventuno_op.docs search "QoS durability ROS_DOMAIN_ID"

# 2) One-shot health check against a remote VENTUNO Q over SSH (local llama.cpp / Ollama)
python3 -m ventuno_op.cli \
  --base-url http://127.0.0.1:18090/v1 \
  --model qwen4 \
  --target ssh://arduino@ventunoq \
  -q "Check OS, disk, memory, App Lab apps, and active ROS 2 nodes/topics."

# 3) Interactive REPL directly on the board
python3 -m ventuno_op.cli \
  --base-url http://127.0.0.1:11434/v1 \
  --model qwen4 \
  --target local
```

Optional editable install (adds `ventuno-op` and `vq-docs` to `PATH`):

```bash
pip install --no-build-isolation -e .
```

Use `--json` for NDJSON event streaming (`turn_start`, `meter`, `tool_call`, `tool_output`, `approval_required`, `transcript_edited`, `final_answer`, `error`).

---

## Included Skills & Docs

### Micro-skills (`skills/`)
- **Board & Hardware:** `ventuno-bringup`, `app-lab-deploy`, `npu-qnn`, `gpio-peripherals`, `edl-recovery`
- **ROS 2 Edge Debugging:** `ros2-graph-triage`, `ros2-edge-node-ops`, `ros2-camera-and-images`

### Docs (`docs/` + optional upstream ROS 2 cache)
- `docs/ventuno-q-overview.md` — IQ-8275, STM32H5 MCU, Bridge, memory/storage layout
- `docs/app-lab-cli.md` — `arduino-app-cli` lifecycle, Bricks, logs, cleanup
- `docs/npu-and-local-ai.md` — Hexagon NPU / QNN vs `llama.cpp` / GGUF tradeoffs
- `docs/gemma-4-e2b-on-board.md` — install and run Gemma 4 E2B on the Hexagon NPU with LiteRT-LM (text, image, audio, tool calling)
- `docs/ros2-on-edge.md`, `docs/ros2-qos-and-dds.md`, `docs/ros2-cli-cheatsheet.md` — QoS matrices, `ROS_DOMAIN_ID`, DDS discovery, `ros2 topic/node/doctor`

To index the full official upstream ROS 2 documentation locally (not vendored into git; upstream `LICENSE`/`NOTICE` preserved):

```bash
./scripts/fetch_ros2_docs.sh
```

This shallow-clones `ros2/ros2_documentation` (CC-BY-4.0) and `ros2/design` (Apache-2.0) into `${XDG_CACHE_HOME:-$HOME/.cache}/ventuno-operator/ros2-docs`, which `vq-docs` and `ventuno-op` automatically index (`.md` and `.rst`). You can also pass `--extra-docs-dir` or `VENTUNO_DOCS_DIRS=/path/a:/path/b`.

---

## Embedding in Your Own HMI / Web UI

`ventuno_op.loop.run_stream()` is a pure-Python generator yielding typed event objects, with an explicit `approval_cb` hook for destructive commands (`edl`, `flash`, `dd`, `rm -rf`, `apt purge`, `reboot`, `mkfs`).

- Mount private/application-specific runbooks at runtime with `--extra-skills-dir` and `--extra-docs-dir` while keeping the open-source core clean.
- See [`examples/embed_sse.py`](examples/embed_sse.py) for a working stdlib SSE server + `/approve` endpoint.

---

## Safety Model

- **Read-only by default:** the prompt and safety gate enforce inspection before mutation.
- **Fail-closed approvals:** destructive commands raise `ApprovalRequired` and are denied unless an interactive prompt or custom `approval_cb` approves them (or `--yes` is explicitly passed).

---

## Tests

```bash
python3 -m unittest discover -s tests -v
```

---

Built by **[BOTIQ MACHINA](https://github.com/BOTIQ-MACHINA)** · Released under the [MIT License](LICENSE).
