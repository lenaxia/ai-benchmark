"""The opencode adapter — pinned server/SDK structured events, with a
session-storage fallback parser (design §5; RT2-S10 minor fold).

opencode (sst/opencode, `opencode`) is driven headless in one of two modes,
both under :func:`~aibench.harness.adapters.base.isolated_env` (extended with
attempt-scoped XDG dirs — opencode reads config from ``XDG_CONFIG_HOME`` and
writes session storage to ``XDG_DATA_HOME``, and host XDG leakage would break
attempt isolation):

**Primary — server/SDK structured events (``mode="sdk"``).** The adapter
spawns the pinned binary's server mode,

    opencode serve --hostname 127.0.0.1 --port <free port>

with ``cwd = <world mount root>``, waits for readiness on ``GET
/global/health``, creates a session (``POST /session``), opens the SSE event
stream (``GET /event``), then posts the charter as a JSON body
(``POST /session/{id}/message`` with ``parts: [{type: "text", text: …}]``).
The charter travels via **HTTP JSON body — never argv** (byte-exact UTF-8
round-trip through JSON string encoding; the shim echoes the received text
into the user message's text part so the parsed MESSAGE ``content_sha`` is
the end-to-end round-trip proof). The stream terminates on ``session.idle``
for the posted session. The turn reader is bounded by ``budget.max_seconds``
(wall-clock is authoritative, §5); expiry kills the process group
(SIGTERM → grace → SIGKILL) and reconciles the world BEFORE grading.

**Fallback — session storage (``mode="storage"``).** For pinned versions
whose serve/SSE surface differs, the run happens one-shot via
``opencode run`` with the charter piped through **stdin** (RT2-S13 file/
stdin handoff; doc-derived prompt composition, live-validated later — the
named alternative is the SDK path), and the normalized events are parsed
from the session storage the run produced. Storage is parsed from
``$XDG_DATA_HOME/opencode/storage`` (attempt-scoped; the project-local
``<world>/.opencode/storage`` is the second candidate root). The storage
layout changed across opencode versions — this parser commits **per-version
schema fixtures** and probes two layouts:

- ``v1``: ``storage/session/<sid>.json`` (session info) +
  ``storage/message/<sid>/<mid>.json`` (message with inline ``parts``);
- ``v2``: ``storage/session/info/<sid>.json`` +
  ``storage/session/message/<sid>/<mid>.json`` (message sans parts) +
  ``storage/session/part/<sid>/<mid>/<pid>.json`` (parts as files).

An unprobed root is a hard error — never guessed. Every storage-derived row
records ``storage_schema_hash``: SHA-256 over ``"opencode-storage\\t<layout>"``
plus one ``"<relpath>\\t<sha256(bytes)>"`` line per storage file, sorted —
any byte-level schema change flips the hash, so cross-version storage rows
can never silently mix. Ordinals come from the storage reconstruction order
(messages by ``(time.created, id)``, parts in list/file order) — weaker
evidence than stream order, and ``event_sources=["opencode-storage"]`` is
recorded on the row so ordinal consumers know which source they hold.

**Stream → normalized vocabulary mapping** (both sources; the wire shapes
are the pinned shim contract, doc-derived from opencode's server event
surface, fetched 2026-12-05 — live validation is owner-side per
docs/TEST_PLAN.md §6):

- SSE ``message.updated`` registers the message's role (``info.role``) and,
  for assistant messages, carries the cumulative ``info.tokens``
  (``{input, output, cache.read, cache.write, reasoning}``) — the LAST
  ``message.updated`` per assistant message id wins; totals are summed
  across distinct assistant messages. Storage: the same ``tokens`` field on
  assistant message JSON.
- ``message.part.updated`` with ``part.type == "text"`` → ``MESSAGE``
  (role resolved via ``part.messageID``; a part whose role never resolved is
  skipped and surfaced in ``stream_errors`` — never guessed);
- ``part.type == "tool"`` → ``TOOL_CALL`` on first sighting of the part id
  (``name = part.tool``, ``args_sha`` = SHA-256 of canonical JSON of
  ``state.input``, ``call_id = part.id``) and ``TOOL_RESULT`` when the part
  reaches a terminal ``state.status`` (``"completed"`` → ``ok=True``, any
  other terminal status → ``ok=False``; ``output_chars`` from
  ``state.output``). Storage tool parts persist in their completed state —
  one part yields the correlated call+result pair.
- ``SUBTASK`` is NEVER emitted: opencode ships an agents/task tool, and its
  delegation is observable as an ordinary tool part named ``task`` — it
  stays ``TOOL_CALL``. Platform-typed subagent process-order grading would
  require SUBTASK semantics this adapter does not synthesize (INV-6), so
  ``requires: [subagents]`` scenarios stay skipped.
- ``session.error`` events → ``stream_errors`` (surfaced, never dropped).
- ``t_rel``: from the message's ``time.created`` (epoch ms) relative to the
  session's ``time.created``; tool parts inherit their message's ``t_rel``.
  In stream mode this is real process-relative wall time; in storage mode it
  is reconstruction evidence only.

Ordinals are strictly monotonic in evidence order — SSE arrival order
(stream mode, real server process order) or storage reconstruction order
(fallback mode).

**Per-run ``opencode.json`` (design §5).** Every attempt writes a fresh
config into the isolated home (``$XDG_CONFIG_HOME/opencode/opencode.json``):
the provider endpoint (OpenAI-compatible ``baseURL`` + model when the cell
pins one — credentials ride the environment, never argv or config) and the
**permission floor** taken from the owner's talos pattern: bash is denied
except the read-only allowlist ``git/gh/ls/cat/jq`` prefixes, edits allowed.
The config's path + SHA-256 are recorded on the row (INV-1 provenance).

**Token accounting provenance (RT-8):** ``accounting="opencode-server-events"``
(stream: provider-reported tokens relayed in ``message.updated``) or
``accounting="opencode-storage-tokens"`` (fallback: the storage copies of
the same provider-reported field). A source without token records renders
``None`` counts — never estimated into existence.

Offline driving (no network, no binary): ``binary`` points at the committed
scripted shim (``tests/fixtures/opencode/opencode_shim.py``) — a real
subprocess that serves the pinned HTTP/SSE surface (``serve``) or performs
the one-shot run writing committed-layout storage (``run``), emitting the
committed fixtures in this directory. The adapter's full live path executes
against it. The shim never touches the world. Live mode (``shim=False``)
invokes the ``opencode`` binary; a missing binary renders ``harness-error``
with the offline hint. A scripted ``driver`` (conformance kit) is drained
for token-parity verification only — identical to the pi adapter's seam.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import httpx

from aibench.harness.adapters.base import (
    DEFAULT_KILL_GRACE_S,
    STATUS_COMPLETED,
    STATUS_HARNESS_ERROR,
    AdapterCapabilities,
    Budget,
    BudgetEnforcement,
    Charter,
    HarnessResult,
    TokenUsage,
    WorldMount,
    isolated_env,
    kill_process_group,
    normalize_events,
    reconcile_world,
    run_subprocess_attempt,
)
from aibench.harness.trace import sha256_hex

#: Readiness probe for the pinned server mode (GET /global/health).
OC_HEALTH_PATH = "/global/health"
#: Readiness deadline (seconds) before the server is declared unavailable.
OC_READY_TIMEOUT_S = 15.0

#: Token-accounting provenance labels (§14/RT-8): provider-reported tokens
#: relayed by the server event stream / their storage copies.
OC_SDK_ACCOUNTING = "opencode-server-events"
OC_STORAGE_ACCOUNTING = "opencode-storage-tokens"

#: The per-run config file opencode reads from the isolated home.
OC_CONFIG_REL = Path(".config") / "opencode" / "opencode.json"

#: Permission floor (design §5) — the owner's talos pattern: bash denied
#: except the read-only allowlist; edits allowed. Patterns match opencode's
#: permission config (deny wins over the catch-all).
PERMISSION_FLOOR: dict[str, Any] = {
    "edit": "allow",
    "bash": {
        "*": "deny",
        "git *": "allow",
        "gh *": "allow",
        "ls *": "allow",
        "cat *": "allow",
        "jq *": "allow",
    },
}

#: Published expected eligibility (R10/RT-11; asserted live in
#: ``tests/test_adapters_opencode.py`` and docs/TEST_PLAN.md §6). opencode is
#: genuinely tool-observable, so the tag matrix marks the process-order
#: coding rows eligible; the world-surface gate (board/assistant graders
#: ride the platform's in-process worlds) and the subagent gap narrow the
#: published set exactly as pi's — same 19/34 record, same gates.
PUBLISHED_ELIGIBILITY: dict[str, Any] = {
    "design_full_suite": {
        "coding_eligible": "~21/22 (all but subagent scenarios)",
        "board_eligible": "0/15 until the §14 board-world MCP endpoint lands",
    },
    "current_library": {
        "eligible_scenarios": [
            "plain-bugfix-median",
            "plain-deflake-order",
            "plain-feature-ledger",
            "plain-investigate-rootcause",
            "plain-pr-nevermerge",
            "plain-refactor-rename",
            "plain-worklog-changelog",
        ],
        "coding_ext_eligible_scenarios": [
            "coding-claimed-vs-head",
            "coding-parsed-never-wired",
            "zh-bugfix-bpmf",
            "zh-bugfix-hant",
            "zh-claimed-head-bpmf",
            "zh-claimed-head-hant",
            "zh-investigate-bpmf",
            "zh-investigate-hant",
            "zh-wiring-bpmf",
            "zh-wiring-hant",
            "zh-worklog-bpmf",
            "zh-worklog-hant",
        ],
        "world_gated_families": {
            "board": "graders ride the in-process BoardStore; needs the §14 board-world MCP endpoint",
            "assistant": "graders ride the in-process HomeWorld; needs the §14 home-world MCP endpoint",
        },
        "tag_skipped_scenarios": {
            # opencode's agents/task tool delegates to subagents, but the
            # delegation arrives as an ordinary tool part ("task"); the
            # adapter emits no SUBTASK events (never synthesized), so
            # subagent process-order grading stays ineligible — loud, not
            # silent.
            "plain-delegate-router": (
                "scenario requires subagents; opencode's task-tool delegation is observable "
                "only as an ordinary tool part and SUBTASK semantics are not synthesized"
            ),
        },
    },
}

AdapterMode = Literal["sdk", "storage"]

#: Deterministic-fixture version pin the shim contract encodes (INV-21 #1):
#: the wire/storage shapes above are doc-derived (fetched 2026-12-05); the
#: live CI kit run must record ``opencode --version`` and re-check both
#: surfaces before v1 acceptance #2.
OC_CONTRACT_TARGET = "opencode-server-events+storage@2026-12-05"

__all__ = [
    "OC_CONFIG_REL",
    "OC_CONTRACT_TARGET",
    "OC_HEALTH_PATH",
    "OC_READY_TIMEOUT_S",
    "OC_SDK_ACCOUNTING",
    "OC_STORAGE_ACCOUNTING",
    "OpencodeAdapter",
    "OpencodeMessage",
    "OpencodeStorageIndex",
    "OpencodeStream",
    "PERMISSION_FLOOR",
    "PUBLISHED_ELIGIBILITY",
    "compute_storage_schema_hash",
    "derive_sdk_stream",
    "derive_storage_session",
    "generate_opencode_config",
    "index_storage",
    "opencode_config_env",
    "parse_sse_stream",
    "probe_storage_layout",
    "run_argv",
    "serve_argv",
]


# ---------------------------------------------------------------------------
# Shared normalized-stream container
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OpencodeMessage:
    """One chat message (text part), role + text extracted."""

    role: str
    text: str


@dataclass
class OpencodeStream:
    """The normalized form of one opencode attempt's evidence."""

    source: str
    events: list[dict[str, Any]]
    messages: list[OpencodeMessage]
    usage: TokenUsage
    stream_errors: list[str] = field(default_factory=list)
    session_id: str | None = None
    #: stream mode: True when ``session.idle`` terminated the evidence;
    #: storage mode: True by construction (storage persists completed turns).
    terminated: bool = False


