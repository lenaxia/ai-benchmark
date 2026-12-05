"""Eligibility matrix: scenario requires x adapter capabilities —
skipped(reason) rows never zeros; the matrix is versioned so support
changes are loud. Also proves the B5/B7 subagents skip end-to-end."""

from __future__ import annotations

from pathlib import Path

from aibench.harness.adapters.base import AdapterCapabilities, Charter
from aibench.harness.adapters.eligibility import (
    ELIGIBILITY_MATRIX_VERSION,
    check_eligibility,
    render_matrix,
    requires_of,
    skipped_row,
)
from aibench.harness.adapters.fake import FakeAdapter
from aibench.harness.adapters.inproc import InprocAdapter
from aibench.scenarios.board_scenarios import (
    board_fanout,
    board_session_orchestrate,
)
from aibench.scenarios.plain_scenarios import PLAIN_SCENARIOS


def _caps(**kw: bool | frozenset[str]) -> AdapterCapabilities:
    base = dict(
        subagents=True, network=False, git=True, tool_observable=True,
        container_runtime=False, tools=frozenset({"bash", "read"}),
    )
    base.update(kw)
    return AdapterCapabilities(**base)  # type: ignore[arg-type]


def test_b5_b7_require_subagents() -> None:
    assert "subagents" in board_session_orchestrate.requires
    assert "subagents" in board_fanout.requires


def test_b5_b7_skipped_under_adapter_without_subagents() -> None:
    aiderish = _caps(subagents=False)
    for scenario in (board_session_orchestrate, board_fanout):
        elig = check_eligibility(scenario, aiderish)
        assert elig.skipped
        assert "subagents" in (elig.reason or "")
        row = skipped_row(scenario, "aider", elig)
        assert row["status"] == "skipped"
        # a skip is NOT a zero: score/passed are None and the reason rides
        assert row["score"] is None and row["passed"] is None
        assert row["reason"] == elig.reason


def test_eligible_pairing_passes_all_gates() -> None:
    caps = _caps(tools=frozenset({"bash", "read", "session_create", "session_read"}))
    elig = check_eligibility(board_session_orchestrate, caps)
    assert elig.eligible and elig.reason is None


def test_tool_pin_gap_skips_with_reason() -> None:
    adapter_without_sessions = _caps(tools=frozenset({"bash"}))
    elig = check_eligibility(board_session_orchestrate, adapter_without_sessions)
    assert elig.skipped and "session_create" in (elig.reason or "")


def test_process_order_scenarios_require_tool_observability() -> None:
    tagged = {s.name: s.requires for s in PLAIN_SCENARIOS}
    assert "tool-observable" in tagged["plain-deflake-order"]
    assert "tool-observable" in tagged["plain-pr-nevermerge"]
    assert "git" in tagged["plain-feature-ledger"]
    assert "subagents" in tagged["plain-delegate-router"]


def test_unknown_requires_tag_refused() -> None:
    class Weird:
        name = "weird"
        requires = frozenset({"telepathy"})
        requires_tools: dict[str, str] = {}

    import pytest

    with pytest.raises(ValueError):
        requires_of(Weird())  # type: ignore[arg-type]


def test_matrix_version_and_digest_move_when_support_changes() -> None:
    scenarios = [*PLAIN_SCENARIOS, board_session_orchestrate, board_fanout]
    adapters = [("inproc", InprocAdapter().capabilities), ("aider", _caps(subagents=False))]
    m1 = render_matrix(adapters, scenarios)
    assert m1["version"] == ELIGIBILITY_MATRIX_VERSION
    # a capability change MUST move the digest (loud support change)
    adapters2 = [("inproc", InprocAdapter().capabilities), ("aider", _caps(subagents=True))]
    m2 = render_matrix(adapters2, scenarios)
    assert m1["digest"] != m2["digest"]
    # and rendering the same support twice is stable
    assert m1["digest"] == render_matrix(adapters, scenarios)["digest"]
    cells = {c["scenario"] + "/" + c["adapter"]: c for c in m1["cells"]}
    b5 = cells["board-session-orchestrate/aider"]
    assert b5["status"] == "skipped" and "subagents" in b5["reason"]
    assert cells["board-session-orchestrate/inproc"]["status"] == "eligible"


def test_charter_survives_fake_adapter_file_handoff(tmp_path: Path) -> None:
    """End-to-end handoff proof through the FakeAdapter's file path."""
    text = "任务 {x}：\n- `bash run.sh` 保持绿\n- 中文\n"
    charter = Charter(text=text)
    import asyncio

    result = asyncio.run(FakeAdapter().run_charter(charter, None, None, None))
    assert result.charter_digest == charter.digest
