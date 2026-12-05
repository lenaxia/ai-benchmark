"""Family aggregate tests (R14/RT2-F9/RT-16): medians-of-medians, common set.

Born-red: family aggregates with mismatched supports refuse comparison —
narrowing to the common eligible set is an explicit, visible step.
"""

import pytest

from aibench.scoring.aggregates import (
    FamilyAggregate,
    SupportMismatchError,
    compare_family_aggregates,
    family_aggregate,
    family_header,
    restrict_to_common_set,
    scenario_medians,
)
from aibench.scoring.headers import FAMILY_PAIRS_NOMINAL


def arow(scenario: str, score_points: float) -> dict[str, object]:
    return {"scenario": scenario, "score_points": score_points}


# -- scenario medians ----------------------------------------------------------


def test_scenario_medians_over_attempts():
    rows = [
        arow("c1", 10.0),
        arow("c1", 30.0),  # median 20
        arow("c1", 90.0),
        arow("c2", 5.0),
        arow("c2", 15.0),
    ]
    med = scenario_medians(rows)
    assert med == {"c1": 30.0, "c2": 10.0}  # odd n -> middle; even n -> mean of middles
    assert scenario_medians([{"scenario": "x", "score_points": "bad"}]) == {}


# -- family aggregate ----------------------------------------------------------


def test_family_aggregate_median_of_scenario_medians_with_iqr():
    fam = family_aggregate("coding", {"s1": 10.0, "s2": 20.0, "s3": 30.0, "s4": 40.0})
    assert fam.median == 25.0
    assert fam.iqr == 15.0  # q75 32.5 - q25 17.5 (linear percentile)
    assert fam.n_scenarios == 4
    assert set(fam.support) == {"s1", "s2", "s3", "s4"}


def test_family_aggregate_empty_support():
    fam = family_aggregate("ops", {})
    assert fam.median is None and fam.iqr is None and fam.n_scenarios == 0


# -- born-red: mismatched supports refuse --------------------------------------


def test_mismatched_supports_refuse_comparison():
    a = family_aggregate("coding", {"s1": 10.0, "s2": 20.0, "s3": 30.0})
    b = family_aggregate("coding", {"s1": 12.0, "s2": 18.0})  # aider's shrunken support
    with pytest.raises(SupportMismatchError) as err:
        compare_family_aggregates(a, b)
    assert "only-in-second" in str(err.value) or "mismatched supports" in str(err.value)


def test_matching_supports_compare_cleanly():
    a = family_aggregate("coding", {"s1": 10.0, "s2": 20.0})
    b = family_aggregate("coding", {"s1": 12.0, "s2": 18.0})
    compare_family_aggregates(a, b)  # no raise


# -- common eligible set (RT2-F9) ----------------------------------------------


def test_restrict_to_common_set_intersects_and_names_dropped():
    inproc = {"s1": 10.0, "s2": 20.0, "s3": 30.0, "s4": 40.0}
    aider = {"s1": 8.0, "s3": 25.0}  # coding-subset eligibility
    common, dropped = restrict_to_common_set(inproc, aider)
    assert common == {"s1": 10.0, "s3": 30.0}
    assert set(dropped) == {"s2", "s4"}


def test_common_set_then_compare_passes():
    a = family_aggregate("coding", {"s1": 10.0, "s3": 30.0})
    b = family_aggregate("coding", {"s1": 12.0, "s3": 25.0})
    compare_family_aggregates(a, b)


def test_family_header_states_n_scenarios():
    header = family_header("coding", 8)
    assert "n_scenarios=8" in header
    assert "common eligible set" in header
    assert str(FAMILY_PAIRS_NOMINAL) in header


def test_family_aggregate_type_roundtrip():
    fam = family_aggregate("board", {"b1": 50.0})
    assert isinstance(fam, FamilyAggregate)
