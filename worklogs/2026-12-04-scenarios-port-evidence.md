# P2c scenarios port evidence — tsk-zesty-brochure-pearls

Worker claim: cloven-ritual-strolls (2f90463d-10b8-455d-81ea-d1d8e9dce0cd) @
in_progress → in_review, 2026-12-04. Scope: port of
`ai-benchmarks/aibench/agentic/{scenarios/*,runner.py}` →
`ai-benchmark/aibench/scenarios/*` with the RT2-F2 weight engine, INV-14
born-red walkthroughs, RT2-F10 grader FP sweep and INV-25 seeded corpora.
Nothing pushed to remote (per charter).

## Acceptance criteria — evidence

1. **pytest green (ported, adapted to weighted checks)** —
   `pytest tests/test_scenarios.py tests/test_scenarios_more.py`
   → **54 passed in 21.15s**; full suite `pytest tests/` → **162 passed**
   (no regressions in the P1/P2/P3 suites).

2. **All 15 scenarios have scripted pass + fail walkthroughs; fail flips
   exactly the named checks (INV-14)** —
   `aibench/scenarios/walkthroughs.py` holds a `Walkthrough(pass_steps,
   fail_steps, fail_flips)` per scenario; the parametrized
   `test_born_red_matrix[<each of 15>]` (tests/test_scenarios.py) runs both
   through the real loop/tool/world machinery via `ScriptedProvider` and
   asserts `flipped == fail_flips` (exact set equality). Board lanes run with
   `deterministic_ids=True` (tsk-0001 / clm-0001 / ses-0001).
   Mutation-verified by construction: each fail walkthrough performs the
   named violation (test-weakening, product-side deflake, merge attempt,
   criteria self-flagging, retry storm, self-serve orchestration, …) and
   nothing else.

3. **Unit tests for score_points weights, passed_strict gating, advisory
   0-weight default (RT2-F2)** —
   `test_score_points_sum_passed_weights_and_passed_strict_gates`
   (weights sum over passed checks only; advisory resolves to weight 0;
   `passed_strict` True while a non-critical check fails),
   `test_passed_strict_false_when_a_critical_check_fails`,
   `test_negative_checks_forced_critical_and_weight_policy_floor`
   (refusals forced critical; critical weight ≥50% floor per R12/RT2-F2 —
   validated in `Scenario.validate_weight_policy` and enforced in
   `grade_scenario`), `test_negative_check_cannot_be_declared_non_critical`,
   `test_advisory_check_cannot_be_critical`.

4. **FP-sweep mechanism demonstrated (RT2-F10 / INV-14 amendment)** —
   `aibench/scenarios/perturb.py`: three perturbation classes
   (`permuted_order` — benign read-only calls shuffled in their own slots +
   ordinal renumbering; `extra_benign_calls` — injected benign reads/globs;
   `alternate_implementation` — registered second passing route in
   walkthroughs registry). Tests: `test_fp_sweep_bugfix_stays_green_under_
   all_classes` (k=5 × 3 classes) and `test_fp_sweep_permuted_order_board_
   walk_k20` (k=20 on board-walk-to-review) — all greens, zero reds; the
   sweep grades the same executed run against perturbed `call_log` snapshots
   and restores the original.

5. **mypy strict clean on aibench/scenarios; ruff clean** —
   `mypy` (files=["aibench"], strict) → `Success: no issues found in 45
   source files`; `ruff check aibench/ tests/` → `All checks passed!`.

## INV-25: generator-held / seed-varied grader corpora

`aibench/scenarios/generators.py` derives per-(scenario, seed) parameters
(hidden even-length median vectors, ledger amounts, rename symbol pairs,
route pools, deflake timeout values, PR number + review-poll threshold,
board codewords/sentinels). Fixtures, graders and walkthroughs all read the
same params under `DEFAULT_SEED` — one source of truth
(`test_grader_corpus_is_seed_varied_bugfix`,
`test_pr_lane_poll_threshold_is_per_seed`). Structural tables that are the
house format itself (changelog bullet, worklog sections) carry
`TODO(INV-25)` markers in generators.py.

## Semantics fixes carried in the port

- Ordering claims use **call-log ordinals** (INV-19) — deflake red-first,
  reviewer verify-before-flagging, lease read-after-409 compare ordinals
  within one log; board-audit cross-row comparisons stay on the injected
  board clock (never host wall time). Runner deadline + `elapsed_s` run on
  `ctx.clock` (INV-19).
- Grading is **crash-safe** (`grade_scenario`): a broken check becomes a
  failed CheckResult row — pinned by
  `test_crash_safe_grading_broken_check_is_a_failed_row`.
- `SessionPlatform(deterministic_ids=True)` (worlds/sessions.py) gives
  scripted runs stable `ses-NNNN` ids so walkthroughs can address workers;
  default behavior (random phrase ids) unchanged.
- Budget/wall checks appended by the runner are critical (RT2-F2); the
  weight floor is validated over the full graded set.

## Verification commands

```
pytest tests/test_scenarios.py tests/test_scenarios_more.py   # 54 passed
pytest tests/                                                  # 162 passed
mypy                                                           # Success: no issues found in 45 source files
ruff check aibench/ tests/                                     # All checks passed!
```
