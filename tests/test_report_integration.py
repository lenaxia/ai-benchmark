"""Report-builder x scoring-layer integration tests (P9).

Covers the P9 acceptance surfaces: per-family tables (median-of-medians +
dispersion + n_scenarios), frontier rendered only within hw_class and only
past the strict_rate floor (violating cells excluded, visible), claim-class
labels on every comparative row (unlabeled output rejected), harness
columns with skipped(reason) rows, RT3-F5 seed pairing, and the
formula-stating headers.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from aibench.results.report import (
    CLAIM_LABELS,
    UnlabeledComparativeRowError,
    _assert_comparative_rows_labeled,
    build_report,
    load_seed_manifest,
)

SUITE = {
    "name": "standard",
    "version": 1,
    "birth_date": "2026-12-05",
    "instance_epoch": 1,
    "mock_version": "llmsafespaces-mock-1",
}
HARNESS = {"name": "inproc", "adapter_version": 1, "version": "loop-1.0"}
ENGINE = {"quant": "awq", "kv_dtype": "fp8", "tp": 2, "pp": 1, "version": "0.27.1", "served_context": 262144}
HW = {"source": "auto", "hw_class": "gpu-ada"}
SAMPLING = {"mode": "pinned", "seed": 7, "temperature": 0.0, "top_p": 1.0}


def make_manifest(bundle_model: str, run_name: str, harness: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "run_id": run_name,
        "run_name": run_name,
        "suite": dict(SUITE),
        "model": {"name": bundle_model, "variant": None, "tokenizer": "tok"},
        "harness": dict(harness or HARNESS),
        "engine": dict(ENGINE),
        "endpoint": {"class": "lan-direct", "relay": False},
        "sampling": dict(SAMPLING),
        "hardware": dict(HW),
        "started_at": "2026-12-05T09:00:00+00:00",
        "finished_at": "2026-12-05T09:10:00+00:00",
        "data_pins": [],
        "provenance_gaps": [],
    }


def comparison_key() -> dict[str, Any]:
    return {
        "suite_version": 1,
        "instance_epoch": 1,
        "scenario_version": 1,
        "language": "en",
        "harness_name": "inproc",
        "harness_adapter_version": 1,
        "harness_version": "loop-1.0",
        "sampling_mode": "pinned",
        "engine_quant": "awq",
        "engine_kv_dtype": "fp8",
        "engine_tp": 2,
        "engine_pp": 1,
        "engine_version": "0.27.1",
        "served_context": 262144,
        "endpoint_class": "lan-direct",
        "hw_class": "gpu-ada",
        "mock_version": "llmsafespaces-mock-1",
    }


def attempt_row(
    scenario: str,
    family: str,
    bundle: str,
    score: float,
    strict: bool,
    *,
    seed: int = 0,
    language: str = "en",
    skipped_reason: str | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "schema_version": 1,
        "scenario": scenario,
        "scenario_version": 1,
        "language": language,
        "family": family,
        "bundle": bundle,
        "scenario_set": "standard",
        "comparison_key": comparison_key(),
        "instance_seed": seed,
        "score_points": score,
        "passed_strict": strict,
    }
    if skipped_reason is not None:
        row.update({"status": "skipped", "score": None, "reason": skipped_reason})
    return row


def write_results_dir(
    root: Path,
    run_name: str,
    bundle: str,
    rows: list[dict[str, Any]],
    seeds: list[dict[str, Any]],
    *,
    harness: dict[str, Any] | None = None,
) -> Path:
    d = root / run_name
    d.mkdir(parents=True)
    (d / "manifest.json").write_text(json.dumps(make_manifest(bundle, run_name, harness)))
    (d / "agentic.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (d / "seeds.json").write_text(json.dumps({"instances": seeds}))
    return d


def default_rows(bundle: str, *, beta: bool = False) -> list[dict[str, Any]]:
    """Rows for one dir. ``beta`` makes the floor-violating competitor:
    raw scores are high (90) but strict passes land on 5/12 attempts of
    every scenario -> bundle strict_rate 15/36 = 0.42 < the 0.5 membership
    floor (RT3-F1), while alpha is strict everywhere."""
    rows: list[dict[str, Any]] = []
    for i in range(12):
        score = 90.0 if beta else 60.0
        strict = (i < 5) if beta else True
        rows.append(attempt_row("plain-bugfix-median", "coding", bundle, score, strict, seed=i))
    # multilingual row, n=12
    for i in range(12):
        strict = (i < 5) if beta else True
        rows.append(
            attempt_row("zh-bugfix-hant", "multilingual", bundle, 40.0, strict, seed=100 + i, language="zh-Hant")
        )
    # assistant family, n=12
    for i in range(12):
        strict = (i < 5) if beta else True
        rows.append(attempt_row("asst-message-triage", "assistant", bundle, 70.0, strict, seed=200 + i))
    return rows


def default_seeds(scenarios: list[str]) -> list[dict[str, Any]]:
    seeds = []
    for s in scenarios:
        for i in range(12):
            seeds.append({"scenario": s, "attempt": f"{s}-a{i}", "instance_seed": i})
    return seeds


def two_dirs(tmp_path: Path, *, beta_floor_violation: bool = True) -> list[Path]:
    """alpha (on-frontier) + beta (floor-violating when beta_floor_violation)."""
    scenarios = ["plain-bugfix-median", "zh-bugfix-hant", "asst-message-triage"]
    alpha_rows = default_rows("model-alpha")
    beta_rows = default_rows("model-beta", beta=beta_floor_violation)
    d1 = write_results_dir(tmp_path, "run-alpha", "model-alpha", alpha_rows, default_seeds(scenarios))
    d2 = write_results_dir(tmp_path, "run-beta", "model-beta", beta_rows, default_seeds(scenarios))
    return [d1, d2]


# -- headers state the formulas --------------------------------------------------


def test_report_headers_state_acc_and_efficiency_formulas(tmp_path: Path) -> None:
    from aibench.scoring.headers import ACC_CELL_FORMULA, EFF_TOKENS_FORMULA, FRONTIER_MEMBERSHIP_FORMULA

    report = build_report(two_dirs(tmp_path))
    assert ACC_CELL_FORMULA in report
    assert EFF_TOKENS_FORMULA in report
    assert FRONTIER_MEMBERSHIP_FORMULA in report
    # headers come BEFORE the tables they govern
    assert report.index("## Scoring formulas") < report.index("## Frontier")


# -- family tables: median-of-medians + dispersion + n_scenarios ------------------


def test_family_aggregate_table_renders_median_iqr_and_n_scenarios(tmp_path: Path) -> None:
    report = build_report(two_dirs(tmp_path))
    assert "## Family aggregates" in report
    assert "n_scenarios" in report
    # cross-harness table: common eligible set, per-harness columns
    assert "common eligible set" in report
    # coding: alpha median 60.0; beta raw-points median 90.0 (its floor
    # violation shows at the frontier, not by hiding its points)
    assert "| coding | 1, 60.0 [0.0] | 1, 90.0 [0.0] |" in report
    assert "| multilingual | 1, 40.0 [0.0] | 1, 40.0 [0.0] |" in report
    assert "| assistant | 1, 70.0 [0.0] | 1, 70.0 [0.0] |" in report

def test_family_table_single_dir_descriptive(tmp_path: Path) -> None:
    scenarios = ["plain-bugfix-median"]
    d1 = write_results_dir(tmp_path, "run-alpha", "model-alpha", default_rows("model-alpha"), default_seeds(scenarios))
    report = build_report([d1])
    assert "| coding | 1 | 60.0 [0.0] | descriptive |" in report
    assert "| multilingual | 1 | 40.0 [0.0] | descriptive |" in report


# -- frontier: per hw_class, strict floor, excluded violating cells ----------------


def test_frontier_per_hw_class_with_strict_floor(tmp_path: Path) -> None:
    report = build_report(two_dirs(tmp_path))
    assert "## Frontier (per hw_class)" in report
    assert "hw_class `gpu-ada`" in report
    # beta: raw points 90 but strict-gated acc_cell 27.8 AND bundle
    # strict_rate 15/36 = 0.42 < 0.5 floor -> refused with the floor reason
    assert "| model-alpha | 56.7 | 1.00 | 1.00 | yes" in report
    assert "| model-beta | 27.8 | 0.42" in report
    assert "membership floor" in report
    assert "| no |" in report


def test_frontier_partitions_by_hw_class(tmp_path: Path) -> None:
    """A bundle in a DIFFERENT hw_class never renders in the gpu-ada frontier."""
    d1, d2 = two_dirs(tmp_path, beta_floor_violation=False)
    # third dir: same model family, other hardware class
    rows = default_rows("model-gamma")
    for row in rows:
        row["comparison_key"]["hw_class"] = "cpu"
        row["scenario_set"] = "standard"
    d3 = write_results_dir(tmp_path, "run-gamma", "model-gamma", rows, default_seeds(["plain-bugfix-median"]))
    report = build_report([d1, d2, d3])
    assert "hw_class `gpu-ada`" in report
    assert "hw_class `cpu`" in report
    gamma_line = [line for line in report.splitlines() if line.startswith("| model-gamma ")]
    assert gamma_line, "gamma renders its own hw_class section"
    gpu_section = report.split("hw_class `gpu-ada`")[1].split("###")[0]
    assert "model-gamma" not in gpu_section


# -- claim-class labels on every comparative row -----------------------------------


def test_every_comparative_row_carries_claim_label(tmp_path: Path) -> None:
    report = build_report(two_dirs(tmp_path))
    for section in ("## Agentic", "## Family aggregates", "## Harness comparison", "## Frontier"):
        block = report.split(section)[1].split("\n## ")[0]
        data_rows = [
            line
            for line in block.splitlines()
            if line.startswith("|")
            and "---" not in line
            and not line.startswith(("| scenario", "| family", "| bundle", "| workload"))
        ]
        assert data_rows, section
        for line in data_rows:
            assert any(tok in line for tok in CLAIM_LABELS), f"{section}: unlabeled row {line!r}"


def test_unlabeled_comparative_row_is_rejected() -> None:
    with pytest.raises(UnlabeledComparativeRowError):
        _assert_comparative_rows_labeled(
            [
                "| scenario | score | claim |",
                "|---|---|---|",
                "| plain-bugfix-median | 60.0 | comparative |",
                "| zh-bugfix-hant | 40.0 | (unlabeled) |",
            ]
        )


def test_claim_ladder_rungs_by_n(tmp_path: Path) -> None:
    """n >= 10 renders comparative; n < 10 renders indicative (RT2-F3)."""
    rows_hi = [attempt_row("plain-bugfix-median", "coding", "model-alpha", 60.0, True, seed=i) for i in range(12)]
    rows_lo = [attempt_row("plain-bugfix-median", "coding", "model-alpha", 60.0, True, seed=i) for i in range(3)]
    d1 = write_results_dir(tmp_path, "run-hi", "model-alpha", rows_hi, default_seeds(["plain-bugfix-median"]))
    d2 = write_results_dir(tmp_path, "run-lo", "model-alpha", rows_lo, default_seeds(["plain-bugfix-median"]))
    report = build_report([d1, d2])
    agentic = report.split("## Agentic")[1].split("## ")[0]
    assert "| plain-bugfix-median" in agentic
    assert "comparative" in agentic and "indicative" in agentic


# -- harness columns with skipped(reason) rows --------------------------------------


def test_harness_columns_render_skipped_reason(tmp_path: Path) -> None:
    d1, d2 = two_dirs(tmp_path)
    aider_harness = {"name": "aider", "adapter_version": 1, "version": "aider-0.9"}
    skip_reason = "scenario requires tool-observable; adapter lacks capability tool_observable"
    board_skip = attempt_row(
        "board-walk-to-review", "board-operate", "model-alpha", 0.0, False, skipped_reason=skip_reason
    )
    coding_ok = [attempt_row("plain-bugfix-median", "coding", "model-alpha", 50.0, True, seed=i) for i in range(8)]
    d3 = write_results_dir(tmp_path, "run-aider", "model-alpha", [board_skip, *coding_ok], [], harness=aider_harness)
    report = build_report([d1, d2, d3])
    assert "## Harness comparison" in report
    assert "skipped(scenario requires tool-observable" in report
    assert "never zeros" in report


# -- RT3-F5 seed pairing gates ordinal claims ----------------------------------------


def test_pairing_section_and_ordinal_claims(tmp_path: Path) -> None:
    d1, d2 = two_dirs(tmp_path, beta_floor_violation=False)
    report = build_report([d1, d2])
    assert "## Seed pairing (RT3-F5)" in report
    assert "| plain-bugfix-median | yes |" in report
    assert "## Family ordinal claims" in report
    # n_pairs=1 per family < every floor -> indicative, never comparative
    assert "indicative" in report.split("## Family ordinal claims")[1].split("## ")[0]
    assert "**comparative**" not in report.split("## Family ordinal claims")[1].split("## ")[0]


def test_unequal_seed_multisets_pair_no(tmp_path: Path) -> None:
    scenarios = ["plain-bugfix-median"]
    d1 = write_results_dir(tmp_path, "run-alpha", "model-alpha", default_rows("model-alpha"), default_seeds(scenarios))
    shifted = [{"scenario": s, "attempt": f"{s}-a{i}", "instance_seed": i + 50} for s in scenarios for i in range(12)]
    beta_rows = [r for r in default_rows("model-beta") if r["bundle"] == "model-beta"]
    d2 = write_results_dir(tmp_path, "run-beta", "model-beta", beta_rows, shifted)
    report = build_report([d1, d2])
    assert "| plain-bugfix-median | no (seed multiset differs — excluded from ordinal claims) |" in report
    claims = report.split("## Family ordinal claims")[1].split("## ")[0]
    assert "_no licenseable family pairs" in claims


def test_load_seed_manifest_multisets(tmp_path: Path) -> None:
    d = tmp_path / "r"
    d.mkdir()
    seeds = [{"scenario": "s", "instance_seed": 3}, {"scenario": "s", "instance_seed": 1}]
    (d / "seeds.json").write_text(json.dumps({"instances": seeds}))
    assert load_seed_manifest(d) == {"s": [3, 1]}
    assert load_seed_manifest(tmp_path / "absent") == {}


# -- version safety still holds (R24/INV-2) -------------------------------------------


def test_mixed_suite_versions_refused(tmp_path: Path) -> None:
    from aibench.results.report import MixedSuiteVersionsError

    d1, d2 = two_dirs(tmp_path)
    m = json.loads((d2 / "manifest.json").read_text())
    m["suite"]["version"] = 2
    (d2 / "manifest.json").write_text(json.dumps(m))
    with pytest.raises(MixedSuiteVersionsError):
        build_report([d1, d2])
