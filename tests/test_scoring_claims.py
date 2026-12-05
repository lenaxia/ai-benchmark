"""Claim-class ladder tests (INV-9 amendment / RT2-F3 / RT3-F3 / INV-27)."""

import pytest

from aibench.scoring.claims import (
    ClaimClass,
    exact_sign_test_pvalue,
    family_ordinal_claim,
    per_scenario_claim_class,
    pooled_dispersion,
    prose_delta_licensed,
    seed_pairs_matched,
    sign_test,
    small_n_ordinal_claim,
)

# -- per-scenario ladder rung --------------------------------------------------


def test_per_scenario_ladder_threshold():
    assert per_scenario_claim_class(9) is ClaimClass.INDICATIVE
    assert per_scenario_claim_class(10) is ClaimClass.COMPARATIVE
    assert per_scenario_claim_class(50) is ClaimClass.COMPARATIVE


def test_pooled_dispersion_quadrature():
    assert pooled_dispersion(3.0, 4.0) == pytest.approx(3.5355, abs=1e-3)  # sqrt(12.5)
    assert pooled_dispersion(0.0, 0.0) == 0.0
    assert pooled_dispersion(2.0, 2.0) == pytest.approx(2.0)


def test_prose_delta_gate_is_1_5x_pooled_dispersion():
    assert prose_delta_licensed(delta=1.6, dispersion=1.0) is True
    assert prose_delta_licensed(delta=1.5, dispersion=1.0) is False  # strictly above
    assert prose_delta_licensed(delta=1.49, dispersion=1.0) is False


# -- exact sign test ------------------------------------------------------------


def test_exact_sign_test_pvalue_15_of_20():
    # 15/20 split: p = 2 * P(X >= 15 | Binom(20, 0.5)) = 43400/1048576 ≈ 0.04139
    p = exact_sign_test_pvalue(n_positive=15, n_negative=5)
    assert abs(p - 43400 / 1048576) < 1e-12
    assert p < 0.05


def test_exact_sign_test_pvalue_edges():
    assert exact_sign_test_pvalue(0, 0) == 1.0
    assert exact_sign_test_pvalue(10, 0) == 2 * 1 / 2**10  # all one way
    assert exact_sign_test_pvalue(5, 5) == 1.0


def test_sign_test_counts_ties_out():
    t = sign_test([1, 1, 1, -1, -1, 0, 0])
    assert (t.positive, t.negative, t.zero) == (3, 2, 2)
    assert t.consistent == 3
    assert t.n_pairs == 7


# -- family ordinal claim (full-ladder regime) ----------------------------------


def _deltas(n_pos: int, n_neg: int) -> list[float]:
    return [1.0] * n_pos + [-1.0] * n_neg


def test_family_ordinal_licensed_at_minimum_floor():
    """15/20 consistency + delta > 1.5x pooled dispersion licenses COMPARATIVE."""
    v = family_ordinal_claim(
        _deltas(15, 5),
        iqr_a=0.5,
        iqr_b=0.5,  # pooled 0.5 -> gate 0.75; delta (median) = 1.0 > 0.75
    )
    assert v.claim_class is ClaimClass.COMPARATIVE
    assert v.licensed is True
    assert v.n_pairs == 20 and v.consistent == 15
    assert v.p_value is not None and v.p_value < 0.05


def test_family_ordinal_refused_below_consistency():
    """10/10 consistency (coin-flip sign pattern) supports no ordinal claim."""
    v = family_ordinal_claim(_deltas(10, 10), iqr_a=1.0, iqr_b=1.0)
    assert v.claim_class is ClaimClass.INDICATIVE
    assert v.licensed is False
    assert "consistency" in v.reason


def test_family_ordinal_refused_below_pair_floor():
    v = family_ordinal_claim(_deltas(15, 0), iqr_a=1.0, iqr_b=1.0)  # only 15 pairs
    assert v.claim_class is ClaimClass.INDICATIVE
    assert v.licensed is False
    assert "floor" in v.reason


def test_family_ordinal_refused_by_dispersion_gate():
    """Even 18/20 consistency cannot license prose inside pooled noise."""
    v = family_ordinal_claim(_deltas(18, 2), iqr_a=100.0, iqr_b=100.0, )
    # delta = median(deltas) = 1.0 <= 1.5 * pooled(141.4) = 212
    assert v.claim_class is ClaimClass.INDICATIVE
    assert v.licensed is False
    assert "dispersion" in v.reason


def test_family_ordinal_delta_is_median_of_paired_deltas():
    deltas = [10.0, 12.0, 14.0, 16.0, 18.0] + [-1.0] * 15  # median = -1
    v = family_ordinal_claim(deltas, iqr_a=0.1, iqr_b=0.1)
    assert abs(v.delta - 1.0) < 1e-12  # |median| — consistent majority wins the test


# -- cross-harness small-n regime (RT3-F3) ---------------------------------------


def test_small_n_licensed_as_indicative_small_n_only():
    v = small_n_ordinal_claim(
        _deltas(7, 1),
        iqr_a=0.4,
        iqr_b=0.4,  # pooled 0.4 -> 2x gate 0.8; delta (median) = 1.0 > 0.8
    )
    assert v.claim_class is ClaimClass.INDICATIVE_SMALL_N
    assert v.licensed is True
    assert "small-n" in v.reason


def test_small_n_refused_below_8_pairs():
    v = small_n_ordinal_claim(_deltas(5, 1), iqr_a=0.01, iqr_b=0.01)
    assert v.claim_class is ClaimClass.REFUSED
    assert v.licensed is False
    assert v.p_value is None


def test_small_n_refused_by_2x_dispersion_gate():
    v = small_n_ordinal_claim(_deltas(6, 2), iqr_a=10.0, iqr_b=10.0)  # delta 1 <= 2*10
    assert v.claim_class is ClaimClass.REFUSED
    assert "dispersion" in v.reason


def test_small_n_never_upgrades_to_comparative():
    v = small_n_ordinal_claim(_deltas(8, 0), iqr_a=0.0, iqr_b=0.0)
    assert v.claim_class is ClaimClass.INDICATIVE_SMALL_N


# -- INV-27 matched seeds ---------------------------------------------------------


def test_seed_pairs_matched_multiset_rule():
    assert seed_pairs_matched([1, 2, 3], [3, 1, 2]) is True  # multiset equality
    assert seed_pairs_matched([1, 2], [1, 3]) is False
    assert seed_pairs_matched([1, None], [1, 5]) is False  # None never matches
    assert seed_pairs_matched([], []) is True
