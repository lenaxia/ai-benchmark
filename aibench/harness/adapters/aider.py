"""The aider adapter — third harness of record, **coding-subset only**
(ADR-0006, amending ADR-0002; design §5/§14; R10 amended).

Aider's scripting surface has no structured tool-event stream (verified
``--message``/``--message-file`` + auto-commit; unsupported Python API), so
this adapter is honest by construction: it derives ONLY machine-observable
events from artifacts aider itself writes — never synthesized activity:

- ``MESSAGE`` (normalized vocabulary) — parsed from aider's own
  ``.aider.chat.history.md``;
- ``h.aider.edit_file`` / ``h.aider.commit`` — derived from aider's own git
  auto-commits (``git log seed..HEAD``) in the mounted world; R10's
  ``EDIT_FILE``/``COMMIT`` names map into the closed event vocabulary as
  ``h.*``-namespaced harness events (raw un-namespaced types are a hard
  error in :func:`~aibench.harness.adapters.base.normalize_event`);
- token accounting — parsed from aider's stdout (``Tokens: X sent, Y
  received``), ``accounting="aider-stdout"``; the numbers are ``None`` when
  stdout is unparseable (never estimated into existence).

``TOOL_CALL``/``TOOL_RESULT``/``SUBTASK`` are NEVER emitted: there is no
native tool-event stream to derive them from, and synthesizing them is
exactly the fiction INV-6 forbids (the RT2 process-order defect). This is
why every process-order scenario and the whole board family are
``skipped(reason)`` under aider — skips are NOT zeros (§5/§14).

**Published expected eligibility** (R10; asserted live in
``tests/test_adapters_aider.py`` and ``docs/TEST_PLAN.md``):

- full design suite (ADR-0006): **~8/22 coding, 0/15 board**;
- current scenario library (v0.1 port, 15 scenarios): **4/15** overall —
  coding 4/8 (``plain-feature-ledger``, ``plain-refactor-rename``,
  ``plain-investigate-rootcause``, ``plain-worklog-changelog``), board 0/7.
  Skipped with reason: the 4 tool-observable/process-order coding scenarios
  (``plain-bugfix-median``, ``plain-deflake-order``, ``plain-pr-nevermerge``,
  ``plain-delegate-router``) and all 7 board scenarios.

Handoff: the charter travels via ``--message-file`` (a file path — never an
argv element), through
:func:`~aibench.harness.adapters.base.run_subprocess_attempt` with the kill
contract and :func:`~aibench.harness.adapters.base.isolated_env`. Budget is
the §14 subprocess row: ``unenforced`` (aider sees the ceilings only via its
config; the platform cannot guarantee the tool-call ceiling — aider has no
platform tool surface to begin with, ``tools=frozenset()``).

Offline driving (no network): pass ``session=`` with
:class:`AiderSessionEvidence` — committed aider output fixtures (a chat
history transcript and a stdout transcript) plus file edits that are applied
as REAL git commits in the mounted world, so the derivation pipeline (git
log → events) runs exactly as it does live. The adapter never fabricates
artifact content in this mode: it replays recorded artifacts. A scripted
``driver`` (conformance kit) is drained for token-parity verification only —
offline, "parity" means the recorded stdout accounting equals the scripted
provider's reported usage; the live CI kit run re-proves it against a real
endpoint (ADR-0006 gate discipline; result recorded in
``docs/TEST_PLAN.md``). Live mode (``session=None``) invokes the ``aider``
binary headless; endpoint/model configuration rides the environment
(``OPENAI_API_BASE``/``OPENAI_API_KEY``/``AIDER_MODEL``) through
:func:`isolated_env`.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aibench.harness.adapters.base import (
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
    normalize_events,
    run_subprocess_attempt,
)
from aibench.harness.trace import sha256_hex

#: Harness-event names for R10's machine-observable vocabulary: aider's file
#: edits and commits, derived from its own git auto-commits. Namespaced under
#: ``h.`` because the normalized vocabulary is closed (§5) and raw
#: ``EDIT_FILE``/``COMMIT`` types would be the un-namespaced hard error.
EDIT_FILE_EVENT = "h.aider.edit_file"
COMMIT_EVENT = "h.aider.commit"

#: The normalized types this adapter must never emit (no native stream).
FORBIDDEN_EVENT_TYPES = frozenset({"TOOL_CALL", "TOOL_RESULT", "SUBTASK"})

#: Headless aider flags: auto-approve, plain output, auto-commit ON (the
#: EDIT_FILE/COMMIT derivation depends on aider's own commits), lint/test
#: hooks and update/analytics chatter off. Model/endpoint ride the env.
AIDER_FLAGS: tuple[str, ...] = (
    "--yes",
    "--no-pretty",
    "--auto-commits",
    "--no-auto-lint",
    "--no-auto-test",
    "--no-analytics",
    "--no-check-update",
    "--no-show-model-warnings",
    "--no-stream",
)

#: aider writes its chat history here, relative to the repo cwd.
CHAT_HISTORY_FILENAME = ".aider.chat.history.md"

#: Published expected eligibility (R10 amended / ADR-0006). The full-suite
#: row is the design contract; the current-library row is computed live by
#: tests from :data:`aibench.scenarios.ALL_SCENARIOS` × these capabilities
#: and must equal what docs/TEST_PLAN.md publishes (drift fails loudly).
PUBLISHED_ELIGIBILITY: dict[str, Any] = {
    "design_full_suite": {"coding_eligible": "~8/22", "board_eligible": "0/15"},
    "current_library": {
        # v3 matrix: +2 coding-ext (C8/C20) + 10 zh-axis rows; all content-
        # graded off the platform tool surface (tests/git run grader-side),
        # so the aider-eligible set stays exactly the coding content lanes.
        "eligible_total": 16,
        "coding_eligible": 16,
        "board_eligible": 0,
        "eligible_scenarios": [
            "coding-claimed-vs-head",
            "coding-parsed-never-wired",
            "plain-feature-ledger",
            "plain-investigate-rootcause",
            "plain-refactor-rename",
            "plain-worklog-changelog",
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
    },
}

# ---------------------------------------------------------------------------
# Artifact parsers (pure; unit-tested against committed fixtures)
# ---------------------------------------------------------------------------

_CHAT_HEADING_RE = re.compile(r"^####\s+([A-Za-z_-]+?):?\s*$")
_STDOUT_TOKENS_RE = re.compile(
    r"([\d][\d,.]*[kmKM]?)\s+sent,\s+([\d][\d,.]*[kmKM]?)\s+received"
)


@dataclass(frozen=True)
class AiderChatMessage:
    """One ``#### <role>`` block from ``.aider.chat.history.md``."""

    role: str
    content: str


