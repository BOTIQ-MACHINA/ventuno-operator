"""Freehand-style single-tool agent loop with typed streaming events."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterator

from ventuno_op.config import OperatorConfig
from ventuno_op.safety import ApprovalCallback, request_approval
from ventuno_op.skills import (
    discover_skills,
    format_loaded_skills,
    route_skills,
)
from ventuno_op.transport import TargetRunner

BASH_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "bash",
        "description": (
            "Execute a bash command on the configured target (local or SSH). "
            "Use for read-only inspection, diagnostics, vq-docs lookups, and "
            "editing the session transcript when pruning stale context."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The bash command to execute.",
                },
                "timeout_s": {
                    "type": "integer",
                    "description": "Execution timeout in seconds (default 60).",
                    "default": 60,
                },
            },
            "required": ["command"],
        },
    },
}

SYSTEM_PROMPT_TEMPLATE = """You are ventuno-op, a concise, disciplined operator for the Arduino VENTUNO Q (Linux MPU + STM32H5 MCU + Hexagon NPU + App Lab + ROS 2).

You have exactly one tool: `bash(command, timeout_s=60)`.

Operating rules:
1. **Docs before guessing:** Never guess pinouts, voltage domains, CLI flags, NPU parameters, or device paths. Run `vq-docs search "<query>"` to find relevant sections, then `vq-docs read <file> <start> <end>` to inspect exact lines.
2. **Measure before claiming:** Run commands on the target via `bash` and report only what you directly observed in command output. If a check was not run or failed, state that clearly.
3. **Read-only first:** Inspect state with non-destructive commands (`uname`, `df`, `free`, `lsusb`, `arduino-app-cli ... list/ps/logs`, `ros2 topic list/info/hz`) before proposing changes. Destructive or state-altering commands (`edl`, flashing, `dd`, `rm -rf`, `apt purge`, `reboot`) are gated by user approval; explain why before attempting them.
4. **Editable transcript:** Your conversation state is mirrored to `{transcript_path}` after each turn. If the context grows noisy with stale command outputs, you may prune obsolete `## [...]` sections in `{transcript_path}` via `bash`; changes are automatically reloaded on the next turn.
5. **Brevity & precision:** Keep final answers compact, citing exact commands, file paths, and measured values.
"""


@dataclass
class OperatorEvent:
    """Base class for typed streaming events yielded by run_stream()."""

    type: str = ""

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["type"] = self.type
        return payload


@dataclass
class TurnStart(OperatorEvent):
    turn: int = 0
    max_turns: int = 0
    type: str = "turn_start"


@dataclass
class ToolCall(OperatorEvent):
    turn: int = 0
    tool: str = "bash"
    command: str = ""
    timeout_s: int = 60
    call_id: str = ""
    type: str = "tool_call"


@dataclass
class ApprovalRequired(OperatorEvent):
    turn: int = 0
    command: str = ""
    reason: str = ""
    approved: bool = False
    type: str = "approval_required"


@dataclass
class ToolOutput(OperatorEvent):
    turn: int = 0
    command: str = ""
    exit_code: int = 0
    output: str = ""
    spilled: bool = False
    spill_path: str | None = None
    timed_out: bool = False
    call_id: str = ""
    type: str = "tool_output"


@dataclass
class TranscriptEdited(OperatorEvent):
    turn: int = 0
    transcript_path: str = ""
    old_sha256: str = ""
    new_sha256: str = ""
    message_count: int = 0
    type: str = "transcript_edited"


@dataclass
class Meter(OperatorEvent):
    turn: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cumulative_tokens: int = 0
    elapsed_ms: int = 0
    type: str = "meter"


@dataclass
class FinalAnswer(OperatorEvent):
    turn: int = 0
    text: str = ""
    cumulative_tokens: int = 0
    type: str = "final_answer"


@dataclass
class Error(OperatorEvent):
    turn: int | None = None
    message: str = ""
    type: str = "error"


_SECTION_HEADER_RE = re.compile(
    r"^##\s+\[(\d+)\]\s+(USER|ASSISTANT|TOOL)(?:\s+(.*))?$"
)
_TOOL_CALLS_COMMENT_RE = re.compile(r"^<!--\s*tool_calls:\s*(\[.*\])\s*-->$")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def render_transcript(messages: list[dict[str, Any]]) -> str:
    """Serialize conversation messages into an editable markdown transcript."""
    blocks: list[str] = ["<!-- ventuno-op transcript v1 -->"]
    for idx, msg in enumerate(messages, start=1):
        role = str(msg.get("role", "user")).upper()
        if role == "USER":
            blocks.append(f"## [{idx}] USER\n{msg.get('content') or ''}")
        elif role == "ASSISTANT":
            header = f"## [{idx}] ASSISTANT"
            lines = [header]
            tool_calls = msg.get("tool_calls")
            if tool_calls:
                lines.append(
                    f"<!-- tool_calls: {json.dumps(tool_calls, ensure_ascii=False)} -->"
                )
            content = msg.get("content") or ""
            if content:
                lines.append(content)
            blocks.append("\n".join(lines))
        elif role == "TOOL":
            call_id = msg.get("tool_call_id", "")
            name = msg.get("name", "bash")
            header = f"## [{idx}] TOOL id={call_id} name={name}"
            blocks.append(f"{header}\n{msg.get('content') or ''}")
        else:
            blocks.append(f"## [{idx}] {role}\n{msg.get('content') or ''}")
    return "\n\n".join(blocks).rstrip() + "\n"


def _parse_attrs(attr_str: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for token in attr_str.split():
        if "=" in token:
            k, v = token.split("=", 1)
            attrs[k.strip()] = v.strip()
    return attrs


def parse_transcript(text: str) -> list[dict[str, Any]]:
    """Parse an edited markdown transcript back into OpenAI-compatible messages."""
    raw_sections: list[tuple[str, str, list[str]]] = []
    cur_role: str | None = None
    cur_attrs = ""
    cur_lines: list[str] = []

    for line in text.splitlines():
        if line.strip() == "<!-- ventuno-op transcript v1 -->" and cur_role is None:
            continue
        match = _SECTION_HEADER_RE.match(line)
        if match:
            if cur_role is not None:
                raw_sections.append((cur_role, cur_attrs, cur_lines))
            cur_role = match.group(2)
            cur_attrs = (match.group(3) or "").strip()
            cur_lines = []
        elif cur_role is not None:
            cur_lines.append(line)

    if cur_role is not None:
        raw_sections.append((cur_role, cur_attrs, cur_lines))

    parsed: list[dict[str, Any]] = []
    for role, attr_str, body_lines in raw_sections:
        # Trim at most one trailing blank separator line added between sections.
        while body_lines and body_lines[-1] == "":
            body_lines.pop()

        if role == "USER":
            parsed.append({"role": "user", "content": "\n".join(body_lines)})
        elif role == "ASSISTANT":
            tool_calls = None
            content_lines: list[str] = []
            for ln in body_lines:
                tc_match = _TOOL_CALLS_COMMENT_RE.match(ln.strip())
                if tc_match and tool_calls is None:
                    try:
                        tool_calls = json.loads(tc_match.group(1))
                        continue
                    except json.JSONDecodeError:
                        pass
                content_lines.append(ln)
            msg: dict[str, Any] = {
                "role": "assistant",
                "content": "\n".join(content_lines) if content_lines else None,
            }
            if tool_calls:
                msg["tool_calls"] = tool_calls
            if msg["content"] is None and not tool_calls:
                msg["content"] = ""
            parsed.append(msg)
        elif role == "TOOL":
            attrs = _parse_attrs(attr_str)
            parsed.append(
                {
                    "role": "tool",
                    "tool_call_id": attrs.get("id", ""),
                    "name": attrs.get("name", "bash"),
                    "content": "\n".join(body_lines),
                }
            )

    return _normalize_tool_pairs(parsed)


def _normalize_tool_pairs(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ensure tool_calls and tool result messages stay valid after manual pruning."""
    valid_tool_ids: set[str] = {
        str(m.get("tool_call_id", ""))
        for m in messages
        if m.get("role") == "tool" and m.get("tool_call_id")
    }
    declared_call_ids: set[str] = set()
    normalized: list[dict[str, Any]] = []

    for msg in messages:
        role = msg.get("role")
        if role == "assistant" and msg.get("tool_calls"):
            kept_calls = [
                tc
                for tc in msg["tool_calls"]
                if str(tc.get("id", "")) in valid_tool_ids
            ]
            for tc in kept_calls:
                declared_call_ids.add(str(tc.get("id", "")))
            if kept_calls:
                new_msg = dict(msg)
                new_msg["tool_calls"] = kept_calls
                normalized.append(new_msg)
            elif msg.get("content"):
                normalized.append({"role": "assistant", "content": msg["content"]})
        elif role == "tool":
            cid = str(msg.get("tool_call_id", ""))
            if cid and cid in declared_call_ids:
                normalized.append(msg)
        else:
            normalized.append(msg)

    return normalized


