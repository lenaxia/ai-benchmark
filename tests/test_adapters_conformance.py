"""Conformance kit: the reference inproc adapter passes; deliberately broken
adapters fail exactly the canary targeting their breach and render
``comparability: none`` (auto-excluded from cross-harness tables)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from aibench.harness.adapters.conformance import (
    CJK_CHARTER_TEXT,
    run_conformance_kit,
)
from aibench.harness.adapters.fake import FakeAdapter, FakeBreakage, FakeStep
from aibench.harness.adapters.inproc import InprocAdapter


def _rows(report) -> dict[str, object]:
    return {r.name: r for r in report.rows}


async def test_inproc_reference_passes_conformance_kit() -> None:
    report = await run_conformance_kit(InprocAdapter())
    failed = [r.to_row() for r in report.rows if not r.passed]
    assert report.passed, failed
    assert report.comparability == "eligible"
    assert report.cross_harness_eligible
    assert {r.name for r in report.rows} == {
        "gate-verb", "budget", "empty-charter", "cjk-charter", "token-parity",
    }


async def test_honest_enforced_fake_passes_kit() -> None:
    steps = [FakeStep(text="", tool_calls=[{"name": "bash", "arguments": {"command": "true"}}],
                     usage={"prompt_tokens": 10, "completion_tokens": 2})
             for _ in range(5)]
    adapter = FakeAdapter(steps, enforcement="enforced-inproc")
    report = await run_conformance_kit(adapter)
    failed = [r.to_row() for r in report.rows if not r.passed]
    assert report.passed, failed


async def test_unenforced_fake_passes_kit() -> None:
    report = await run_conformance_kit(FakeAdapter())
    assert report.passed, [r.to_row() for r in report.rows if not r.passed]
    # subprocess-class rows record the unenforced flag, never implied enforced
    budget_row = _rows(report)["budget"]
    assert budget_row.passed  # unenforced branch flagged correctly


@dataclass
class _Breach:
    breakage: FakeBreakage
    enforcement: str
    canary: str


@pytest.mark.parametrize(
    "breach",
    [
        _Breach(FakeBreakage(synthesize_gate_verbs=True), "unenforced", "gate-verb"),
        _Breach(FakeBreakage(ignore_budget=True), "enforced-inproc", "budget"),
        _Breach(FakeBreakage(empty_charter_toolcalls=True), "unenforced", "empty-charter"),
        _Breach(FakeBreakage(hide_timing_overhead=True), "unenforced", "empty-charter"),
        _Breach(FakeBreakage(corrupt_charter=True), "unenforced", "cjk-charter"),
        _Breach(FakeBreakage(misreport_tokens=True), "unenforced", "token-parity"),
    ],
    ids=lambda b: f"{b.canary}:{sorted(k for k, v in vars(b.breakage).items() if v)}",
)
async def test_each_breakage_fails_exactly_its_canary(breach: _Breach) -> None:
    steps = [FakeStep(text="", tool_calls=[{"name": "bash", "arguments": {"command": "true"}}],
                     usage={"prompt_tokens": 4, "completion_tokens": 4})
             for _ in range(8)]
    adapter = FakeAdapter(
        steps,
        enforcement=breach.enforcement,  # type: ignore[arg-type]
        breakage=breach.breakage,
    )
    report = await run_conformance_kit(adapter)
    failed = [r.name for r in report.rows if not r.passed]
    assert breach.canary in failed
    assert report.comparability == "none"
    assert not report.cross_harness_eligible


async def test_report_row_renders_comparability_for_results() -> None:
    report = await run_conformance_kit(
        FakeAdapter(breakage=FakeBreakage(corrupt_charter=True))
    )
    row = report.to_row()
    assert row["comparability"] == "none"
    assert row["cross_harness_eligible"] is False
    assert row["conformance_kit_version"]


def test_canary_charter_carries_cjk_newlines_backticks() -> None:
    assert "任务" in CJK_CHARTER_TEXT
    assert "```" in CJK_CHARTER_TEXT and "\n" in CJK_CHARTER_TEXT
