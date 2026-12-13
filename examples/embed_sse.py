"""Minimal web HMI SSE server example consuming `loop.run_stream()`.

Demonstrates:
- Streaming typed operator events over Server-Sent Events (`text/event-stream`).
- Thread-safe interactive approval callback (`approval_cb`) resolved via `POST /approve`.
- Extending skills & docs via `extra_skills_dirs` and `extra_docs_dirs`.

Usage:
    python3 examples/embed_sse.py --port 8090 --base-url http://127.0.0.1:8080/v1
"""

from __future__ import annotations

import argparse
import json
import queue
import sys
import threading
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from ventuno_op.config import OperatorConfig
from ventuno_op.loop import Error, run_stream


class _ApprovalBroker:
    """Thread-safe pending approval store bridging `approval_cb` and HTTP POST /approve."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[threading.Event, dict[str, Any]]] = {}

    def request(
        self,
        command: str,
        reason: str,
        emit_fn: Any,
        timeout_s: float = 120.0,
    ) -> bool:
        req_id = uuid.uuid4().hex[:12]
        gate = threading.Event()
        holder: dict[str, Any] = {"approved": False}
        with self._lock:
            self._pending[req_id] = (gate, holder)

        emit_fn(
            {
                "type": "approval_prompt",
                "approval_id": req_id,
                "command": command,
                "reason": reason,
            }
        )
        gate.wait(timeout=timeout_s)
        with self._lock:
            self._pending.pop(req_id, None)
        return bool(holder["approved"])

    def resolve(self, approval_id: str, approved: bool) -> bool:
        with self._lock:
            item = self._pending.get(approval_id)
            if item is None:
                return False
            gate, holder = item
            holder["approved"] = approved
            gate.set()
            return True


def make_handler(base_config: OperatorConfig, broker: _ApprovalBroker):
    class HmiHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/health":
                self._send_json(HTTPStatus.OK, {"status": "ok"})
                return

            if parsed.path != "/stream":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return

            params = parse_qs(parsed.query)
            prompt = (params.get("q") or [""])[0].strip()
            if not prompt:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "missing ?q=..."})
                return

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()

            out_queue: queue.Queue[dict[str, Any] | None] = queue.Queue()

            def _approval_cb(command: str, reason: str) -> bool:
                return broker.request(command, reason, out_queue.put)

            def _worker() -> None:
                try:
                    for event in run_stream(
                        prompt,
                        base_config,
                        approval_cb=_approval_cb,
                    ):
                        out_queue.put(event.to_dict())
                except Exception as exc:
                    out_queue.put(Error(turn=None, message=str(exc)).to_dict())
                finally:
                    out_queue.put(None)

            threading.Thread(target=_worker, daemon=True).start()

            while True:
                item = out_queue.get()
                if item is None:
                    break
                payload = f"event: {item['type']}\ndata: {json.dumps(item)}\n\n"
                try:
                    self.wfile.write(payload.encode("utf-8"))
                    self.wfile.flush()
                except OSError:
                    break

        def do_POST(self) -> None:  # noqa: N802
            if urlparse(self.path).path != "/approve":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            try:
                body = json.loads(raw)
            except json.JSONDecodeError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid json"})
                return
            approval_id = str(body.get("approval_id", ""))
            approved = bool(body.get("approved", False))
            if not broker.resolve(approval_id, approved):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "unknown approval_id"})
                return
            self._send_json(HTTPStatus.OK, {"approval_id": approval_id, "approved": approved})

        def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args: Any) -> None:
            return

    return HmiHandler


def main() -> None:
    parser = argparse.ArgumentParser(description="Minimal SSE web HMI example for ventuno-operator.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--base-url", default="http://127.0.0.1:8080/v1")
    parser.add_argument("--model", default="qwen4-35B-A3B")
    parser.add_argument("--target", default="local")
    parser.add_argument("--extra-skills-dir", action="append", default=[])
    parser.add_argument("--extra-docs-dir", action="append", default=[])
    args = parser.parse_args()

    config = OperatorConfig(
        base_url=args.base_url,
        model=args.model,
        target=args.target,
        extra_skills_dirs=[Path(p) for p in args.extra_skills_dir],
        extra_docs_dirs=[Path(p) for p in args.extra_docs_dir],
    )
    server = ThreadingHTTPServer((args.host, args.port), make_handler(config, _ApprovalBroker()))
    print(f"Serving SSE operator on http://{args.host}:{args.port}/stream?q=...")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
