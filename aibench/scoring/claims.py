"""Claim-class ladder (INV-9 amendment, RT2-F3; RT3-F3): statistics over vibes.

Ladder regimes, enumerated per claim class:

- **per-scenario comparative** columns require n >= 10 attempts
  (``PER_SCENARIO_CLAIM_MIN_N``); below that the column renders
  ``indicative`` and supports no comparative claim;
- **family-level paired ordinal** (sign test over paired scenario medians,
  INV-27 matched seeds) is licensed at the minimum floor with
  >= 15/20 consistency (``FAMILY_PAIRS_NOMINAL`` /
  ``FAMILY_CONSISTENCY_MIN``) AND delta > 1.5x pooled dispersion;
- **cross-harness small-n** regime (RT3-F3, e.g. aider's ~8-scenario common
  eligible set) licenses only ``indicative-small-n``: exact sign test at
  n >= 8 pairs AND delta > 2x pooled dispersion;
- comparative prose at any level requires delta > 1.5x pooled dispersion
  (``COMPARATIVE_DISPERSION_GATE``) or is dropped.

Pooled dispersion of two cells is the quadrature pool of their IQRs — the
formula is stated in ``headers.POOLED_DISPERSION_FORMULA``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from aibench.scoring.headers import (
    COMPARATIVE_DISPERSION_GATE,
    FAMILY_CONSISTENCY_MIN,
    FAMILY_PAIRS_NOMINAL,
    PER_SCENARIO_CLAIM_MIN_N,
    SMALL_N_DISPERSION_GATE,
    SMALL_N_SIGN_TEST_MIN_N,
)


class ClaimClass(StrEnum):
    """Licensed claim class for a comparison (INV-9 amendment)."""

    COMPARATIVE = "comparative"
    INDICATIVE = "indicative"
    INDICATIVE_SMALL_N = "indicative-small-n"
    REFUSED = "refused"


def _median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        return 0.0
    mid = n // 2
    if n % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def seed_pairs_matched(seeds_a: Sequence[int | None], seeds_b: Sequence[int | None]) -> bool:
    """INV-27 matched-instance-seeds gate: same multiset per scenario.

    Unequal seed multisets mean the runs are ``paired: no`` and are excluded
    from ordinal family claims (RT3-F5 seed manifest rule).
    """
    return sorted(s for s in seeds_a if s is not None) == sorted(s for s in seeds_b if s is not None)


def per_scenario_claim_class(n_attempts: int) -> ClaimClass:
    """Ladder rung for one scenario column: comparative at n >= 10."""
    return ClaimClass.COMPARATIVE if n_attempts >= PER_SCENARIO_CLAIM_MIN_N else ClaimClass.INDICATIVE


def pooled_dispersion(iqr_a: float, iqr_b: float) -> float:
    """Quadrature pool of two cells' IQRs (headers.POOLED_DISPERSION_FORMULA)."""
    return math.sqrt((iqr_a * iqr_a + iqr_b * iqr_b) / 2.0)


def prose_delta_licensed(delta: float, dispersion: float) -> bool:
    """Comparative prose gate: delta must exceed 1.5x the pooled dispersion."""
    return delta > COMPARATIVE_DISPERSION_GATE * dispersion


def exact_sign_test_pvalue(n_positive: int, n_negative: int) -> float:
    """Two-sided exact binomial sign-test p-value over nonzero pairs.

    With n = positives + negatives nonzero paired deltas and w = max side,
    p = 2 * P(X >= w | X ~ Binom(n, 0.5)), capped at 1.
    """
    n = n_positive + n_negative
    if n == 0:
        return 1.0
    w = max(n_positive, n_negative)
    tail = sum(math.comb(n, k) for k in range(w, n + 1))
    p = 2.0 * float(tail) / float(2**n)
    return min(1.0, p)


@dataclass(frozen=True)
class SignTestResult:
    """Ordinal sign test over paired scenario medians (INV-27 matched seeds)."""

    n_pairs: int
    positive: int
    negative: int
    zero: int
    consistent: int  # the larger side (15/20-style consistency count)
    consistency_rate: float
    p_value: float


def sign_test(deltas: Sequence[float]) -> SignTestResult:
    """Sign test over paired deltas; zeros (ties) drop out of the test."""
    positive = sum(1 for d in deltas if d > 0)
    negative = sum(1 for d in deltas if d < 0)
    zero = sum(1 for d in deltas if d == 0)
    n = len(deltas)
    consistent = max(positive, negative)
    return SignTestResult(
        n_pairs=n,
        positive=positive,
        negative=negative,
        zero=zero,
        consistent=consistent,
        consistency_rate=(consistent / n) if n else 0.0,
        p_value=exact_sign_test_pvalue(positive, negative),
    )


