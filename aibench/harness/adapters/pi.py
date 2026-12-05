"""The pi adapter — harness of record, native headless mode (design §5; R10).

pi (`pi`, ``@earendil-works/pi-coding-agent``, pi-mono) ships a structured
headless mode; this adapter drives exactly it and normalizes the stream into
the platform vocabulary. Unlike aider, pi's stream is genuinely
tool-observable, so ``TOOL_CALL``/``TOOL_RESULT`` events are derived from
pi's own records — never synthesized.

**Headless invocation (the P6 spec surface, named exactly):**

    pi --mode json [--model <pattern>] --no-session --no-extensions \
       --no-skills --no-prompt-templates --no-themes --no-context-files

run with ``cwd = <world mount root>`` under
:func:`~aibench.harness.adapters.base.isolated_env`. ``--mode json`` is the
output mode (strict JSONL session events on stdout, diagnostics on stderr,
one-shot run); ``--no-session`` keeps the session in memory so the stream —
not a session file — is the record of truth and the mounted world stays
clean; the ``--no-*`` resource flags disable discovered extensions, skills,
prompt templates, themes and AGENTS.md/CLAUDE.md discovery (determinism:
nothing outside the charter and pi's own defaults enters the run — the
fairness rule INV-6 pins what may differ, and none of this is scenario
content). ``--model`` is appended only when a cell pins a model; otherwise
pi's own model selection applies (its agent-dir settings ride the isolated
``HOME``). Model/provider credentials ride the environment, never argv.

**Charter handoff:** the charter travels via **stdin** — pi composes the
piped stdin into the first prompt (docs: "cli.md — Invocation and output";
with no positional message the piped content IS the prompt). Never argv:
byte-identical round-trip for newlines, backticks and CJK text is proven by
the digest and, offline, by the shim echoing the received prompt back into
the session's user-message record.

**Stream → normalized vocabulary mapping** (canonical reference:
pi-mono ``packages/coding-agent/docs/json.md``, session-header schema
version 3; fetched 2026-12-05):

- ``message_end`` (user) with string content → ``MESSAGE`` (role=user);
- ``message_end`` (assistant) → ``MESSAGE`` (role=assistant); the chat
  content is the concatenation of its ``text`` blocks — ``toolCall`` blocks
  are NOT chat and normalize below; ``content_sha`` covers the text content
  exactly;
- user messages whose content is a ``toolResult`` block yield no MESSAGE —
  that content reaches the vocabulary as ``TOOL_RESULT``;
- ``tool_execution_start`` → ``TOOL_CALL`` {name=toolName, args_sha
  =sha256(canonical JSON of args), call_id=toolCallId};
- ``tool_execution_end`` → ``TOOL_RESULT`` {name, call_id, ok=not isError,
  duration_s=durationMs/1000 (None when absent — "absent when the tool did
  not run"), output_chars, args_sha correlated from the start record};
- ``SUBTASK`` is NEVER emitted (pi ships no subagents);
- harness-frame records (``session``, ``agent_start/end/settled``,
  ``turn_start/end``, ``message_start/update``, ``queue_update``, retry and
  compaction records) carry no additional normalized content — the completed
  ``message_end``/``tool_execution_*`` records are authoritative (pi docs:
  "Replace the whole partial message with message_end.message") and are
  reflected in metadata instead.

Ordinals are strictly monotonic in stdout record order — pi's own process
order, the real process-order evidence process-order graders consume.
``t_rel`` provenance: MESSAGE events use the message's own ``timestamp``
(epoch ms) relative to the session-header timestamp; tool-execution records
carry no wall timestamp (only the ``durationMs`` duration), so their
``t_rel`` is 0.0 — never invented (INV-21 finding #5).

**Token accounting:** ``accounting="pi-json-usage"`` — pi relays the
provider-reported per-assistant-message usage (``input``/``output``/
``cacheRead``/``cacheWrite``). Per assistant message the final cumulative
usage is taken from ``message_end.message.usage`` when present, else the
last ``message_update.usage``; counts are summed across assistant messages.
A stream without usage records renders ``None`` counts (never estimated
into existence). ``cached_tokens`` maps ``cacheRead``.

**INV-21 findings (state-then-validate; offline port — live validation is
owner-side per docs/TEST_PLAN.md §5):**

1. **Version pin.** The shim contract targets the pi-mono documented JSON
   stream (session schema ``version: 3``, docs fetched 2026-12-05). The
   live CI kit run must record ``pi --version`` and re-check the stream
   schema before v1 acceptance #2; a schema bump is a divergence finding.
2. **Bare-stdin prompt composition.** Documented behavior ("Piped stdin —
   Prepend its contents to the first prompt") implies the prompt is the
   piped content when no positional message is given. Unvalidated live;
   the shim contract encodes exactly this — if live pi requires a
   positional prompt, the ``@<file>`` transport (a path, never charter
   text) is the named fallback.
3. **Usage placement.** Per-response cumulative usage rides
   ``message_update.usage`` and the completed message; the take-``message_end``-
   first-else-last-update rule is read off the docs. Live kit must prove
   parity against the endpoint's own usage report (token-parity canary).
4. **No built-in permission floor.** pi runs with the launching process's
   permissions and has no permission system (README: "Permissions &
   Containerization") — unlike opencode's config permission floor, the
   destructive-bash floor is NOT enforceable for pi. Isolation rides
   ``isolated_env`` only; the container boundary (pi's own recommended
   pattern) is the §14 container-runtime work, out of this port's scope.
   Capability record: ``network=False`` (no purposeful network tool;
   incidental bash reach documented here), ``git=True`` (pi edits the
   mounted repo through edit/write/bash and can run git),
   ``tool_observable=True``.
5. **Tool-record timestamps.** ``tool_execution_*`` records carry no wall
   timestamp (only ``durationMs``), so ``TOOL_CALL``/``TOOL_RESULT``
   ``t_rel`` is 0.0; ordinals (record order) are the process-order
   evidence. Cross-source t_rel comparability with inproc is therefore
   NOT claimed — ordinal claims only.
6. **Assistant content hashing.** ``content_sha`` covers the concatenated
   ``text`` blocks of the assistant message (the chat content), not the
   raw serialized message including ``toolCall`` blocks — the latter
   normalize as tool events. Documented here so graders never expect a
   whole-message hash.

Offline driving (no network): point ``binary`` at the committed scripted
shim (``tests/fixtures/pi/pi_shim.py``) — a real subprocess that speaks
pi's argv/stdin contract and emits committed JSONL fixture sessions
(selected by the received charter: empty charter → empty session, else the
canonical session). The full live code path —
:func:`~aibench.harness.adapters.base.run_subprocess_attempt` with the kill
contract, isolated env, stdout parsing — executes against it. The shim
never touches the world: pi's file edits are world changes pi itself makes
live, and nothing is fabricated offline. Live mode (``shim=False``)
invokes the ``pi`` binary headless; missing binary renders
``harness-error`` with the offline hint. A scripted ``driver``
(conformance kit) is drained for token-parity verification only, exactly
like the aider adapter.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aibench.harness.adapters.base import (
    STATUS_HARNESS_ERROR,
    AdapterCapabilities,
    Budget,
    BudgetEnforcement,
    Charter,
    HarnessResult,
    TokenUsage,
    WorldMount,
    normalize_events,
    run_subprocess_attempt,
)
from aibench.harness.trace import sha256_hex

#: pi's headless output mode (docs/cli.md "Invocation and output"): one-shot
#: run, strict JSONL session events on stdout, diagnostics on stderr.
PI_MODE = "json"

#: Headless flags (see module docstring for the per-flag rationale). Model
#: selection is appended per-cell via ``--model`` when pinned, never here.
PI_FLAGS: tuple[str, ...] = (
    "--no-session",
    "--no-extensions",
    "--no-skills",
    "--no-prompt-templates",
    "--no-themes",
    "--no-context-files",
)

#: Session-header schema version the shim contract targets (INV-21 #1).
PI_SESSION_SCHEMA_VERSION = 3

#: Token-accounting provenance label: pi's JSON-stream usage records are
#: provider-reported numbers relayed by pi (§14 accounting vocabulary).
PI_ACCOUNTING = "pi-json-usage"

#: Published expected eligibility (R10; asserted live in
#: ``tests/test_adapters_pi.py`` and docs/TEST_PLAN.md §5).
#:
#: The eligibility matrix matches ``requires`` tags only and marks every
#: tool-observable board/assistant scenario eligible under pi; those rows
#: are additionally gated by WORLD-SURFACE reach: board scenarios operate
#: the platform's in-process ``BoardStore`` and assistant scenarios the
#: in-process ``HomeWorld`` — a subprocess harness reaches them only via
#: the §14 board/home MCP endpoint wiring, which this port does not land.
#: Published eligibility is the matrix ∩ world-surface-reachable set; the
#: delta is enumerated, reasoned, and loudly documented (never silent).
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
        # v3 matrix: the C8/C20 coding-ext + 10 zh-axis rows are likewise
        # pi-eligible (content-graded plain-toolset lanes; C20 variants are
        # git-tagged and pi ships git).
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
            "plain-delegate-router": "scenario requires subagents; pi ships none",
        },
    },
}

#: The ``--mode`` + flags argv prefix; ``PI_INVOCATION`` documents the exact
#: headless surface this adapter drives (the P6 spec requirement).
PI_INVOCATION = ("pi", "--mode", PI_MODE, *PI_FLAGS)


# ---------------------------------------------------------------------------
# Stream parsing (pure; unit-tested against committed fixture sessions)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PiMessage:
    """One completed message (``message_end``), text content extracted."""

    role: str
    text: str
    #: True when the message's content blocks include a toolResult (a
    #: pi tool-result delivery — normalized as TOOL_RESULT, not MESSAGE).
    is_tool_result: bool = False


@dataclass
class PiStream:
    """The parsed form of one pi ``--mode json`` stdout stream."""

    header: dict[str, Any] | None
    events: list[dict[str, Any]]
    messages: list[PiMessage]
    usage: TokenUsage
    #: reasons from ``assistantMessageEvent`` error records and final
    #: ``auto_retry_end`` failures — surfaced via metadata, never dropped
    stream_errors: list[str]
    #: total JSONL records consumed (events ⊆ records; the rest are frames)
    record_count: int

    @property
    def event_records(self) -> int:
        return len(self.events)


def parse_jsonl_stream(text: str) -> list[dict[str, Any]]:
    """Parse strict JSONL (one object per LF-terminated line).

    Per pi's framing contract: split records only on LF, strip an optional
    preceding CR; Unicode line/paragraph separators are NOT boundaries
    (JSON parsing handles them inside strings). A malformed record is a
    hard error — an approximate stream is exactly the RT2 process-order
    defect the closed vocabulary exists to prevent.
    """
    records: list[dict[str, Any]] = []
    for lineno, line in enumerate(text.split("\n"), start=1):
        stripped = line.rstrip("\r").strip()
        if not stripped:
            continue
        try:
            record = json.loads(stripped)
        except json.JSONDecodeError as e:
            raise ValueError(f"pi stream line {lineno}: invalid JSON: {e}") from e
        if not isinstance(record, dict):
            raise ValueError(f"pi stream line {lineno}: record is not a JSON object")
        records.append(record)
    return records


def _text_of_content(content: Any) -> tuple[str, bool]:
    """Chat text + toolResult flag of a pi message ``content`` value.

    String content is chat text verbatim; block content contributes its
    ``text`` blocks (``toolCall`` blocks are tool events, ``toolResult``
    blocks mark a tool-result delivery).
    """
    if isinstance(content, str):
        return content, False
    if not isinstance(content, list):
        return "", False
    parts: list[str] = []
    tool_result = False
    for block in content:
        if not isinstance(block, dict):
            continue
        btype = str(block.get("type", ""))
        if btype == "text":
            parts.append(str(block.get("text", "")))
        elif btype == "toolResult":
            tool_result = True
    return "".join(parts), tool_result


def _message_role(message: Any) -> str | None:
    if isinstance(message, dict):
        role = message.get("role")
        if isinstance(role, str):
            return role
    return None


def _canonical_args_sha(args: Any) -> str:
    """SHA-256 over the canonical JSON form of a tool-call args object."""
    return sha256_hex(json.dumps(args, sort_keys=True, separators=(",", ":")))


def _result_text(result: Any) -> str:
    """Text content of a tool result (``content`` blocks with type=text)."""
    if not isinstance(result, dict):
        return ""
    parts: list[str] = []
    content = result.get("content")
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
    return "".join(parts)


def _usage_row(raw: Any) -> dict[str, int] | None:
    """Provider-reported usage fields of one pi usage object (or None)."""
    if not isinstance(raw, dict):
        return None
    row: dict[str, int] = {}
    for key in ("input", "output", "cacheRead", "cacheWrite"):
        value = raw.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            row[key] = int(value)
    return row or None


def derive_stream(records: list[dict[str, Any]]) -> PiStream:
    """Derive the normalized event stream + usage from pi JSONL records.

    Pure function of the records: ordinals are stdout record order; MESSAGE
    events come from completed user/assistant messages; TOOL_CALL /
    TOOL_RESULT from correlated ``tool_execution_start``/``end`` pairs; no
    ``SUBTASK`` by construction. Usage is summed per assistant message with
    ``message_end`` taking precedence over the last ``message_update``.
    """
    header: dict[str, Any] | None = None
    events: list[dict[str, Any]] = []
    messages: list[PiMessage] = []
    stream_errors: list[str] = []
    ordinal = 1
    session_ts: int | None = None
    # usage accumulation per assistant message: the last message_update
    # usage is the fallback when message_end carries none.
    last_update_usage: dict[str, int] | None = None
    totals: dict[str, int] = {}
    saw_usage = False
    # toolCallId → (name, args_sha) from tool_execution_start, for the
    # TOOL_RESULT args_sha correlation.
    pending_tools: dict[str, tuple[str, str]] = {}

    def _t_rel(timestamp: Any) -> float:
        nonlocal session_ts
        if (
            session_ts is not None
            and isinstance(timestamp, (int, float))
            and not isinstance(timestamp, bool)
        ):
            return max(0.0, (float(timestamp) - float(session_ts)) / 1000.0)
        return 0.0

    for record in records:
        rtype = str(record.get("type", ""))
        if rtype == "session":
            if header is None:
                header = record
                ts = record.get("timestamp")
                if isinstance(ts, (int, float)) and not isinstance(ts, bool):
                    session_ts = int(ts)
            continue
        if rtype == "message_end":
            message = record.get("message")
            role = _message_role(message)
            if role is None:
                continue
            text, is_tool_result = _text_of_content(message.get("content") if isinstance(message, dict) else None)
            messages.append(PiMessage(role=role, text=text, is_tool_result=is_tool_result))
            if is_tool_result:
                # tool-result deliveries normalize via tool_execution_end
                continue
            if text:
                events.append(
                    {
                        "type": "MESSAGE",
                        "ordinal": ordinal,
                        "t_rel": _t_rel(message.get("timestamp") if isinstance(message, dict) else None),
                        "depth": 0,
                        "role": role,
                        "content_chars": len(text),
                        "content_sha": sha256_hex(text),
                        "source": "pi-json-stream",
                    }
                )
                ordinal += 1
            if role == "assistant":
                usage_raw = message.get("usage") if isinstance(message, dict) else None
                per_message = _usage_row(usage_raw) or last_update_usage
                if per_message is not None:
                    saw_usage = True
                    for key, value in per_message.items():
                        totals[key] = totals.get(key, 0) + value
                last_update_usage = None
            continue
        if rtype == "message_update":
            update_usage = _usage_row(record.get("usage"))
            if update_usage is not None:
                last_update_usage = update_usage
            nested = record.get("assistantMessageEvent")
            if isinstance(nested, dict) and nested.get("type") == "error":
                reason = str(nested.get("reason", ""))
                detail = str(nested.get("error", ""))
                stream_errors.append(f"assistantMessageEvent error: {reason} {detail}".strip())
            continue
        if rtype == "tool_execution_start":
            call_id = str(record.get("toolCallId", ""))
            name = str(record.get("toolName", ""))
            args_sha = _canonical_args_sha(record.get("args"))
            pending_tools[call_id] = (name, args_sha)
            events.append(
                {
                    "type": "TOOL_CALL",
                    "ordinal": ordinal,
                    "t_rel": 0.0,  # no wall timestamp on tool records (INV-21 #5)
                    "depth": 0,
                    "name": name,
                    "args_sha": args_sha,
                    "call_id": call_id,
                    "source": "pi-json-stream",
                }
            )
            ordinal += 1
            continue
        if rtype == "tool_execution_end":
            call_id = str(record.get("toolCallId", ""))
            name = str(record.get("toolName", ""))
            _, args_sha = pending_tools.pop(call_id, ("", sha256_hex("null")))
            duration_ms = record.get("durationMs")
            duration_s = (
                float(duration_ms) / 1000.0
                if isinstance(duration_ms, (int, float)) and not isinstance(duration_ms, bool)
                else None
            )
            output = _result_text(record.get("result"))
            events.append(
                {
                    "type": "TOOL_RESULT",
                    "ordinal": ordinal,
                    "t_rel": 0.0,
                    "depth": 0,
                    "name": name,
                    "args_sha": args_sha,
                    "call_id": call_id,
                    "ok": record.get("isError") is not True,
                    "duration_s": duration_s,
                    "output_chars": len(output),
                    "source": "pi-json-stream",
                }
            )
            ordinal += 1
            continue
        if rtype == "auto_retry_end" and record.get("success") is False:
            stream_errors.append(f"auto_retry failed: {record.get('finalError', '')}".strip())
            continue
        # all other records are harness frames with no normalized content
        # (agent_*/turn_*/message_start/queue_update/compaction/...); their
        # payload is fully reflected in the completed records above.
    usage = TokenUsage(
        prompt_tokens=totals.get("input") if saw_usage else None,
        completion_tokens=totals.get("output") if saw_usage else None,
        cached_tokens=totals.get("cacheRead") if saw_usage else None,
        reasoning_tokens=None,
        accounting=PI_ACCOUNTING,
    )
    return PiStream(
        header=header,
        events=events,
        messages=messages,
        usage=usage,
        stream_errors=stream_errors,
        record_count=len(records),
    )


def pi_argv(binary: str, model: str | None = None) -> list[str]:
    """The exact headless argv for one pi attempt (never carries the charter)."""
    argv = [binary, "--mode", PI_MODE, *PI_FLAGS]
    if model:
        argv.extend(["--model", model])
    return argv


# ---------------------------------------------------------------------------
# The adapter
# ---------------------------------------------------------------------------


class PiAdapter:
    """Subprocess harness adapter driving pi's native headless JSON mode."""

    name = "pi"
    version = "1.0.0"

    budget_enforcement: BudgetEnforcement = "unenforced"

    capabilities = AdapterCapabilities(
        subagents=False,
        network=False,
        git=True,
        tool_observable=True,
        container_runtime=False,
        tools=frozenset({"read", "bash", "edit", "write"}),
    )

    def __init__(
        self,
        *,
        binary: str = "pi",
        model: str | None = None,
        shim: bool = False,
    ) -> None:
        self.binary = binary
        self.model = model
        #: True when ``binary`` is the offline scripted shim (metadata echo).
        self.shim = shim

    async def run_charter(
        self,
        charter: Charter,
        mount: WorldMount | None = None,
        budget: Budget | None = None,
        driver: Any | None = None,
    ) -> HarnessResult:
        if mount is None:
            raise ValueError("PiAdapter.run_charter requires a WorldMount (mounted world workspace)")
        budget = budget or Budget()
        t0 = time.monotonic()

        # Charter handoff: stdin (run_subprocess_attempt pipes the handoff
        # file), never argv. Reading the handoff file back proves the bytes
        # that reached the pipe are the charter bytes (round-trip proof).
        charter_path = charter.write_handoff_file(mount.attempt_dir / "charter.txt")
        received = charter_path.read_bytes()
        digest = sha256_hex(received.decode("utf-8"))
        roundtrip_ok = digest == charter.digest

        if shutil.which(self.binary) is None:
            return HarnessResult(
                status=STATUS_HARNESS_ERROR,
                stop_reason=f"pi binary not found: {self.binary}",
                events=[],
                usage=TokenUsage(prompt_tokens=None, completion_tokens=None, accounting=PI_ACCOUNTING),
                wall_time_s=time.monotonic() - t0,
                charter_digest=digest,
                metadata={
                    "harness": self.name,
                    "harness_version": self.version,
                    "budget": budget.to_row(self.budget_enforcement),
                    "charter_roundtrip_ok": roundtrip_ok,
                    "charter_transport": "stdin",
                    "mode": "shim" if self.shim else "live",
                    "offline_hint": "point binary= at tests/fixtures/pi/pi_shim.py for offline runs",
                },
            )

        attempt = run_subprocess_attempt(
            pi_argv(self.binary, self.model),
            mount=mount,
            charter=charter,
            budget=budget,
            harness_name=self.name,
            harness_version=self.version,
            # no charter_arg: the prompt travels via stdin only
        )
        result = attempt.result
        stdout_log = str(result.metadata.get("stdout_log", ""))
        stdout_path = Path(stdout_log) if stdout_log else None
        stdout_text = (
            stdout_path.read_text(encoding="utf-8", errors="replace")
            if stdout_path is not None and stdout_path.exists()
            else ""
        )
        stream = derive_stream(parse_jsonl_stream(stdout_text)) if stdout_text else None

        result.events = normalize_events(stream.events if stream else [])
        result.usage = stream.usage if stream else TokenUsage(accounting=PI_ACCOUNTING)
        result.charter_digest = digest
        result.transcript = [
            {"role": m.role, "content": m.text} for m in (stream.messages if stream else [])
        ]
        header = stream.header if stream else None
        result.metadata.update(
            {
                "charter_roundtrip_ok": roundtrip_ok,
                "charter_transport": "stdin",
                "invocation": list(PI_INVOCATION),
                "binary_version": self._binary_version(),
                "mode": "shim" if self.shim else "live",
                "timing_overhead_s": max(0.0, time.monotonic() - t0),
                "pi_session": dict(header) if header else None,
                "pi_session_schema_version": (
                    header.get("version") if header else None
                ),
                "pi_records": stream.record_count if stream else 0,
                "event_sources": ["pi-json-stream"],
                "stream_errors": stream.stream_errors if stream else [],
                "budget": budget.to_row(self.budget_enforcement),
                # honesty counters: every event cites its stream provenance;
                # this count exposes any future synthesis path regression
                "synthesized_tool_events": sum(
                    1
                    for e in result.events
                    if e["type"] in ("TOOL_CALL", "TOOL_RESULT", "SUBTASK")
                    and e.get("source") != "pi-json-stream"
                ),
            }
        )
        if attempt.kill_mode:
            result.metadata["kill"] = attempt.kill_mode
            result.metadata["reconcile"] = attempt.reconcile

        provider = self._drain_driver(driver)
        if provider is not None:
            p, c = provider
            result.metadata["provider_usage"] = {
                "prompt_tokens": p,
                "completion_tokens": c,
            }
            usage = result.usage
            result.metadata["token_parity_ok"] = (
                usage.prompt_tokens == p and usage.completion_tokens == c
            )
        return result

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

    def _drain_driver(self, driver: Any) -> tuple[int, int] | None:
        """Consume a scripted driver's steps; returns its reported usage.

        Offline token-parity: the fixture stream's usage accounting must
        equal what the provider reported for the same consumption. A driver
        without a ``consume_next`` seam is ignored (live has no platform
        driver) — identical to the aider adapter's seam.
        """
        consume = getattr(driver, "consume_next", None)
        if consume is None:
            return None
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
        return prompt, completion


__all__ = [
    "PI_ACCOUNTING",
    "PI_FLAGS",
    "PI_INVOCATION",
    "PI_MODE",
    "PI_SESSION_SCHEMA_VERSION",
    "PiAdapter",
    "PiMessage",
    "PiStream",
    "PUBLISHED_ELIGIBILITY",
    "derive_stream",
    "parse_jsonl_stream",
    "pi_argv",
]