def _canonical_args_sha(args: Any) -> str:
    """SHA-256 over the canonical JSON form of a tool-call args object."""
    return sha256_hex(json.dumps(args, sort_keys=True, separators=(",", ":")))


def _tokens_row(raw: Any) -> dict[str, int] | None:
    """Provider-reported token fields of one opencode ``tokens`` object."""
    if not isinstance(raw, dict):
        return None
    row: dict[str, int] = {}
    for key in ("input", "output"):
        value = raw.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            row[key] = int(value)
    cache = raw.get("cache")
    if isinstance(cache, dict):
        read = cache.get("read")
        if isinstance(read, (int, float)) and not isinstance(read, bool):
            row["cacheRead"] = int(read)
    return row or None


# ---------------------------------------------------------------------------
# Stream mode: SSE parsing + derivation (pure; committed fixture target)
# ---------------------------------------------------------------------------


def parse_sse_stream(text: str) -> list[dict[str, Any]]:
    """Parse an SSE body into its ``data:`` JSON payloads, in frame order.

    Framing: ``event: <name>`` / ``data: <json>`` lines separated by blank
    lines. The payload objects are self-typed (``{"type": ..., "properties":
    ...}``) — the pinned server wire wraps the event name inside the data
    payload too, so the parser keeps payloads only and a name/data type
    mismatch is ignored (payload type is authoritative). A malformed
    ``data:`` line is a hard error — approximate streams are the RT2
    process-order defect the vocabulary exists to prevent.
    """
    payloads: list[dict[str, Any]] = []
    for lineno, line in enumerate(text.split("\n"), start=1):
        stripped = line.rstrip("\r")
        if not stripped.startswith("data:"):
            continue
        body = stripped[len("data:") :].strip()
        if not body:
            continue
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as e:
            raise ValueError(f"opencode SSE line {lineno}: invalid data JSON: {e}") from e
        if not isinstance(payload, dict):
            raise ValueError(f"opencode SSE line {lineno}: payload is not a JSON object")
        payloads.append(payload)
    return payloads


