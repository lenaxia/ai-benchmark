# Worklog: Scoring Layer — Claim Ladder, Frontier, Efficiency

**Date:** 2026-12-05
**Session:** 2f90463d-10b8-455d-81ea-d1d8e9dce0cd (tsk-copper-signal-prosper)
**Status:** Complete

## Objective

Build `aibench/scoring/` (typed, pure functions) per design §7/§14/§15 with
the RT2-F2/F3/F7/F9/F14 and RT3-F1/F3 amendments: claim-class ladder,
strict-gated frontier with bootstrap stability, eff_tokens efficiency cells,
family aggregates over the common eligible set, and the weights validator —
with report-builder header constants stating every formula, and born-red
tests for the gamer/refusal corners.

## Work Completed

### Headers (`aibench/scoring/headers.py`)

- Enumerated thresholds (none unspecified, INV-9 amendment):
  `CRITICAL_WEIGHT_FLOOR=0.5`, `ADVISORY_WEIGHT_CAP=0.10`,
  `DEFAULT_LAMBDA_CACHED=0.1`, `MIN_EFF_CELL_N=3`,
  `PER_SCENARIO_CLAIM_MIN_N=10`, `SMALL_N_SIGN_TEST_MIN_N=8`,
  `SMALL_N_DISPERSION_GATE=2.0`, `COMPARATIVE_DISPERSION_GATE=1.5`,
  `FAMILY_PAIRS_NOMINAL=20`, `FAMILY_CONSISTENCY_MIN=15`,
  `FRONTIER_MIN_REPEATS=5`, `FRONTIER_MIN_STRICT_RATE=0.5`,
  `FRONTIER_MIN_STABILITY=0.5`, `BOOTSTRAP_RESAMPLES=10000`.
- Formula strings (`ACC_CELL_FORMULA`, `EFF_TOKENS_FORMULA`,
  `FAMILY_AGGREGATE_FORMULA`, `CLAIM_LADDER_FORMULA`,
  `POOLED_DISPERSION_FORMULA`, `FRONTIER_MEMBERSHIP_FORMULA` — includes the
  RT3-F1 pure-refusal corner note — and `WEIGHTS_POLICY_FORMULA`), exported
  as `SCORING_HEADER_LINES` / `SCORING_HEADER`.

### Weights (`aibench/scoring/weights.py`)

- `WeightCheckSpec` projection from serialized `checks[]` rows;
  `validate_weights(specs, mode="zero"|"cap10")` enforces the critical ≥50%
  floor, advisory 0-weight (strict) / ≤10% (cap), negative-checks-are-
  critical (INV-15), advisory-not-critical; `weights_signature` +
  `assert_weight_change_bumps_version` enforce the INV-3/R12 version-bump
  rule. Declaration-time counterpart in `scenarios/base.py` is untouched.

### Aggregates (`aibench/scoring/aggregates.py`)

- `scenario_medians` (per-scenario median `score_points`),
  `family_aggregate` (median-of-scenario-medians + IQR, RT-16),
  `restrict_to_common_set` (RT2-F9: explicit narrowing returning dropped
  scenario names), `compare_family_aggregates` (refuses mismatched supports
  with `SupportMismatchError` — narrowing must be explicit), and
  `family_header` stating `n_scenarios=` (RT2-F9).

### Claims (`aibench/scoring/claims.py`)

- `ClaimClass` StrEnum (`comparative` / `indicative` / `indicative-small-n` /
  `refused`); `per_scenario_claim_class` (n≥10 rung, RT2-F3).
- `exact_sign_test_pvalue` (two-sided exact binomial via `math.comb`),
  `sign_test` (ties drop out; consistency = max side),
  `seed_pairs_matched` (INV-27 multiset equality → paired gate).
