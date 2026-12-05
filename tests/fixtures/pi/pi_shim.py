#!/usr/bin/env python3
"""Scripted pi shim — the offline stand-in for `pi --mode json` (P6c).

A committed fixture executable that speaks pi's headless contract so the
PiAdapter's FULL live code path (argv construction, stdin charter handoff,
kill contract, stdout JSONL parsing) runs offline, no network, no binary:

- argv: options are accepted and ignored except ``--version``/``-v`` (pi's
  own CLI accepts far more; the shim contract is "tolerates the adapter's
  exact argv");
- stdin: read to EOF as UTF-8 bytes — this is the charter handoff transport
  the adapter uses (never argv); the received bytes are echoed verbatim
  into the session's user-message records, which is how the tests prove the
  charter round-trip end-to-end through a real subprocess;
- stdout: strict JSONL, one session per the committed fixtures in this
  directory — the canonical session (``session.jsonl``) for any non-blank
  charter, the empty session (``empty_session.jsonl``) for a blank one;
  the ``__AIBENCH_CHARTER__`` placeholder inside a fixture's user-message
  content is replaced by the received charter text;
- the shim NEVER touches the working directory: pi's real file edits are
  world changes pi itself makes live, and nothing is fabricated offline;
- sessions are deterministic (fixed ids/timestamps) — provenance for tests,
  not a claim about live pi's session id shape (uuids live).

Schema target: pi-mono documented JSON event stream, session-header schema
version 3 (see aibench/harness/adapters/pi.py, INV-21 finding #1).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent
PLACEHOLDER = "__AIBENCH_CHARTER__"
SHIM_VERSION = "pi 1.0.0 (aibench scripted shim; fixture contract, not live pi)"


def _substitute(node: object, charter: str) -> object:
    """Replace the placeholder inside every string value (recursive walk)."""
    if isinstance(node, str):
        return node.replace(PLACEHOLDER, charter)
    if isinstance(node, list):
        return [_substitute(item, charter) for item in node]
    if isinstance(node, dict):
        return {key: _substitute(value, charter) for key, value in node.items()}
    return node


def main() -> int:
    args = sys.argv[1:]
    if "--version" in args or "-v" in args:
        sys.stdout.buffer.write((SHIM_VERSION + "\n").encode("utf-8"))
        return 0
    charter = sys.stdin.buffer.read().decode("utf-8")
    fixture = "empty_session.jsonl" if charter.strip() == "" else "session.jsonl"
    text = (FIXTURES / fixture).read_text(encoding="utf-8")
    out = sys.stdout.buffer
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        record = _substitute(json.loads(stripped), charter)
        out.write((json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8"))
    out.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