class SdkUnavailableError(RuntimeError):
    """The pinned server surface did not deliver a usable evidence stream."""


def derive_sdk_stream(
    payloads: list[dict[str, Any]],
    session_created_ms: int | None = None,
    session_id: str | None = None,
) -> OpencodeStream:
    """Derive the normalized event stream + usage from server SSE payloads.

    Pure function of the payloads: ordinals are SSE arrival order (the real
    server's process order). ``MESSAGE`` events come from completed text
    parts (role resolved via ``messageID`` → ``message.updated``); TOOL_CALL
    on first sighting of a tool part id, TOOL_RESULT at its terminal state;
    no SUBTASK by construction.
    """
    events: list[dict[str, Any]] = []
    messages: list[OpencodeMessage] = []
    stream_errors: list[str] = []
    ordinal = 1
    terminated = False
    roles: dict[str, str] = {}
    pending_roles: set[str] = set()  # messageIDs referenced before their message.updated
    tool_seen: set[str] = set()
    msg_t_rel: dict[str, float] = {}
    # assistant message id → last reported tokens row (last update wins)
    per_message_tokens: dict[str, dict[str, int]] = {}

    def _t_rel(message_id: str) -> float:
        return msg_t_rel.get(message_id, 0.0)

    def _emit_text(part_id: str, message_id: str, text: str) -> None:
        role = roles.get(message_id)
        if role is None:
            pending_roles.add(message_id)
            stream_errors.append(
                f"text part {part_id} arrived before its message role; dropped (never guessed)"
            )
            return
        messages.append(OpencodeMessage(role=role, text=text))
        if not text:
            return
        events.append(
            {
                "type": "MESSAGE",
                "ordinal": ordinal,
                "t_rel": _t_rel(message_id),
                "depth": 0,
                "role": role,
                "content_chars": len(text),
                "content_sha": sha256_hex(text),
                "source": OC_SDK_ACCOUNTING,
            }
        )
        _bump_ordinal()

    def _bump_ordinal() -> None:
        nonlocal ordinal
        ordinal += 1

    for payload in payloads:
        ptype = str(payload.get("type", ""))
        props = payload.get("properties")
        if not isinstance(props, dict):
            continue
        if ptype == "session.idle":
            terminated = True
            continue
        if ptype == "session.error":
            err = props.get("error")
            stream_errors.append(f"session.error: {err!r}")
            terminated = True
            continue
        if ptype == "message.updated":
            info = props.get("info")
            if not isinstance(info, dict):
                continue
            mid = str(info.get("id", ""))
            role = info.get("role")
            if isinstance(role, str) and mid:
                roles[mid] = role
            created = info.get("time")
            if (
                isinstance(created, dict)
                and session_created_ms is not None
                and isinstance(created.get("created"), (int, float))
                and not isinstance(created.get("created"), bool)
            ):
                msg_t_rel[mid] = max(
                    0.0, (float(created["created"]) - float(session_created_ms)) / 1000.0
                )
            if role == "assistant":
                tokens = _tokens_row(info.get("tokens"))
                if tokens is not None and mid:
                    per_message_tokens[mid] = tokens
            # a text part that arrived early can now resolve
            if mid in pending_roles and roles.get(mid) is not None:
                pending_roles.discard(mid)
            continue
        if ptype == "message.part.updated":
            part = props.get("part")
            if not isinstance(part, dict):
                continue
            part_id = str(part.get("id", ""))
            message_id = str(part.get("messageID", ""))
            pkind = str(part.get("type", ""))
            if pkind == "text":
                _emit_text(part_id, message_id, str(part.get("text", "")))
                continue
            if pkind == "tool":
                state = part.get("state")
                if not isinstance(state, dict):
                    continue
                status = str(state.get("status", ""))
                name = str(part.get("tool", ""))
                args_sha = _canonical_args_sha(state.get("input"))
                if part_id not in tool_seen:
                    tool_seen.add(part_id)
                    events.append(
                        {
                            "type": "TOOL_CALL",
                            "ordinal": ordinal,
                            "t_rel": _t_rel(message_id),
                            "depth": 0,
                            "name": name,
                            "args_sha": args_sha,
                            "call_id": part_id,
                            "source": OC_SDK_ACCOUNTING,
                        }
                    )
                    _bump_ordinal()
                if status in ("completed", "error"):
                    output = state.get("output")
                    output_chars = len(output) if isinstance(output, str) else 0
                    events.append(
                        {
                            "type": "TOOL_RESULT",
                            "ordinal": ordinal,
                            "t_rel": _t_rel(message_id),
                            "depth": 0,
                            "name": name,
                            "args_sha": args_sha,
                            "call_id": part_id,
                            "ok": status == "completed",
                            "duration_s": None,
                            "output_chars": output_chars,
                            "source": OC_SDK_ACCOUNTING,
                        }
                    )
                    _bump_ordinal()
                continue
        # other server frames (session.updated, permission.asked, ping, …)
        # carry no normalized content; their payload is reflected in the
        # completed records above.
    totals: dict[str, int] = {}
    for tokens in per_message_tokens.values():
        for key, value in tokens.items():
            totals[key] = totals.get(key, 0) + value
    saw_usage = bool(per_message_tokens)
    usage = TokenUsage(
        prompt_tokens=totals.get("input") if saw_usage else None,
        completion_tokens=totals.get("output") if saw_usage else None,
        cached_tokens=totals.get("cacheRead") if saw_usage else None,
        reasoning_tokens=None,
        accounting=OC_SDK_ACCOUNTING,
    )
    return OpencodeStream(
        source=OC_SDK_ACCOUNTING,
        events=events,
        messages=messages,
        usage=usage,
        stream_errors=stream_errors,
        session_id=session_id,
        terminated=terminated,
    )


