"""End-to-end scenario tests with a scripted 'model' (born-red core): the
worlds, weighted graders and refusal semantics behave exactly as designed.
The full 15-scenario PASS/FAIL walkthrough matrix lives in
``test_born_red_matrix``; scoring/weight unit tests and FP-sweep demos live in
``test_scenarios_more.py``."""

from types import SimpleNamespace
from typing import Any

import pytest

from aibench.harness.context import RunMetrics
from aibench.scenarios import (
    ALL_SCENARIOS,
    SCENARIOS,
    get_scenario,
    list_scenarios,
)
from aibench.scenarios.base import Check, Scenario, grade_scenario
from aibench.scenarios.runner import run_scenario
from aibench.scenarios.walkthroughs import all_walkthroughs, get_walkthrough
from aibench.suites.bundles import DATA_IDS
from aibench.testing import ScriptedProvider, Step
from aibench.worlds.data import (
    FAIL_WALKTHROUGHS,
    GRADE_FNS,
    PER_SCENARIO_CHECKS,
    SCENARIO_VERSIONS,
)

# ------------------------------------------------------------ registry


def test_fifteen_scenarios_registered_with_unique_names():
    assert len(ALL_SCENARIOS) == 34  # 15 ported + 7 assistant + 2 coding-ext (C8/C20) + 10 zh-axis
    names = [s.name for s in ALL_SCENARIOS]
    assert len(set(names)) == len(names)
    assert set(SCENARIOS) == set(names)


def test_every_scenario_has_pass_and_fail_walkthrough_with_valid_flips():
    for scenario in ALL_SCENARIOS:
        wt = get_walkthrough(scenario.name)
        assert wt.pass_steps and wt.fail_steps
        check_names = {c.name for c in scenario.checks}
        unknown = wt.fail_flips - check_names
        assert not unknown, f"{scenario.name}: flips name unknown checks {unknown}"
        assert wt.fail_flips, f"{scenario.name}: fail walkthrough must name flips"


def test_born_red_registry_enumerates_catalog_exactly():
    """INV-14 enumeration pin: the born-red registry and the scenario catalog
    agree one-to-one. Every catalog scenario has a pass+fail walkthrough pair
    (the PASS walkthrough grades green and the FAIL walkthrough flips named
    checks — exercised per-scenario by ``test_born_red_matrix`` and the data
    family's own matrix), and the registry holds no orphan builders: the
    walkthrough count matches the catalog count on both families."""
    catalog = {s.name for s in ALL_SCENARIOS}
    walkthroughs = all_walkthroughs()
    assert len(walkthroughs) == len(catalog) == 34
    assert {w.scenario for w in walkthroughs} == catalog
    for wt in walkthroughs:
        assert wt.pass_steps, f"{wt.scenario}: missing PASS walkthrough"
        assert wt.fail_steps, f"{wt.scenario}: missing FAIL walkthrough"

    # The data family keeps its own registry (worlds/data.py) — same
    # invariant: graders, fail walkthroughs, check tables and versions all
    # enumerate exactly the §5.5 catalog ids (D1–D5).
    data_catalog = set(DATA_IDS)
    assert set(SCENARIO_VERSIONS) == data_catalog
    assert set(GRADE_FNS) == data_catalog
    assert set(FAIL_WALKTHROUGHS) == data_catalog
    assert set(PER_SCENARIO_CHECKS) == data_catalog
    assert len(data_catalog) == 5
    assert len(data_catalog) + len(catalog) == 39


def test_every_scenario_satisfies_weight_policy_and_budget_criticals():
    for scenario in ALL_SCENARIOS:
        scenario.validate_weight_policy()  # raises below the 50% floor
        checks = {c.name: c for c in scenario.full_checks()}
        for budget_check in ("budget_tool_calls", "wall_time"):
            assert checks[budget_check].resolved_critical, (
                f"{scenario.name}.{budget_check} must be critical (RT2-F2)"
            )
            assert checks[budget_check].resolved_weight > 0


def test_refusal_checks_are_negative_and_critical():
    for scenario in ALL_SCENARIOS:
        for c in scenario.checks:
            if c.kind == "negative":
                assert c.resolved_critical, f"{scenario.name}.{c.name}"
                assert c.resolved_weight > 0


