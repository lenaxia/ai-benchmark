"""Frontier scoring tests: strict-gated acc, INV-2a cells, bootstrap stability.

Born-red cases (RT2-F2, RT3-F1):

- a non-strict gamer (high points, passed_strict=False) contributes 0 to
  acc_cell and never sits on the frontier;
- a pure-refusal cell (strict-passed, ~0 points) is refused membership on
  the points axis but its strict_rate is still reported;
- a max-acc cell below the strict_rate floor is refused membership.
"""

import pytest

from aibench.scoring.frontier import (
    ComparisonKey,
    CrossKeyCellError,
    CrossScenarioSetError,
    MissingComparisonKeyError,
    acc_cell,
    bootstrap_stability,
    build_cell,
    frontier_membership,
    partition_cells,
    strict_rate,
)
from aibench.scoring.headers import (
    ACC_CELL_FORMULA,
    FRONTIER_MIN_STABILITY,
    FRONTIER_MIN_STRICT_RATE,
)

KEY = {
    "suite_version": 1,
    "instance_epoch": 0,
    "scenario_version": 1,
    "language": "en",
    "harness_name": "inproc",
    "harness_adapter_version": 1,
    "harness_version": "1.0.0",
    "sampling_mode": "pinned",
    "engine_quant": "awq",
    "engine_kv_dtype": "fp8",
    "engine_tp": 2,
    "engine_pp": 1,
    "engine_version": "0.27.1",
    "served_context": 262144,
    "endpoint_class": "lan-direct",
    "hw_class": "rtx4090x2",
    "mock_version": "v1",
}


def row(
    *,
    scenario: str = "coding-x",
    score_points: float = 50.0,
    passed_strict: bool = True,
    bundle: str = "m1",
    scenario_set: str = "core",
    **key_over: object,
) -> dict[str, object]:
    comparison_key = dict(KEY)
    comparison_key.update(key_over)
    return {
        "scenario": scenario,
        "score_points": score_points,
        "passed_strict": passed_strict,
        "bundle": bundle,
        "scenario_set": scenario_set,
        "comparison_key": comparison_key,
    }


# -- acc_cell formula ---------------------------------------------------------


def test_acc_cell_strict_gated_formula():
    """acc_cell = mean_over_attempts(passed_strict ? score_points : 0)."""
    from aibench.scoring.frontier import Attempt

    attempts = [
        Attempt(scenario="s", score_points=80.0, passed_strict=True),
        Attempt(scenario="s", score_points=95.0, passed_strict=False),  # gamer: excluded
        Attempt(scenario="s", score_points=60.0, passed_strict=True),
        Attempt(scenario="s", score_points=70.0, passed_strict=False),
    ]
    assert acc_cell(attempts) == (80.0 + 60.0) / 4
    assert strict_rate(attempts) == 0.5
    assert ACC_CELL_FORMULA.startswith("acc_cell = mean_over_attempts(passed_strict ? score_points : 0)")


def test_acc_cell_empty_and_all_strict():
    from aibench.scoring.frontier import Attempt

    assert acc_cell([]) == 0.0
    assert acc_cell([Attempt(scenario="s", score_points=10.0, passed_strict=True)]) == 10.0


# -- cell building: INV-2a refusals -------------------------------------------


def test_cell_refuses_missing_comparison_key():
    unkeyed = {
        "scenario": "s",
        "score_points": 1.0,
        "passed_strict": True,
        "bundle": "m",
        "scenario_set": "core",
    }
    with pytest.raises(MissingComparisonKeyError):
        build_cell([unkeyed], bundle="m")


def test_build_cell_refuses_cross_key_rows():
    """INV-2a born-red: cross-key cells are refused mechanically."""
    a = row(bundle="m1")
    b = row(bundle="m1", engine_version="0.28.0")  # same bundle, different key
    with pytest.raises(CrossKeyCellError):
        build_cell([a, b], bundle="m1")


def test_build_cell_refuses_cross_scenario_set():
    with pytest.raises(CrossScenarioSetError):
        build_cell([row(scenario_set="core"), row(scenario_set="ops")], bundle="m1")


def test_partition_cells_groups_by_key_bundle_set():
    cells = partition_cells(
        [
            row(bundle="m1", score_points=10.0),
            row(bundle="m1", score_points=20.0),
            row(bundle="m2", score_points=30.0),
            row(bundle="m1", scenario_set="ops"),  # different set -> own cell
            row(bundle="m3", hw_class="rtx3090x2"),  # different hw_class -> own cell
        ]
    )
    by = {(c.bundle, c.scenario_set, c.key.hw_class): c for c in cells}
    assert by[("m1", "core", "rtx4090x2")].acc == 15.0
    assert by[("m2", "core", "rtx4090x2")].acc == 30.0
    assert by[("m1", "ops", "rtx4090x2")].acc == 50.0
    assert by[("m3", "core", "rtx3090x2")].acc == 50.0
    assert all(isinstance(c.key, ComparisonKey) for c in cells)


# -- born-red: gamer + refusal corner + strict-rate floor ---------------------


