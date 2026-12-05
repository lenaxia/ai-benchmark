"""Frontier scoring (RT2-F2, RT2-F4/F5, RT3-F1): strict-gated acc + stability.

Rules:

- the accuracy axis is strict-gated:
  ``acc_cell = mean_over_attempts(passed_strict ? score_points : 0)`` — a
  non-strict gamer contributes 0 per attempt and cannot sit on the frontier;
- cells are partitioned mechanically by the enumerated INV-2a comparison key
  (which includes ``hw_class``): building a cell from rows that span more
  than one key or more than one ``scenario_set`` is refused, not merged
  (``CrossKeyCellError`` / ``CrossScenarioSetError``);
- membership requires bundle-level ``strict_rate >= 0.5`` (RT3-F1) AND
  bootstrap stability >= ``FRONTIER_MIN_STABILITY`` (the share of resamples
  in which the bundle's resampled acc_cell stays on the frontier — a rate,
  never a binary flag, INV-9 amendment);
- CORNER (RT3-F1): a pure-refusal cell (strict-passed, ~0 points) cannot
  claim membership on the points axis — its ``strict_rate`` is still
  reported so the corner is visible, never hidden.
"""

from __future__ import annotations

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from aibench.scoring.headers import (
    ACC_CELL_FORMULA,
    FRONTIER_MIN_STABILITY,
    FRONTIER_MIN_STRICT_RATE,
)


class CrossKeyCellError(ValueError):
    """Rows spanning more than one INV-2a comparison key fed to one cell."""


class CrossScenarioSetError(ValueError):
    """Rows spanning more than one scenario_set fed to one cell/frontier."""


class MissingComparisonKeyError(ValueError):
    """A row carries no enumerated comparison key (INV-2a: never reconstructed)."""


@dataclass(frozen=True)
class ComparisonKey:
    """The enumerated INV-2a comparison tuple (partitioned mechanically).

    Members follow ``00-INVARIANTS.md`` INV-2a verbatim; ``hw_class`` rides
    in the tuple (RT-3: frontier computed within hardware class).
    """

    suite_version: int
    instance_epoch: int
    scenario_version: int
    language: str
    harness_name: str
    harness_adapter_version: int
    harness_version: str
    sampling_mode: str
    engine_quant: str
    engine_kv_dtype: str
    engine_tp: int
    engine_pp: int
    engine_version: str
    served_context: int
    endpoint_class: str
    hw_class: str
    mock_version: str

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> ComparisonKey:
        """Read the enumerated key block a run-writer stamped onto the row.

        Refuses to reconstruct a key from scattered provenance fields — the
        writer/joiner owns the tuple (INV-2a).
        """
        raw = row.get("comparison_key")
        if not isinstance(raw, Mapping):
            raise MissingComparisonKeyError(
                "row carries no 'comparison_key' block: cells are partitioned by the "
                "enumerated INV-2a tuple, never reconstructed per-report (INV-2a)"
            )
        def _int_field(name: str) -> int:
            value = raw.get(name)
            if not isinstance(value, int) or isinstance(value, bool):
                raise MissingComparisonKeyError(f"comparison_key.{name} must be an int, got {value!r}")
            return value

        def _str_field(name: str) -> str:
            value = raw.get(name)
            if not isinstance(value, str) or not value:
                raise MissingComparisonKeyError(
                    f"comparison_key.{name} must be a non-empty string, got {value!r}"
                )
            return value

        return cls(
            suite_version=_int_field("suite_version"),
            instance_epoch=_int_field("instance_epoch"),
            scenario_version=_int_field("scenario_version"),
            language=_str_field("language"),
            harness_name=_str_field("harness_name"),
            harness_adapter_version=_int_field("harness_adapter_version"),
            harness_version=_str_field("harness_version"),
            sampling_mode=_str_field("sampling_mode"),
            engine_quant=_str_field("engine_quant"),
            engine_kv_dtype=_str_field("engine_kv_dtype"),
            engine_tp=_int_field("engine_tp"),
            engine_pp=_int_field("engine_pp"),
            engine_version=_str_field("engine_version"),
            served_context=_int_field("served_context"),
            endpoint_class=_str_field("endpoint_class"),
            hw_class=_str_field("hw_class"),
            mock_version=_str_field("mock_version"),
        )


