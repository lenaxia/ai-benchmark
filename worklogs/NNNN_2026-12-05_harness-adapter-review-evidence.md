# Worklog: harness-adapters review evidence (tsk-tender-larkspur-loses, in_review)

**Date:** 2026-12-05
**Session:** reviewer for tsk-tender-larkspur-loses (stage in_review)
**Status:** Approved

## Scope

Independent re-verification of `aibench/harness/adapters/` (design §5 + §14,
ADR-0006, INV-6/9/23/26, R10/R11/R33) after the prior fail verdict
(distant-elephant-hauls), whose single blocker was the INV-23 worklog
filename gate.

## Prior blocker — resolved

- **INV-23 worklog name gate.** The implementer's worklog previously used a
  hyphen date↔slug separator (`NNNN_2026-12-05-harness-adapters.md`), which
  fails `scripts/check_worklog_names.py` and
  `tests/test_cli.py::test_worklog_names_pass_on_current_repo`. Verified
  fixed: the worklog is now `NNNN_2026-12-05_harness-adapter-conformance.md`
  (underscore separator); `python3 scripts/check_worklog_names.py` exits 0
  and the CLI gate test passes on the current repo.

## Acceptance criteria — evidence

1. **Reference inproc passes the kit; broken fake fails it.**
   `tests/test_adapters_conformance.py::test_inproc_reference_passes_conformance_kit`
   proves all five canaries (gate-verb, budget, empty-charter, cjk-charter,
   token-parity) pass with `comparability: eligible`. Six parametrized
   `FakeBreakage` breaches (gate-verb synthesis, budget-ignoring,
   empty-charter tool spam, hidden overhead, charter corruption, token
   misreporting) each fail exactly their canary and render
   `comparability: none` + `cross_harness_eligible: false`
   (`test_each_breakage_fails_exactly_its_canary`,
   `test_report_row_renders_comparability_for_results`).
2. **isolated_env + kill/reconciler.** `tests/test_adapters_base.py`:
   paths/dirs created (`HOME`, attempt-scoped `TMPDIR`,
   `GIT_CONFIG_SYSTEM=/dev/null`, minimal `GIT_CONFIG_GLOBAL`); a REAL
   `git config --global --list` under the env shows only the attempt
   identity (no aliases/credential helpers/signing keys); `mktemp` lands
   inside the attempt TMPDIR; host environ never mutated. Born-red
   reconciler: sabotaged world (tracked edit + untracked junk +
   `.git/index.lock`) restored to `seed_head` with clean status
   (`test_reconciler_restores_sabotaged_world`); a TERM-ignoring hung
   harness escalates SIGTERM→SIGKILL, gets reconciled BEFORE grading, and
   stays gradeable (`test_budget_kill_escalates_to_sigkill_and_reconciles`);
   destroyed repo → `budget-kill-unrecoverable`, excluded from aggregates
   per INV-9 (`test_reconciler_unrecoverable_when_repo_destroyed`,
   `test_budget_kill_unrecoverable_is_excluded`).
3. **Eligibility matrix.** B5 `board-session-orchestrate` and B7
   `board-fanout` carry `requires={"subagents"}` in source; under a
   subagent-less adapter both render `skipped` with a reason naming the
   gap, `score`/`passed` `None` — a skip is NOT a zero
   (`test_b5_b7_skipped_under_adapter_without_subagents`). Tool-pin gaps
   skip with reasons; unknown tags refused at parse time; the matrix is
   versioned (`ELIGIBILITY_MATRIX_VERSION`) and its content digest moves on
   any capability change (`test_matrix_version_and_digest_move_when_support_changes`).
   Process-order scenarios carry `tool-observable`; `plain-feature-ledger`
   `git`; `plain-delegate-router` `subagents`.
4. **Charter handoff contract.** Byte-identity proven at three levels:
   `to_bytes`/`from_bytes` round-trip (`test_charter_roundtrip_byte_identical`),
   file handoff (`test_charter_handoff_file_byte_identical`), and END-TO-END
   stdin through a real subprocess that cats stdin to a file and matches
   bytes + digest against a CJK/newline/backtick charter
   (`test_subprocess_attempt_completes_with_stdin_charter`). argv never
   receives charter text (`charter_arg` carries a flag NAME only).
5. **Gates.** `python3 -m pytest -q` — all pass (34 adapter tests verified
   individually: 34 passed); `python3 -m mypy` — Success, no issues in 53
   source files (strict); `python3 -m ruff check aibench tests` — All
   checks passed; `scripts/check_worklog_names.py` — OK.

## Design conformance spot-checks

- Budget matrix (§14): `Budget.tool_calls_row` — `enforced-inproc` carries
  the numeric ceiling; every other row records the literal `"unenforced"`
  (`test_budget_matrix_rows`); the canary enforces the distinction both ways.
- INV-26: `GATE_VERBS = {notification, approval}`; `normalize_event` keeps
  the vocabulary closed (un-namespaced harness verbs like `EDIT_FILE` are a
  `NormalizationError`); `gate_verb_tool_events` is the breach probe the
  canary consumes.
- INV-6 fairness: the inproc adapter injects nothing beyond the charter;
  the harness system prompt is hashed into row metadata (`system_sha`).
- R33: `isolated_env` matches the amendment exactly (generated HOME,
  minimal GIT_CONFIG_GLOBAL, GIT_CONFIG_SYSTEM=/dev/null, attempt-scoped
  TMPDIR). The documented deviation — an attempt-scoped `user.email`
  alongside `user.name` — is necessary (git refuses commits without an
  email, so the seed commit and `seed_head` would not exist), carries only
  the fixed attempt identity, and is asserted leak-free in tests. Accepted.
- R10 (amended): aider-class expectations are now expressible purely via
  the matrix (coding-subset capabilities, board/process-order scenarios
  `skipped(reason)`, never zeros).

## Verdict

**Approve.** All five acceptance criteria are met with real implementations
and honest born-red negative tests; the prior blocker is resolved; the full
gate set (pytest / mypy strict / ruff / worklog-name check) is green.
