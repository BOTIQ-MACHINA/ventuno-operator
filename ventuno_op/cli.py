"""CLI entry point (`ventuno-op`) for interactive REPL and one-shot queries."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from ventuno_op.config import OperatorConfig
from ventuno_op.loop import (
    ApprovalRequired,
    Error,
    FinalAnswer,
    Meter,
    ToolCall,
    ToolOutput,
    TranscriptEdited,
    TurnStart,
    run_stream,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ventuno-op",
        description="Freehand-hybrid operator for the Arduino VENTUNO Q.",
    )
    parser.add_argument(
        "-q",
        "--query",
        default=None,
        help="Run a single one-shot prompt and exit. Omit for interactive REPL.",
    )
    parser.add_argument(
        "--target",
        default="local",
        help="Execution target: 'local' (default) or 'ssh://user@host[:port]'.",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="OpenAI-compatible API base URL (default: $VENTUNO_BASE_URL or http://127.0.0.1:8080/v1).",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help="Optional API key (default: $VENTUNO_API_KEY or $OPENAI_API_KEY).",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Model name (default: $VENTUNO_MODEL or qwen4-35B-A3B).",
    )
    parser.add_argument(
        "--extra-skills-dir",
        action="append",
        default=[],
        help="Additional read-only micro-skills directory (repeatable).",
    )
    parser.add_argument(
        "--extra-docs-dir",
        action="append",
        default=[],
        help="Additional markdown docs directory (repeatable).",
    )
    parser.add_argument(
        "--session-dir",
        default=None,
        help="Optional directory for transcript.md and spilled command logs.",
    )
    parser.add_argument(
        "--max-turns",
        type=int,
        default=24,
        help="Maximum LLM turns per query (default: 24).",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Auto-approve destructive commands without prompting (use with care).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit typed events as NDJSON lines on stdout.",
    )
    return parser


def _make_approval_callback(auto_approve: bool):
    def _approve(command: str, reason: str) -> bool:
        if auto_approve:
            return True
        if not sys.stdin.isatty():
            return False
        print(f"\n[APPROVAL REQUIRED] {reason}", file=sys.stderr)
        print(f"Command: {command}", file=sys.stderr)
        try:
            reply = input("Allow execution? [y/N]: ").strip().lower()
        except EOFError:
            return False
        return reply in ("y", "yes")

    return _approve


def _run_once(prompt: str, config: OperatorConfig, *, auto_approve: bool, json_mode: bool) -> int:
    exit_code = 0
    for event in run_stream(
        prompt,
        config,
        approval_cb=_make_approval_callback(auto_approve),
    ):
        if json_mode:
            print(json.dumps(event.to_dict()), flush=True)
            if isinstance(event, Error):
                exit_code = 1
            continue

        if isinstance(event, TurnStart):
            print(f"[turn {event.turn}/{event.max_turns}]", file=sys.stderr)
        elif isinstance(event, ToolCall):
            print(f"$ {event.command}", file=sys.stderr)
        elif isinstance(event, ApprovalRequired):
            status = "approved" if event.approved else "denied"
            print(f"[safety: {status}] {event.reason}", file=sys.stderr)
        elif isinstance(event, ToolOutput):
            if event.spilled and event.spill_path:
                print(
                    f"[exit={event.exit_code} spilled -> {event.spill_path}]",
                    file=sys.stderr,
                )
            else:
                print(f"[exit={event.exit_code}]", file=sys.stderr)
        elif isinstance(event, TranscriptEdited):
            print(
                f"[transcript reloaded: {event.message_count} messages]",
                file=sys.stderr,
            )
        elif isinstance(event, Meter):
            print(
                f"[meter: +{event.total_tokens} tok, total={event.cumulative_tokens}, {event.elapsed_ms}ms]",
                file=sys.stderr,
            )
        elif isinstance(event, FinalAnswer):
            print(event.text)
        elif isinstance(event, Error):
            print(f"Error: {event.message}", file=sys.stderr)
            exit_code = 1
    return exit_code


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    config_kwargs: dict[str, object] = {
        "target": args.target,
        "extra_skills_dirs": args.extra_skills_dir,
        "extra_docs_dirs": args.extra_docs_dir,
        "max_turns": args.max_turns,
    }
    if args.base_url is not None:
        config_kwargs["base_url"] = args.base_url
    if args.api_key is not None:
        config_kwargs["api_key"] = args.api_key
    if args.model is not None:
        config_kwargs["model"] = args.model
    if args.session_dir is not None:
        config_kwargs["session_dir"] = args.session_dir

    try:
        config = OperatorConfig(**config_kwargs)  # type: ignore[arg-type]
    except Exception as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    if args.query is not None:
        return _run_once(
            args.query,
            config,
            auto_approve=args.yes,
            json_mode=args.json,
        )

    # Interactive REPL
    print(
        f"ventuno-op REPL (target={config.target}, model={config.model}, base_url={config.base_url})",
        file=sys.stderr,
    )
    print("Type a task or 'exit' / Ctrl-D to quit.", file=sys.stderr)
    while True:
        try:
            line = input("ventuno-op> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("", file=sys.stderr)
            return 0
        if not line:
            continue
        if line in ("exit", "quit", ":q"):
            return 0
        _run_once(
            line,
            config,
            auto_approve=args.yes,
            json_mode=args.json,
        )


if __name__ == "__main__":
    raise SystemExit(main())
