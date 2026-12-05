#!/usr/bin/env python3
"""Scripted opencode shim — the offline stand-in for the pinned opencode
server/SDK surface (P6 opencode adapter).

A committed fixture executable that speaks the adapter's pinned contract so
the OpencodeAdapter's FULL live path runs offline, no network, no binary:

- ``serve --hostname H --port P`` — an HTTP server over the pinned surface:
  ``GET /global/health`` (readiness), ``POST /session`` (session create),
  ``GET /event`` (SSE: one ``event:``/``data:`` frame per payload, closed
  after the turn's ``session.idle``), ``POST /session/{id}/message``
  (charter as JSON body; the shim substitutes the received text into the
  committed fixture payloads and streams them). After the message turn the
  shim writes the committed ``storage_v2`` layout under
  ``$XDG_DATA_HOME/opencode/storage`` (the adapter's fallback-parser root);
- ``run [flags...]`` — the one-shot mode: reads the charter from **stdin**
  (never argv), writes the storage tree (``storage_v2`` for a non-blank
  charter, ``storage_empty_v2`` otherwise) and prints the assistant's final
  text on stdout;
- ``--version`` — the pinned shim version line;
- the ``__AIBENCH_CHARTER__`` placeholder inside a fixture is replaced by
  the received charter text (recursive walk over every string value);
- the shim NEVER touches the working directory: opencode's real file edits
  are world changes opencode itself makes live, and nothing is fabricated
  offline;
- sessions/ids/timestamps are deterministic — provenance for tests, not a
  claim about live opencode's id shapes (uuids live).

Schema target: opencode's server event wire + session storage, doc-derived
fetched 2026-12-05 (see aibench/harness/adapters/opencode.py,
OC_CONTRACT_TARGET; live validation is owner-side per docs/TEST_PLAN.md §6).
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent
PLACEHOLDER = "__AIBENCH_CHARTER__"
SHIM_VERSION = "opencode 1.0.0 (aibench scripted shim; fixture contract, not live opencode)"
SESSION_ID = "ses_aibench_shim_0001"
SESSION_CREATED_MS = 1764912000000
SHIM_SSE_TIMEOUT_S = 30


def _substitute(node: object, charter: str) -> object:
    """Replace the placeholder inside every string value (recursive walk)."""
    if isinstance(node, str):
        return node.replace(PLACEHOLDER, charter)
    if isinstance(node, list):
        return [_substitute(item, charter) for item in node]
    if isinstance(node, dict):
        return {key: _substitute(value, charter) for key, value in node.items()}
    return node


def _sse_payloads(fixture: str) -> list[dict[str, object]]:
    text = (FIXTURES / fixture).read_text(encoding="utf-8")
    payloads: list[dict[str, object]] = []
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("data:"):
            payloads.append(json.loads(stripped[len("data:") :]))
    return payloads


def _storage_src(charter: str) -> str:
    return "storage_empty_v2" if charter.strip() == "" else "storage_v2"


def _data_home() -> Path | None:
    """The shim's data dir: XDG_DATA_HOME, else the HOME default (the same
    resolution the adapter's fallback parser performs)."""
    explicit = os.environ.get("XDG_DATA_HOME")
    if explicit:
        return Path(explicit)
    home = os.environ.get("HOME")
    return Path(home) / ".local" / "share" if home else None


