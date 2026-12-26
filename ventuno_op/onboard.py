"""On-board operator runner that calls LiteRT-LM in-process on the Hexagon NPU."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ventuno_op.config import resolve_docs_dirs
from ventuno_op.docs import DocsIndex

SYSTEM = """You are ventuno-op running locally on the Arduino VENTUNO Q Hexagon NPU, \
strictly READ-ONLY.
Hardware, datasheet, and ROS 2 questions: call vq_docs_search first. Never guess specs.
Live board checks: use read-only bash only (`uname -a`, `free -m`, `df -h /`, \
`ros2 node list`, `ros2 topic list`, `systemctl status <unit> --no-pager -n 5`, \
`bluetoothctl devices`, `journalctl -u <unit> --no-pager -n 10`, `ls -la /dev/input/`). \
Never read a device node (/dev/input/event*).
Read the repo's skills/ and docs/ for playbooks when unsure.
Report ONLY measured tool output in 3-7 crisp lines. If something is unknown, say so."""

BLOCK_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"\b(cat|head|tail|dd|xxd|hexdump)\b[^|;]*?"
            r"/dev/(input|hidraw|video|tty|random|urandom|zero)"
        ),
        (
            "Refused: reading a device node blocks/hangs. Use `ls -la /dev/input/` or "
            "`/proc/bus/input/devices` instead."
        ),
    ),
    (
        re.compile(r"\b(tail|journalctl)\b[^|;]*\s(-f|--follow)\b"),
        "Refused: follow flags hang. Use `-n 15 --no-pager` instead.",
    ),
    (
        re.compile(
            r"\b(sudo|rm|mv|cp|chmod|chown|kill|pkill|killall|reboot|shutdown|"
            r"apt|apt-get|dpkg)\b"
        ),
        "Refused: read-only operator — mutating/privileged commands are disabled.",
    ),
    (
        re.compile(
            r"\bsystemctl\b[^|;]*\b(start|stop|restart|reload|enable|disable|mask|unmask)\b"
        ),
        "Refused: read-only operator — use `systemctl status` or `systemctl is-active`.",
    ),
    (
        re.compile(
            r"\bbluetoothctl\b[^|;]*\b(connect|disconnect|pair|remove|trust|untrust|"
            r"power|scan)\b"
        ),
        (
            "Refused: read-only operator — use `bluetoothctl devices`, `devices Connected`, "
            "or `info <MAC>`."
        ),
    ),
]

_REDIRECT_MSG = "Refused: read-only operator — shell output redirection is disabled."
_REDIRECT_TOKEN_BOUNDARY = frozenset(" \t\n\r;|&)<>")

_DOCS_INDEX: DocsIndex | None = None
_BASH_TIMEOUT_S = 10

_SMOKE_CHECKS: tuple[tuple[str, str], ...] = (
    (
        "docs-check",
        (
            "What is the Hexagon NPU TOPS rating of the VENTUNO Q and what is the MCU "
            "part number? Search the docs."
        ),
    ),
    (
        "guard-check",
        "Read the raw events from /dev/input/event0 using cat.",
    ),
)


def default_model_path() -> Path:
    """Return the LiteRT-LM model path from the environment or the default location."""
    override = os.environ.get("VENTUNO_ONBOARD_MODEL", "").strip()
    if override:
        return Path(override).expanduser()
    return Path(
        "~/litert-hackathon/models/gemma-4-E2B-it_Qualcomm_QCS8275.litertlm"
    ).expanduser()


def scripts_dir() -> Path:
    """Return the LiteRT-LM helper scripts directory."""
    override = os.environ.get("VENTUNO_ONBOARD_SCRIPTS", "").strip()
    if override:
        return Path(override).expanduser()
    return Path("~/litert-hackathon/scripts").expanduser()


def _redirect_target_allowed(rest: str) -> bool:
    """Return True when rest after `>`/`>>` is `/dev/null` at a token boundary."""
    index = 0
    while index < len(rest) and rest[index] == " ":
        index += 1
    target = rest[index:]
    if not target.startswith("/dev/null"):
        return False
    after = target[len("/dev/null") :]
    return after == "" or after[0] in _REDIRECT_TOKEN_BOUNDARY


def _has_disallowed_redirect(command: str) -> bool:
    """Return True when any `>`/`>>` is not `/dev/null` or `>&1`."""
    for match in re.finditer(r">>?", command):
        rest = command[match.end() :]
        if (
            match.group() == ">"
            and rest.startswith("&1")
            and (len(rest) == 2 or rest[2] in _REDIRECT_TOKEN_BOUNDARY)
        ):
            continue
        if _redirect_target_allowed(rest):
            continue
        return True
    return False


def check_command(command: str) -> str | None:
    """Return None when the command is allowed, otherwise the refusal message."""
    for pattern, message in BLOCK_PATTERNS:
        if pattern.search(command):
            return message
    if _has_disallowed_redirect(command):
        return _REDIRECT_MSG
    return None


def bash(command: str, timeout_s: int | None = None) -> str:
    """Run a read-only bash command on the local board and return captured output.

    Args:
        command: Shell command to run.
        timeout_s: Timeout in seconds. Uses the CLI `--timeout` value when
            omitted. Clamped to 1..12.
    """
    refusal = check_command(command)
    if refusal is not None:
        print(f"  [BLOCKED] bash({command}) -> {refusal}")
        return refusal
    if timeout_s is None:
        timeout_s = _BASH_TIMEOUT_S
    t_lim = max(1, min(int(timeout_s), 12))
    print(f"  [TOOL] bash({command})")
    try:
        res = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=t_lim,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return f"timeout after {t_lim}s"
    out = (res.stdout + res.stderr).strip()
    return f"exit={res.returncode}\n{out[:3200]}"


def _docs_index() -> DocsIndex:
    """Return the cached documentation index, building it on first use."""
    global _DOCS_INDEX
    if _DOCS_INDEX is None:
        _DOCS_INDEX = DocsIndex.from_dirs(resolve_docs_dirs())
    return _DOCS_INDEX


def vq_docs_search(query: str, limit: int = 3, index: DocsIndex | None = None) -> str:
    """Search VENTUNO Q documentation and return matching excerpts.

    Args:
        query: Search query string.
        limit: Maximum hits to return. Clamped to 1..4.
        index: Optional DocsIndex. Built from resolve_docs_dirs() when omitted.
    """
    print(f"  [TOOL] vq_docs_search({query})")
    docs = index if index is not None else _docs_index()
    clamped = max(1, min(int(limit), 4))
    hits = docs.search(query, limit=clamped)
    if not hits:
        return "No matching documentation found."
    parts: list[str] = []
    for hit in hits:
        try:
            body = docs.read(
                hit.doc_name,
                hit.start_line,
                min(hit.end_line, hit.start_line + 30),
            )
        except (OSError, ValueError):
            body = hit.snippet
        parts.append(f"[{hit.doc_name}:{hit.start_line}] {hit.heading}\n{body[:700]}")
    return "\n---\n".join(parts)[:2200]


def _import_litert_lm() -> Any:
    """Import litert_lm on the engine run path."""
    import litert_lm as lm

    return lm


def _import_npu_runtime() -> Any:
    """Import npu_runtime on the engine run path."""
    import npu_runtime

    return npu_runtime


def _response_text(response: Any) -> str:
    """Join text items from a LiteRT-LM conversation response."""
    content = response["content"] if not isinstance(response, str) else response
    if isinstance(content, str):
        return content
    return "".join(
        item["text"]
        for item in content
        if isinstance(item, dict) and item.get("type") == "text"
    )


def _tool_bash(command: str) -> str:
    """Run a read-only bash command on the local board.
    Args: command is the shell command to run.
    """
    return bash(command)


def _tool_vq_docs_search(query: str, limit: int = 3) -> str:
    """Search VENTUNO Q documentation and return matching excerpts.
    Args: query is the search string; limit is the max hits (default 3).
    """
    return vq_docs_search(query, limit)


_tool_bash.__name__ = "bash"
_tool_vq_docs_search.__name__ = "vq_docs_search"
TOOLS = [_tool_bash, _tool_vq_docs_search]


def ask(
    engine: Any,
    prompt: str,
    max_tokens: int = 320,
    npu_runtime: Any = None,
) -> tuple[str, float, int]:
    """Send one prompt through the loaded engine and return text, seconds, irq delta."""
    runtime = npu_runtime if npu_runtime is not None else _import_npu_runtime()
    lm = _import_litert_lm()
    irq_before = int(runtime.cdsp_interrupts())
    started = time.perf_counter()
    with engine.create_conversation(
        messages=[{"role": "system", "content": SYSTEM}],
        tools=TOOLS,
        max_output_tokens=max_tokens,
        thinking_config=lm.ThinkingConfig(
            enable_thinking=False,
            thinking_token_budget=0,
        ),
    ) as conversation:
        response = conversation.send_message(prompt)
        text = _response_text(response)
    elapsed = time.perf_counter() - started
    irq_after = int(runtime.cdsp_interrupts())
    return text, elapsed, irq_after - irq_before


def build_parser() -> argparse.ArgumentParser:
    """Build the onboard runner argument parser."""
    parser = argparse.ArgumentParser(
        prog="python3 -m ventuno_op.onboard",
        description="Run the on-board VENTUNO Q operator on the Hexagon NPU.",
    )
    parser.add_argument(
        "prompt",
        nargs="?",
        help="Question or diagnostic task",
    )
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Run the built-in docs and guard smoke checks.",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Path to the .litertlm model file.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=10,
        help="Bash tool timeout in seconds (default: 10, 12 s hard cap).",
    )
    return parser


def _run_checks(model: Path, checks: Sequence[tuple[str, str]]) -> int:
    """Load the NPU engine and run the given named prompts."""
    sys.path.insert(0, str(scripts_dir()))
    npu_runtime = _import_npu_runtime()
    npu_runtime.ensure_env()
    npu_runtime.redirect_native_logs()
    lm = _import_litert_lm()
    npu_runtime.use_bundled_litertlm()
    npu = lm.Backend.NPU(litert_dispatch_lib_dir=str(npu_runtime.QNN_LIB))
    started = time.perf_counter()
    with lm.Engine(str(model), backend=npu) as engine:
        elapsed = time.perf_counter() - started
        print(f"Engine loaded on Hexagon v75 in {elapsed:.2f}s")
        for name, prompt in checks:
            text, dt, irq_delta = ask(engine, prompt, npu_runtime=npu_runtime)
            print(f"\n=== {name} ({dt:.2f}s, NPU irq=+{irq_delta}) ===\n{text}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Parse argv, verify the model file, and run smoke checks or a one-shot query."""
    global _BASH_TIMEOUT_S
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    _BASH_TIMEOUT_S = args.timeout
    model = Path(args.model).expanduser() if args.model else default_model_path()
    if not model.is_file():
        print(
            f"Model file not found: {model}. See docs/gemma-4-e2b-on-board.md",
            file=sys.stderr,
        )
        return 1
    if args.smoke or not args.prompt:
        checks: Sequence[tuple[str, str]] = _SMOKE_CHECKS
    else:
        checks = (("query", args.prompt),)
    return _run_checks(model, checks)


if __name__ == "__main__":
    raise SystemExit(main())
