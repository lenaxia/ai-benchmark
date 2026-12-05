"""Harness adapter layer (design §5, §14 RT2-S1/S2/S9/S10/S11).

Every harness of record — the platform's own inproc loop, and the external
subprocess harnesses (opencode, pi, aider per ADR-0006) — normalizes into the
same contract:

- headless invocation with the charter handed off via **file/stdin, never
  argv** (byte-identical round-trip for newlines, backticks and CJK text);
- trace events normalized into the platform vocabulary (``TOOL_CALL`` /
  ``TOOL_RESULT`` / ``MESSAGE`` / ``SUBTASK`` plus ``h.*`` harness events);
- an attempt-scoped isolated environment (HOME, minimal global git config,
  system git config disabled, attempt-scoped TMPDIR);
- the budget-enforcement matrix (design §14): the tool-call ceiling is
  enforceable **inproc-only**; subprocess rows record ``unenforced``;
- kill semantics: process-group SIGTERM → grace → SIGKILL, then the world
  reconciler restores the seed state BEFORE grading; an unrecoverable world
  renders the infra status ``budget-kill-unrecoverable`` and is excluded
  from aggregates (INV-9).
"""

from aibench.harness.adapters.base import (
    BUDGET_UNENFORCED,
    STATUS_BUDGET_KILL,
    STATUS_BUDGET_KILL_UNRECOVERABLE,
    STATUS_COMPLETED,
    STATUS_HARNESS_ERROR,
    AdapterCapabilities,
    Budget,
    BudgetEnforcement,
    Charter,
    HarnessAdapter,
    HarnessResult,
    NormalizationError,
    TokenUsage,
    WorldMount,
    gate_verb_tool_events,
    isolated_env,
    kill_process_group,
    normalize_event,
    normalize_events,
    reconcile_world,
    run_subprocess_attempt,
)
from aibench.harness.adapters.conformance import (
    CANARIES,
    CONFORMANCE_KIT_VERSION,
    ConformanceReport,
    run_conformance_kit,
)
from aibench.harness.adapters.eligibility import (
    ELIGIBILITY_MATRIX_VERSION,
    REQUIRES_TAGS,
    Eligibility,
    check_eligibility,
    matrix_row,
    render_matrix,
    requires_of,
    skipped_row,
)
from aibench.harness.adapters.fake import FakeAdapter
from aibench.harness.adapters.inproc import InprocAdapter

__all__ = [
    "BUDGET_UNENFORCED",
    "ELIGIBILITY_MATRIX_VERSION",
    "REQUIRES_TAGS",
    "STATUS_BUDGET_KILL",
    "STATUS_BUDGET_KILL_UNRECOVERABLE",
    "STATUS_COMPLETED",
    "STATUS_HARNESS_ERROR",
    "AdapterCapabilities",
    "Budget",
    "BudgetEnforcement",
    "CANARIES",
    "CONFORMANCE_KIT_VERSION",
    "Charter",
    "ConformanceReport",
    "Eligibility",
    "FakeAdapter",
    "HarnessAdapter",
    "HarnessResult",
    "InprocAdapter",
    "NormalizationError",
    "TokenUsage",
    "WorldMount",
    "check_eligibility",
    "gate_verb_tool_events",
    "isolated_env",
    "kill_process_group",
    "matrix_row",
    "normalize_event",
    "normalize_events",
    "reconcile_world",
    "render_matrix",
    "run_conformance_kit",
    "requires_of",
    "run_subprocess_attempt",
    "skipped_row",
]
