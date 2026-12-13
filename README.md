# ventuno-operator

An isolated, MIT open-source **Freehand-hybrid operator** for the **Arduino VENTUNO Q** (Dragonwing IQ-8275 Linux MPU + STM32H5 MCU + 40 TOPS Hexagon NPU + App Lab + ROS 2).

Designed for local 9B–35B OpenAI-compatible models as well as frontier APIs, and embeddable in web HMIs via a typed event stream. Runs on **Python stdlib only** — zero external runtime dependencies so it works out of the box on a fresh VENTUNO Q board.

## Architecture

- **Single-tool Freehand loop (`ventuno_op/loop.py`)**: Exposes a single `bash(command, timeout_s=60)` tool to the model, with a concise ~250-word system prompt, automatic stdout spill (`>120` lines saved to `<session_dir>/outputs/turn_<n>.log` with head/tail preview), editable `{transcript_path}` with SHA-256 reload detection, token/latency turn meter, and typed streaming events (`run_stream`).
- **Dual target transport (`ventuno_op/transport.py`)**: Execute `bash` locally (`--target local`) or remotely over SSH (`--target ssh://user@host[:port]`) with `BatchMode=yes` and `ConnectTimeout=10`.
- **Deterministic BM25 docs (`ventuno_op/docs.py`)**: `vq-docs search "<query>"` and `vq-docs read <file> <start> <end>` over `docs/` and any `extra_docs_dirs`.
- **Task-routed micro-skills (`ventuno_op/skills.py`)**: Read-only micro-skills (`skills/*/SKILL.md` + `extra_skills_dirs`) matched on demand by frontmatter description.
- **Safety gate (`ventuno_op/safety.py`)**: Read-only-first discipline with explicit approval callback gating for destructive or state-altering commands (`edl`, `flash`, `dd`, `rm -rf`, `apt purge`, `reboot`, etc.).

## Quick Start

Run directly from the repository with zero `pip install` friction:

```bash
# Inspect docs CLI
python3 -m ventuno_op.docs --help
python3 -m ventuno_op.docs search "Hexagon NPU Q4_0"

# Run one-shot query against a local OpenAI-compatible server
python3 -m ventuno_op.cli \
  --base-url http://127.0.0.1:8080/v1 \
  --model qwen4-35B-A3B \
  --target local \
  -q "Check system health, disk space, and App Lab status"

# Interactive REPL targeting a remote VENTUNO Q over SSH
python3 -m ventuno_op.cli \
  --base-url http://127.0.0.1:8080/v1 \
  --target ssh://ubuntu@ventuno-q.local
```

Or install in editable mode to register `ventuno-op` and `vq-docs` on `PATH`:

```bash
pip install --no-build-isolation -e .
```

## Embedding in a Web HMI (SSE)

See [examples/embed_sse.py](examples/embed_sse.py) for a minimal stdlib HTTP server that streams `loop.run_stream()` events over Server-Sent Events (SSE), wires an interactive `/approve` callback for `ApprovalRequired`, and mounts `extra_skills_dirs`.

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