def _ensure_vq_docs_shim(session_dir: Path, docs_dirs: list[Path]) -> dict[str, str]:
    """Create a local `vq-docs` shim script so bash can run `vq-docs` without pip install."""
    bin_dir = session_dir / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    shim_path = bin_dir / "vq-docs"
    repo_root = Path(__file__).resolve().parent.parent

    python_exe = sys.executable or "python3"
    docs_env = os.pathsep.join(str(d) for d in docs_dirs)
    existing_pp = os.environ.get("PYTHONPATH", "")
    py_path = f"{repo_root}{os.pathsep}{existing_pp}" if existing_pp else str(repo_root)

    script = (
        "#!/usr/bin/env bash\n"
        f"export PYTHONPATH={shlex.quote(py_path)}\n"
        f"export VENTUNO_DOCS_DIRS={shlex.quote(docs_env)}\n"
        f"exec {shlex.quote(python_exe)} -m ventuno_op.docs \"$@\"\n"
    )
    shim_path.write_text(script, encoding="utf-8")
    shim_path.chmod(0o755)

    current_path = os.environ.get("PATH", "")
    new_path = f"{bin_dir}{os.pathsep}{current_path}" if current_path else str(bin_dir)
    return {"PATH": new_path, "VENTUNO_DOCS_DIRS": docs_env}