- `family_ordinal_claim`: licensed COMPARATIVE iff n_pairs ≥ 20 (nominal
  floor), consistency ≥ 15/20, delta > 1.5× `pooled_dispersion` (quadrature
  pool of the two cells' IQRs, stated in `POOLED_DISPERSION_FORMULA`);
  below the floor → INDICATIVE.
- `small_n_ordinal_claim` (RT3-F3): `indicative-small-n` only, exact sign
  test at n ≥ 8 pairs AND delta > 2× pooled dispersion; never upgrades.

### Frontier (`aibench/scoring/frontier.py`)

- `ComparisonKey`: the enumerated INV-2a tuple (17 members incl.
  `hw_class`), read from a writer-stamped `comparison_key` block — never
  reconstructed per-report (`MissingComparisonKeyError`).
- `acc_cell = mean_over_attempts(passed_strict ? score_points : 0)`
  (RT2-F2); `build_cell` refuses cross-key (`CrossKeyCellError`) and
  cross-scenario_set (`CrossScenarioSetError`) input; `partition_cells`
  groups mechanically by (key, bundle, scenario_set).
- `bootstrap_stability` (seeded `random.Random`, resamples per cell,
  reports the share of resamples on the frontier — a rate, never a flag).
- `frontier_membership` (RT3-F1): membership requires `strict_rate ≥ 0.5`
  AND stability ≥ 0.5; a pure-refusal cell (`acc_cell == 0`, strict-passed)
  is refused with `corner="pure-refusal"` while its `strict_rate` is still
  reported.

### Efficiency (`aibench/scoring/efficiency.py`)

- `eff_tokens = prompt + completion + reasoning_reported − λ·cached` with λ
  recorded on the cell (default 0.1, R13/RT2-F7).
- Cells computed over strict passes only (RT-7), labeled
  `efficiency among strict passes` (RT2-F14), suppressed (`None`) below
  n_eff ≥ 3 post-filter.
- Opaque reasoning: any strict row missing `reasoning_tokens` labels the
  model `reasoning: opaque`; `cross_model_efficiency_table` excludes opaque
  cells and returns the named exclusion reasons.

### Report wiring (`aibench/results/report.py`)

- `build_report` now renders a `## Scoring formulas` section from
  `SCORING_HEADER_LINES` so every report states the formulas and the
  pure-refusal corner up front.

## Key Decisions

- **Pooled dispersion = quadrature pool of the two cells' IQRs**
  (`sqrt((IQR_a² + IQR_b²)/2)`). The docs say "pooled dispersion" without a
  formula; quadrature pooling matches the IQR-based dispersion convention
  (INV-9) and is stated in `POOLED_DISPERSION_FORMULA` so the choice is
  visible, not hidden. Unvalidated against owner preference — flagged here
  per Rule 7; trivially swappable in one function + one header string.
- **Membership stability threshold 0.5** (`FRONTIER_MIN_STABILITY`): RT2-F3
  mandates membership claims BE stability rates but names no floor; 0.5
  mirrors the strict-rate floor and is a documented parameter.
- **Pure-refusal corner guard**: `acc_cell <= 0` refuses membership with an
  explicit corner flag. RT3-F1's stated mechanism is the strict-rate floor,
  but a strict-passed zero-points cell (the born-red fixture the task names)
  passes that floor — so the corner needs its own guard, documented in
  `FRONTIER_MEMBERSHIP_FORMULA`.
- **Opaque models render within-model**: `efficiency_cell` emits opaque
  cells (labeled) instead of dropping them, so within-model efficiency
  trends stay visible; only `cross_model_efficiency_table` drops them.
- **Bootstrap RNG is stdlib `random.Random` with a required `seed`**
  parameter (determinism, INV-10 spirit); `# noqa: S311` justified
  inline — statistical resampling, never crypto.

## Blockers

None.

## Tests Run

- `python -m pytest tests -q` — 337 passed (69 new scoring tests across
  `tests/test_scoring_{frontier,claims,efficiency,weights,aggregates,headers}.py`).
- Born-red cases green:
  `test_born_red_non_strict_gamer_excluded_from_frontier`,
  `test_born_red_pure_refusal_corner_refused_but_strict_rate_shown`,
  `test_born_red_strict_rate_floor_refuses_even_max_acc`,
  `test_mismatched_supports_refuse_comparison`,
  `test_opaque_model_renders_labeled_but_excluded_from_cross_model`,
  `test_critical_below_half_of_total_refused`,
  `test_nonzero_advisory_refused_in_zero_mode`,
  `test_build_cell_refuses_cross_key_rows`,
  `test_weight_change_without_version_bump_refused`.
- `python -m mypy` — Success: no issues found in 63 source files (strict).
- `python -m ruff check aibench tests` — All checks passed.

## Next Steps

- Report layer (P5 remainder): render claim-ladder verdicts, frontier
  membership tables, and efficiency strips from these functions in
  `results/report.py` (the header block is already wired).
- Joiner that stamps `comparison_key` blocks onto rows at write time (the
  frontier reader expects the writer-stamped INV-2a tuple).
- Owner sign-off on the pooled-dispersion convention (quadrature IQR).

## Files Modified

- `aibench/scoring/__init__.py` (new)
- `aibench/scoring/headers.py` (new)
- `aibench/scoring/weights.py` (new)
- `aibench/scoring/aggregates.py` (new)
- `aibench/scoring/claims.py` (new)
- `aibench/scoring/frontier.py` (new)
- `aibench/scoring/efficiency.py` (new)
- `aibench/results/report.py` (scoring-formulas header section)
- `tests/test_scoring_frontier.py` (new)
- `tests/test_scoring_claims.py` (new)
- `tests/test_scoring_efficiency.py` (new)
- `tests/test_scoring_weights.py` (new)
- `tests/test_scoring_aggregates.py` (new)
- `tests/test_scoring_headers.py` (new)
- `worklogs/README.md` (index row)