@dataclass(frozen=True)
class Attempt:
    """Minimal scoring projection of one agentic attempt row."""

    scenario: str
    score_points: float
    passed_strict: bool
    instance_seed: int | None = None


def _attempt(row: Mapping[str, Any]) -> Attempt:
    scenario = row.get("scenario")
    points = row.get("score_points")
    strict = row.get("passed_strict")
    if not isinstance(scenario, str) or not scenario:
        raise ValueError(f"attempt row missing 'scenario': {dict(row)!r}")
    if not isinstance(points, (int, float)) or isinstance(points, bool):
        raise ValueError(f"attempt {scenario!r}: 'score_points' must be a number")
    if not isinstance(strict, bool):
        raise ValueError(f"attempt {scenario!r}: 'passed_strict' must be a boolean")
    seed = row.get("instance_seed")
    return Attempt(
        scenario=scenario,
        score_points=float(points),
        passed_strict=strict,
        instance_seed=seed if isinstance(seed, int) and not isinstance(seed, bool) else None,
    )


def acc_cell(attempts: Sequence[Attempt]) -> float:
    """``mean_over_attempts(passed_strict ? score_points : 0)`` (RT2-F2)."""
    if not attempts:
        return 0.0
    return sum(a.score_points if a.passed_strict else 0.0 for a in attempts) / len(attempts)


def strict_rate(attempts: Sequence[Attempt]) -> float:
    """Fraction of attempts with ``passed_strict`` (§7)."""
    if not attempts:
        return 0.0
    return sum(1 for a in attempts if a.passed_strict) / len(attempts)


@dataclass(frozen=True)
class FrontierCell:
    """One INV-2a-keyed bundle cell over one scenario set."""

    key: ComparisonKey
    bundle: str
    scenario_set: str
    attempts: tuple[Attempt, ...]
    acc: float = field(init=False)
    strict: float = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "acc", acc_cell(self.attempts))
        object.__setattr__(self, "strict", strict_rate(self.attempts))


def build_cell(rows: Sequence[Mapping[str, Any]], *, bundle: str) -> FrontierCell:
    """Build one cell from rows; refuse cross-key / cross-scenario_set input.

    The refusal is mechanical (INV-2a): a cell that silently spans keys or
    scenario sets is a comparability violation, not a merge candidate.
    """
    keys = {ComparisonKey.from_row(r) for r in rows}
    if len(keys) > 1:
        raise CrossKeyCellError(
            f"refusing cell '{bundle}': rows span {len(keys)} distinct INV-2a comparison keys "
            "(partition mechanically, never merge across keys)"
        )
    key = next(iter(keys))
    sets = {r.get("scenario_set") for r in rows}
    if len(sets) > 1:
        raise CrossScenarioSetError(
            f"refusing cell '{bundle}': rows span scenario_sets {sorted(str(s) for s in sets)} "
            "(one frontier per scenario_set, RT2-F4/F5)"
        )
    scenario_set = next(iter(sets))
    if not isinstance(scenario_set, str) or not scenario_set:
        raise ValueError(f"cell '{bundle}': rows must carry a non-empty 'scenario_set'")
    return FrontierCell(key=key, bundle=bundle, scenario_set=scenario_set, attempts=tuple(_attempt(r) for r in rows))


def partition_cells(rows: Sequence[Mapping[str, Any]]) -> list[FrontierCell]:
    """Group rows into cells by (comparison_key, bundle, scenario_set)."""
    groups: dict[tuple[ComparisonKey, str, str], list[Mapping[str, Any]]] = {}
    for row in rows:
        key = ComparisonKey.from_row(row)
        bundle = row.get("bundle")
        scenario_set = row.get("scenario_set")
        if not isinstance(bundle, str) or not bundle:
            raise ValueError("frontier rows must carry a non-empty 'bundle'")
        if not isinstance(scenario_set, str) or not scenario_set:
            raise ValueError("frontier rows must carry a non-empty 'scenario_set'")
        groups.setdefault((key, bundle, scenario_set), []).append(row)
    return [
        build_cell(group, bundle=bundle)
        for (key, bundle, scenario_set), group in sorted(
            groups.items(), key=lambda kv: (kv[0][1], kv[0][2])
        )
    ]


