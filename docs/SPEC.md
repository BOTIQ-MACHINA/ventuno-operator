# ventuno-operator — Build Spec (v1)

An isolated, MIT open-source **Freehand-hybrid operator** for the **Arduino VENTUNO Q** (Linux + MCU + NPU + App Lab + ROS 2), designed for local 9B–35B models (`qwen4-35B-A3B`, `inkling`) as well as frontier APIs, and embeddable in web HMIs (e.g. OZ UI).

**Strict isolation rule:** Zero proprietary project/cell references (no `pti-cell`, `objectzero`, customer names, or private IPs). Generic VENTUNO Q hardware, Debian/Ubuntu, `arduino-app-cli`, NPU/QNN, and ROS 2 only.

---

## Architecture

```
ventuno-operator/
├── pyproject.toml               # Python >=3.11, minimal deps (zero heavy frameworks; stdlib + httpx/openai-compat)
├── README.md
├── LICENSE                      # MIT
├── ventuno_op/
│   ├── __init__.py
│   ├── config.py                # OperatorConfig: base_url, model, target (local | ssh://user@host), extra_skills_dirs, extra_docs_dirs
│   ├── transport.py             # TargetRunner: executes bash commands either locally or via ssh (batch-friendly, timeout, exit code)
│   ├── docs.py                  # Deterministic BM25 index + CLI (`vq-docs search` / `vq-docs read <file> <start> <end>`)
│   ├── skills.py                # Task-routed micro-skill loader (reads frontmatter descriptions, loads matched skill on demand; supports extra_skills_dirs)
│   ├── safety.py                # Read-only-first + destructive-command gate (edl, dd, rm -rf, apt purge, reboot, flash) with callback hook
│   ├── loop.py                  # Freehand-style agent loop: 1 `bash` tool, editable `{transcript_path}`, auto stdout spill (>120 lines -> file + head/tail), turn meter, yields typed Events
│   └── cli.py                   # `ventuno-op` CLI: interactive REPL + `-q` one-shot + `--target local|ssh://...` + `--base-url` + `--model`
├── docs/                        # Public VENTUNO Q reference docs (markdown)
│   ├── ventuno-q-overview.md    # Dragonwing IQ-8275, 16GB LPDDR5, 40 TOPS NPU, STM32H5 MCU, Bridge, App Lab
│   ├── app-lab-cli.md           # `arduino-app-cli` commands, bricks, model install/list, logs, cleanup
│   ├── npu-and-local-ai.md      # Hexagon NPU / QNN vs llama.cpp Vulkan/CPU, GGUF quirks
│   └── ros2-on-edge.md          # Sourcing ROS 2, DDS discovery, QoS, camera compressed vs raw
├── skills/                      # Read-only micro-skills (500–1500 tokens each)
│   ├── ventuno-bringup/SKILL.md
│   ├── app-lab-deploy/SKILL.md
│   ├── npu-qnn/SKILL.md
│   ├── gpio-peripherals/SKILL.md
│   ├── edl-recovery/SKILL.md
│   ├── ros2-camera-and-images/SKILL.md   # (copied from hermes-ros2-console; adapt tool refs to bash/ros2 CLI equivalents while keeping core rules)
│   ├── ros2-edge-node-ops/SKILL.md       # (same)
│   └── ros2-graph-triage/SKILL.md        # (same)
├── examples/
│   └── embed_sse.py             # Minimal example showing a web HMI consuming `loop.run_stream()` events + approval callback + `extra_skills_dirs`
└── tests/
    ├── test_docs.py             # BM25 search + surgical line-range read + extra_docs_dirs
    ├── test_skills.py           # Micro-skill discovery + task routing + extra_skills_dirs
    ├── test_safety.py           # Destructive command detection + approval callback allow/deny
    ├── test_transport.py        # Local bash execution + ssh command construction (mocked/unit)
    └── test_loop.py             # Mocked OpenAI-compat server: 1-tool bash loop, editable transcript reload, stdout spill (>120 lines), turn meter, typed event stream
```

## Key Design Requirements

1. **Freehand-style minimal system prompt (~250 words):**
   - Only 1 tool exposed to the model: `bash(command: str, timeout_s: int = 60)`.
   - Instruct the model on:
     - `vq-docs search "<query>"` and `vq-docs read <file> <start> <end>` for VENTUNO Q facts (never guess pinouts, CLI flags, or paths).
     - `{transcript_path}`: editable context file written after every turn; model can prune stale sections via `bash`.
     - Measure-before-claiming: run commands on the target, report actual output.
     - Read-only first; destructive commands require user approval.
2. **Typed Event Stream (`loop.py`):**
   - `run_stream(prompt, config, approval_cb=...)` yields dataclasses/dicts:
     `TurnStart`, `ToolCall`, `ToolOutput`, `TranscriptEdited`, `ApprovalRequired`, `Meter`, `FinalAnswer`, `Error`.
   - This makes both `cli.py` and web HMIs (OZ UI) first-class consumers.
3. **Editable Context + Auto Stdout Spill (`loop.py`):**
   - Write formatted transcript to `{transcript_path}` after each turn; track SHA-256 hash. Before next LLM call, if file hash changed, parse/load the edited transcript as the new context and emit `TranscriptEdited`.
   - If `bash` stdout+stderr exceeds 120 lines, write full output to a scratch file under `<session_dir>/outputs/turn_<n>.log` and place head (40 lines) + tail (40 lines) + path in the tool result.
4. **Dual Target (`transport.py`):**
   - `--target local`: executes via `subprocess` in `bash`.
   - `--target ssh://user@host[:port]`: executes via `ssh` (`BatchMode=yes`, `ConnectTimeout=10`) with clean quoting so the model still just calls `bash(...)`.
5. **Defer `/learn` (skill writing) to v2:**
   - `skills/` is strictly read-only in v1.
6. **Zero external runtime bloat:**
   - Use Python 3.11+ stdlib (`urllib.request`, `json`, `subprocess`, `dataclasses`, `hashlib`, `pathlib`, `argparse`, `re`, `math`) so `ventuno-operator` can run directly on a fresh VENTUNO Q Debian/Ubuntu board with zero `pip install` friction! (Put `[project.scripts]` in `pyproject.toml` for `ventuno-op` and `vq-docs`.)

## Acceptance Criteria

Run with `python3 -m unittest discover -s tests -v`:
- All unit tests pass with exit code 0, covering:
  - `vq-docs` search & surgical read + `extra_docs_dirs`
  - `skills` routing & `extra_skills_dirs`
  - `safety` destructive-command blocking & approval callback
  - `transport` local execution & ssh command building
  - `loop` end-to-end against a local mock HTTP OpenAI-compat server (tool call -> bash -> stdout spill -> transcript edit detection -> meter -> final answer).
- `python3 -m ventuno_op.cli --help` and `python3 -m ventuno_op.docs --help` exit 0.