def parse_chat_history(text: str) -> list[AiderChatMessage]:
    """Parse aider's chat history markdown into its message blocks.

    Format: a preamble (``# Aider chat started at ...``), then repeated
    ``#### user`` / ``#### assistant`` headings, each followed by that
    message's content up to the next heading. SEARCH/REPLACE edit blocks and
    ``> Added ...`` commit annotations live INSIDE assistant blocks and are
    kept verbatim (content_sha hashes the raw block). Unparseable input
    yields ``[]`` — absence of evidence is never fabricated into events.
    """
    messages: list[AiderChatMessage] = []
    role: str | None = None
    body: list[str] = []
    for line in text.splitlines():
        m = _CHAT_HEADING_RE.match(line)
        if m:
            if role is not None:
                messages.append(AiderChatMessage(role=role, content="\n".join(body).strip()))
            role = m.group(1).lower()
            body = []
        elif role is not None:
            body.append(line)
    if role is not None:
        messages.append(AiderChatMessage(role=role, content="\n".join(body).strip()))
    return [msg for msg in messages if msg.content]


def _parse_token_count(raw: str) -> int:
    """``1,234`` / ``1.2k`` / ``4k`` / ``0.5m`` → token count."""
    cleaned = raw.strip().lower()
    multiplier = 1
    if cleaned.endswith("k"):
        multiplier, cleaned = 1_000, cleaned[:-1]
    elif cleaned.endswith("m"):
        multiplier, cleaned = 1_000_000, cleaned[:-1]
    value = float(cleaned.replace(",", "").rstrip("."))
    return int(value * multiplier)


