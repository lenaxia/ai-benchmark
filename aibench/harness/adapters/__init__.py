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

from aibench.harness.adapters.aider import (
    AIDER_FLAGS,
    CHAT_HISTORY_FILENAME,
    COMMIT_EVENT,
    EDIT_FILE_EVENT,
    PUBLISHED_ELIGIBILITY,
    AiderAdapter,
    AiderChatMessage,
    AiderEdit,
    AiderSessionEvidence,
    derive_events_from_git,
    derived_event_stream,
    message_events,
    parse_chat_history,
    parse_stdout_tokens,
)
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
from aibench.harness.adapters.opencode import (
    OC_SDK_ACCOUNTING,
    OC_STORAGE_ACCOUNTING,
    OpencodeAdapter,
    OpencodeMessage,
    OpencodeStorageIndex,
    OpencodeStream,
    compute_storage_schema_hash,
    derive_sdk_stream,
    derive_storage_session,
    generate_opencode_config,
    index_storage,
    opencode_config_env,
    parse_sse_stream,
    probe_storage_layout,
    run_argv,
    serve_argv,
)
from aibench.harness.adapters.opencode import (
    PUBLISHED_ELIGIBILITY as OPENCODE_PUBLISHED_ELIGIBILITY,
)
from aibench.harness.adapters.pi import (
    PI_ACCOUNTING,
    PI_FLAGS,
    PI_INVOCATION,
    PI_MODE,
    PI_SESSION_SCHEMA_VERSION,
    PiAdapter,
    PiMessage,
    PiStream,
    derive_stream,
    parse_jsonl_stream,
    pi_argv,
)
from aibench.harness.adapters.pi import (
    PUBLISHED_ELIGIBILITY as PI_PUBLISHED_ELIGIBILITY,
)

__all__ = [
    "AIDER_FLAGS",
    "BUDGET_UNENFORCED",
    "CHAT_HISTORY_FILENAME",
    "COMMIT_EVENT",
    "EDIT_FILE_EVENT",
    "ELIGIBILITY_MATRIX_VERSION",
    "OPENCODE_PUBLISHED_ELIGIBILITY",
    "PUBLISHED_ELIGIBILITY",
    "PI_ACCOUNTING",
    "PI_FLAGS",
    "PI_INVOCATION",
    "PI_MODE",
    "PI_PUBLISHED_ELIGIBILITY",
    "PI_SESSION_SCHEMA_VERSION",
    "OC_SDK_ACCOUNTING",
    "OC_STORAGE_ACCOUNTING",
    "REQUIRES_TAGS",
    "STATUS_BUDGET_KILL",
    "STATUS_BUDGET_KILL_UNRECOVERABLE",
    "STATUS_COMPLETED",
    "STATUS_HARNESS_ERROR",
    "AdapterCapabilities",
    "AiderAdapter",
    "AiderChatMessage",
    "AiderEdit",
    "AiderSessionEvidence",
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
    "OpencodeAdapter",
    "OpencodeMessage",
    "OpencodeStorageIndex",
    "OpencodeStream",
    "PiAdapter",
    "PiMessage",
    "PiStream",
    "TokenUsage",
    "WorldMount",
    "check_eligibility",
    "compute_storage_schema_hash",
    "derived_event_stream",
    "derive_events_from_git",
    "derive_sdk_stream",
    "derive_storage_session",
    "derive_stream",
    "gate_verb_tool_events",
    "generate_opencode_config",
    "index_storage",
    "isolated_env",
    "kill_process_group",
    "matrix_row",
    "message_events",
    "normalize_event",
    "normalize_events",
    "opencode_config_env",
    "parse_chat_history",
    "parse_jsonl_stream",
    "parse_sse_stream",
    "parse_stdout_tokens",
    "pi_argv",
    "probe_storage_layout",
    "reconcile_world",
    "render_matrix",
    "run_argv",
    "run_conformance_kit",
    "requires_of",
    "run_subprocess_attempt",
    "serve_argv",
    "skipped_row",
]