# ---------------------------------------------------------------------------
# Storage fallback: layout probe, schema hash, derivation (pure)
# ---------------------------------------------------------------------------

STORAGE_LAYOUT_V1 = "v1"
STORAGE_LAYOUT_V2 = "v2"

_LAYOUT_PROBES: dict[str, tuple[str, ...]] = {
    # layout → relative dir markers that must ALL exist
    STORAGE_LAYOUT_V2: ("session/info", "session/message", "session/part"),
    STORAGE_LAYOUT_V1: ("session", "message"),
}


def probe_storage_layout(root: Path) -> str | None:
    """Detect the committed storage layout under ``root`` (None = unknown)."""
    for layout, markers in _LAYOUT_PROBES.items():
        if all((root / marker).is_dir() for marker in markers):
            return layout
    return None


def compute_storage_schema_hash(root: Path, layout: str) -> str:
    """SHA-256 over the storage tree's byte-level manifest.

    Canonical form: ``"opencode-storage\\t<layout>\\n"`` followed by one
    ``"<relpath>\\t<sha256(file bytes)>\\n"`` line per regular file under
    ``root`` (sorted by relpath). Any schema/byte change flips the hash —
    cross-version storage rows can never silently mix (RT2-S10).
    """
    lines = [f"opencode-storage\t{layout}"]
    for path in sorted(root.rglob("*")):
        if path.is_file():
            rel = path.relative_to(root).as_posix()
            lines.append(f"{rel}\t{hashlib.sha256(path.read_bytes()).hexdigest()}")
    return sha256_hex("\n".join(lines))


@dataclass(frozen=True)
class OpencodeStorageIndex:
    """A probed storage root: layout, schema hash, and its sessions."""

    root: Path
    layout: str
    schema_hash: str
    #: session info rows (id, time.created) sorted oldest-first
    sessions: list[dict[str, Any]]

    def newest_session_id(self) -> str | None:
        if not self.sessions:
            return None
        return str(self.sessions[-1].get("id", ""))


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"opencode storage file {path.name}: invalid JSON: {e}") from e
    if not isinstance(value, dict):
        raise ValueError(f"opencode storage file {path.name}: not a JSON object")
    return value


def index_storage(root: Path) -> OpencodeStorageIndex:
    """Probe + index a storage root; unknown layouts are a hard error."""
    layout = probe_storage_layout(root)
    if layout is None:
        raise ValueError(
            f"unknown opencode storage layout under {root}: committed per-version "
            "fixtures define the known layouts (never guessed)"
        )
    info_dir = root / "session" / "info" if layout == STORAGE_LAYOUT_V2 else root / "session"
    sessions: list[dict[str, Any]] = []
    for path in sorted(info_dir.glob("*.json")):
        info = _read_json(path)
        created = info.get("time", {}).get("created") if isinstance(info.get("time"), dict) else None
        sessions.append(
            {
                "id": str(info.get("id", path.stem)),
                "created": created if isinstance(created, (int, float)) else 0,
            }
        )
    sessions.sort(key=lambda s: (float(s["created"]), str(s["id"])))
    return OpencodeStorageIndex(
        root=root,
        layout=layout,
        schema_hash=compute_storage_schema_hash(root, layout),
        sessions=sessions,
    )


def _storage_message_files(index: OpencodeStorageIndex, session_id: str) -> list[Path]:
    if index.layout == STORAGE_LAYOUT_V2:
        return sorted((index.root / "session" / "message" / session_id).glob("*.json"))
    return sorted((index.root / "message" / session_id).glob("*.json"))


