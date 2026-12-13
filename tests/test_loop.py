"""End-to-end tests for loop.run_stream() against a local mock OpenAI-compat server."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from ventuno_op.config import OperatorConfig
from ventuno_op.loop import (
    ApprovalRequired,
    FinalAnswer,
    Meter,
    ToolCall,
    ToolOutput,
    TranscriptEdited,
    TurnStart,
    run_stream,
)


class _MockOpenAIServer:
    """Thread-safe programmable mock for POST /v1/chat/completions."""

    def __init__(self, handler_fn: Any) -> None:
        self._handler_fn = handler_fn
        self.requests: list[dict[str, Any]] = []
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def __enter__(self) -> "_MockOpenAIServer":
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                if self.path != "/v1/chat/completions":
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                outer.requests.append(body)
                turn_idx = len(outer.requests)
                resp_payload = outer._handler_fn(turn_idx, body)
                raw = json.dumps(resp_payload).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, format: str, *args: Any) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_args: Any) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()

    @property
    def base_url(self) -> str:
        assert self._server is not None
        host, port = self._server.server_address
        return f"http://{host}:{port}/v1"


class TestLoop(unittest.TestCase):
    def test_end_to_end_spill_transcript_edit_meter_and_final_answer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session_dir = Path(tmp)
            transcript_path = session_dir / "transcript.md"

            def mock_llm(turn_idx: int, req: dict[str, Any]) -> dict[str, Any]:
                # Verify single bash tool & concise system prompt
                tools = req["tools"]
                self.assertEqual(len(tools), 1)
                self.assertEqual(tools[0]["function"]["name"], "bash")
                sys_msg = req["messages"][0]["content"]
                self.assertIn(str(transcript_path), sys_msg)
                self.assertIn("vq-docs", sys_msg)
                self.assertLess(len(sys_msg.split()), 300)

                if turn_idx == 1:
                    # Emit >120 lines to trigger stdout spill to outputs/turn_1.log
                    return {
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": None,
                                    "tool_calls": [
                                        {
                                            "id": "call_spill",
                                            "type": "function",
                                            "function": {
                                                "name": "bash",
                                                "arguments": json.dumps(
                                                    {
                                                        "command": "python3 -c 'for i in range(1, 161): print(f\"line-{i}\")'",
                                                        "timeout_s": 15,
                                                    }
                                                ),
                                            },
                                        }
                                    ],
                                }
                            }
                        ],
                        "usage": {
                            "prompt_tokens": 100,
                            "completion_tokens": 20,
                            "total_tokens": 120,
                        },
                    }

                if turn_idx == 2:
                    # Verify tool result sent back contains head (line-1..40), tail (line-121..160), and spill path
                    last_tool_msg = req["messages"][-1]["content"]
                    self.assertIn("line-1\n", last_tool_msg)
                    self.assertIn("line-40\n", last_tool_msg)
                    self.assertNotIn("line-80\n", last_tool_msg)
                    self.assertIn("line-121\n", last_tool_msg)
                    self.assertIn("line-160", last_tool_msg)
                    self.assertIn("turn_1.log", last_tool_msg)

                    # Edit transcript.md via bash to prune the noisy spill result and rewrite user note
                    py_edit = (
                        "from pathlib import Path; "
                        f"p = Path({str(transcript_path)!r}); "
                        "p.write_text('<!-- ventuno-op transcript v1 -->\\n\\n## [1] USER\\nPruned context: verified 160 lines.\\n', encoding='utf-8')"
                    )
                    return {
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": None,
                                    "tool_calls": [
                                        {
                                            "id": "call_prune",
                                            "type": "function",
                                            "function": {
                                                "name": "bash",
                                                "arguments": json.dumps(
                                                    {"command": f"python3 -c {json.dumps(py_edit)}"}
                                                ),
                                            },
                                        }
                                    ],
                                }
                            }
                        ],
                        "usage": {
                            "prompt_tokens": 150,
                            "completion_tokens": 25,
                            "total_tokens": 175,
                        },
                    }

                # Turn 3: verify the reloaded pruned transcript is what reached the LLM
                user_contents = [m["content"] for m in req["messages"] if m["role"] == "user"]
                self.assertEqual(user_contents[0], "Pruned context: verified 160 lines.")
                # Old call_spill should have been pruned out
                all_tool_ids = [
                    m.get("tool_call_id") for m in req["messages"] if m["role"] == "tool"
                ]
                self.assertNotIn("call_spill", all_tool_ids)
                self.assertIn("call_prune", all_tool_ids)

                return {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "Observed 160 lines and pruned transcript.",
                            }
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 80,
                        "completion_tokens": 15,
                        "total_tokens": 95,
                    },
                }

            with _MockOpenAIServer(mock_llm) as server:
                cfg = OperatorConfig(
                    base_url=server.base_url,
                    model="qwen4-35B-A3B",
                    target="local",
                    session_dir=session_dir,
                    max_turns=5,
                )
                events = list(run_stream("Check output spill and transcript edit", cfg))

            turn_starts = [e for e in events if isinstance(e, TurnStart)]
            tool_calls = [e for e in events if isinstance(e, ToolCall)]
            tool_outputs = [e for e in events if isinstance(e, ToolOutput)]
            edits = [e for e in events if isinstance(e, TranscriptEdited)]
            meters = [e for e in events if isinstance(e, Meter)]
            finals = [e for e in events if isinstance(e, FinalAnswer)]

            self.assertEqual([e.turn for e in turn_starts], [1, 2, 3])
            self.assertEqual(len(tool_calls), 2)
            self.assertTrue(tool_outputs[0].spilled)
            self.assertIsNotNone(tool_outputs[0].spill_path)
            spill_file = Path(tool_outputs[0].spill_path or "")
            self.assertTrue(spill_file.is_file())
            self.assertEqual(len(spill_file.read_text(encoding="utf-8").splitlines()), 160)

            self.assertEqual(len(edits), 1)
            self.assertEqual(edits[0].turn, 2)
            self.assertEqual(len(meters), 3)
            self.assertEqual(meters[-1].cumulative_tokens, 120 + 175 + 95)

            self.assertEqual(len(finals), 1)
            self.assertEqual(finals[0].text, "Observed 160 lines and pruned transcript.")
            self.assertEqual(finals[0].cumulative_tokens, 390)

    def test_destructive_command_gated_in_loop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session_dir = Path(tmp)
            marker = session_dir / "should_not_exist"

            def mock_llm(turn_idx: int, _req: dict[str, Any]) -> dict[str, Any]:
                if turn_idx == 1:
                    return {
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": None,
                                    "tool_calls": [
                                        {
                                            "id": "call_danger",
                                            "type": "function",
                                            "function": {
                                                "name": "bash",
                                                "arguments": json.dumps(
                                                    {"command": f"rm -rf {marker} && touch {marker}"}
                                                ),
                                            },
                                        }
                                    ],
                                }
                            }
                        ],
                        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                    }
                return {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "Command was denied by safety gate.",
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                }

            with _MockOpenAIServer(mock_llm) as server:
                cfg = OperatorConfig(
                    base_url=server.base_url,
                    session_dir=session_dir,
                    max_turns=3,
                )
                events = list(
                    run_stream("Clean directory", cfg, approval_cb=lambda _c, _r: False)
                )

            approvals = [e for e in events if isinstance(e, ApprovalRequired)]
            outputs = [e for e in events if isinstance(e, ToolOutput)]
            finals = [e for e in events if isinstance(e, FinalAnswer)]

            self.assertEqual(len(approvals), 1)
            self.assertFalse(approvals[0].approved)
            self.assertEqual(outputs[0].exit_code, 126)
            self.assertIn("DENIED", outputs[0].output)
            self.assertFalse(marker.exists())
            self.assertEqual(finals[0].text, "Command was denied by safety gate.")


if __name__ == "__main__":
    unittest.main()