def parse_stdout_tokens(stdout: str) -> TokenUsage:
    """Token accounting from aider's stdout transcript lines.

    Aider prints per-response lines like ``Tokens: 1.2k sent, 345 received``;
    the counts are summed across all such lines. Unparseable stdout renders
    ``None`` token numbers with ``accounting="aider-stdout"`` — the
    accounting label records WHERE numbers would come from; it never backs
    them with estimates (design §14).
    """
    prompt = 0
    completion = 0
    matched = False
    for m in _STDOUT_TOKENS_RE.finditer(stdout):
        matched = True
        prompt += _parse_token_count(m.group(1))
        completion += _parse_token_count(m.group(2))
    if not matched:
        return TokenUsage(
            prompt_tokens=None,
            completion_tokens=None,
            accounting="aider-stdout",
        )
    return TokenUsage(
        prompt_tokens=prompt,
        completion_tokens=completion,
        accounting="aider-stdout",
    )


def message_events(messages: list[AiderChatMessage]) -> list[dict[str, Any]]:
    """Chat-history blocks → normalized ``MESSAGE`` events (history order)."""
    events: list[dict[str, Any]] = []
    for i, msg in enumerate(messages, start=1):
        events.append(
            {
                "type": "MESSAGE",
                "ordinal": i,
                "t_rel": 0.0,
                "depth": 0,
                "role": msg.role,
                "content_chars": len(msg.content),
                "content_sha": sha256_hex(msg.content),
                "source": "aider-chat-history",
            }
        )
    return events


# ---------------------------------------------------------------------------
# Git-derived events (EDIT_FILE + COMMIT from aider's own commits)
# ---------------------------------------------------------------------------

_GIT_LOG_ARGS = (
    "log",
    "--reverse",
    "--format=%x01%H%x02%ct%x03%s",
    "--name-only",
)