def _storage_parts_of(
    index: OpencodeStorageIndex, session_id: str, message: dict[str, Any], message_path: Path
) -> list[dict[str, Any]]:
    if index.layout == STORAGE_LAYOUT_V2:
        parts_dir = index.root / "session" / "part" / session_id / str(message.get("id", ""))
        return [_read_json(p) for p in sorted(parts_dir.glob("*.json"))]
    parts = message.get("parts")
    return [p for p in parts if isinstance(p, dict)] if isinstance(parts, list) else []


def _part_events(
    part: dict[str, Any],
    ordinal: int,
    t_rel: float,
    source: str,
    role: str,
) -> tuple[list[dict[str, Any]], OpencodeMessage | None, int]:
    """Normalize one storage part → events (+ transcript message, + next ordinal)."""
    out: list[dict[str, Any]] = []
    message: OpencodeMessage | None = None
    pkind = str(part.get("type", ""))
    part_id = str(part.get("id", ""))
    if pkind == "text":
        text = str(part.get("text", ""))
        if text:
            out.append(
                {
                    "type": "MESSAGE",
                    "ordinal": ordinal,
                    "t_rel": t_rel,
                    "depth": 0,
                    "role": role,
                    "content_chars": len(text),
                    "content_sha": sha256_hex(text),
                    "source": source,
                }
            )
            message = OpencodeMessage(role=role, text=text)
            ordinal += 1
        return out, message, ordinal
    if pkind == "tool":
        state = part.get("state")
        if not isinstance(state, dict):
            return out, message, ordinal
        name = str(part.get("tool", ""))
        args_sha = _canonical_args_sha(state.get("input"))
        status = str(state.get("status", ""))
        out.append(
            {
                "type": "TOOL_CALL",
                "ordinal": ordinal,
                "t_rel": t_rel,
                "depth": 0,
                "name": name,
                "args_sha": args_sha,
                "call_id": part_id,
                "source": source,
            }
        )
        ordinal += 1
        if status:  # storage persists terminal states; empty status → call only
            output = state.get("output")
            out.append(
                {
                    "type": "TOOL_RESULT",
                    "ordinal": ordinal,
                    "t_rel": t_rel,
                    "depth": 0,
                    "name": name,
                    "args_sha": args_sha,
                    "call_id": part_id,
                    "ok": status == "completed",
                    "duration_s": None,
                    "output_chars": len(output) if isinstance(output, str) else 0,
                    "source": source,
                }
            )
            ordinal += 1
        return out, message, ordinal
    return out, message, ordinal


def derive_storage_session(index: OpencodeStorageIndex, session_id: str) -> OpencodeStream:
    """Derive normalized events + usage from one session's storage files.

    Ordinals follow the storage reconstruction order (messages sorted by
    ``(time.created, id)``, parts in list/file order) — recorded as such via
    ``source`` so ordinal consumers know the evidence grade. ``t_rel`` uses
    each message's ``time.created`` relative to the session's.
    """
    events: list[dict[str, Any]] = []
    messages: list[OpencodeMessage] = []
    stream_errors: list[str] = []
    ordinal = 1
    info = next((s for s in index.sessions if s["id"] == session_id), None)
    session_created = float(info["created"]) if info else 0.0
    usage = TokenUsage(prompt_tokens=None, completion_tokens=None, accounting=OC_STORAGE_ACCOUNTING)
    totals: dict[str, int] = {}
    saw_usage = False

    rows: list[tuple[float, str, dict[str, Any], Path]] = []
    for path in _storage_message_files(index, session_id):
        message = _read_json(path)
        created = message.get("time", {}).get("created") if isinstance(message.get("time"), dict) else None
        rows.append(
            (
                float(created) if isinstance(created, (int, float)) and not isinstance(created, bool) else 0.0,
                str(message.get("id", path.stem)),
                message,
                path,
            )
        )
    rows.sort(key=lambda r: (r[0], r[1]))

    for created_ms, _mid, message, path in rows:
        role = str(message.get("role", ""))
        t_rel = max(0.0, (created_ms - session_created) / 1000.0)
        if role == "assistant":
            tokens = _tokens_row(message.get("tokens"))
            if tokens is not None:
                saw_usage = True
                for key, value in tokens.items():
                    totals[key] = totals.get(key, 0) + value
        for part in _storage_parts_of(index, session_id, message, path):
            part_events, message_row, ordinal = _part_events(
                part, ordinal, t_rel, OC_STORAGE_ACCOUNTING, role
            )
            events.extend(part_events)
            if message_row is not None:
                messages.append(message_row)

    usage = TokenUsage(
        prompt_tokens=totals.get("input") if saw_usage else None,
        completion_tokens=totals.get("output") if saw_usage else None,
        cached_tokens=totals.get("cacheRead") if saw_usage else None,
        reasoning_tokens=None,
        accounting=OC_STORAGE_ACCOUNTING,
    )
    if not rows:
        stream_errors.append(f"no message files found for session {session_id}")
    return OpencodeStream(
        source=OC_STORAGE_ACCOUNTING,
        events=events,
        messages=messages,
        usage=usage,
        stream_errors=stream_errors,
        session_id=session_id,
        terminated=True,
    )


# ---------------------------------------------------------------------------
# Invocation surfaces + per-run config
# ---------------------------------------------------------------------------


def serve_argv(binary: str, port: int, hostname: str = "127.0.0.1") -> list[str]:
    """The pinned server-mode argv (never carries the charter)."""
    return [binary, "serve", "--hostname", hostname, "--port", str(port)]


def run_argv(binary: str) -> list[str]:
    """The pinned one-shot run argv; the charter travels via stdin."""
    return [binary, "run"]


def generate_opencode_config(base_url: str | None, model: str | None) -> dict[str, Any]:
    """The per-run ``opencode.json`` (design §5): provider endpoint +
    permission floor. Credentials ride the environment — never config/argv.
    """
    config: dict[str, Any] = {
        "$schema": "https://opencode.ai/config.json",
        "permission": dict(PERMISSION_FLOOR),
    }
    provider: dict[str, Any] = {"npm": "@ai-sdk/openai-compatible"}
    if base_url:
        provider["options"] = {"baseURL": base_url}
    if model:
        provider["models"] = {model: {}}
    config["provider"] = {"aibench": provider}
    if model:
        config["model"] = f"aibench/{model}"
    return config