def _is_standalone_vq_docs(command: str) -> bool:
    stripped = command.strip()
    if not (stripped == "vq-docs" or stripped.startswith("vq-docs ")):
        return False
    # If chained or piped with remote commands, let the target runner handle it.
    return not any(tok in stripped for tok in (";", "&&", "||", "|", ">", "<", "`", "$("))


def _call_chat_completions(
    messages: list[dict[str, Any]],
    system_prompt: str,
    config: OperatorConfig,
) -> dict[str, Any]:
    """Perform an OpenAI-compatible POST /chat/completions request using stdlib."""
    url = f"{config.base_url}/chat/completions"
    payload = {
        "model": config.model,
        "messages": [{"role": "system", "content": system_prompt}, *messages],
        "tools": [BASH_TOOL_SCHEMA],
        "tool_choice": "auto",
        "temperature": config.temperature,
        "max_tokens": config.max_tokens,
    }
    data = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"

    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=config.request_timeout_s) as resp:
        body = resp.read().decode("utf-8", errors="replace")
    return json.loads(body)


def _ane_summarize_spill(output: str, config: OperatorConfig) -> str | None:
    """Summarize a large spilled log via the local ANE lane; return None on any error."""
    if not config.ane_spill_enabled or not config.ane_spill_url:
        return None
    sample = output
    if len(sample) > config.ane_spill_max_input_chars:
        half = config.ane_spill_max_input_chars // 2
        sample = (
            sample[:half]
            + f"\n... [{len(output) - config.ane_spill_max_input_chars} middle chars truncated before summary] ...\n"
            + sample[-half:]
        )
    prompt = (
        "Summarize this large command/log output for an embedded ROS 2 engineer. "
        "Keep EVERY error, exception, exit code, warning, timestamp, topic/node name, "
        "file path, and exact numeric value verbatim. Drop repetitive normal lines. "
        "Output at most 14 short lines.\n\n" + sample
    )
    url = config.ane_spill_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": config.ane_spill_model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 360,
        "temperature": 0.1,
        "reasoning_effort": "none",
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=config.ane_spill_timeout_s) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
        content = ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        return content.strip() or None
    except Exception:  # noqa: BLE001 — fall back silently to head+tail preview
        return None


def _spill_if_needed(
    output: str,
    turn: int,
    call_index: int,
    outputs_dir: Path,
    config: OperatorConfig,
) -> tuple[str, bool, str | None]:
    lines = output.splitlines()
    if len(lines) <= config.spill_line_limit:
        return output, False, None

    outputs_dir.mkdir(parents=True, exist_ok=True)
    filename = f"turn_{turn}.log" if call_index == 1 else f"turn_{turn}_{call_index}.log"
    spill_file = outputs_dir / filename
    spill_file.write_text(output, encoding="utf-8")

    head = "\n".join(lines[: config.spill_head_lines])
    tail = "\n".join(lines[-config.spill_tail_lines :])
    omitted = max(0, len(lines) - config.spill_head_lines - config.spill_tail_lines)
    size_bytes = len(output.encode("utf-8"))
    summary_block = ""
    if config.ane_spill_enabled and size_bytes >= config.ane_spill_min_bytes:
        summary = _ane_summarize_spill(output, config)
        if summary:
            summary_block = (
                f"\n[ANE summary of full {size_bytes // 1024} KB output "
                f"via {config.ane_spill_model}]:\n{summary}\n"
            )
    preview = (
        f"{head}\n\n"
        f"... [{omitted} lines omitted; full output ({len(lines)} lines, {size_bytes} bytes) saved to {spill_file}] ...\n"
        f"{summary_block}\n"
        f"{tail}"
    )
    return preview, True, str(spill_file)