def _refuse_cross_scenario_set(cells: Sequence[FrontierCell]) -> str:
    sets = {c.scenario_set for c in cells}
    if len(sets) > 1:
        raise CrossScenarioSetError(
            f"refusing one frontier over scenario_sets {sorted(sets)}: "
            "cross-set cells are refused in one frontier (RT2-F4/F5)"
        )
    return next(iter(sets))


def _frontier_bundles(cells: Sequence[FrontierCell]) -> frozenset[str]:
    """Bundles on the points-axis frontier: acc equals the maximum.

    (Multi-axis Pareto presentation lives in the report layer; membership
    claims ride the strict-gated accuracy axis, RT2-F2.)
    """
    if not cells:
        return frozenset()
    best = max(c.acc for c in cells)
    return frozenset(c.bundle for c in cells if c.acc >= best)


def bootstrap_stability(
    cells: Sequence[FrontierCell],
    *,
    n_resamples: int = 1000,
    seed: int = 0,
) -> dict[str, float]:
    """Frontier-membership stability rate per bundle (INV-9 amendment).

    Resamples each cell's attempts with replacement (seeded RNG —
    deterministic given ``seed``), recomputes acc_cell, and reports the
    share of resamples in which each bundle stays on the frontier.
    """
    _refuse_cross_scenario_set(cells)
    rng = random.Random(seed)  # noqa: S311 — seeded statistical resampling, determinism required (INV-10), never crypto
    counts = {c.bundle: 0 for c in cells}
    if not cells:
        return {}
    for _ in range(n_resamples):
        resampled: list[FrontierCell] = []
        for cell in cells:
            attempts = tuple(cell.attempts[rng.randrange(len(cell.attempts))] for _ in cell.attempts)
            resampled.append(
                FrontierCell(key=cell.key, bundle=cell.bundle, scenario_set=cell.scenario_set, attempts=attempts)
            )
        on = _frontier_bundles(resampled)
        for bundle in on:
            counts[bundle] += 1
    return {b: counts[b] / n_resamples for b in counts}


@dataclass(frozen=True)
class FrontierMembership:
    """One bundle's membership verdict — a stability rate, never a flag alone."""

    bundle: str
    scenario_set: str
    acc_cell: float
    strict_rate: float
    stability_rate: float
    on_frontier: bool
    corner: str | None
    reason: str


def frontier_membership(
    cells: Sequence[FrontierCell],
    *,
    n_resamples: int = 1000,
    seed: int = 0,
    min_stability: float = FRONTIER_MIN_STABILITY,
) -> dict[str, FrontierMembership]:
    """Membership per bundle: strict_rate floor AND bootstrap stability (RT3-F1).

    - ``strict_rate < 0.5`` refuses membership even when acc_cell is max
      (the strict-rate floor is tested born-red);
    - ``acc_cell <= 0`` refuses membership (pure-refusal corner) while the
      bundle's ``strict_rate`` is still reported — the corner is stated in
      report headers, never hidden.
    """
    _refuse_cross_scenario_set(cells)
    stability = bootstrap_stability(cells, n_resamples=n_resamples, seed=seed)
    out: dict[str, FrontierMembership] = {}
    for cell in cells:
        rate = stability.get(cell.bundle, 0.0)
        corner: str | None = None
        on = False
        reason: str
        if cell.acc <= 0.0:
            corner = "pure-refusal"
            reason = (
                f"{ACC_CELL_FORMULA} evaluates to 0 (pure-refusal corner): refused membership "
                "on the points axis; strict_rate still reported (RT3-F1)"
            )
        elif cell.strict < FRONTIER_MIN_STRICT_RATE:
            reason = (
                f"strict_rate {cell.strict:.2f} < {FRONTIER_MIN_STRICT_RATE} membership floor "
                "(RT3-F1)"
            )
        elif rate < min_stability:
            reason = f"bootstrap stability {rate:.2f} < {min_stability} floor"
        else:
            on = True
            reason = (
                f"member: strict_rate {cell.strict:.2f} >= floor, stability {rate:.2f} >= "
                f"{min_stability} (share of resamples on frontier)"
            )
        out[cell.bundle] = FrontierMembership(
            bundle=cell.bundle,
            scenario_set=cell.scenario_set,
            acc_cell=cell.acc,
            strict_rate=cell.strict,
            stability_rate=rate,
            on_frontier=on,
            corner=corner,
            reason=reason,
        )
    return out
