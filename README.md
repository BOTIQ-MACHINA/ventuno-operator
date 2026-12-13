# ventuno-operator

An isolated, MIT open-source **Freehand-hybrid operator** for the **Arduino VENTUNO Q** (Dragonwing IQ-8275 Linux MPU + STM32H5 MCU + 40 TOPS Hexagon NPU + App Lab + ROS 2).

Designed for local 9B–35B OpenAI-compatible models as well as frontier APIs, and embeddable in web HMIs via a typed event stream. Runs on **Python stdlib only** — zero external runtime dependencies so it works out of the box on a fresh VENTUNO Q board.

## Architecture

- **Single-tool Freehand loop (`ventuno_op/loop.py`)**: Exposes a single `bash(command, timeout_s=60)` tool to the model, with a concise ~250-word system prompt, automatic stdout spill (`>120` lines saved to `<session_dir>/outputs/turn_<n>.log` with head/tail preview), editable `{transcript_path}` with SHA-256 reload detection, token/latency turn meter, and typed streaming events (`run_stream`).
- **Dual target transport (`ventuno_op/transport.py`)**: Execute `bash` locally (`--target local`) or remotely over SSH (`--target ssh://user@host[:port]`) with `BatchMode=yes` and `ConnectTimeout=10`.
- **Deterministic BM25 docs (`ventuno_op/docs.py`)**: `vq-docs search "<query>"` and `vq-docs read <file> <start> <end>` over `docs/` (including `ros2-on-edge.md`, `ros2-qos-and-dds.md`, and `ros2-cli-cheatsheet.md`), `VENTUNO_DOCS_DIRS`, any `extra_docs_dirs`, and optionally cached upstream ROS 2 docs.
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

## Documentation & Upstream ROS 2 Docs

Built-in MIT documentation lives in `docs/`, including:
- `docs/ros2-on-edge.md` — edge sourcing, discovery, QoS, and camera bandwidth
- `docs/ros2-qos-and-dds.md` — QoS durability/reliability compatibility, `ROS_DOMAIN_ID`, discovery range, and RMW (`rmw_fastrtps_cpp` / `rmw_cyclonedds_cpp`) configuration
- `docs/ros2-cli-cheatsheet.md` — `ros2 topic`, `ros2 node`, `ros2 service`, `ros2 doctor`, and `ros2 daemon` debugging

Both `OperatorConfig.resolved_docs_dirs()` (`ventuno-op`) and `vq-docs` resolve documentation directories in order:
1. Built-in `docs/` (or `OperatorConfig.docs_dir` if overridden)
2. `${XDG_CACHE_HOME:-$HOME/.cache}/ventuno-operator/ros2-docs` (auto-included if present)
3. Colon-separated directories from `VENTUNO_DOCS_DIRS` (e.g. `export VENTUNO_DOCS_DIRS=/path/one:/path/two`)
4. Explicit `extra_docs_dirs` / `--extra-docs-dir` / `--docs-dir` flags

To optionally index official upstream ROS 2 docs locally (not vendored into git; upstream `LICENSE`/`NOTICE` preserved):

```bash
./scripts/fetch_ros2_docs.sh
```

This shallow-clones `ros2/ros2_documentation` (CC-BY-4.0) and `ros2/design` (Apache-2.0) into `${XDG_CACHE_HOME:-$HOME/.cache}/ventuno-operator/ros2-docs`, after which `vq-docs` and `ventuno-op` automatically include them (indexing both `.md` and `.rst` files).

## Embedding in a Web HMI (SSE)

See [examples/embed_sse.py](examples/embed_sse.py) for a minimal stdlib HTTP server that streams `loop.run_stream()` events over Server-Sent Events (SSE), wires an interactive `/approve` callback for `ApprovalRequired`, and mounts `extra_skills_dirs`.

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
