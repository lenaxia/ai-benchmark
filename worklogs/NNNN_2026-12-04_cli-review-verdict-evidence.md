# Worklog: CLI Port Review Verdict Evidence

**Date:** 2026-12-04
**Session:** rich-piano-stencils
**Status:** Complete

## Objective

Review `tsk-tinted-sitar-types` (CLI port + offline CI) at `in_review` against
its five acceptance criteria, with locally reproduced evidence for every gate.

## Work Completed

### Evidence gathering (all gates reproduced locally)

- `ruff check .` — pass. `mypy` strict — pass (46 source files).
- `pytest` — 178 passed (~59 s), fully offline.
- Coverage floor (exact CI invocation): scenarios+results paths **95.15%**
  (floor 90) over `test_scenarios.py test_scenarios_more.py test_results.py
  test_cli.py` — 98 passed.
- `python scripts/check_worklog_names.py` — pass on all 10 worklogs.
- `aibench scenarios` — lists exactly 15 (8 plain + 7 board), asserted by
  `tests/test_cli.py::test_scenarios_lists_all_15_ported_scenarios`.
- Offline e2e replayed by hand from the README quickstart: `validate` OK →
  `run` produces the full §3 tree (`manifest.json`, `perf.jsonl`,
  `agentic.jsonl`, `summary.json`, `seeds.json`, `report.md`, non-empty
  `transcripts/ trace-events/ world-final/`) → `report` rebuild OK.
  `hardware --json` works.
- Version-safety: `report` refuses mixed `schema_version` (test + CLI rc=1).
- Scripted walkthrough integrity: with the real `get_walkthrough().pass_steps`
  and the exact e2e config shape, the attempt PASSes 1.00 with all 6 checks
  green — the e2e PASS is genuine, not a fluke.

### Findings (recorded on the review verdict)

1. **Major — README.md quickstart claim vs behavior.** The quickstart says the
   smoke config "replays the `plain-bugfix-median` PASS walkthrough", but the
   shown YAML omits `provider.script_steps`; a zero-step `scripted` provider
   answers `"(scripted end)"`, so the attempt FAILs 0.60 in 1 turn (reproduced
   by running the exact README config). Commands/flags/config keys all match
   the CLI; the behavioral claim is the mismatch.
2. **Minor — tests/test_cli.py duplicate defs.** `_write_config`,
   `_only_run_dir`, `_read_jsonl` are each defined twice (lines 61/69/75 and
   179/187/194); the later definitions shadow the earlier at runtime (ruff F811
   does not fire because the first bindings are referenced before the
   redefinition). Remove the first trio; keep the second `_write_config`'s
   kwargs-merge semantics.
3. **Minor — e2e/FIFO coupling note.** In the e2e config the perf decode leg
   runs first and its request consumes walkthrough FIFO step 0 (the red-first
   test run); the row still PASSes because graders are outcome-based. Worth a
   docstring note in the test so future readers don't assume a full-step replay.

## Key Decisions

- Verdict **fail** (not approve-with-notes): criterion 5 ("README quickstart
  matches implemented CLI") is attested false by finding 1 — a first-time user
  following the quickstart lands on an unexplained red FAIL. Two-line doc fix;
  bounce is cheaper than a false Done.
- Worklog written before verdict so the next implementer inherits exact repro
  commands (claim-vs-record discipline).

## Blockers

None.

## Tests Run

- `ruff check .` → pass; `mypy` → pass; `pytest` → 178 passed; coverage floor
  → 95.15% ≥ 90; `python scripts/check_worklog_names.py` → pass.
- Manual: `aibench scenarios [--json]` (15 rows), README quickstart replay
  (validate/run/report), `hardware --json`, mixed-schema report refusal
  (rc=1), exact-walkthrough e2e replay (PASS 1.00).

## Next Steps

- Implementer: fix README quickstart (embed walkthrough `script_steps`, e.g.
  materialize via `python -c "from aibench.scenarios import get_walkthrough;
  ..."` writing the YAML, or reword the claim), dedupe the three test helpers,
  add the FIFO-coupling docstring note; re-run the four CI-equivalent
  commands; resubmit.
- Reviewer (next round): re-verify only the three findings + full gates.

## Files Modified

- worklogs/NNNN_2026-12-04_cli-review-verdict-evidence.md (this file)
- worklogs/README.md (index row appended)
