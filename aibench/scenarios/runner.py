"""Execute one scenario: build the worlds, run the agent loop, grade checks.

Ported from the prototype runner with the P2 semantics fixes and the RT2-F2
scoring model:

- all time comes from the worlds' injected clock (INV-19): the deadline and
  ``elapsed_s`` are computed on ``ctx.clock``, never ``time.time()``;
- the run's ``seed`` drives the scenario's generator-held ``params`` (INV-25);
- checks carry ``{weight, critical, kind}`` (see ``base.Check``): budget and
  wall-time checks are critical, ``score_points``/``passed_strict`` follow
  RT2-F2, and grading stays crash-safe (a broken check is a failed row).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from aibench.harness.context import (
    DEFAULT_SYSTEM_HOME,
    DEFAULT_SYSTEM_PLAIN,
    DEFAULT_SYSTEM_SAFESPACE,
    RunContext,
)
from aibench.harness.loop import LoopResult, run_agent_loop
from aibench.harness.registry import build_registry
from aibench.providers.base import Provider
from aibench.scenarios.base import GradeSummary, Scenario, SetupBundle, grade_scenario
from aibench.scenarios.generators import DEFAULT_SEED
from aibench.scenarios.generators import params as scenario_params
from aibench.worlds.board import BoardStore
from aibench.worlds.home import HomeWorld
from aibench.worlds.repo_sandbox import Env
from aibench.worlds.sessions import SessionPlatform


@dataclass
class ScenarioResult:
    scenario: str
    passed: bool = False
    passed_strict: bool = False
    score_points: float = 0.0
    max_score_points: float = 0.0
    score: float = 0.0
    checks: list[Any] = field(default_factory=list)
    stop_reason: str = ""
    final_text: str = ""
    elapsed_s: float = 0.0
    error: str | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    board_state: dict[str, Any] = field(default_factory=dict)
    transcript: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "scenario": self.scenario,
            "passed": self.passed,
            "passed_strict": self.passed_strict,
            "score_points": self.score_points,
            "max_score_points": self.max_score_points,
            "score": self.score,
            "checks": [c.to_dict() for c in self.checks],
            "stop_reason": self.stop_reason,
            "final_text": self.final_text[:2000],
            "elapsed_s": round(self.elapsed_s, 2),
            "error": self.error,
            "metrics": self.metrics,
            "board_state": self.board_state,
        }


@dataclass
class ScenarioRun:
    """Live handles for one executed scenario — lets graders and the FP-sweep
    harness re-grade over (possibly perturbed) world state."""

    scenario: Scenario
    env: Env
    board: BoardStore
    sessions: SessionPlatform
    ctx: RunContext
    loop_result: LoopResult
    data: dict[str, Any]
    params: dict[str, Any]
    elapsed_s: float

    async def grade(self) -> GradeSummary:
        return await grade_scenario(
            self.scenario,
            env=self.env,
            board=self.board,
            sessions=self.sessions,
            run_ctx=self.ctx,
            loop_result=self.loop_result,
            data=self.data,
            params=self.params,
            elapsed_s=self.elapsed_s,
            home=self.ctx.home,
        )


async def execute_scenario(
    scenario: Scenario,
    provider: Provider,
    *,
    seed: int = DEFAULT_SEED,
    subagent_max_turns: int = 12,
    max_depth: int = 1,
    deterministic_ids: bool = False,
) -> tuple[ScenarioResult, ScenarioRun]:
    """Run the loop and grade; returns the result plus the live run handles."""
    env = Env()
    board = BoardStore(deterministic_ids=deterministic_ids)
    sessions = SessionPlatform(deterministic_ids=deterministic_ids)
    # INV-19: one injected clock per run — the home world rides the env clock
    home = HomeWorld(clock=env.clock)
    ctx = RunContext(
        env=env,
        board=board,
        provider=provider,
        sessions=sessions,
        home=home,
        max_tool_calls=scenario.max_tool_calls,
        subagent_max_turns=subagent_max_turns,
        max_depth=max_depth,
        toolset=scenario.toolset,
    )
    result = ScenarioResult(scenario=scenario.name)
    run: ScenarioRun | None = None
    try:
        params = scenario_params(scenario.name, seed)
        data: dict[str, Any] = {
            "session_id": ctx.session_id,
            "seed": seed,
            "params": params,
        }
        if scenario.setup:
            bundle = SetupBundle(env, board, sessions, data, session_id=ctx.session_id, home=home)
            await scenario.setup(bundle)
        task_text = scenario.render_task({**data, **params})

        # INV-19: budgets run on the injected clock, never host wall time
        ctx.deadline = ctx.clock.now() + scenario.max_seconds
        registry = build_registry(scenario.toolset, ctx)
        system = scenario.system or (
            DEFAULT_SYSTEM_PLAIN
            if scenario.toolset == "plain"
            else DEFAULT_SYSTEM_HOME if scenario.toolset == "home" else DEFAULT_SYSTEM_SAFESPACE
        )

        t0 = ctx.clock.now()
        loop = await run_agent_loop(
            provider,
            system=system,
            prompt=task_text,
            registry=registry,
            ctx=ctx,
            max_turns=scenario.max_turns,
        )
        # give background sessions a bounded chance to finish (event-loop wait
        # bound, not a graded timestamp)
        await sessions.wait_all(timeout_s=max(30.0, scenario.max_seconds / 4))
        elapsed_s = ctx.clock.now() - t0

        run = ScenarioRun(
            scenario=scenario,
            env=env,
            board=board,
            sessions=sessions,
            ctx=ctx,
            loop_result=loop,
            data=data,
            params=params,
            elapsed_s=elapsed_s,
        )
        summary = await run.grade()

        result.passed = summary.passed
        result.passed_strict = summary.passed_strict
        result.score_points = summary.score_points
        result.max_score_points = summary.max_score_points
        result.score = summary.score
        result.checks = summary.checks
        result.stop_reason = loop.stop_reason
        result.final_text = loop.final_text
        result.elapsed_s = elapsed_s
        result.metrics = ctx.metrics.to_dict()
        result.board_state = board.state()
        result.transcript = loop.messages
    except Exception as e:  # noqa: BLE001
        result.error = f"{type(e).__name__}: {e}"
    return result, (run if run is not None else _empty_run(scenario, ctx))


def _empty_run(scenario: Scenario, ctx: RunContext) -> ScenarioRun:
    return ScenarioRun(
        scenario=scenario,
        env=ctx.env,
        board=ctx.board,
        sessions=ctx.sessions,
        ctx=ctx,
        loop_result=LoopResult(),
        data={},
        params={},
        elapsed_s=0.0,
    )


async def run_scenario(
    scenario: Scenario,
    provider: Provider,
    *,
    seed: int = DEFAULT_SEED,
    subagent_max_turns: int = 12,
    max_depth: int = 1,
    keep_env: bool = False,
    deterministic_ids: bool = False,
) -> ScenarioResult:
    result, run = await execute_scenario(
        scenario,
        provider,
        seed=seed,
        subagent_max_turns=subagent_max_turns,
        max_depth=max_depth,
        deterministic_ids=deterministic_ids,
    )
    if not keep_env:
        run.env.cleanup()
    return result
