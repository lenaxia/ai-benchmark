# Worklog: aider adapter review evidence

**Date:** 2026-12-05
**Session:** reviewer for tsk-open-windmill-paints (stage in_review)
**Status:** Complete

## Objective

Independent re-verification of the P6d aider adapter (`aibench/harness/
adapters/aider.py`, `eligibility.py`, `tests/test_adapters_aider.py`)
against ADR-0006, design §5/§14 (RT2-S1), the t3 adapter contract, INV-6
(no synthesized activity), and R10 (eligibility published upfront).

## Acceptance criteria — evidence

1. **Machine-observable events only; TOOL_CALL never synthesized.**
   `parse_chat_history` parses `.aider.chat.history.md` `#### role` blocks
   into `MESSAGE` events (content verbatim, `content_sha` over the raw
   block); `derive_events_from_git` walks `git log seed..HEAD` oldest-first
   over a REAL fixture repo (seeded via `WorldMount.prepare`, edits applied
   as real git commits with the isolated attempt identity) and emits one
   `h.aider.edit_file` per touched path + one `h.aider.commit` per commit —
   both namespaced `h.*` because the normalized vocabulary is closed
   (un-namespaced types are a `NormalizationError`). The pipeline has no
   synthesis path by construction: structural absence of
   TOOL_CALL/TOOL_RESULT/SUBTASK is asserted in tests (line ~195), and
   `metadata["synthesized_tool_events"] == 0` is a measured count on every
   run, exposing any future regression honestly.
2. **Eligibility + published counts.** aider's capabilities
   (`git=true, tool_observable=false, subagents=false, tools=∅`) render the
   4 tool-observable/process-order coding scenarios
   (`plain-bugfix-median`, `plain-deflake-order`, `plain-pr-nevermerge`,
   `plain-delegate-router`) and all 7 board scenarios `skipped(reason)` —
   never zeros. Expected counts published in three coordinated places:
   adapter docstring (full-suite ~8/22 coding, 0/15 board; current library
   4/15), `PUBLISHED_ELIGIBILITY` (asserted live against the real scenario
   matrix by `test_published_counts_match_live_matrix` — drift fails
   loudly), and `docs/TEST_PLAN.md` §1. Matrix version bumped 1→2
   (`board-walk-to-review`/`board-epic-lane` now declare
   `tool-observable`).
3. **Conformance-kit gate result recorded (ADR-0006 swap gate).**
   `docs/TEST_PLAN.md` §2 records: **PASS on the coding subset (offline
   replay mode), swap gate NOT triggered** — aider stays third harness of
   record. All 5 canaries pass via
   `test_conformance_kit_passes_on_coding_subset` (CI re-runs on every
   commit). The mode caveat is honest: token parity is proven offline
   (recorded stdout == scripted provider usage); the **live-endpoint kit
   run (real aider binary vs vLLM endpoint) is a recorded CI obligation
   before v1 acceptance #2**, with the named swap (claude-code headless
   stream-json) on failure — exactly the ADR-0006 discipline.
4. **Charter handoff + token accounting.** `--message-file` (flag NAME in
   `charter_arg`, file path as transport, never charter text in argv);
   digest round-trip asserted (`charter_roundtrip_ok`). Stdout token parse
   handles `1,234` / `1.2k` / `0.5m` forms, sums per-response lines, and
   returns `None` numbers with `accounting="aider-stdout"` on unparseable
   stdout — never estimated into existence.
5. **Gates.** `pytest -q` — 380 passed (24 in `test_adapters_aider.py`,
   incl. both gate tests); `mypy --strict` on the adapter modules —
   Success; `ruff check` on the task's files — All checks passed.
   **Repo-wide gate drift attribution:** `mypy` currently reports 6 errors
   in `aibench/scenarios/zh_scenarios.py` and `ruff check` 2×UP032 in
   `aibench/scenarios/coding_ext_scenarios.py` — both files belong to
   in-flight tasks (P3 multilingual `tsk-handsome-poncho-shines`,
   P7 `tsk-quixotic-zinc-verifies`), absent when this task's implementer
   ran its gates (worklog: 54 files strict-clean, all checks passed).
   Not a regression of this deliverable; P3/P7 must land their own gates
   green before their done transitions.

## Key Decisions

- Scoped-gate interpretation for criterion 4: the deliverable's files are
  strict-clean and the drift is provably from parallel tasks' untracked
  files (git status: untracked `aibench/scenarios/zh_scenarios.py`,
  `coding_ext_scenarios.py`). Fixed nothing in foreign in-flight files —
  editing them would collide with the holding tasks' pens.

## Blockers

None.

## Tests Run

- `python3 -m pytest -q` — 380 passed, 0 failed.
- `python3 -m mypy --strict aibench/harness/adapters/aider.py
  aibench/harness/adapters/eligibility.py` — Success.
- `python3 -m ruff check aibench/harness/adapters/{aider,eligibility,__init__}.py
  tests/test_adapters_aider.py` — All checks passed.

## Next Steps

- P3/P7: land mypy/ruff green on `zh_scenarios.py` /
  `coding_ext_scenarios.py` before their done transitions (repo gate is
  currently red through their files only).
- Before v1 acceptance #2: live-endpoint aider conformance-kit run; failure
  there triggers the ADR-0006 swap (recorded in TEST_PLAN §2).

## Files Modified

- `worklogs/NNNN_2026-12-05_aider-adapter-review-evidence.md` (this file)
