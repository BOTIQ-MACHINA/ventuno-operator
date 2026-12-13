# ventuno-operator

**An MIT open-source, Freehand-hybrid AI operator for the Arduino VENTUNO Q** — built to run fast on local 9B–35B models (`qwen4-35B-A3B`, `inkling`, Ollama / `llama.cpp`) as well as frontier APIs, with **zero external Python dependencies**.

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
- **Editable context + auto stdout spill** — noisy `dmesg`/`colcon`/`journalctl` outputs (>120 lines) spill to log files with head/tail previews, and the model can prune `{transcript_path}` itself.
- **Pure Python 3.11+ stdlib** — no `pip` dependency tree; runs on your laptop over SSH or directly on the VENTUNO Q.

---

## Architecture

```mermaid
flowchart TB
    subgraph Entry["Interfaces (Typed Event Stream)"]
        CLI["ventuno-op CLI<br/>REPL · -q · --json"]
        HMI["Web HMI / SSE<br/>examples/embed_sse.py"]
    end

    subgraph Harness["Freehand-Hybrid Harness (ventuno_op/loop.py)"]
        Router["Skill Router (skills.py)<br/>BM25 match on frontmatter<br/>+ --extra-skills-dir"]
        Prompt["Minimal Prompt (~1.7k tok)<br/>~250-word Freehand core<br/>+ matched micro-skill"]
        LLM["OpenAI-Compat Model<br/>qwen4 · inkling · Ollama · API"]
        Tool["Single Tool: bash(cmd, timeout_s)"]
        Spill["Auto Stdout Spill<br/>>120L → turn_N.log + head/tail"]
        Transcript["Editable {transcript_path}<br/>SHA-256 change reload + Turn Meter"]

        Router --> Prompt --> LLM
        LLM -->|tool_call| Tool
        Spill --> Transcript --> LLM
    end

    subgraph Knowledge["Surgical Knowledge (docs.py)"]
        VQDocs["vq-docs CLI<br/>BM25 search · line-range read"]
        Docs["docs/ + VENTUNO_DOCS_DIRS<br/>+ cached ros2-docs (.md/.rst)"]
        VQDocs --> Docs
    end

    subgraph Execution["Safety & Dual Transport"]
        Safety["safety.py<br/>Read-only first · fail-closed<br/>ApprovalRequired gate"]
        Local["--target local<br/>subprocess bash"]
        SSH["--target ssh://user@host<br/>BatchMode · ConnectTimeout=10"]
        Board["Arduino VENTUNO Q<br/>Linux · App Lab · NPU · ROS 2"]

        Safety -->|approved| Local & SSH --> Board
    end

    CLI & HMI <-->|run_stream events / approval_cb| Harness
    Tool --> Safety
    Tool -.->|vq-docs search / read| VQDocs
    Board -->|stdout / exit_code| Spill
```

### Measured in the field (local `qwen4-35B-A3B` over SSH to VENTUNO Q)
- **Board health audit:** 4 turns, ~48 s wall clock, 1,724 Turn-1 prompt tokens, **$0 API cost**.
- **ROS 2 graph triage:** 5 turns — isolated a `ROS_AUTOMATIC_DISCOVERY_RANGE` (`LOCALHOST` vs `SUBNET` daemon) mismatch, enumerated live nodes/topics, measured topic `hz` & JPEG frame freshness, and flagged a dead-input topic (`0` publishers / `1` subscriber) without touching state.

---

## Quick Start

Clone and run directly with Python `>=3.11` (no `pip install` required):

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
