"""Headers + report-wiring tests: every formula stated, corner documented.

The report builder must render the scoring formulas verbatim (RT2-F2/F3/
F7/F9/F14, RT3-F1/F3) — including the pure-refusal corner note.
"""

from pathlib import Path

from aibench.results.report import build_report
from aibench.results.writer import ResultsWriter, build_manifest
from aibench.scoring.headers import (
    ACC_CELL_FORMULA,
    CLAIM_LADDER_FORMULA,
    EFF_TOKENS_FORMULA,
    FAMILY_AGGREGATE_FORMULA,
    FRONTIER_MEMBERSHIP_FORMULA,
    POOLED_DISPERSION_FORMULA,
    SCORING_HEADER_LINES,
    WEIGHTS_POLICY_FORMULA,
)


def test_header_lines_state_every_formula():
    joined = "\n".join(SCORING_HEADER_LINES)
    assert ACC_CELL_FORMULA in joined
    assert EFF_TOKENS_FORMULA in joined
    assert FAMILY_AGGREGATE_FORMULA in joined
    assert CLAIM_LADDER_FORMULA in joined
    assert FRONTIER_MEMBERSHIP_FORMULA in joined
    assert POOLED_DISPERSION_FORMULA in joined
    assert WEIGHTS_POLICY_FORMULA in joined


def test_header_documents_pure_refusal_corner_and_small_n():
    joined = "\n".join(SCORING_HEADER_LINES)
    assert "pure-refusal" in joined  # RT3-F1 corner documented
    assert "indicative-small-n" in joined  # RT3-F3 regime
    assert "n_scenarios" in joined  # RT2-F9 common-set header
    assert "opaque" in joined  # RT2-F7 reasoning opacity
    assert "strict_rate" in joined and "0.5" in joined  # RT3-F1 floor


def test_report_renders_scoring_formulas_section(tmp_path: Path):
    manifest = build_manifest(
        run_name="scoring",
        config_echo={},
        code_hash="test",
        suite={"name": "core", "version": 1, "birth_date": "2026-12-05", "scenario_versions": {}},
        model={"name": "qwen"},
        engine={"name": "vllm"},
        endpoint={"base_url": "http://localhost/v1", "class": "lan-direct"},
        sampling={"mode": "pinned"},
        hardware={"source": "auto"},
        harness={"name": "inproc"},
        started_at="2026-12-05T00:00:00Z",
    )
    writer = ResultsWriter(tmp_path, "scoring", manifest=manifest)
    writer.write_agentic_row(
        {
            "scenario": "s1",
            "scenario_version": 1,
            "language": "en",
            "harness": "inproc",
            "attempt": "a1",
            "instance_seed": 1,
            "started_at": "2026-12-05T00:00:00Z",
            "finished_at": "2026-12-05T00:01:00Z",
            "passed_strict": True,
            "score_points": 10.0,
            "cost": {"wall_s": 1.0, "prompt_tokens": 1, "completion_tokens": 1, "cached_tokens": 0},
            "checks": [{"name": "c", "weight": 1.0, "critical": True, "kind": "positive", "passed": True}],
        }
    )
    report = build_report([writer.dir])
    assert "## Scoring formulas" in report
    assert ACC_CELL_FORMULA in report
    assert "eff_tokens" in report and "lambda*cached_tokens" in report
    assert "pure-refusal" in report
    assert "indicative-small-n" in report
    assert "n_scenarios" in report