@dataclass(frozen=True)
class OrdinalClaimVerdict:
    """The ladder's verdict on one family-level paired ordinal claim."""

    claim_class: ClaimClass
    licensed: bool
    n_pairs: int
    consistent: int
    delta: float
    pooled_dispersion: float
    p_value: float | None
    reason: str


def family_ordinal_claim(
    deltas: Sequence[float],
    *,
    iqr_a: float,
    iqr_b: float,
    min_pairs: int = FAMILY_PAIRS_NOMINAL,
    consistency_min: int = FAMILY_CONSISTENCY_MIN,
    dispersion_gate: float = COMPARATIVE_DISPERSION_GATE,
) -> OrdinalClaimVerdict:
    """Family-level paired ordinal claim: comparative at the minimum floor.

    Licensed iff n_pairs >= ``min_pairs`` (nominal ~20 paired scenario
    medians), consistency >= ``consistency_min`` (>=15/20), AND
    delta > ``dispersion_gate`` x pooled dispersion. Below ``min_pairs`` the
    claim renders ``indicative`` (full-ladder regime) — use
    ``small_n_ordinal_claim`` for the cross-harness small-n regime.
    """
    test = sign_test(deltas)
    delta = abs(_median(deltas))
    pooled = pooled_dispersion(iqr_a, iqr_b)
    if test.n_pairs < min_pairs:
        return OrdinalClaimVerdict(
            claim_class=ClaimClass.INDICATIVE,
            licensed=False,
            n_pairs=test.n_pairs,
            consistent=test.consistent,
            delta=delta,
            pooled_dispersion=pooled,
            p_value=None,
            reason=f"n_pairs {test.n_pairs} < floor {min_pairs}: renders indicative "
            "(family paired-ordinal floor)",
        )
    licensed = (
        test.consistent >= consistency_min
        and delta > dispersion_gate * pooled
    )
    reason = (
        "licensed: family paired ordinal (sign test) at minimum floor with "
        f"{test.consistent}/{test.n_pairs} consistency and delta > {dispersion_gate}x pooled dispersion"
        if licensed
        else (
            f"consistency {test.consistent}/{test.n_pairs} below {consistency_min}"
            if test.consistent < consistency_min
            else f"delta {delta:.4g} <= {dispersion_gate}x pooled dispersion {pooled:.4g}"
        )
    )
    return OrdinalClaimVerdict(
        claim_class=ClaimClass.COMPARATIVE if licensed else ClaimClass.INDICATIVE,
        licensed=licensed,
        n_pairs=test.n_pairs,
        consistent=test.consistent,
        delta=delta,
        pooled_dispersion=pooled,
        p_value=test.p_value if test.n_pairs >= SMALL_N_SIGN_TEST_MIN_N else None,
        reason=reason,
    )


def small_n_ordinal_claim(
    deltas: Sequence[float],
    *,
    iqr_a: float,
    iqr_b: float,
    min_pairs: int = SMALL_N_SIGN_TEST_MIN_N,
    dispersion_gate: float = SMALL_N_DISPERSION_GATE,
) -> OrdinalClaimVerdict:
    """Cross-harness small-n regime (RT3-F3): ``indicative-small-n`` only.

    Licensed iff exact sign test over n >= ``min_pairs`` pairs AND
    delta > ``dispersion_gate`` (2x) pooled dispersion. Never upgrades to a
    comparative claim — the full-ladder protocol requires the nominal floor.
    """
    test = sign_test(deltas)
    delta = abs(_median(deltas))
    pooled = pooled_dispersion(iqr_a, iqr_b)
    if test.n_pairs < min_pairs:
        return OrdinalClaimVerdict(
            claim_class=ClaimClass.REFUSED,
            licensed=False,
            n_pairs=test.n_pairs,
            consistent=test.consistent,
            delta=delta,
            pooled_dispersion=pooled,
            p_value=None,
            reason=f"n_pairs {test.n_pairs} < small-n floor {min_pairs}: claim refused",
        )
    licensed = delta > dispersion_gate * pooled
    reason = (
        "licensed: indicative-small-n (exact sign test at "
        f"n={test.n_pairs}, delta > {dispersion_gate}x pooled dispersion)"
        if licensed
        else f"delta {delta:.4g} <= {dispersion_gate}x pooled dispersion {pooled:.4g}"
    )
    return OrdinalClaimVerdict(
        claim_class=ClaimClass.INDICATIVE_SMALL_N if licensed else ClaimClass.REFUSED,
        licensed=licensed,
        n_pairs=test.n_pairs,
        consistent=test.consistent,
        delta=delta,
        pooled_dispersion=pooled,
        p_value=test.p_value,
        reason=reason,
    )