def _write_storage_jsonl(charter: str, rebind_session: bool = False) -> None:
    """Copy the committed storage fixture into the shim's data dir.

    This is the session storage the adapter's fallback parser reads back in
    ``storage`` mode — committed-layout bytes, charter substituted. SERVE
    mode rebinds the empty fixture's session id to the created session
    (the wire payloads carry the same id).
    """
    data_home = _data_home()
    if data_home is None:
        return
    root = data_home / "opencode" / "storage"
    src = FIXTURES / _storage_src(charter)
    for path in sorted(src.rglob("*")):
        if not path.is_file():
            continue
        target = root / path.relative_to(src)
        target.parent.mkdir(parents=True, exist_ok=True)
        substituted = _substitute(json.loads(path.read_text(encoding="utf-8")), charter)
        if rebind_session:
            substituted = _rebind_session(substituted)
        target.write_text(
            json.dumps(substituted, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )


def _final_assistant_text(charter: str) -> str:
    if charter.strip() == "":
        return ""
    return "Fixed the median branch; tests pass now."


def _rebind_session(node: object) -> object:
    """Rewrite the empty-fixture session id to the created session id.

    SERVE mode creates the session (``POST /session`` → SESSION_ID) before
    the charter (and thus the empty/canonical fixture choice) is known — the
    real server stamps its payloads with the created id, so the shim does
    the same instead of emitting a foreign session's ids on the wire.
    """
    if isinstance(node, str):
        return node.replace("ses_aibench_shim_0002", SESSION_ID)
    if isinstance(node, list):
        return [_rebind_session(item) for item in node]
    if isinstance(node, dict):
        return {key: _rebind_session(value) for key, value in node.items()}
    return node


class _ShimServer(ThreadingHTTPServer):
    """HTTP server carrying the SSE event queue for one fixture session."""

    events_queue: queue.Queue[dict[str, object] | None]

    def __init__(self, address: tuple[str, int], handler: type[BaseHTTPRequestHandler]) -> None:
        super().__init__(address, handler)
        self.events_queue = queue.Queue()


class _Handler(BaseHTTPRequestHandler):
    server: _ShimServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass  # silent; diagnostics would pollute the serve stderr log

    def _json(self, code: int, payload: object) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 — http.server API
        if self.path == "/global/health":
            self._json(200, {"healthy": True})
            return
        if self.path == "/event":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            while True:
                try:
                    payload = self.server.events_queue.get(timeout=SHIM_SSE_TIMEOUT_S)
                except queue.Empty:
                    break
                if payload is None:
                    break
                ptype = str(payload.get("type", ""))
                frame = (
                    f"event: {ptype}\n"
                    f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                )
                self.wfile.write(frame.encode("utf-8"))
                self.wfile.flush()
            return
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802 — http.server API
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        if self.path == "/session":
            self._json(
                200,
                {"id": SESSION_ID, "time": {"created": SESSION_CREATED_MS}},
            )
            return
        if self.path.startswith("/session/") and self.path.endswith("/message"):
            body = json.loads(raw) if raw else {}
            parts = body.get("parts") if isinstance(body, dict) else None
            text = ""
            if isinstance(parts, list) and parts and isinstance(parts[0], dict):
                text = str(parts[0].get("text", ""))
            charter = text
            for payload in _sse_payloads(
                "empty_session.sse" if charter.strip() == "" else "session.sse"
            ):
                substituted = _substitute(payload, charter)
                assert isinstance(substituted, dict)
                self.server.events_queue.put(_rebind_session(substituted))
            self.server.events_queue.put(None)
            _write_storage_jsonl(charter, rebind_session=True)
            self._json(
                200,
                {"info": {"id": "msg_user", "sessionID": SESSION_ID, "role": "user"}},
            )
            return
        self._json(404, {"error": "not found"})


def _serve(argv: list[str]) -> int:
    """Run the pinned server surface over the committed SSE fixtures."""
    parser = argparse.ArgumentParser(prog="opencode-shim-serve")
    parser.add_argument("--hostname", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    opts = parser.parse_args(argv)
    server = _ShimServer((str(opts.hostname), int(opts.port)), _Handler)
    server.serve_forever()
    return 0


def _run(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="opencode-shim-run")
    parser.parse_args(argv)  # tolerates the adapter's exact argv
    charter = sys.stdin.buffer.read().decode("utf-8")
    _write_storage_jsonl(charter)
    out = sys.stdout.buffer
    out.write(_final_assistant_text(charter).encode("utf-8"))
    out.write(b"\n")
    out.flush()
    return 0


def main() -> int:
    args = sys.argv[1:]
    if "--version" in args or "-v" in args:
        sys.stdout.buffer.write((SHIM_VERSION + "\n").encode("utf-8"))
        return 0
    if not args:
        sys.stderr.write("usage: opencode_shim.py serve|run [--version]\n")
        return 2
    if args[0] == "serve":
        return _serve(args[1:])
    if args[0] == "run":
        return _run(args[1:])
    sys.stderr.write(f"unknown subcommand: {args[0]}\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
