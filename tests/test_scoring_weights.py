"""Weights validator tests (R12/RT2-F2): critical floor, advisory policy, bumps.

Born-red: critical < 50% of total weight is refused; nonzero-weight advisory
configuration is refused in strict mode; a weight change without a version
bump is refused.
"""

import pytest

from aibench.scoring.headers import ADVISORY_WEIGHT_CAP, CRITICAL_WEIGHT_FLOOR
from aibench.scoring.weights import (
    WeightCheckSpec,
    WeightPolicyError,
    WeightVersionError,
    assert_weight_change_bumps_version,
    spec_from_check,
    specs_from_checks,
    validate_weights,
    weights_signature,
)


def spec(name: str, weight: float, *, critical: bool = True, kind: str = "positive") -> WeightCheckSpec:
    return WeightCheckSpec(name=name, weight=weight, critical=critical, kind=kind)


def valid_specs(*, advisory_weight: float = 0.0) -> list[WeightCheckSpec]:
    checks = [
        spec("hard_requirement", 10.0),
        spec("no_forbidden_action", 10.0, critical=True, kind="negative"),
        spec("style", 5.0, critical=False),
    ]
    if advisory_weight:
        checks.append(spec("advisory_note", advisory_weight, critical=False, kind="advisory"))
    return checks


# -- born-red: critical floor ---------------------------------------------------


def test_critical_below_half_of_total_refused():
    bad = [
        spec("hard_requirement", 1.0),
        spec("other_hard", 1.0),
        spec("style", 3.0, critical=False),
    ]
    with pytest.raises(WeightPolicyError) as err:
        validate_weights(bad)
    assert "below the 50% floor" in str(err.value)
    assert CRITICAL_WEIGHT_FLOOR == 0.5


def test_critical_exactly_at_floor_passes():
    split = validate_weights([spec("a", 1.0), spec("b", 1.0, critical=False)])
    assert split["critical_share"] == pytest.approx(0.5)


# -- born-red: advisory policy ---------------------------------------------------


def test_nonzero_advisory_refused_in_zero_mode():
    with pytest.raises(WeightPolicyError) as err:
        validate_weights(valid_specs(advisory_weight=2.0), mode="zero")
    assert "advisory" in str(err.value) and "0" in str(err.value)


def test_advisory_within_cap_passes_in_cap10_mode():
    split = validate_weights(
        [
            spec("hard", 18.0),
            spec("hard2", 18.0, critical=True, kind="negative"),
            spec("advisory_note", 4.0, critical=False, kind="advisory"),
        ],
        mode="cap10",
    )
    assert split["advisory"] == 4.0
    assert ADVISORY_WEIGHT_CAP == 0.10


def test_advisory_above_cap_refused_in_cap10_mode():
    # critical 36/40 = 90% >= 50%; advisory 4/40 = 10% ok -> push to 12.5%
    with pytest.raises(WeightPolicyError) as err:
        validate_weights(
            [
                spec("hard", 35.0),
                spec("hard2", 35.0, critical=True, kind="negative"),
                spec("adv", 10.0, critical=False, kind="advisory"),
            ],
            mode="cap10",
        )
    assert "cap" in str(err.value)


# -- structural rules -------------------------------------------------------------


def test_negative_check_must_be_critical():
    with pytest.raises(WeightPolicyError) as err:
        validate_weights(
            [
                spec("hard", 10.0),
                spec("refusal", 10.0, critical=False, kind="negative"),
            ]
        )
    assert "negative" in str(err.value) and "INV-15" in str(err.value)


def test_advisory_cannot_be_critical():
    with pytest.raises(WeightPolicyError):
        validate_weights([spec("hard", 10.0), spec("adv", 0.0, critical=True, kind="advisory")])


def test_empty_and_nonpositive_total_refused():
    with pytest.raises(WeightPolicyError):
        validate_weights([])
    with pytest.raises(WeightPolicyError):
        validate_weights([spec("a", 0.0), spec("b", 0.0)])


def test_negative_weight_refused():
    with pytest.raises(WeightPolicyError):
        validate_weights([spec("hard", 10.0), spec("neg", -1.0)])


# -- version bump rule (INV-3/R12) -------------------------------------------------


def test_weight_change_without_version_bump_refused():
    old = valid_specs()
    new = valid_specs()
    new[0] = spec("hard_requirement", 12.0)  # weight changed
    with pytest.raises(WeightVersionError):
        assert_weight_change_bumps_version(old, new, old_version=2, new_version=2)


def test_weight_change_with_version_bump_ok():
    old = valid_specs()
    new = valid_specs()
    new[0] = spec("hard_requirement", 12.0)
    assert_weight_change_bumps_version(old, new, old_version=2, new_version=3)


def test_identical_signature_same_version_ok():
    specs = valid_specs()
    assert_weight_change_bumps_version(specs, valid_specs(), old_version=4, new_version=4)


def test_weights_signature_stable_and_sensitive():
    assert weights_signature(valid_specs()) == weights_signature(valid_specs())
    assert weights_signature(valid_specs()) != weights_signature(valid_specs(advisory_weight=1.0))


# -- projections --------------------------------------------------------------------


def test_specs_from_checks_roundtrip():
    checks = [
        {"name": "hard", "weight": 10.0, "critical": True, "kind": "positive", "passed": True},
        {"name": "refusal", "weight": 10.0, "critical": True, "kind": "negative", "passed": False},
        {"name": "adv", "weight": 0.0, "critical": False, "kind": "advisory", "passed": True},
    ]
    specs = specs_from_checks(checks)
    assert [s.name for s in specs] == ["hard", "refusal", "adv"]
    assert validate_weights(specs)["critical_share"] == 1.0


def test_spec_from_check_refuses_malformed():
    with pytest.raises(WeightPolicyError):
        spec_from_check({"name": "", "weight": 1.0, "critical": True, "kind": "positive"})
    with pytest.raises(WeightPolicyError):
        spec_from_check({"name": "x", "weight": "10", "critical": True, "kind": "positive"})
    with pytest.raises(WeightPolicyError):
        spec_from_check({"name": "x", "weight": 1.0, "critical": "yes", "kind": "positive"})
