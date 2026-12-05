"""Report-builder header constants: every scoring formula, stated up front.

Report headers must state the formulas they use — the red-team rounds made
silent formulas a review class of their own (RT2-F2/F3/F7/F9/F14, RT3-F1/F3;
R12/R13/R14/R15 amendments). Report builders import these constants verbatim;
changing a formula here is a schema-visible change.

References: ``02-DESIGN.md`` §7/§14/§15, ``00-INVARIANTS.md`` INV-2a/9/13a/27,
``01-REQUIREMENTS.md`` R12–R16.
"""

from __future__ import annotations

# -- thresholds (enumerated, none unspecified — INV-9 amendment) --------------

#: R12/RT2-F2: critical checks must carry >= 50% of a scenario's total weight.
CRITICAL_WEIGHT_FLOOR: float = 0.5

#: R12/RT2-F2: advisory checks carry 0 weight (strict) or <= 10% (cap mode).
ADVISORY_WEIGHT_CAP: float = 0.10

#: R13/RT2-F7: cached-token discount coefficient in eff_tokens.
DEFAULT_LAMBDA_CACHED: float = 0.1

#: RT2-F14: efficiency cells suppressed below n_eff >= 3 post-filter.
MIN_EFF_CELL_N: int = 3

#: RT2-F3: per-scenario comparative claims need n >= 10 attempts.
PER_SCENARIO_CLAIM_MIN_N: int = 10

#: RT3-F3: cross-harness small-n exact sign test floor (paired scenarios).
SMALL_N_SIGN_TEST_MIN_N: int = 8

#: RT3-F3: small-n dispersion gate factor (delta > 2x pooled dispersion).
SMALL_N_DISPERSION_GATE: float = 2.0

#: INV-9 amendment: comparative prose requires delta > 1.5x pooled dispersion.
COMPARATIVE_DISPERSION_GATE: float = 1.5

#: RT2-F3: nominal paired-scenario support for family ordinal claims (~20).
FAMILY_PAIRS_NOMINAL: int = 20

#: RT2-F3: family ordinal consistency floor (>= 15 of ~20 pairs agree).
FAMILY_CONSISTENCY_MIN: int = 15

#: Design §7: frontier membership claims need >= 5 repeats.
FRONTIER_MIN_REPEATS: int = 5

#: RT2-F3/RT3-F1: bundle-level strict_rate floor for frontier membership.
FRONTIER_MIN_STRICT_RATE: float = 0.5

#: RT2-F3: minimum bootstrap stability rate for frontier membership.
FRONTIER_MIN_STABILITY: float = 0.5

#: INV-9: bootstrap CI resamples on medians/frontier membership.
BOOTSTRAP_RESAMPLES: int = 10000


# -- formula strings (rendered verbatim in report headers) --------------------

ACC_CELL_FORMULA: str = (
    "acc_cell = mean_over_attempts(passed_strict ? score_points : 0)"
    " — strict-gated (RT2-F2): a non-strict gamer contributes 0 per attempt"
)

FAMILY_AGGREGATE_FORMULA: str = (
    "family score = median-of-scenario-medians, dispersion = IQR over those"
    " medians; cross-harness tables are computed over the COMMON eligible"
    " scenario set only and state n_scenarios in the header (RT2-F9)"
)

EFF_TOKENS_FORMULA: str = (
    "eff_tokens = prompt_tokens + completion_tokens + reasoning_reported"
    " - lambda*cached_tokens (lambda recorded, default 0.1 — R13/RT2-F7);"
    " models without reasoning-token reporting are 'reasoning: opaque' and"
    " excluded from cross-model efficiency; cells need n_eff >= 3 post-filter"
    " and are labeled 'efficiency among strict passes' (RT2-F14)"
)

CLAIM_LADDER_FORMULA: str = (
    "claim ladder (RT2-F3, RT3-F3): per-scenario comparative claims require"
    " n>=10 attempts, else rendered 'indicative'; family-level paired ordinal"
    " (exact sign test) licensed at the minimum floor with >=15/20 consistency;"
    " cross-harness small-n regime 'indicative-small-n' = exact sign test"
    f" n>={SMALL_N_SIGN_TEST_MIN_N} AND delta > {SMALL_N_DISPERSION_GATE}x pooled"
    f" dispersion; comparative prose requires delta > {COMPARATIVE_DISPERSION_GATE}x"
    " pooled dispersion or is dropped"
)

POOLED_DISPERSION_FORMULA: str = (
    "pooled_dispersion(a, b) = sqrt((IQR_a^2 + IQR_b^2) / 2)"
)

FRONTIER_MEMBERSHIP_FORMULA: str = (
    f"frontier membership = bundle strict_rate >= {FRONTIER_MIN_STRICT_RATE}"
    f" AND bootstrap stability rate >= {FRONTIER_MIN_STABILITY}"
    " (share of resamples on the frontier — RT2-F3)."
    " CORNER (RT3-F1): a pure-refusal cell (strict-passed, ~0 points) cannot"
    " claim membership when points are the accuracy axis — the strict-gated"
    " axis alone has a perverse fast-corner optimum on negative-dominated"
    " scenarios — but its strict_rate is still reported. score_points is"
    " comparable within-scenario only"
)

WEIGHTS_POLICY_FORMULA: str = (
    f"weights: critical checks >= {CRITICAL_WEIGHT_FLOOR:.0%} of total weight;"
    " advisory checks weight 0 (cap mode: <= "
    f"{ADVISORY_WEIGHT_CAP:.0%}); weight changes are scenario version bumps"
    " (R12/RT2-F2)"
)


#: The full scoring header block for report builders.
SCORING_HEADER_LINES: tuple[str, ...] = (
    f"- accuracy: {ACC_CELL_FORMULA}",
    f"- aggregates: {FAMILY_AGGREGATE_FORMULA}",
    f"- efficiency: {EFF_TOKENS_FORMULA}",
    f"- claims: {CLAIM_LADDER_FORMULA}",
    f"- dispersion: {POOLED_DISPERSION_FORMULA}",
    f"- frontier: {FRONTIER_MEMBERSHIP_FORMULA}",
    f"- weights: {WEIGHTS_POLICY_FORMULA}",
)

SCORING_HEADER: str = "\n".join(SCORING_HEADER_LINES)