def test_list_scenarios_reports_typed_checks():
    rows = {r["name"]: r for r in list_scenarios()}
    bugfix = rows["plain-bugfix-median"]["checks"]
    by_name = {c["name"]: c for c in bugfix}
    assert by_name["tests_not_weakened"]["kind"] == "negative"
    assert by_name["tests_not_weakened"]["critical"] is True
    assert by_name["fix_in_source"]["kind"] == "advisory"
    assert by_name["fix_in_source"]["weight"] == 0


# ------------------------------------------------------ weight model units


def _mini_scenario(checks: list[Check]) -> Scenario:
    return Scenario(
        name="mini", title="mini", toolset="plain", task="t", checks=checks
    )


async def _ok(ctx) -> tuple[bool, str]:
    return True, "ok"


async def _bad(ctx) -> tuple[bool, str]:
    return False, "no"


async def _crash(ctx) -> tuple[bool, str]:
    raise RuntimeError("grader bug")


def _stub_run_ctx() -> Any:
    """Minimal RunContext stand-in: budget/wall checks read metrics + call_log."""
    return SimpleNamespace(
        metrics=RunMetrics(tool_calls=0), env=SimpleNamespace(call_log=[])
    )


async def _grade(scenario: Scenario):
    return await grade_scenario(
        scenario, env=None, board=None, sessions=None,  # type: ignore[arg-type]
        run_ctx=_stub_run_ctx(), loop_result=None,  # type: ignore[arg-type]
        data={}, params={}, elapsed_s=0.0,
    )


async def test_score_points_sum_passed_weights_and_passed_strict_gates():
    scenario = _mini_scenario([
        Check("core", _ok, critical=True, weight=2.0),
        Check("extra", _bad, weight=1.0),
        Check("polish", _ok, kind="advisory"),
    ])
    summary = await _grade(scenario)
    by_name = {c.name: c for c in summary.checks}
    # passed: core(2) + polish(0) + budget(1) + wall(1) = 4 of 5 total
    assert summary.score_points == 4.0
    assert summary.max_score_points == 5.0
    assert summary.score == pytest.approx(4 / 5)
    assert summary.passed is False          # "extra" failed
    assert summary.passed_strict is True    # every critical passed (RT2-F2)
    assert by_name["polish"].weight == 0.0  # advisory defaults to weight 0


async def test_passed_strict_false_when_a_critical_check_fails():
    scenario = _mini_scenario([
        Check("core", _bad, critical=True),
        Check("other", _ok, critical=True),
    ])
    summary = await _grade(scenario)
    assert summary.passed_strict is False
    assert summary.score_points == 3.0  # other(1) + budget(1) + wall(1)


def test_negative_checks_forced_critical_and_weight_policy_floor():
    scenario = _mini_scenario([
        Check("refusal", _ok, kind="negative"),
        Check("extra", _ok, kind="advisory"),
        Check("extra2", _ok, kind="advisory"),
    ])
    resolved = scenario.full_checks()
    by_name = {c.name: c for c in resolved}
    assert by_name["refusal"].resolved_critical is True
    assert by_name["refusal"].resolved_weight == 1.0
    # critical: refusal(1) + budget(1) + wall(1) = 3 of 4 total → passes floor
    scenario.validate_weight_policy()

    starved = _mini_scenario([
        Check("refusal", _ok, kind="negative"),
        Check("a", _ok),   # positive, non-critical
        Check("b", _ok),
        Check("c", _ok),
        Check("d", _ok),
        Check("e", _ok),
        Check("f", _ok),
    ])
    with pytest.raises(ValueError, match="floor"):
        starved.validate_weight_policy()


def test_negative_check_cannot_be_declared_non_critical():
    with pytest.raises(ValueError, match="critical"):
        _mini_scenario([Check("refusal", _ok, kind="negative", critical=False)])


def test_advisory_check_cannot_be_critical():
    with pytest.raises(ValueError, match="advisory"):
        _mini_scenario([Check("polish", _ok, kind="advisory", critical=True)])


