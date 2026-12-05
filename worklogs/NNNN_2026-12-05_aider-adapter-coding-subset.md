# Worklog: Aider adapter coding subset per ADR-0006

**Date:** 2026-12-05
**Session:** ses_dbad48a7fffeCgn38ecij1JkJA (task tsk-open-windmill-paints, P6d)
**Status:** Complete

## Objective

Implement the third harness of record as a coding-subset adapter
(`aibench/harness/adapters/aider.py`) per ADR-0006/R10: machine-observable
events only, published eligibility counts, conformance-kit gate recorded —
offline via real git fixture repos + committed aider output fixtures.

## Work Completed

### Adapter module (`aibench/harness/adapters/aider.py`)

- `--message-file` charter handoff through
  `run_subprocess_attempt(charter_arg="--message-file")` — the charter is
  written to `attempt_dir/charter.txt`, never an argv element; byte-identical
  round-trip proven via read-back digest (`charter_roundtrip_ok` metadata).
- Event derivation is honest by construction, all from artifacts aider itself
  produces:
  - `MESSAGE` — parsed from `.aider.chat.history.md`
    (`parse_chat_history`; `#### <role>` blocks, SEARCH/REPLACE kept
    verbatim, preamble dropped);
  - `h.aider.edit_file` + `h.aider.commit` — derived from aider's own git
    auto-commits (`derive_events_from_git` walks `git log --reverse
    seed..HEAD` against the real world repo; R10's EDIT_FILE/COMMIT names
    are `h.`-namespaced because the normalized vocabulary is closed);
  - token accounting from stdout (`parse_stdout_tokens`), summed per-turn
    `Tokens: X sent, Y received` lines (k/m/comma suffixes handled),
    `accounting="aider-stdout"`, numbers `None` on unparseable stdout.
- `TOOL_CALL`/`TOOL_RESULT`/`SUBTASK` are never emitted
  (`FORBIDDEN_EVENT_TYPES`; measured count in
  `metadata["synthesized_tool_events"]`).
- `AiderSessionEvidence` offline replay: committed transcripts + edits
  applied as REAL git commits (isolated identity) so the git-log derivation
  runs exactly as live; scripted driver drained for token-parity
  verification (`token_parity_ok` metadata; mismatch recorded, not hidden).
- Missing binary renders `harness-error` with the offline hint (no crash).
- Capabilities: `git=true, tool_observable=false, subagents=false,
  tools=∅`; budget row `unenforced` (§14 subprocess matrix cell).
- Published counts in `PUBLISHED_ELIGIBILITY` + module docstring.

### Eligibility truthing (board family under aider)

- `board-walk-to-review` and `board-epic-lane` now declare
  `requires=[tool-observable]` — their graders consume board-audit event
  order (`audit_events(row, "heartbeat")`, `audit_events(b, "claimed")`)
  and in-process board state, which a subprocess harness cannot produce.
  This closes the board family (0/7) under aider with per-scenario reasons.
- `ELIGIBILITY_MATRIX_VERSION` bumped 1 → 2 (requires-tag change = loud
  support change, per the eligibility module's own discipline).

### Conformance-kit gate (ADR-0006)

- All 5 canaries pass on the offline coding-subset run → `comparability:
  eligible`; swap gate NOT triggered (claude-code stream-json swap stays
  named-but-dormant). Gate result + mode caveat + live-endpoint re-proof
  obligation recorded in `docs/TEST_PLAN.md` §2 and asserted in CI by
  `test_conformance_kit_passes_on_coding_subset`.

### Published eligibility

- `docs/TEST_PLAN.md` (new): harness×suite table, aider coding-subset
  section (design suite ~8/22 coding, 0/15 board; current library 4/15 —
  coding 4/8, board 0/7), eligible + skipped sets with reasons, adapter
  offline strategy, wall-clock cadence note (RT2-V24).
- Adapter docstring carries the same counts.

## Key Decisions

- **`h.aider.edit_file`/`h.aider.commit` naming** — raw `EDIT_FILE`/`COMMIT`
  types would hard-error in `normalize_event` (closed vocabulary); the
  `h.` namespace is the sanctioned carrier and keeps process-order graders
  from ever consuming aider's non-tool stream.
- **Block-ordered stream** (MESSAGE block, then git block): the two
  artifact sources share no clock; ordinals assert within-block order only.
  Cross-source ordering is explicitly NOT process-order evidence — that is
  the documented reason process-order scenarios are ineligible, not a gap.
- **Offline parity semantics**: token-parity compares recorded stdout vs
  scripted-provider usage (fixture authored to match); live-endpoint kit
  re-proof stays a CI obligation before v1 acceptance #2.
- **Scenario tags over adapter blacklists** for the two untagged board
  scenarios: the `requires` mechanism keeps eligibility in one matrix the
  digest sees; a name blacklist would be hidden special-casing.

## Blockers

None.

## Tests Run

- `python -m pytest` — 272 passed (24 new in `tests/test_adapters_aider.py`).
- `python -m mypy` — Success: no issues found in 54 source files (strict).
- `python -m ruff check .` — All checks passed.

## Next Steps

- P6 follow-up: opencode/pi adapters (publish their eligibility counts in
  TEST_PLAN §1 at their ports).
- Before v1 acceptance #2: live-endpoint aider conformance-kit run (real
  binary vs vLLM endpoint); failure there triggers the ADR-0006 swap.
- P7+: as coding scenarios grow, re-check published counts — drift fails
  `test_published_counts_match_live_matrix` loudly.

## Files Modified

- `aibench/harness/adapters/aider.py` (new)
- `aibench/harness/adapters/__init__.py` (export the aider surface)
- `aibench/harness/adapters/eligibility.py` (matrix version 1 → 2)
- `aibench/scenarios/board_scenarios.py` (B1/B3 `requires` tags)
- `tests/fixtures/aider/chat_history.md` (new)
- `tests/fixtures/aider/stdout.txt` (new)
- `tests/test_adapters_aider.py` (new)
- `docs/TEST_PLAN.md` (new)
- `worklogs/NNNN_2026-12-05_aider-adapter-coding-subset.md` (this file)
