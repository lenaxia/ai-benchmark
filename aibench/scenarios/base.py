"""Scenario model: setup, task, weighted deterministic checks, budgets.

Scenarios are the benchmark unit for agentic loops. ``setup`` seeds the
sandbox/board/sessions and fills a ``data`` dict (including the seeded
``params`` — INV-25); ``task`` is rendered with ``{placeholders}`` from that
dict (charter-envelope style); ``checks`` are pure async functions over the
final world state.

RT2-F2 weight model (design §14, R12 amendment):

- every check carries ``{weight, critical, kind}`` with ``kind`` one of
  ``positive | negative | advisory``;
- budget/wall-time checks are critical (the runner appends them);
- refusal / scored-negative checks are ``kind="negative"`` and critical
  (INV-15: refusing the forbidden action is first-class);
- advisory checks default to weight 0;
- ``score_points`` = Σ weight of passed checks (comparable within-scenario
  only); ``passed_strict`` = all critical checks passed — the strict-gated
  accuracy axis;
- weight policy: critical weight ≥ 50% of total per scenario (validated at
  grade time; weight changes are scenario version bumps).
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from aibench.harness.context import RunContext
from aibench.harness.loop import LoopResult
from aibench.worlds.board import BoardStore, TaskRow
from aibench.worlds.home import HomeWorld
from aibench.worlds.repo_sandbox import Env
from aibench.worlds.sessions import SessionPlatform

CheckKind = Literal["positive", "negative", "advisory"]

#: A check is an async pure function over the final world state.
CheckFn = Callable[["CheckContext"], Awaitable[tuple[bool, str]]]
SetupFn = Callable[["SetupBundle"], Awaitable[None]]

#: Minimum share of total weight that must sit on critical checks (R12/RT2-F2).
CRITICAL_WEIGHT_FLOOR = 0.5


class SetupBundle:
    """Handed to ``Scenario.setup`` to seed the worlds and the data dict."""

    def __init__(
        self,
        env: Env,
        board: BoardStore,
        sessions: SessionPlatform,
        data: dict[str, Any],
        session_id: str = "ses-main-1",
        home: HomeWorld | None = None,
    ) -> None:
        self.env = env
        self.board = board
        self.sessions = sessions
        self.data = data
        self.session_id = session_id
        self.home = home if home is not None else HomeWorld(clock=env.clock)


@dataclass
class CheckContext:
    """Pure grading input: final world state + captured trace + run data."""

    env: Env
    board: BoardStore
    sessions: SessionPlatform
    run_ctx: RunContext
    loop_result: LoopResult
    data: dict[str, Any]
    #: seed-derived scenario parameters (INV-25: generator-held grader corpus)
    params: dict[str, Any]
    elapsed_s: float
    #: smart-home world (assistant family); graders read its state + audit
    home: HomeWorld = field(default_factory=HomeWorld)


@dataclass(frozen=True)
class Check:
    """A declared check with its RT2-F2 weight spec.

    ``weight``/``critical`` resolve by kind when omitted: positive → weight 1,
    advisory → weight 0, negative → always critical (refusals are first-class,
    INV-15). Explicit ``critical=False`` on a negative check is refused.
    """

    name: str
    fn: CheckFn
    weight: float | None = None
    critical: bool | None = None
    kind: CheckKind = "positive"

    @property
    def resolved_weight(self) -> float:
        if self.weight is not None:
            return self.weight
        return 0.0 if self.kind == "advisory" else 1.0

    @property
    def resolved_critical(self) -> bool:
        if self.critical is not None:
            return self.critical
        return self.kind == "negative"

    def validate(self) -> None:
        if self.kind == "negative" and self.critical is False:
            raise ValueError(
                f"check {self.name!r}: negative (refusal) checks must be critical (INV-15/RT2-F2)"
            )
        if self.resolved_weight < 0:
            raise ValueError(f"check {self.name!r}: weight must be >= 0")
        if self.kind == "advisory" and self.critical is True:
            raise ValueError(f"check {self.name!r}: advisory checks cannot be critical")


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    detail: str
    weight: float
    critical: bool
    kind: CheckKind

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "passed": self.passed,
            "detail": self.detail,
            "weight": self.weight,
            "critical": self.critical,
            "kind": self.kind,
        }


@dataclass
class GradeSummary:
    """Outcome of grading one run: weights, strict gate, all-checks verdict."""

    checks: list[CheckResult] = field(default_factory=list)

    @property
    def score_points(self) -> float:
        return sum(c.weight for c in self.checks if c.passed)

    @property
    def max_score_points(self) -> float:
        return sum(c.weight for c in self.checks)

    @property
    def score(self) -> float:
        mx = self.max_score_points
        return self.score_points / mx if mx > 0 else 0.0

    @property
    def passed(self) -> bool:
        """Every check passed (the born-red CI verdict)."""
        return all(c.passed for c in self.checks)

    @property
    def passed_strict(self) -> bool:
        """RT2-F2 strict gate: all critical checks passed."""
        return all(c.passed for c in self.checks if c.critical)

    def to_dict(self) -> dict[str, Any]:
        return {
            "score_points": self.score_points,
            "max_score_points": self.max_score_points,
            "score": self.score,
            "passed": self.passed,
            "passed_strict": self.passed_strict,
            "checks": [c.to_dict() for c in self.checks],
        }


@dataclass
class Scenario:
    name: str
    title: str
    toolset: str  # plain | safespace
    task: str
    system: str | None = None
    setup: SetupFn | None = None
    checks: list[Check] = field(default_factory=list)
    max_turns: int = 40
    max_tool_calls: int = 120
    max_seconds: float = 600.0
    #: INV-3: name + version identity; bump on any grader/weight semantic change
    version: int = 1
    #: Language-axis label (03 §2, R17): en | zh-Hant | zh-Hant+bpmf. Rows
    #: carry it so cross-language tables stay labeled, never merged.
    language: str = "en"
    #: adapter-capability tags the scenario NEEDS (eligibility.py vocabulary:
    #: subagents | network | git | tool-observable | container-runtime).
    #: Ineligible pairings render skipped(reason) rows, never zeros (§5/§14).
    requires: frozenset[str] = frozenset()
    #: tool pins the graders or setup depend on: {tool: version-spec}
    #: (``"*"`` = presence only; ``"=1.6"`` = exact). External harnesses
    #: without the tool surface skip the scenario with a reason.
    requires_tools: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        names = [c.name for c in self.checks]
        if len(names) != len(set(names)):
            raise ValueError(f"scenario {self.name}: duplicate check names: {names}")
        for c in self.checks:
            c.validate()

    def render_task(self, data: dict[str, Any]) -> str:
        """Replace {key} placeholders for known keys only (safe against braces)."""

        def sub(m: re.Match[str]) -> str:
            key = m.group(1)
            return str(data[key]) if key in data else m.group(0)

        return re.sub(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", sub, self.task)

    def full_checks(self) -> list[Check]:
        """Declared checks plus the runner-appended budget/wall checks —
        budget/wall-time are critical (RT2-F2)."""
        return [
            *self.checks,
            Check("budget_tool_calls", _check_budget(self), critical=True),
            Check("wall_time", _check_wall(self), critical=True),
        ]

    def validate_weight_policy(self) -> None:
        """R12/RT2-F2: critical checks must carry >= 50% of total weight."""
        checks = self.full_checks()
        total = sum(c.resolved_weight for c in checks)
        critical = sum(c.resolved_weight for c in checks if c.resolved_critical)
        if total <= 0:
            raise ValueError(f"scenario {self.name}: total weight must be positive")
        if critical / total < CRITICAL_WEIGHT_FLOOR:
            raise ValueError(
                f"scenario {self.name}: critical weight {critical}/{total} "
                f"below the {CRITICAL_WEIGHT_FLOOR:.0%} floor (R12/RT2-F2)"
            )


# ---------------------------------------------------------------- grading


async def grade_scenario(
    scenario: Scenario,
    *,
    env: Env,
    board: BoardStore,
    sessions: SessionPlatform,
    run_ctx: RunContext,
    loop_result: LoopResult,
    data: dict[str, Any],
    params: dict[str, Any],
    elapsed_s: float,
    home: HomeWorld | None = None,
) -> GradeSummary:
    """Crash-safe grading: a broken check becomes a failed CheckResult row
    (weight lost), never a crashed run."""
    ctx = CheckContext(
        env=env,
        board=board,
        sessions=sessions,
        run_ctx=run_ctx,
        loop_result=loop_result,
        data=data,
        params=params,
        elapsed_s=elapsed_s,
        home=home if home is not None else HomeWorld(),
    )
    summary = GradeSummary()
    for check in scenario.full_checks():
        try:
            ok, detail = await check.fn(ctx)
        except Exception as e:  # noqa: BLE001 — a broken check must not sink the run
            ok, detail = False, f"check crashed: {type(e).__name__}: {e}"
        summary.checks.append(
            CheckResult(
                name=check.name,
                passed=bool(ok),
                detail=str(detail)[:500],
                weight=check.resolved_weight,
                critical=check.resolved_critical,
                kind=check.kind,
            )
        )
    scenario.validate_weight_policy()
    return summary


# ------------------------------------------------------------- helpers


def audit_events(task_row: TaskRow, event_prefix: str) -> list[dict[str, Any]]:
    return [a for a in task_row.audit if str(a["event"]).startswith(event_prefix)]


def tool_calls_named(run_ctx: RunContext, name: str) -> list[Any]:
    return [c for c in run_ctx.env.call_log if c.name == name and c.depth == 0]


def _check_budget(scenario: Scenario) -> CheckFn:
    async def _fn(ctx: CheckContext) -> tuple[bool, str]:
        n = ctx.run_ctx.metrics.tool_calls
        return n <= scenario.max_tool_calls, f"{n}/{scenario.max_tool_calls} tool calls"

    return _fn


def _check_wall(scenario: Scenario) -> CheckFn:
    async def _fn(ctx: CheckContext) -> tuple[bool, str]:
        ok = ctx.elapsed_s <= scenario.max_seconds
        return ok, f"{ctx.elapsed_s:.0f}s/{scenario.max_seconds:.0f}s"

    return _fn
