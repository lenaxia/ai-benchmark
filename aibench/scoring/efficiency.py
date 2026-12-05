"""Efficiency scoring (R13/RT2-F7/RT2-F14): honest denominators, gated cells.

Rules:

- ``eff_tokens = prompt + completion + reasoning_reported − λ·cached`` with
  λ recorded on the cell (default ``DEFAULT_LAMBDA_CACHED = 0.1``) — the
  denominator is defined, not implied;
- models that do not report reasoning tokens are labeled
  ``reasoning: opaque`` and are EXCLUDED from cross-model efficiency
  comparisons (their denominators are structurally smaller);
- efficiency cells are computed over strict passes only
  (``passed_strict``, RT-7) and are suppressed below ``n_eff >= 3``
  post-filter, labeled ``efficiency among strict passes`` (RT2-F14).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from aibench.scoring.headers import DEFAULT_LAMBDA_CACHED, MIN_EFF_CELL_N

ReasoningVisibility = Literal["reported", "opaque"]

EFFICIENCY_CELL_LABEL = "efficiency among strict passes"
OPAQUE_REASONING_LABEL = "reasoning: opaque"


class OpaqueReasoningError(ValueError):
    """A cross-model efficiency claim was attempted over opaque-reasoning models."""


@dataclass(frozen=True)
class UsageRow:
    """Token usage projection of one attempt (R13 cost vector)."""

    model: str
    score_points: float
    passed_strict: bool
    wall_s: float
    prompt_tokens: int
    completion_tokens: int
    reasoning_tokens: int | None
    cached_tokens: int


def _int(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def usage_row(row: Mapping[str, Any]) -> UsageRow:
    """Build a usage projection from an agentic row's ``cost`` block."""
    model = row.get("model")
    if not isinstance(model, str) or not model:
        raise ValueError("efficiency rows must carry a non-empty 'model'")
    cost = row.get("cost")
    if not isinstance(cost, Mapping):
        raise ValueError(f"attempt {model!r}: missing 'cost' block (R13)")
    points = row.get("score_points")
    strict = row.get("passed_strict")
    wall = cost.get("wall_s")
    if not isinstance(points, (int, float)) or isinstance(points, bool):
        raise ValueError(f"attempt {model!r}: 'score_points' must be a number")
    if not isinstance(strict, bool):
        raise ValueError(f"attempt {model!r}: 'passed_strict' must be a boolean")
    if not isinstance(wall, (int, float)) or isinstance(wall, bool):
        raise ValueError(f"attempt {model!r}: cost.wall_s must be a number")
    prompt = _int(cost.get("prompt_tokens"))
    completion = _int(cost.get("completion_tokens"))
    if prompt is None or completion is None:
        raise ValueError(f"attempt {model!r}: cost must carry prompt/completion token counts")
    return UsageRow(
        model=model,
        score_points=float(points),
        passed_strict=strict,
        wall_s=float(wall),
        prompt_tokens=prompt,
        completion_tokens=completion,
        reasoning_tokens=_int(cost.get("reasoning_tokens")),
        cached_tokens=_int(cost.get("cached_tokens")) or 0,
    )


def reasoning_visibility(row: UsageRow) -> ReasoningVisibility:
    """``reported`` when reasoning tokens are on the row, else ``opaque``."""
    return "reported" if row.reasoning_tokens is not None else "opaque"


def eff_tokens(row: UsageRow, lam: float = DEFAULT_LAMBDA_CACHED) -> float:
    """``prompt + completion + reasoning_reported − λ·cached`` (RT2-F7).

    For opaque-reasoning rows the reported term is 0 — the value stays
    computable but the row is cross-model-ineligible (see
    ``cross_model_efficiency_table``).
    """
    reasoning = row.reasoning_tokens or 0
    return float(row.prompt_tokens + row.completion_tokens + reasoning) - lam * float(row.cached_tokens)


@dataclass(frozen=True)
class EfficiencyCell:
    """One model's efficiency over its strict passes (RT-7/RT2-F14)."""

    model: str
    n_eff: int
    lam: float
    eff_tokens_mean: float
    points_per_1k_tokens: float
    points_per_hour: float
    reasoning: ReasoningVisibility
    label: str = EFFICIENCY_CELL_LABEL


def efficiency_cell(
    rows: Sequence[UsageRow],
    *,
    lam: float = DEFAULT_LAMBDA_CACHED,
    min_n_eff: int = MIN_EFF_CELL_N,
) -> EfficiencyCell | None:
    """One model's efficiency cell over strict passes; None when suppressed.

    n_eff counts strict passes (post the strict-pass filter, RT-7/RT2-F14:
    suppression below n_eff >= 3). A model with ANY missing-reasoning-token
    row is ``opaque`` — its denominator is structurally incomplete, so
    conservative visibility; opaque cells still render (within-model,
    labeled) but are cross-model-ineligible.
    """
    if not rows:
        return None
    model = rows[0].model
    strict = [r for r in rows if r.passed_strict and r.model == model]
    if len(strict) < min_n_eff:
        return None
    opaque = any(r.reasoning_tokens is None for r in strict)
    tokens = [eff_tokens(r, lam) for r in strict]
    points = [r.score_points for r in strict]
    mean_tokens = sum(tokens) / len(tokens)
    mean_points = sum(points) / len(points)
    mean_wall = sum(r.wall_s for r in strict) / len(strict)
    if mean_tokens <= 0:
        raise ValueError(f"model {model!r}: eff_tokens mean must be positive")
    return EfficiencyCell(
        model=model,
        n_eff=len(strict),
        lam=lam,
        eff_tokens_mean=mean_tokens,
        points_per_1k_tokens=mean_points / mean_tokens * 1000.0,
        points_per_hour=mean_points / (mean_wall / 3600.0) if mean_wall > 0 else 0.0,
        reasoning="opaque" if opaque else "reported",
    )


def cross_model_efficiency_table(
    cells: Sequence[EfficiencyCell],
) -> tuple[list[EfficiencyCell], list[str]]:
    """Filter cells to cross-model-eligible (reasoning-reported) models.

    Returns ``(eligible, excluded)`` where ``excluded`` names each dropped
    model with its reason — opaque-reasoning models never enter a
    cross-model efficiency claim (RT2-F7).
    """
    eligible: list[EfficiencyCell] = []
    excluded: list[str] = []
    for cell in cells:
        if cell.reasoning == "opaque":
            excluded.append(f"{cell.model}: {OPAQUE_REASONING_LABEL} — excluded from cross-model efficiency (RT2-F7)")
        else:
            eligible.append(cell)
    return eligible, excluded
