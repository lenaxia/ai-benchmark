"""Family aggregates (R14/RT2-F9/RT-16): median-of-scenario-medians + dispersion.

Rules:

- a family aggregate is the median of its per-scenario score medians, with
  IQR dispersion over those medians — family means alone never support a
  conclusion (RT-16);
- cross-harness family tables are computed over the COMMON eligible scenario
  set only (scenarios eligible under every compared harness — skipped
  scenarios shrink a harness's support, RT2-F9), with ``n_scenarios`` stated
  in the header;
- comparing family aggregates with mismatched supports is refused
  (``SupportMismatchError``), not silently narrowed — narrowing is an
  explicit ``restrict_to_common_set`` step so the dropped scenarios are
  visible.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from aibench.metrics import percentile
from aibench.scoring.headers import FAMILY_PAIRS_NOMINAL


class SupportMismatchError(ValueError):
    """Family aggregates compared with mismatched scenario supports."""


@dataclass(frozen=True)
class FamilyAggregate:
    """Median-of-scenario-medians for one family over a stated support."""

    family: str
    scenario_medians: Mapping[str, float]
    median: float | None
    iqr: float | None

    @property
    def n_scenarios(self) -> int:
        return len(self.scenario_medians)

    @property
    def support(self) -> frozenset[str]:
        return frozenset(self.scenario_medians)


def scenario_medians(rows: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    """Per-scenario median ``score_points`` over attempt rows (§7)."""
    buckets: dict[str, list[float]] = {}
    for row in rows:
        scenario = row.get("scenario")
        points = row.get("score_points")
        if isinstance(scenario, str) and isinstance(points, (int, float)) and not isinstance(points, bool):
            buckets.setdefault(scenario, []).append(float(points))
    return {
        s: pct
        for s, v in sorted(buckets.items())
        if (pct := percentile(v, 50)) is not None
    }


def family_aggregate(family: str, medians: Mapping[str, float]) -> FamilyAggregate:
    """Median-of-scenario-medians + IQR dispersion over the given support."""
    if not medians:
        return FamilyAggregate(family=family, scenario_medians=dict(medians), median=None, iqr=None)
    values = list(medians.values())
    q25 = percentile(values, 25)
    q75 = percentile(values, 75)
    return FamilyAggregate(
        family=family,
        scenario_medians=dict(medians),
        median=percentile(values, 50),
        iqr=(q75 - q25) if (q75 is not None and q25 is not None) else None,
    )


def family_header(family: str, n_scenarios: int, *, regime: str = "common eligible set") -> str:
    """Header line stating the family's support size (RT2-F9)."""
    return f"{family} — n_scenarios={n_scenarios} ({regime}; family floor pairs={FAMILY_PAIRS_NOMINAL})"


def restrict_to_common_set(
    *supports: Mapping[str, float],
) -> tuple[dict[str, float], tuple[str, ...]]:
    """Intersect scenario supports, returning the common slice + dropped names.

    The explicit narrowing step required before a cross-harness family
    comparison — the dropped scenarios are returned so the header can name
    them rather than hiding the support change (RT2-F9).
    """
    if not supports:
        return {}, ()
    common: set[str] = set(supports[0])
    for s in supports[1:]:
        common &= set(s)
    dropped = tuple(sorted((set(supports[0]) - common) | set().union(*(set(s) - common for s in supports))))
    return {k: supports[0][k] for k in sorted(common)}, dropped


def compare_family_aggregates(a: FamilyAggregate, b: FamilyAggregate) -> None:
    """Refuse comparing family aggregates with mismatched supports (born-red).

    A common-set comparison must go through ``restrict_to_common_set`` first
    so the narrowed support is stated in the header, never silent.
    """
    if a.support != b.support:
        only_a = sorted(a.support - b.support)
        only_b = sorted(b.support - a.support)
        raise SupportMismatchError(
            f"refusing family comparison with mismatched supports "
            f"({a.family}: n={a.n_scenarios}, {b.family}: n={b.n_scenarios}); "
            f"only-in-first={only_a} only-in-second={only_b} — "
            "restrict both to the common eligible set first (RT2-F9)"
        )