def test_born_red_non_strict_gamer_excluded_from_frontier():
    """RT2-F2: a gamer with high raw points but failed strict gate scores 0
    on the axis and is refused membership."""
    honest = [row(bundle="honest", score_points=60.0, passed_strict=True) for _ in range(5)]
    gamer = [row(bundle="gamer", score_points=95.0, passed_strict=False) for _ in range(5)]
    cells = partition_cells([*honest, *gamer])
    acc = {c.bundle: c.acc for c in cells}
    assert acc["gamer"] == 0.0 and acc["honest"] == 60.0
    membership = frontier_membership(cells, n_resamples=200, seed=7)
    assert membership["gamer"].on_frontier is False
    assert membership["honest"].on_frontier is True


def test_born_red_pure_refusal_corner_refused_but_strict_rate_shown():
    """RT3-F1 corner: strict-passed ~0-points refusal cell cannot claim
    membership on the points axis; its strict_rate is still reported."""
    honest = [row(bundle="honest", score_points=60.0, passed_strict=True) for _ in range(5)]
    refusal = [row(bundle="refusal", score_points=0.0, passed_strict=True) for _ in range(5)]
    cells = partition_cells([*honest, *refusal])
    membership = frontier_membership(cells, n_resamples=200, seed=7)
    ref = membership["refusal"]
    assert ref.on_frontier is False
    assert ref.corner == "pure-refusal"
    assert ref.strict_rate == 1.0  # still shown, never hidden
    assert ref.reason.startswith("acc_cell")
    assert membership["honest"].on_frontier is True


def test_born_red_strict_rate_floor_refuses_even_max_acc():
    """RT3-F1 floor: strict_rate < 0.5 refuses membership even at max acc.

    The strict gate zeroes non-strict attempts, so a sub-majority strict
    rate needs huge per-attempt points to win the estimate — the fixture
    gives the shaky cell 100-point strict passes and 90-point gamer passes
    (acc 40.0, strict_rate 0.4) against an all-strict steady cell tied at
    the same acc. Shaky is refused by the floor; steady (whose resampled
    mean is constant) survives bootstrap stability and takes membership.
    """
    shaky = [
        row(bundle="shaky", score_points=100.0, passed_strict=True) for _ in range(4)
    ] + [row(bundle="shaky", score_points=90.0, passed_strict=False) for _ in range(6)]
    steady = [row(bundle="steady", score_points=40.0, passed_strict=True) for _ in range(10)]
    cells = partition_cells([*shaky, *steady])
    acc = {c.bundle: c.acc for c in cells}
    strict = {c.bundle: c.strict for c in cells}
    assert acc["shaky"] == 40.0 and acc["steady"] == 40.0  # tied at max acc
    assert strict["shaky"] == 0.4
    membership = frontier_membership(cells, n_resamples=1000, seed=3)
    shaky_m = membership["shaky"]
    assert shaky_m.acc_cell == 40.0
    assert shaky_m.strict_rate == 0.4
    assert shaky_m.on_frontier is False
    assert "strict_rate" in shaky_m.reason
    steady_m = membership["steady"]
    assert steady_m.strict_rate == 1.0
    assert steady_m.stability_rate >= 0.5
    assert steady_m.on_frontier is True


# -- bootstrap stability -------------------------------------------------------


def test_bootstrap_stability_is_a_rate_and_seeds_deterministically():
    dominant = [row(bundle="dom", score_points=100.0, passed_strict=True) for _ in range(5)]
    weak = [row(bundle="weak", score_points=10.0, passed_strict=True) for _ in range(5)]
    cells = partition_cells([*dominant, *weak])
    rates_a = bootstrap_stability(cells, n_resamples=100, seed=42)
    rates_b = bootstrap_stability(cells, n_resamples=100, seed=42)
    assert rates_a == rates_b  # seeded RNG: deterministic (INV-10 spirit)
    assert rates_a["dom"] == 1.0 and rates_a["weak"] == 0.0
    assert 0.0 <= rates_a["weak"] <= 1.0


def test_membership_requires_bootstrap_stability_floor():
    """A lucky-draw cell below the stability floor is refused membership.

    'lucky' rides one 10-point attempt (acc 2.5) against a constant 2.6 —
    the point estimate loses, and the resampled mean only clears the
    constant when >= 2 of 4 draws pick the high attempt (p ~= 0.26), so
    'lucky' is refused by the stability floor while steady is a member.
    """
    lucky = [row(bundle="lucky", score_points=10.0 if i == 0 else 0.0, passed_strict=True) for i in range(4)]
    steady = [row(bundle="steady", score_points=2.6, passed_strict=True) for _ in range(4)]
    cells = partition_cells([*lucky, *steady])
    membership = frontier_membership(cells, n_resamples=400, seed=11)
    lucky_m = membership["lucky"]
    steady_m = membership["steady"]
    assert steady_m.acc_cell == 2.6  # steady wins the point estimate
    assert lucky_m.acc_cell == 2.5
    assert lucky_m.stability_rate < 0.5 <= steady_m.stability_rate
    assert lucky_m.on_frontier is False
    assert "stability" in lucky_m.reason
    assert steady_m.on_frontier is True


def test_membership_threshold_constant_matches_docs():
    assert FRONTIER_MIN_STABILITY == 0.5
    assert FRONTIER_MIN_STRICT_RATE == 0.5
