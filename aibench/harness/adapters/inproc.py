"""The reference inproc adapter — the platform's own tool loop (design §5).

This is the harness of record for CI and the conformance-kit reference: the
charter becomes the loop prompt, the world is used in-process (its audit
log IS the tool-call record), and budgets are enforced by the platform loop
itself (``enforced-inproc`` — the only enforcement class with a guaranteed
tool-call ceiling, per the §14 budget matrix).

Offline driving: pass a scripted provider (``aibench.testing.ScriptedProvider``)
as ``driver``; live runs pass a real provider. The adapter never injects
scenario-specific prompts beyond the charter (INV-6 fairness rule).
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from aibench.harness.adapters.base import (
    STATUS_COMPLETED,
    STATUS_HARNESS_ERROR,
    AdapterCapabilities,
    Budget,
    BudgetEnforcement,
    Charter,
    HarnessResult,
    TokenUsage,
    WorldMount,
)
from aibench.harness.context import DEFAULT_SYSTEM_PLAIN, DEFAULT_SYSTEM_SAFESPACE, RunContext
from aibench.harness.loop import run_agent_loop
from aibench.harness.registry import build_registry
from aibench.harness.tools.plain import plain_tools
from aibench.harness.tools.safespace import safespace_tools
from aibench.harness.tools.subtask import SubtaskTool
from aibench.harness.trace import sha256_hex
from aibench.worlds.board import BoardStore
from aibench.worlds.repo_sandbox import Env
from aibench.worlds.sessions import SessionPlatform

if TYPE_CHECKING:
    from aibench.providers.base import Provider


def _tool_surface() -> frozenset[str]:
    """Every tool name the inproc harness can invoke (plain + safespace + subtask)."""
    names = {t.name for t in plain_tools()}
    names |= {t.name for t in safespace_tools(lambda: SessionPlatform())}
    names.add(SubtaskTool().name)
    return frozenset(names)


class InprocAdapter:
    """Reference adapter wrapping :func:`aibench.harness.loop.run_agent_loop`."""

    name = "inproc"
    version = "1.0.0"

    budget_enforcement: BudgetEnforcement = "enforced-inproc"

    capabilities = AdapterCapabilities(
        subagents=True,
        network=False,
        git=True,
        tool_observable=True,
        container_runtime=False,
        tools=_tool_surface(),
    )

    def __init__(self, *, max_depth: int = 1, deterministic_ids: bool = True) -> None:
        self.max_depth = max_depth
        self.deterministic_ids = deterministic_ids

    async def run_charter(
        self,
        charter: Charter,
        mount: WorldMount | None = None,
        budget: Budget | None = None,
        driver: Provider | None = None,
    ) -> HarnessResult:
        if driver is None:
            raise ValueError("InprocAdapter.run_charter requires a provider (offline: scripted)")
        budget = budget or Budget()

        if mount is not None:
            env = Env(root=mount.root)
        else:
            env = Env()
        board = BoardStore(deterministic_ids=self.deterministic_ids)
        sessions = SessionPlatform(deterministic_ids=self.deterministic_ids)

        system = charter.system or (
            DEFAULT_SYSTEM_SAFESPACE if charter.toolset in ("safespace", "both") else DEFAULT_SYSTEM_PLAIN
        )
        deadline = env.clock.now() + budget.max_seconds
        ctx = RunContext(
            env=env,
            board=board,
            provider=driver,
            sessions=sessions,
            max_tool_calls=budget.max_tool_calls,
            max_depth=self.max_depth,
            deadline=deadline,
            toolset=charter.toolset,
        )

        t0 = time.monotonic()
        loop_result = await run_agent_loop(
            driver,
            system=system,
            prompt=charter.text,
            registry=build_registry(charter.toolset, ctx),
            ctx=ctx,
            max_turns=budget.max_turns,
        )
        wall = time.monotonic() - t0

        provider_ms = sum(float(row.get("total_ms") or 0.0) for row in ctx.metrics.per_turn)
        usage = TokenUsage(
            prompt_tokens=ctx.metrics.prompt_tokens,
            completion_tokens=ctx.metrics.completion_tokens,
            cached_tokens=ctx.metrics.cached_tokens,
            reasoning_tokens=ctx.metrics.reasoning_tokens,
            accounting="provider",
        )
        status = STATUS_HARNESS_ERROR if loop_result.infra_failure else STATUS_COMPLETED
        events = ctx.trace.to_dicts()
        return HarnessResult(
            status=status,
            stop_reason=loop_result.stop_reason,
            events=events,
            usage=usage,
            wall_time_s=wall,
            transcript=loop_result.messages,
            charter_digest=charter.digest,
            metadata={
                "harness": self.name,
                "harness_version": self.version,
                "budget": budget.to_row(self.budget_enforcement),
                "system_sha": sha256_hex(system),
                "turns": loop_result.turns,
                "by_tool": dict(ctx.metrics.by_tool),
                # RT2-F16: harness-added overhead = wall time minus provider
                # time; measured on EVERY run, canaried on the empty charter.
                "timing_overhead_s": max(0.0, wall - provider_ms / 1000.0),
            },
        )
