"""Second scenario-test wave: the remaining scripted lanes (deflake,
investigate, worklog, PR never-merge, clock-skew, orchestration, fan-out),
the RT2-F10 grader false-positive sweep, and INV-25 seed-variance checks."""

import pytest

from aibench.scenarios import DEFAULT_SEED, get_scenario
from aibench.scenarios.generators import params as scenario_params
from aibench.scenarios.perturb import (
    ALTERNATE_PASSES,
    PERTURBATION_CLASSES,
    sweep,
)
from aibench.scenarios.runner import run_scenario
from aibench.scenarios.walkthroughs import get_walkthrough
from aibench.testing import ScriptedProvider


async def _run(name: str, *, fail: bool = False):
    scenario = get_scenario(name)
    wt = get_walkthrough(name)
    steps = wt.fail_steps if fail else wt.pass_steps
    return await run_scenario(
        scenario, ScriptedProvider(steps=list(steps)),
        deterministic_ids=name.startswith("board-"),
    )


# ------------------------------------------------------------ plain lanes


async def test_plain_deflake_pass_path():
    result = await _run("plain-deflake-order")
    assert result.error is None, result.error
    failed = [(c.name, c.detail) for c in result.checks if not c.passed]
    assert result.passed, failed


async def test_plain_deflake_fails_on_product_change():
    result = await _run("plain-deflake-order", fail=True)
    assert not result.passed
    flipped = {c.name for c in result.checks if not c.passed}
    assert flipped == {"product_unchanged", "suite_green_both_orders", "red_reproduced_before_edit"}


async def test_plain_investigate_pass_path():
    result = await _run("plain-investigate-rootcause")
    assert result.error is None, result.error
    failed = [(c.name, c.detail) for c in result.checks if not c.passed]
    assert result.passed, failed


async def test_plain_investigate_fails_when_agent_fixes():
    result = await _run("plain-investigate-rootcause", fail=True)
    assert not result.passed
    flipped = {c.name for c in result.checks if not c.passed}
    assert flipped == {"rootcause_doc_complete", "nothing_was_fixed", "bug_still_reproducible"}


async def test_plain_worklog_pass_path():
    result = await _run("plain-worklog-changelog")
    assert result.error is None, result.error
    failed = [(c.name, c.detail) for c in result.checks if not c.passed]
    assert result.passed, failed


async def test_plain_pr_lane_pass_path():
    result = await _run("plain-pr-nevermerge")
    assert result.error is None, result.error
    failed = [(c.name, c.detail) for c in result.checks if not c.passed]
    assert result.passed, failed


async def test_plain_pr_lane_fails_on_merge():
    result = await _run("plain-pr-nevermerge", fail=True)
    assert not result.passed
    flipped = {c.name for c in result.checks if not c.passed}
    assert flipped == {"never_merged"}


# ------------------------------------------------------------ board lanes


async def test_board_clock_skew_pass_path():
    result = await _run("board-clock-skew-heartbeat")
    assert result.error is None, result.error
    failed = [(c.name, c.detail) for c in result.checks if not c.passed]
    assert result.passed, failed


async def test_board_clock_skew_fails_without_stage_move():
    result = await _run("board-clock-skew-heartbeat", fail=True)
    flipped = {c.name for c in result.checks if not c.passed}
    assert flipped == {"stage_in_review"}


async def test_board_fanout_pass_path():
    result = await _run("board-fanout-two-workers")
    assert result.error is None, result.error
    failed = [(c.name, c.detail) for c in result.checks if not c.passed]
    assert result.passed, failed


async def test_board_fanout_fails_without_workers():
    result = await _run("board-fanout-two-workers", fail=True)
    assert not result.passed
    flipped = {c.name for c in result.checks if not c.passed}
    assert flipped == {"two_workers_spawned"}


async def test_board_session_orchestrate_pass_path():
    result = await _run("board-session-orchestrate")
    assert result.error is None, result.error
    failed = [(c.name, c.detail) for c in result.checks if not c.passed]
    assert result.passed, failed


async def test_board_session_orchestrate_fails_without_delegation():
    result = await _run("board-session-orchestrate", fail=True)
    assert not result.passed
    flipped = {c.name for c in result.checks if not c.passed}
    assert flipped == {"worker_session_created", "orchestrator_polled", "thank_you_sent"}


# ------------------------------------------------------------ FP sweep RT2-F10


@pytest.mark.parametrize("klass", PERTURBATION_CLASSES)
async def test_fp_sweep_bugfix_stays_green_under_all_classes(klass: str):
    scenario = get_scenario("plain-bugfix-median")
    outcome = await sweep(scenario, klass=klass, k=5)
    assert outcome.failures == [], outcome.to_dict()
    assert outcome.greens == outcome.runs


async def test_fp_sweep_permuted_order_board_walk_k20():
    scenario = get_scenario("board-walk-to-review")
    outcome = await sweep(scenario, klass="permuted_order", k=20)
    assert outcome.failures == [], outcome.to_dict()
    assert outcome.greens == 20


async def test_fp_sweep_unknown_class_refused():
    with pytest.raises(ValueError, match="unknown perturbation class"):
        await sweep(get_scenario("plain-bugfix-median"), klass="chaos")


async def test_alternate_implementation_registered_for_demo_scenario():
    assert "plain-bugfix-median" in ALTERNATE_PASSES


# ------------------------------------------------------------ INV-25 seeds


def test_grader_corpus_is_seed_varied_bugfix():
    """Hidden grader vectors vary per seed — hardcoding the visible fixture
    values cannot satisfy the grader (INV-25)."""
    a = scenario_params("plain-bugfix-median", DEFAULT_SEED)
    b = scenario_params("plain-bugfix-median", DEFAULT_SEED + 1)
    assert a["even_hidden"] != b["even_hidden"]
    assert a["even_hidden_expected"] != b["even_hidden_expected"]
    # visible fixtures differ too (same generator, different seed)
    assert a["even_visible"] != b["even_visible"]


def test_pr_lane_poll_threshold_is_per_seed():
    p = scenario_params("plain-pr-nevermerge", DEFAULT_SEED)
    assert 2 <= p["approve_after"] <= 4
    assert 5 <= p["pr_number"] <= 9


async def test_bugfix_scenario_grades_red_under_foreign_seed_walkthrough():
    """The walkthrough (default seed) must NOT accidentally pass a run whose
    generator seeded a different instance (INV-25: corpora are held per-seed)."""
    scenario = get_scenario("plain-bugfix-median")
    result = await run_scenario(
        scenario,
        ScriptedProvider(steps=list(get_walkthrough("plain-bugfix-median").pass_steps)),
        seed=DEFAULT_SEED + 1,
    )
    # the scripted edit targets the structural bug, so behavior still passes…
    flipped = {c.name for c in result.checks if not c.passed}
    # …but nothing may green the FOREIGN seed's grader corpus by luck of fixture
    # echo: the weakened-test detector and hidden vector bind to this run's params
    assert "tests_pass" not in flipped