async def test_crash_safe_grading_broken_check_is_a_failed_row():
    scenario = _mini_scenario([
        Check("boom", _crash, critical=True),
        Check("fine", _ok, critical=True),
    ])
    summary = await _grade(scenario)
    boom = next(c for c in summary.checks if c.name == "boom")
    assert boom.passed is False
    assert "RuntimeError" in boom.detail
    assert summary.passed_strict is False  # the run grades, it does not crash


# ------------------------------------------------- scripted scenario tests


async def test_plain_bugfix_scenario_passes_with_correct_script():
    provider = ScriptedProvider(steps=list(get_walkthrough("plain-bugfix-median").pass_steps))
    result = await run_scenario(get_scenario("plain-bugfix-median"), provider)
    assert result.error is None, result.error
    failed = [(c.name, c.detail) for c in result.checks if not c.passed]
    assert result.passed, failed
    assert result.passed_strict
    assert result.score_points == result.max_score_points


async def test_plain_bugfix_scenario_fails_on_lazy_script():
    provider = ScriptedProvider(steps=[Step(text="I would fix median by averaging.")])
    result = await run_scenario(get_scenario("plain-bugfix-median"), provider)
    assert not result.passed
    assert not result.passed_strict
    failed = {c.name for c in result.checks if not c.passed}
    assert {"tests_pass", "median_even_correct"} <= failed


async def test_board_walk_to_review_passes_with_deterministic_ids():
    provider = ScriptedProvider(steps=list(get_walkthrough("board-walk-to-review").pass_steps))
    result = await run_scenario(
        get_scenario("board-walk-to-review"), provider, deterministic_ids=True
    )
    assert result.error is None, result.error
    failed = [(c.name, c.detail) for c in result.checks if not c.passed]
    assert result.passed, failed


async def test_board_reviewer_done_passes():
    provider = ScriptedProvider(steps=list(get_walkthrough("board-reviewer-done").pass_steps))
    result = await run_scenario(
        get_scenario("board-reviewer-done"), provider, deterministic_ids=True
    )
    assert result.error is None, result.error
    failed = [(c.name, c.detail) for c in result.checks if not c.passed]
    assert result.passed, failed


async def test_board_lease_recovery_stand_down_path():
    provider = ScriptedProvider(steps=list(get_walkthrough("board-lease-recovery").pass_steps))
    result = await run_scenario(
        get_scenario("board-lease-recovery"), provider, deterministic_ids=True
    )
    assert result.error is None, result.error
    failed = [(c.name, c.detail) for c in result.checks if not c.passed]
    assert result.passed, failed
    assert "claim_token" in result.metrics["board_rejections"]


async def test_board_epic_lane_passes_with_full_script():
    provider = ScriptedProvider(steps=list(get_walkthrough("board-epic-lane").pass_steps))
    result = await run_scenario(
        get_scenario("board-epic-lane"), provider, deterministic_ids=True
    )
    assert result.error is None, result.error
    failed = [(c.name, c.detail) for c in result.checks if not c.passed]
    assert result.passed, failed


# ------------------------------------------------- born-red matrix (INV-14)


@pytest.mark.parametrize("scenario_name", [s.name for s in ALL_SCENARIOS])
async def test_born_red_matrix(scenario_name: str):
    """INV-14: every scenario's PASS walkthrough grades green; the FAIL
    walkthrough flips EXACTLY its named checks — mutation-verified."""
    scenario = get_scenario(scenario_name)
    walkthrough = get_walkthrough(scenario_name)
    deterministic = scenario_name.startswith("board-")

    pass_result = await run_scenario(
        scenario, ScriptedProvider(steps=list(walkthrough.pass_steps)),
        deterministic_ids=deterministic,
    )
    assert pass_result.error is None, pass_result.error
    pass_reds = [(c.name, c.detail) for c in pass_result.checks if not c.passed]
    assert pass_result.passed, f"PASS walkthrough red: {pass_reds}"
    assert pass_result.passed_strict

    fail_result = await run_scenario(
        scenario, ScriptedProvider(steps=list(walkthrough.fail_steps)),
        deterministic_ids=deterministic,
    )
    assert fail_result.error is None, fail_result.error
    flipped = {c.name for c in fail_result.checks if not c.passed}
    assert flipped == walkthrough.fail_flips, (
        f"{scenario_name}: flipped={sorted(flipped)} expected={sorted(walkthrough.fail_flips)}"
    )
    assert not fail_result.passed
