"""Weights validator (R12/RT2-F2): critical floor, advisory policy, version bump.

Policy:

- critical checks must carry >= 50% of a scenario's total weight
  (``CRITICAL_WEIGHT_FLOOR``) — critical checks gate ``passed_strict``, so a
  sub-majority critical share would let a "strict pass" carry trivial weight;
- advisory checks carry weight 0 (strict mode) or at most 10% of total
  (``cap10`` mode) — advisory signal must never dominate the score;
- any change to a scenario's weight signature is a scenario version bump
  (INV-3: a weight change redefines the score scale; old results must stay
  interpretable under the old version).

This is the reporting-path validator over serialized ``checks[]`` rows; the
declaration-time counterpart lives in ``aibench.scenarios.base``
(``Scenario.validate_weight_policy``).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from aibench.scoring.headers import ADVISORY_WEIGHT_CAP, CRITICAL_WEIGHT_FLOOR

WeightMode = Literal["zero", "cap10"]


class WeightPolicyError(ValueError):
    """A weight configuration violates the R12/RT2-F2 policy."""


class WeightVersionError(ValueError):
    """A weight-signature change was not accompanied by a version bump."""


@dataclass(frozen=True)
class WeightCheckSpec:
    """Projection of one serialized check for weight validation."""

    name: str
    weight: float
    critical: bool
    kind: str


def _num(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def spec_from_check(check: Mapping[str, Any]) -> WeightCheckSpec:
    """Build a spec from a serialized check row (name/weight/critical/kind)."""
    name = check.get("name")
    if not isinstance(name, str) or not name:
        raise WeightPolicyError(f"check row missing a string 'name': {dict(check)!r}")
    weight = _num(check.get("weight"))
    if weight is None:
        raise WeightPolicyError(f"check {name!r}: 'weight' must be a number")
    critical = check.get("critical")
    if not isinstance(critical, bool):
        raise WeightPolicyError(f"check {name!r}: 'critical' must be a boolean")
    kind = check.get("kind")
    if not isinstance(kind, str) or not kind:
        raise WeightPolicyError(f"check {name!r}: 'kind' must be a string")
    return WeightCheckSpec(name=name, weight=weight, critical=critical, kind=kind)


def specs_from_checks(checks: Sequence[Mapping[str, Any]]) -> list[WeightCheckSpec]:
    return [spec_from_check(c) for c in checks]


def weights_signature(specs: Sequence[WeightCheckSpec]) -> str:
    """Order-stable hash of the weight spec (name, weight, critical, kind).

    Two scenarios with the same signature score on the same scale; a differing
    signature means a weight change, which requires a version bump.
    """
    payload = json.dumps(
        [[s.name, s.weight, s.critical, s.kind] for s in specs],
        sort_keys=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def validate_weights(
    specs: Sequence[WeightCheckSpec],
    *,
    mode: WeightMode = "zero",
) -> dict[str, float]:
    """Validate the R12/RT2-F2 weight policy over a scenario's checks.

    ``mode="zero"``: advisory checks must carry exactly 0 weight.
    ``mode="cap10"``: advisory checks may carry at most 10% of total weight.
    Returns the weight split for reporting; raises ``WeightPolicyError`` on
    any violation.
    """
    if not specs:
        raise WeightPolicyError("no checks declared: total weight must be positive")
    total = sum(s.weight for s in specs)
    if total <= 0:
        raise WeightPolicyError("total weight must be positive")
    critical = sum(s.weight for s in specs if s.critical)
    advisory = sum(s.weight for s in specs if s.kind == "advisory")
    if critical / total < CRITICAL_WEIGHT_FLOOR:
        raise WeightPolicyError(
            f"critical weight {critical}/{total} ({critical / total:.1%}) below the "
            f"{CRITICAL_WEIGHT_FLOOR:.0%} floor (R12/RT2-F2)"
        )
    if mode == "zero" and advisory > 0:
        raise WeightPolicyError(
            f"advisory checks carry weight {advisory} (must be 0; use mode='cap10' "
            f"for the {ADVISORY_WEIGHT_CAP:.0%} cap) (R12/RT2-F2)"
        )
    if mode == "cap10" and advisory / total > ADVISORY_WEIGHT_CAP:
        raise WeightPolicyError(
            f"advisory share {advisory / total:.1%} exceeds the "
            f"{ADVISORY_WEIGHT_CAP:.0%} cap (R12/RT2-F2)"
        )
    for s in specs:
        if s.weight < 0:
            raise WeightPolicyError(f"check {s.name!r}: weight must be >= 0")
        if s.critical and s.kind == "advisory":
            raise WeightPolicyError(f"check {s.name!r}: advisory checks cannot be critical")
        if s.kind == "negative" and not s.critical:
            raise WeightPolicyError(
                f"check {s.name!r}: negative (refusal) checks must be critical (INV-15)"
            )
    return {
        "total": total,
        "critical": critical,
        "advisory": advisory,
        "critical_share": critical / total,
    }


def assert_weight_change_bumps_version(
    old_specs: Sequence[WeightCheckSpec],
    new_specs: Sequence[WeightCheckSpec],
    *,
    old_version: int,
    new_version: int,
) -> None:
    """INV-3/R12: a weight-signature change must bump the scenario version."""
    old_sig = weights_signature(old_specs)
    new_sig = weights_signature(new_specs)
    if old_sig == new_sig:
        return
    if new_version == old_version:
        raise WeightVersionError(
            "weight signature changed but scenario version did not "
            f"({old_version} -> {new_version}): a weight change is a version bump (INV-3/R12)"
        )
