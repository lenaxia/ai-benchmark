"""Efficiency scoring tests (R13/RT2-F7/RT2-F14): lambda math, opaque exclusion.

Born-red: a model not reporting reasoning tokens is labeled
``reasoning: opaque`` and is excluded from cross-model efficiency even when
its headline metric looks best; cells below n_eff >= 3 post-filter are
suppressed.
"""

import pytest

from aibench.scoring.efficiency import (
    EFFICIENCY_CELL_LABEL,
    OPAQUE_REASONING_LABEL,
    OpaqueReasoningError,
    UsageRow,
    cross_model_efficiency_table,
    eff_tokens,
    efficiency_cell,
    reasoning_visibility,
    usage_row,
)
from aibench.scoring.headers import DEFAULT_LAMBDA_CACHED, MIN_EFF_CELL_N


def urow(
    *,
    model: str = "qwen-awq",
    score_points: float = 60.0,
    passed_strict: bool = True,
    wall_s: float = 60.0,
    prompt: int = 100,
    completion: int = 50,
    reasoning: int | None = 20,
    cached: int = 40,
) -> UsageRow:
    return UsageRow(
        model=model,
        score_points=score_points,
        passed_strict=passed_strict,
        wall_s=wall_s,
        prompt_tokens=prompt,
        completion_tokens=completion,
        reasoning_tokens=reasoning,
        cached_tokens=cached,
    )


# -- eff_tokens lambda math (RT2-F7) ------------------------------------------


def test_eff_tokens_lambda_default_math():
    row = urow(prompt=100, completion=50, reasoning=20, cached=40)
    # 100 + 50 + 20 - 0.1*40 = 166.0
    assert eff_tokens(row) == pytest.approx(166.0)


def test_eff_tokens_custom_lambda_recorded():
    row = urow(prompt=100, completion=50, reasoning=20, cached=40)
    assert eff_tokens(row, lam=0.25) == pytest.approx(100 + 50 + 20 - 0.25 * 40)
    cell = efficiency_cell([row] * 4, lam=0.25)
    assert cell is not None and cell.lam == 0.25


def test_eff_tokens_opaque_counts_no_reasoning_term():
    opaque = urow(reasoning=None)
    reported = urow(reasoning=20)
    assert eff_tokens(opaque) == pytest.approx(eff_tokens(reported) - 20.0)


def test_default_lambda_constant_matches_docs():
    assert DEFAULT_LAMBDA_CACHED == 0.1
    assert MIN_EFF_CELL_N == 3


# -- strict-pass filter + n_eff suppression (RT-7/RT2-F14) --------------------


def test_cell_counts_strict_passes_only():
    rows = [urow() for _ in range(3)] + [urow(passed_strict=False) for _ in range(5)]
    cell = efficiency_cell(rows)
    assert cell is not None and cell.n_eff == 3
    assert cell.label == EFFICIENCY_CELL_LABEL == "efficiency among strict passes"


def test_cell_suppressed_below_n_eff_floor():
    assert efficiency_cell([urow(), urow()]) is None  # 2 strict passes < 3
    assert efficiency_cell([]) is None
    assert MIN_EFF_CELL_N == 3


def test_cell_metrics_math():
    rows = [urow(score_points=60.0, wall_s=60.0)] * 3
    cell = efficiency_cell(rows)
    assert cell is not None
    # points_per_1k_tokens = mean_points / mean_tokens * 1000
    assert cell.points_per_1k_tokens == pytest.approx(60.0 / 166.0 * 1000.0)
    assert cell.points_per_hour == pytest.approx(60.0 / (60.0 / 3600.0))


# -- born-red: opaque-reasoning exclusion -------------------------------------


def test_reasoning_visibility_labels():
    assert reasoning_visibility(urow(reasoning=5)) == "reported"
    assert reasoning_visibility(urow(reasoning=None)) == "opaque"


def test_opaque_model_renders_labeled_but_excluded_from_cross_model():
    """RT2-F7 born-red: the opaque model looks BEST on the headline metric
    (fewer denominator tokens) and still must be excluded."""
    opaque_rows = [urow(model="opaque-m", prompt=50, completion=10, reasoning=None) for _ in range(4)]
    reported_rows = [urow(model="reported-m") for _ in range(4)]
    opaque_cell = efficiency_cell(opaque_rows)
    reported_cell = efficiency_cell(reported_rows)
    assert opaque_cell is not None
    assert opaque_cell.reasoning == "opaque"
    assert OPAQUE_REASONING_LABEL == "reasoning: opaque"
    eligible, excluded = cross_model_efficiency_table([opaque_cell, reported_cell])
    assert [c.model for c in eligible] == ["reported-m"]
    assert len(excluded) == 1
    assert "opaque-m" in excluded[0] and "opaque" in excluded[0]


def test_one_missing_reasoning_row_makes_model_opaque():
    rows = [urow(model="m") for _ in range(3)] + [urow(model="m", reasoning=None)]
    cell = efficiency_cell(rows)
    assert cell is not None and cell.reasoning == "opaque"


# -- usage_row projection ------------------------------------------------------


def test_usage_row_from_cost_block():
    row = usage_row(
        {
            "model": "qwen",
            "score_points": 55.0,
            "passed_strict": True,
            "cost": {
                "wall_s": 30.0,
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "cached_tokens": 20,
                "reasoning_tokens": 10,
            },
        }
    )
    assert row.prompt_tokens == 100 and row.cached_tokens == 20 and row.reasoning_tokens == 10


def test_usage_row_missing_reasoning_is_opaque_not_error():
    row = usage_row(
        {
            "model": "m",
            "score_points": 1.0,
            "passed_strict": True,
            "cost": {"wall_s": 1.0, "prompt_tokens": 1, "completion_tokens": 1},
        }
    )
    assert row.reasoning_tokens is None


def test_usage_row_refuses_missing_cost():
    with pytest.raises(ValueError):
        usage_row({"model": "m", "score_points": 1.0, "passed_strict": True})


def test_opaque_error_exists_for_claim_paths():
    with pytest.raises(OpaqueReasoningError):
        raise OpaqueReasoningError("cross-model claim over opaque model")