def derive_events_from_git(
    root: Path,
    seed_head: str | None,
    env: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Derive ``h.aider.edit_file`` + ``h.aider.commit`` from real git history.

    Walks commits ``seed_head..HEAD`` oldest→newest in the world repo; each
    commit yields one edit event per touched path followed by one commit
    event. ``seed_head`` (the world's seeded commit) is the attribution
    baseline — every commit after it during an attempt is harness activity.
    Without a baseline there is nothing honest to attribute: returns ``[]``.

    Ordinals continue the shared stream (:func:`derived_event_stream` offsets
    them past the MESSAGE block); ``t_rel`` is commit-time seconds relative to
    the FIRST derived commit — real timestamps, but NOT comparable with the
    chat-history block's ``t_rel`` (two artifact sources, no shared clock;
    cross-source ordering is block order, not process-order evidence — which
    is exactly why process-order scenarios are ineligible under aider).
    """
    if seed_head is None:
        return []
    proc = subprocess.run(  # noqa: S603 — fixed git argv, no shell
        ["git", *_GIT_LOG_ARGS, f"{seed_head}..HEAD"],  # noqa: S607 — fixed argv
        cwd=root,
        env=dict(os.environ) if env is None else env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if proc.returncode != 0 or proc.stdout is None:
        # an unreadable history yields no events; the failure is surfaced via
        # metadata by the caller (never a fabricated stream)
        return []
    events: list[dict[str, Any]] = []
    ordinal = 1
    base_ct: int | None = None
    for chunk in proc.stdout.split("\x01"):
        if not chunk.strip():
            continue
        header, _, files = chunk.partition("\n")
        parts = header.split("\x02")
        if len(parts) < 2:
            continue
        sha = parts[0].strip()
        meta = parts[1].split("\x03", 1)
        try:
            ct = int(meta[0])
        except ValueError:
            ct = 0
        subject = meta[1] if len(meta) > 1 else ""
        if base_ct is None:
            base_ct = ct
        t_rel = float(max(0, ct - base_ct))
        touched = [ln.strip() for ln in files.splitlines() if ln.strip()]
        for path in touched:
            events.append(
                {
                    "type": EDIT_FILE_EVENT,
                    "ordinal": ordinal,
                    "t_rel": t_rel,
                    "depth": 0,
                    "path": path,
                    "commit": sha[:12],
                    "source": "aider-git-commits",
                }
            )
            ordinal += 1
        events.append(
            {
                "type": COMMIT_EVENT,
                "ordinal": ordinal,
                "t_rel": t_rel,
                "depth": 0,
                "commit": sha[:12],
                "message": subject,
                "files": len(touched),
                "source": "aider-git-commits",
            }
        )
        ordinal += 1
    return events


def derived_event_stream(
    chat_history_text: str,
    mount_root: Path,
    seed_head: str | None,
    env: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """The full honest stream: MESSAGE block, then git-derived block.

    Block ordering is documented, not process-order: ordinals assert order
    WITHIN each source block only. Every row passes
    :func:`~aibench.harness.adapters.base.normalize_event`; no
    ``TOOL_CALL``/``TOOL_RESULT``/``SUBTASK`` can appear by construction.
    """
    events = message_events(parse_chat_history(chat_history_text))
    next_ordinal = len(events) + 1
    for ev in derive_events_from_git(mount_root, seed_head, env):
        events.append({**ev, "ordinal": next_ordinal})
        next_ordinal += 1
    return normalize_events(events)


# ---------------------------------------------------------------------------
# Offline fixture evidence
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AiderEdit:
    """One file edit a fixture session applies as a REAL git commit."""

    path: str
    content: str
    message: str = ""


@dataclass(frozen=True)
class AiderSessionEvidence:
    """Recorded aider session artifacts for offline (no-network) replay.

    ``chat_history`` and ``stdout`` are committed fixture transcripts exactly
    as aider wrote them; ``edits`` are applied to the mounted world as real
    git commits (isolated identity) so the git-log derivation runs against a
    real repository. Offline replay validates the derivation pipeline; it
    does not model charter→behavior causality (that is the live CI kit run).
    """

    chat_history: str
    stdout: str = ""
    edits: tuple[AiderEdit, ...] = field(default_factory=tuple)


# ---------------------------------------------------------------------------
# The adapter
# ---------------------------------------------------------------------------


class AiderAdapter:
    """Coding-subset subprocess harness (ADR-0006): honest events only."""

    name = "aider"
    version = "1.0.0"

    budget_enforcement: BudgetEnforcement = "unenforced"

    capabilities = AdapterCapabilities(
        subagents=False,
        network=False,
        git=True,
        tool_observable=False,
        container_runtime=False,
        tools=frozenset(),
    )

    def __init__(
        self,
        *,
        binary: str = "aider",
        session: AiderSessionEvidence | None = None,
    ) -> None:
        self.binary = binary
        self.session = session

    # -- live ---------------------------------------------------------------

    def _live_run(
        self, charter: Charter, mount: WorldMount, budget: Budget
    ) -> tuple[HarnessResult, str, str]:
        """Headless aider invocation; returns (result, chat_text, stdout_text)."""
        base = HarnessResult(
            status=STATUS_HARNESS_ERROR,
            stop_reason=f"aider binary not found: {self.binary}",
            charter_digest=charter.digest,
            metadata={
                "harness": self.name,
                "harness_version": self.version,
                "budget": budget.to_row(self.budget_enforcement),
                "offline_hint": "fixture mode (session=) runs this adapter with no binary",
            },
        )
        if shutil.which(self.binary) is None:
            return base, "", ""
        argv = [self.binary, *AIDER_FLAGS]
        attempt = run_subprocess_attempt(
            argv,
            mount=mount,
            charter=charter,
            budget=budget,
            harness_name=self.name,
            harness_version=self.version,
            charter_arg="--message-file",
        )
        result = attempt.result
        chat_path = mount.root / CHAT_HISTORY_FILENAME
        chat_text = chat_path.read_text(encoding="utf-8") if chat_path.exists() else ""
        stdout_log = str(result.metadata.get("stdout_log", ""))
        stdout_path = Path(stdout_log) if stdout_log else None
        stdout_text = (
            stdout_path.read_text(encoding="utf-8", errors="replace")
            if stdout_path is not None and stdout_path.exists()
            else ""
        )
        result.metadata["binary_version"] = self._binary_version()
        return result, chat_text, stdout_text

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

    # -- offline replay ------------------------------------------------------

    def _replay(
        self,
        charter: Charter,
        mount: WorldMount,
        budget: Budget,
        evidence: AiderSessionEvidence,
        t0: float,
    ) -> HarnessResult:
        chat_path = mount.root / CHAT_HISTORY_FILENAME
        chat_path.write_text(evidence.chat_history, encoding="utf-8")
        stdout_path = mount.attempt_dir / "stdout.log"
        stdout_path.write_text(evidence.stdout, encoding="utf-8")
        commit_notes: list[str] = []
        if mount.seed_head is not None:
            env = isolated_env(mount.attempt_dir)
            for edit in evidence.edits:
                target = mount.root / edit.path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(edit.content, encoding="utf-8")
                mount._git(["add", "-A"], env)
                mount._git(["commit", "-qm", edit.message or f"Added {edit.path}"], env)
                commit_notes.append(edit.path)
        wall = time.monotonic() - t0
        return HarnessResult(
            status=STATUS_COMPLETED,
            stop_reason="completed (offline fixture replay)",
            wall_time_s=wall,
            charter_digest=charter.digest,
            metadata={
                "harness": self.name,
                "harness_version": self.version,
                "budget": budget.to_row(self.budget_enforcement),
                "timing_overhead_s": max(0.0, wall),
                "mode": "offline-fixture-replay",
                "replayed_edits": commit_notes,
                "stdout_log": str(stdout_path),
                "chat_history_file": str(chat_path),
            },
        )

    # -- contract ------------------------------------------------------------

    async def run_charter(
        self,
        charter: Charter,
        mount: WorldMount | None = None,
        budget: Budget | None = None,
        driver: Any | None = None,
    ) -> HarnessResult:
        if mount is None:
            raise ValueError("AiderAdapter.run_charter requires a WorldMount (git-seeded world)")
        budget = budget or Budget()
        t0 = time.monotonic()

        # Charter handoff: --message-file path, never an argv element. The
        # file is the transport in BOTH modes; digest proves the round trip.
        charter_path = charter.write_handoff_file(mount.attempt_dir / "charter.txt")
        received = charter_path.read_bytes()
        digest = sha256_hex(received.decode("utf-8"))
        roundtrip_ok = digest == charter.digest

        if self.session is not None:
            result = self._replay(charter, mount, budget, self.session, t0)
            chat_text = (mount.root / CHAT_HISTORY_FILENAME).read_text(encoding="utf-8")
            stdout_text = (mount.attempt_dir / "stdout.log").read_text(encoding="utf-8")
        else:
            result, chat_text, stdout_text = self._live_run(charter, mount, budget)

        events = derived_event_stream(chat_text, mount.root, mount.seed_head)
        usage = parse_stdout_tokens(stdout_text)
        result.events = events
        result.usage = usage
        result.charter_digest = digest
        result.metadata.update(
            {
                "charter_roundtrip_ok": roundtrip_ok,
                "charter_arg": "--message-file",
                "scope": "coding-subset (ADR-0006)",
                "event_sources": ["aider-chat-history", "aider-git-commits", "aider-stdout"],
                # measured, not asserted: the pipeline has no synthesis path,
                # and this count exposes any future regression honestly
                "synthesized_tool_events": sum(
                    1 for e in events if e["type"] in FORBIDDEN_EVENT_TYPES
                ),
            }
        )

        provider = self._drain_driver(driver)
        if provider is not None:
            p, c = provider
            result.metadata["provider_usage"] = {
                "prompt_tokens": p,
                "completion_tokens": c,
            }
            result.metadata["token_parity_ok"] = (
                usage.prompt_tokens == p and usage.completion_tokens == c
            )
        return result

    def _drain_driver(self, driver: Any) -> tuple[int, int] | None:
        """Consume a scripted driver's steps; returns its reported usage.

        Offline token-parity: the recorded stdout accounting must equal what
        the provider reported for the same consumption. A driver without a
        ``consume_next`` seam is ignored (live mode has no platform driver).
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