def _parse_bash_args(raw_args: Any, default_timeout: int) -> tuple[str, int]:
    if isinstance(raw_args, dict):
        parsed = raw_args
    elif isinstance(raw_args, str):
        try:
            parsed = json.loads(raw_args) if raw_args.strip() else {}
        except json.JSONDecodeError:
            parsed = {"command": raw_args}
    else:
        parsed = {}
    command = str(parsed.get("command", ""))
    timeout_raw = parsed.get("timeout_s", default_timeout)
    try:
        timeout_s = max(1, int(timeout_raw))
    except (TypeError, ValueError):
        timeout_s = default_timeout
    return command, timeout_s


def run_stream(
    prompt: str,
    config: OperatorConfig,
    *,
    approval_cb: ApprovalCallback | None = None,
    runner: TargetRunner | None = None,
) -> Iterator[OperatorEvent]:
    """Run the Freehand single-tool agent loop and yield typed streaming events."""
    session_dir = (
        config.session_dir
        if config.session_dir is not None
        else Path(tempfile.mkdtemp(prefix="ventuno-op-"))
    )
    session_dir.mkdir(parents=True, exist_ok=True)
    outputs_dir = session_dir / "outputs"
    transcript_path = session_dir / "transcript.md"

    docs_dirs = config.resolved_docs_dirs()
    local_env = _ensure_vq_docs_shim(session_dir, docs_dirs)

    target_runner = runner or TargetRunner(
        config.target,
        default_timeout_s=config.default_timeout_s,
        env=local_env if config.target == "local" else None,
    )
    local_docs_runner = TargetRunner(
        "local",
        default_timeout_s=config.default_timeout_s,
        env=local_env,
    )

    skills = discover_skills(config.resolved_skills_dirs())
    matched_skills = route_skills(prompt, skills, max_skills=2)
    loaded_skills_text = format_loaded_skills(matched_skills)

    system_prompt = SYSTEM_PROMPT_TEMPLATE.format(
        transcript_path=str(transcript_path),
    )

    initial_user_content = prompt
    if loaded_skills_text:
        initial_user_content = (
            f"{prompt}\n\n"
            f"---\n"
            f"Matched read-only micro-skills for this task:\n\n"
            f"{loaded_skills_text}"
        )

    messages: list[dict[str, Any]] = [{"role": "user", "content": initial_user_content}]
    transcript_path.write_text(render_transcript(messages), encoding="utf-8")
    last_sha256 = _sha256_file(transcript_path)

    cumulative_tokens = 0

    for turn in range(1, config.max_turns + 1):
        # Reload edited transcript if modified externally or between turns.
        if transcript_path.is_file():
            current_sha = _sha256_file(transcript_path)
            if current_sha != last_sha256:
                old_sha = last_sha256
                edited_text = transcript_path.read_text(encoding="utf-8", errors="replace")
                messages = parse_transcript(edited_text)
                last_sha256 = current_sha
                yield TranscriptEdited(
                    turn=turn,
                    transcript_path=str(transcript_path),
                    old_sha256=old_sha,
                    new_sha256=current_sha,
                    message_count=len(messages),
                )

        yield TurnStart(turn=turn, max_turns=config.max_turns)

        t0 = time.monotonic()
        try:
            response = _call_chat_completions(messages, system_prompt, config)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace") if exc.fp else str(exc)
            yield Error(turn=turn, message=f"LLM HTTP {exc.code}: {detail}")
            return
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            yield Error(turn=turn, message=f"LLM request failed: {exc}")
            return
        elapsed_ms = int((time.monotonic() - t0) * 1000)

        usage = response.get("usage") or {}
        prompt_toks = int(usage.get("prompt_tokens") or 0)
        comp_toks = int(usage.get("completion_tokens") or 0)
        total_toks = int(usage.get("total_tokens") or (prompt_toks + comp_toks))
        cumulative_tokens += total_toks

        yield Meter(
            turn=turn,
            prompt_tokens=prompt_toks,
            completion_tokens=comp_toks,
            total_tokens=total_toks,
            cumulative_tokens=cumulative_tokens,
            elapsed_ms=elapsed_ms,
        )

        choices = response.get("choices") or []
        if not choices:
            yield Error(turn=turn, message="LLM response contained no choices.")
            return

        assistant_msg = choices[0].get("message") or {}
        content = assistant_msg.get("content")
        tool_calls = assistant_msg.get("tool_calls") or []

        if not tool_calls:
            final_text = (content or "").strip()
            messages.append({"role": "assistant", "content": final_text})
            transcript_path.write_text(render_transcript(messages), encoding="utf-8")
            last_sha256 = _sha256_file(transcript_path)
            yield FinalAnswer(
                turn=turn,
                text=final_text,
                cumulative_tokens=cumulative_tokens,
            )
            return

        assistant_entry: dict[str, Any] = {
            "role": "assistant",
            "content": content,
            "tool_calls": tool_calls,
        }

        pending_tool_results: list[dict[str, Any]] = []
        for idx, tc in enumerate(tool_calls, start=1):
            call_id = str(tc.get("id") or f"call_{turn}_{idx}")
            fn = tc.get("function") or {}
            tool_name = str(fn.get("name") or "")

            if tool_name != "bash":
                err_msg = f"Unsupported tool {tool_name!r}; only 'bash' is available."
                yield ToolOutput(
                    turn=turn,
                    command="",
                    exit_code=2,
                    output=err_msg,
                    call_id=call_id,
                )
                pending_tool_results.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "name": tool_name or "unknown",
                        "content": err_msg,
                    }
                )
                continue

            command, timeout_s = _parse_bash_args(
                fn.get("arguments"), config.default_timeout_s
            )
            yield ToolCall(
                turn=turn,
                tool="bash",
                command=command,
                timeout_s=timeout_s,
                call_id=call_id,
            )

            decision, approved = request_approval(command, approval_cb)
            if decision.requires_approval:
                yield ApprovalRequired(
                    turn=turn,
                    command=command,
                    reason=decision.reason,
                    approved=approved,
                )
                if not approved:
                    denied_msg = (
                        f"[DENIED] Command blocked by safety policy: {decision.reason}"
                    )
                    yield ToolOutput(
                        turn=turn,
                        command=command,
                        exit_code=126,
                        output=denied_msg,
                        call_id=call_id,
                    )
                    pending_tool_results.append(
                        {
                            "role": "tool",
                            "tool_call_id": call_id,
                            "name": "bash",
                            "content": denied_msg,
                        }
                    )
                    continue

            active_runner = (
                local_docs_runner
                if target_runner.is_remote and _is_standalone_vq_docs(command)
                else target_runner
            )
            result = active_runner.run(command, timeout_s=timeout_s)
            combined = result.combined_output
            bounded_output, spilled, spill_path = _spill_if_needed(
                combined,
                turn=turn,
                call_index=idx,
                outputs_dir=outputs_dir,
                config=config,
            )

            tool_payload = (
                f"exit_code={result.exit_code}\n{bounded_output}"
                if bounded_output
                else f"exit_code={result.exit_code}\n(no output)"
            )

            yield ToolOutput(
                turn=turn,
                command=command,
                exit_code=result.exit_code,
                output=bounded_output,
                spilled=spilled,
                spill_path=spill_path,
                timed_out=result.timed_out,
                call_id=call_id,
            )
            pending_tool_results.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": "bash",
                    "content": tool_payload,
                }
            )

        # If a bash tool call itself edited transcript.md, reload pruned history first
        # before appending this turn's assistant tool call and tool outputs.
        if transcript_path.is_file():
            post_tool_sha = _sha256_file(transcript_path)
            if post_tool_sha != last_sha256:
                edited_text = transcript_path.read_text(encoding="utf-8", errors="replace")
                messages = parse_transcript(edited_text)
                yield TranscriptEdited(
                    turn=turn,
                    transcript_path=str(transcript_path),
                    old_sha256=last_sha256,
                    new_sha256=post_tool_sha,
                    message_count=len(messages),
                )

        messages.append(assistant_entry)
        messages.extend(pending_tool_results)
        transcript_path.write_text(render_transcript(messages), encoding="utf-8")
        last_sha256 = _sha256_file(transcript_path)

    yield Error(
        turn=config.max_turns,
        message=f"Reached max_turns={config.max_turns} without a final answer.",
    )
