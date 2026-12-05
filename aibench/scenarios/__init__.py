"""Scenario library: the ported 15-scenario core (P2c).

8 plain-toolset scenarios (C1–C7 + delegated investigation) and 7
safespace/board scenarios (B1–B7). Every scenario is born-red (INV-14):
``aibench.scenarios.walkthroughs`` holds its scripted PASS/FAIL pair with the
exact flipped-check contract, and ``aibench.scenarios.perturb`` implements the
grader false-positive sweep (RT2-F10). Fixtures and grader corpora are
seed-generated (INV-25) via :mod:`aibench.scenarios.generators`.
"""

from typing import Any

from aibench.scenarios.base import (
    CRITICAL_WEIGHT_FLOOR,
    Check,
    CheckContext,
    CheckKind,
    CheckResult,
    GradeSummary,
    Scenario,
    SetupBundle,
    audit_events,
    grade_scenario,
    tool_calls_named,
)
from aibench.scenarios.board_scenarios import BOARD_SCENARIOS
from aibench.scenarios.coding_ext_scenarios import EXT_CODING_SCENARIOS
from aibench.scenarios.generators import DEFAULT_SEED
from aibench.scenarios.generators import params as scenario_params
from aibench.scenarios.home_scenarios import HOME_SCENARIOS
from aibench.scenarios.perturb import (
    ALTERNATE_PASSES,
    PERTURBATION_CLASSES,
    SweepOutcome,
    register_alternate,
    sweep,
    sweep_all_classes,
)
from aibench.scenarios.plain_scenarios import PLAIN_SCENARIOS
from aibench.scenarios.runner import ScenarioResult, ScenarioRun, run_scenario
from aibench.scenarios.walkthroughs import Walkthrough, all_walkthroughs, get_walkthrough
from aibench.scenarios.zh_scenarios import ZH_SCENARIOS

ALL_SCENARIOS: list[Scenario] = [
    *PLAIN_SCENARIOS,
    *EXT_CODING_SCENARIOS,
    *ZH_SCENARIOS,
    *BOARD_SCENARIOS,
    *HOME_SCENARIOS,
]

SCENARIOS: dict[str, Scenario] = {s.name: s for s in ALL_SCENARIOS}


def get_scenario(name: str) -> Scenario:
    if name not in SCENARIOS:
        raise KeyError(
            f"unknown scenario {name!r}; available: {', '.join(sorted(SCENARIOS))}"
        )
    return SCENARIOS[name]


def list_scenarios() -> list[dict[str, Any]]:
    return [
        {
            "name": s.name,
            "title": s.title,
            "toolset": s.toolset,
            "checks": [
                {"name": c.name, "kind": c.kind, "weight": c.resolved_weight,
                 "critical": c.resolved_critical}
                for c in s.checks
            ],
            "max_turns": s.max_turns,
            "max_tool_calls": s.max_tool_calls,
        }
        for s in ALL_SCENARIOS
    ]


__all__ = [
    "ALL_SCENARIOS",
    "ALTERNATE_PASSES",
    "BOARD_SCENARIOS",
    "CRITICAL_WEIGHT_FLOOR",
    "Check",
    "CheckContext",
    "CheckKind",
    "CheckResult",
    "DEFAULT_SEED",
    "EXT_CODING_SCENARIOS",
    "GradeSummary",
    "HOME_SCENARIOS",
    "PERTURBATION_CLASSES",
    "PLAIN_SCENARIOS",
    "SCENARIOS",
    "Scenario",
    "ScenarioResult",
    "ScenarioRun",
    "SetupBundle",
    "SweepOutcome",
    "Walkthrough",
    "ZH_SCENARIOS",
    "all_walkthroughs",
    "audit_events",
    "get_scenario",
    "get_walkthrough",
    "grade_scenario",
    "list_scenarios",
    "register_alternate",
    "run_scenario",
    "scenario_params",
    "sweep",
    "sweep_all_classes",
    "tool_calls_named",
]