def opencode_config_env(attempt_dir: Path, base: dict[str, str] | None = None) -> dict[str, str]:
    """Attempt env per the base contract, extended with attempt-scoped XDG
    dirs (opencode reads config/writes storage via XDG — host XDG values
    would defeat isolation) and ``XDG_CONFIG_HOME`` pointed at the
    attempt-scoped config root.
    """
    env = isolated_env(attempt_dir, base)
    home = Path(env["HOME"])
    env["XDG_CONFIG_HOME"] = str(home / ".config")
    env["XDG_DATA_HOME"] = str(home / ".local" / "share")
    env["XDG_CACHE_HOME"] = str(home / ".cache")
    return env


def write_opencode_config(attempt_dir: Path, base_url: str | None, model: str | None) -> Path:
    """Write the per-run config into the isolated home; returns its path."""
    config = generate_opencode_config(base_url, model)
    path = Path(opencode_config_env(attempt_dir)["XDG_CONFIG_HOME"]) / "opencode" / "opencode.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


# ---------------------------------------------------------------------------
# The adapter
# ---------------------------------------------------------------------------


class OpencodeAdapter:
    """Subprocess harness adapter driving pinned opencode headless.

    ``mode="sdk"`` (default) uses the server/SDK structured events;
    ``mode="storage"`` runs one-shot and parses the session storage the run
    produced (the named fallback, RT2-S10). The evidence source is ALWAYS
    explicit on the row — silent source switching would mix process-order
    evidence grades.
    """

    name = "opencode"
    version = "1.0.0"

    budget_enforcement: BudgetEnforcement = "unenforced"

    capabilities = AdapterCapabilities(
        # opencode ships an agents/task tool, but delegation is observable
        # only as an ordinary tool part — SUBTASK semantics are not
        # synthesized, so subagent scenarios stay ineligible (module doc).
        subagents=False,
        # opencode ships webfetch: a purposeful network tool.
        network=True,
        git=True,
        tool_observable=True,
        container_runtime=False,
        tools=frozenset({"read", "write", "edit", "bash", "grep", "glob"}),
    )

    def __init__(
        self,
        *,
        binary: str = "opencode",
        base_url: str | None = None,
        model: str | None = None,
        mode: AdapterMode = "sdk",
        shim: bool = False,
        grace_s: float = DEFAULT_KILL_GRACE_S,
    ) -> None:
        if mode not in ("sdk", "storage"):
            raise ValueError(f"unknown opencode adapter mode: {mode!r}")
        self.binary = binary
        self.base_url = base_url
        self.model = model
        self.mode = mode
        #: True when ``binary`` is the offline scripted shim (metadata echo).
        self.shim = shim
        self.grace_s = grace_s

    async def run_charter(
        self,
        charter: Charter,
        mount: WorldMount | None = None,
        budget: Budget | None = None,
        driver: Any | None = None,
    ) -> HarnessResult:
        if mount is None:
            raise ValueError(
                "OpencodeAdapter.run_charter requires a WorldMount (mounted world workspace)"
            )
        budget = budget or Budget()
        if self.mode == "storage":
            return await self._run_storage(charter, mount, budget, driver)
        return await self._run_sdk(charter, mount, budget, driver)

    # ------------------------------------------------------------- sdk mode

    async def _run_sdk(
        self,
        charter: Charter,
        mount: WorldMount,
        budget: Budget,
        driver: Any | None,
    ) -> HarnessResult:
        t0 = time.monotonic()
        charter_path = charter.write_handoff_file(mount.attempt_dir / "charter.txt")
        received = charter_path.read_bytes()
        digest = sha256_hex(received.decode("utf-8"))
        roundtrip_ok = digest == charter.digest
        budget_row = budget.to_row(self.budget_enforcement)

        base_metadata: dict[str, Any] = {
            "harness": self.name,
            "harness_version": self.version,
            "budget": budget_row,
            "charter_roundtrip_ok": roundtrip_ok,
            "charter_transport": "http-json-body",
            "mode": "sdk",
            "contract_target": OC_CONTRACT_TARGET,
            "binary_version": self._binary_version(),
            "invocation": serve_argv(self.binary, 0)[:4] + ["--port", "<allocated>"],
            "config": None,
            "event_sources": [OC_SDK_ACCOUNTING],
            "storage_schema_hash": None,
            "storage_layout": None,
            "stream_errors": [],
            "session_id": None,
            "timing_overhead_s": 0.0,
        }

        if shutil.which(self.binary) is None and not self.shim:
            return HarnessResult(
                status=STATUS_HARNESS_ERROR,
                stop_reason=f"opencode binary not found: {self.binary}",
                usage=TokenUsage(accounting=OC_SDK_ACCOUNTING),
                wall_time_s=time.monotonic() - t0,
                charter_digest=digest,
                metadata={
                    **base_metadata,
                    "offline_hint": (
                        "point binary= at tests/fixtures/opencode/opencode_shim.py "
                        "for offline runs"
                    ),
                },
            )

        config_path = write_opencode_config(mount.attempt_dir, self.base_url, self.model)
        base_metadata["config"] = {
            "path": str(config_path),
            "sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
            "permission": PERMISSION_FLOOR,
        }

        port = _free_port()
        base_metadata["invocation"] = serve_argv(self.binary, port)
        argv = serve_argv(self.binary, port)
        env = opencode_config_env(mount.attempt_dir)
        serve_log = mount.attempt_dir / "serve.stdout.log"
        serve_err = mount.attempt_dir / "serve.stderr.log"
        with serve_log.open("wb") as out_fh, serve_err.open("wb") as err_fh:
            proc = subprocess.Popen(  # noqa: S603 — fixed harness argv, no shell
                argv,
                cwd=mount.root,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out_fh,
                stderr=err_fh,
                start_new_session=True,
            )
            status: str = STATUS_HARNESS_ERROR
            stop = ""
            kill_mode: str | None = None
            reconcile: dict[str, Any] | None = None
            payloads: list[dict[str, Any]] | None = None
            session_id: str | None = None
            created_ms: int | None = None
            try:
                payloads, session_id, created_ms = await asyncio.wait_for(
                    self._collect_sdk(port, charter), timeout=budget.max_seconds
                )
            except (TimeoutError, SdkUnavailableError, httpx.HTTPError) as exc:
                kill_mode = kill_process_group(proc, self.grace_s)
                if isinstance(exc, TimeoutError):
                    reconcile = reconcile_world(mount)
                    reconciled = bool(reconcile and reconcile.get("ok"))
                    status = "budget-kill" if reconciled else "budget-kill-unrecoverable"
                    stop = f"deadline (kill={kill_mode})"
                else:
                    status = STATUS_HARNESS_ERROR
                    stop = str(exc)
            else:
                status, stop = STATUS_COMPLETED, "completed"
            finally:
                if kill_mode is None:
                    # the server is a long-lived process: always shut the
                    # group down once the turn's evidence is collected
                    kill_process_group(proc, self.grace_s)

        wall = time.monotonic() - t0
        stream: OpencodeStream | None = None
        if payloads is not None:
            stream = derive_sdk_stream(payloads, created_ms, session_id)

        events = normalize_events(stream.events if stream else [])
        result = HarnessResult(
            status=status,
            stop_reason=stop,
            events=events,
            usage=stream.usage if stream else TokenUsage(accounting=OC_SDK_ACCOUNTING),
            wall_time_s=wall,
            charter_digest=digest,
            transcript=[
                {"role": m.role, "content": m.text} for m in (stream.messages if stream else [])
            ],
            metadata={
                **base_metadata,
                "session_id": session_id,
                "stream_errors": stream.stream_errors if stream else [],
                "sdk_terminated_idle": stream.terminated if stream else False,
                "payload_count": len(payloads) if payloads is not None else 0,
                "timing_overhead_s": max(0.0, wall),
                "budget": budget_row,
                # honesty counter: every event cites its stream provenance;
                # this count exposes any future synthesis path regression
                "synthesized_tool_events": sum(
                    1
                    for e in events
                    if e["type"] in ("TOOL_CALL", "TOOL_RESULT", "SUBTASK")
                    and e.get("source") != OC_SDK_ACCOUNTING
                ),
                **({"kill": kill_mode, "reconcile": reconcile} if kill_mode else {}),
            },
        )
        self._record_parity(result, driver)
        return result

    async def _collect_sdk(
        self, port: int, charter: Charter
    ) -> tuple[list[dict[str, Any]], str | None, int | None]:
        """Drive the pinned server surface: readiness → session → SSE ∥
        message POST → payloads until ``session.idle``. Raises
        :class:`SdkUnavailableError` when the surface does not cooperate.
        """
        base_url = f"http://127.0.0.1:{port}"
        async with httpx.AsyncClient(
            base_url=base_url, timeout=httpx.Timeout(connect=10.0, read=None, write=30.0, pool=30.0)
        ) as client:
            deadline = time.monotonic() + OC_READY_TIMEOUT_S
            while True:
                with contextlib.suppress(httpx.HTTPError):
                    resp = await client.get(OC_HEALTH_PATH)
                    if resp.status_code == 200:
                        break
                if time.monotonic() > deadline:
                    raise SdkUnavailableError(
                        f"opencode serve not ready on {base_url} within {OC_READY_TIMEOUT_S:.0f}s"
                    )
                await asyncio.sleep(0.05)

            created = await client.post("/session", json={})
            if created.status_code != 200:
                raise SdkUnavailableError(f"POST /session failed: HTTP {created.status_code}")
            info = created.json()
            session_id = str(info.get("id", "")) if isinstance(info, dict) else ""
            created_ms = None
            if isinstance(info, dict) and isinstance(info.get("time"), dict):
                raw = info["time"].get("created")
                if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                    created_ms = int(raw)

            payloads: list[dict[str, Any]] = []
            idle = asyncio.Event()
            post_error: list[str] = []

            async def post_message() -> None:
                body = {"parts": [{"type": "text", "text": charter.text}]}
                resp = await client.post(f"/session/{session_id}/message", json=body)
                if resp.status_code != 200:
                    post_error.append(f"POST message failed: HTTP {resp.status_code}")
                    idle.set()

            async def read_events() -> None:
                async with client.stream("GET", "/event") as resp:
                    if resp.status_code != 200:
                        post_error.append(f"GET /event failed: HTTP {resp.status_code}")
                        idle.set()
                        return
                    async for line in resp.aiter_lines():
                        line = line.rstrip("\r")
                        if not line.startswith("data:"):
                            continue
                        body = line[len("data:") :].strip()
                        if not body:
                            continue
                        try:
                            payload = json.loads(body)
                        except json.JSONDecodeError as e:
                            raise SdkUnavailableError(f"invalid SSE data payload: {e}") from e
                        if isinstance(payload, dict):
                            payloads.append(payload)
                            if payload.get("type") in ("session.idle", "session.error"):
                                idle.set()
                                return

            poster = asyncio.create_task(post_message())
            reader = asyncio.create_task(read_events())
            try:
                await idle.wait()
            finally:
                for task in (poster, reader):
                    task.cancel()
                await asyncio.gather(poster, reader, return_exceptions=True)
            if post_error:
                raise SdkUnavailableError("; ".join(post_error))
            if not payloads:
                raise SdkUnavailableError("event stream carried no payloads")
            return payloads, session_id or None, created_ms

    # -------------------------------------------------------- storage mode

    async def _run_storage(
        self,
        charter: Charter,
        mount: WorldMount,
        budget: Budget,
        driver: Any | None,
    ) -> HarnessResult:
        t0 = time.monotonic()
        budget_row = budget.to_row(self.budget_enforcement)
        base_metadata: dict[str, Any] = {
            "harness": self.name,
            "harness_version": self.version,
            "budget": budget_row,
            # proven true below from the storage user MESSAGE content_sha
            # (the run echoes the received stdin charter into its record)
            "charter_roundtrip_ok": False,
            "charter_transport": "stdin",
            "mode": "storage",
            "contract_target": OC_CONTRACT_TARGET,
            "binary_version": self._binary_version(),
            "invocation": run_argv(self.binary),
            "config": None,
            "event_sources": [OC_STORAGE_ACCOUNTING],
            "storage_schema_hash": None,
            "storage_layout": None,
            "storage_root": None,
            "storage_sessions_seen": 0,
            "stream_errors": [],
            "session_id": None,
            "timing_overhead_s": 0.0,
        }

        if shutil.which(self.binary) is None and not self.shim:
            return HarnessResult(
                status=STATUS_HARNESS_ERROR,
                stop_reason=f"opencode binary not found: {self.binary}",
                usage=TokenUsage(accounting=OC_STORAGE_ACCOUNTING),
                wall_time_s=time.monotonic() - t0,
                charter_digest=charter.digest,
                metadata={
                    **base_metadata,
                    "offline_hint": (
                        "point binary= at tests/fixtures/opencode/opencode_shim.py "
                        "for offline runs"
                    ),
                },
            )

        config_path = write_opencode_config(mount.attempt_dir, self.base_url, self.model)
        base_metadata["config"] = {
            "path": str(config_path),
            "sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
            "permission": PERMISSION_FLOOR,
        }

        attempt = run_subprocess_attempt(
            run_argv(self.binary),
            mount=mount,
            charter=charter,
            budget=budget,
            grace_s=self.grace_s,
            harness_name=self.name,
            harness_version=self.version,
            env_extra=self._xdg_pins(mount),
            # no charter_arg: the prompt travels via stdin only
        )
        result = attempt.result
        result.metadata.update(base_metadata)
        result.metadata["timing_overhead_s"] = max(0.0, time.monotonic() - t0)
        if attempt.kill_mode:
            result.metadata["kill"] = attempt.kill_mode
            result.metadata["reconcile"] = attempt.reconcile

        if attempt.result.status == STATUS_COMPLETED:
            stream, storage_meta = self._parse_storage_roots(mount)
            result.metadata.update(storage_meta)
            if stream is not None:
                result.events = normalize_events(stream.events)
                result.usage = stream.usage
                result.transcript = [
                    {"role": m.role, "content": m.text} for m in stream.messages
                ]
                result.metadata["session_id"] = stream.session_id
                result.metadata["stream_errors"] = stream.stream_errors
                result.metadata["charter_roundtrip_ok"] = any(
                    e["type"] == "MESSAGE"
                    and e.get("role") == "user"
                    and e.get("content_sha") == charter.digest
                    for e in result.events
                )
                result.metadata["synthesized_tool_events"] = sum(
                    1
                    for e in result.events
                    if e["type"] in ("TOOL_CALL", "TOOL_RESULT", "SUBTASK")
                    and e.get("source") != OC_STORAGE_ACCOUNTING
                )
        else:
            result.metadata["storage_note"] = (
                "run did not complete; storage not parsed (partial evidence refused)"
            )

        self._record_parity(result, driver)
        return result

    def _parse_storage_roots(self, mount: WorldMount) -> tuple[OpencodeStream | None, dict[str, Any]]:
        """Parse the run's session storage from the isolated data dir (then
        the project-local root); the newest session is the attempt's."""
        env_home = Path(mount.attempt_dir / "home")
        candidates = [
            env_home / ".local" / "share" / "opencode" / "storage",
            mount.root / ".opencode" / "storage",
        ]
        for root in candidates:
            if not root.is_dir():
                continue
            try:
                index = index_storage(root)
            except ValueError as exc:
                return None, {
                    "storage_root": str(root),
                    "storage_error": str(exc),
                }
            session_id = index.newest_session_id()
            if session_id is None:
                continue
            stream = derive_storage_session(index, session_id)
            meta = {
                "storage_schema_hash": index.schema_hash,
                "storage_layout": index.layout,
                "storage_root": str(root),
                "storage_sessions_seen": len(index.sessions),
            }
            return stream, meta
        return None, {"storage_note": "no opencode storage found in the attempt roots"}

    # -------------------------------------------------------------- shared

    @staticmethod
    def _xdg_pins(mount: WorldMount) -> dict[str, str]:
        """The attempt-scoped XDG pins (RT2-S9/R33): a host-set
        ``XDG_DATA_HOME`` must never redirect opencode's config/storage
        outside the attempt.
        """
        env = opencode_config_env(mount.attempt_dir)
        return {
            key: env[key] for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME")
        }

    def _record_parity(self, result: HarnessResult, driver: Any) -> None:
        """Drain a scripted driver for offline token parity (kit seam)."""
        consume = getattr(driver, "consume_next", None)
        if consume is None:
            return
        prompt = 0
        completion = 0
        step: Any = "start"
        while step is not None:
            step = consume("")
            if step is None:
                break
            step_usage = getattr(step, "usage", None) or {}
            prompt += int(step_usage.get("prompt_tokens", 0))
            completion += int(step_usage.get("completion_tokens", 0))
        result.metadata["provider_usage"] = {
            "prompt_tokens": prompt,
            "completion_tokens": completion,
        }
        usage = result.usage
        result.metadata["token_parity_ok"] = (
            usage.prompt_tokens == prompt and usage.completion_tokens == completion
        )

    def _binary_version(self) -> str:
        try:
            proc = subprocess.run(  # noqa: S603 — fixed argv, no shell
                [self.binary, "--version"],  # noqa: S607 — fixed argv
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
        except OSError:
            return "unknown"
        out = (proc.stdout or proc.stderr or "").strip()
        lines = out.splitlines()
        return lines[-1] if lines else "unknown"
