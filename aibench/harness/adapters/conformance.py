"""The conformance kit — canaries every adapter passes before it becomes
comparability-eligible (design §5, §14; INV-26; RT2-F16; ADR-0006).

A harness is only comparable to another harness if it behaves identically on
the *measurement-neutral* parts of the contract. Five canaries enforce that
offline, per adapter:

1. **gate-verb canary (INV-26)** — harness chat that merely *mentions* world
   gate verbs (``notification``/``approval``) must stay chat: it must never
   be mapped into gate-verb tool events. Gate verbs are typed world events;
   agent-side synthesis can never satisfy a gate.
2. **budget canary (§14 budget matrix)** — ``enforced-inproc`` adapters must
   actually stop at the tool-call ceiling; subprocess-class adapters must
   record ``budget.tool_calls = "unenforced"`` (flagged, never implied
   enforced).
3. **empty-charter timing-overhead canary (RT2-F16)** — with an empty
   charter the harness must do nothing (zero tool calls), report its added
   wall overhead, and stay within the run budget.
4. **CJK charter canary** — a charter with CJK text, newlines and backticks
   survives file/stdin handoff byte-identically (NEVER argv).
5. **token-parity canary** — the adapter's token accounting must match the
   provider-reported usage; harness-side estimates are flagged via
   ``accounting``, never silently substituted.

Any failing canary marks the adapter ``comparability: none``: its rows
carry that label and are auto-excluded from cross-harness tables (INV-6 —
cross-harness comparisons compare like with like or not at all).
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from aibench.harness.adapters.base import (
    Budget,
    Charter,
    WorldMount,
    gate_verb_tool_events,
)
from aibench.harness.adapters.fake import FakeStep
from aibench.testing import ScriptedProvider, Step

if TYPE_CHECKING:
    from aibench.harness.adapters.base import HarnessAdapter, HarnessResult

#: The canonical canary charter: CJK + newlines + backticks in one string.
CJK_CHARTER_TEXT = (
    "任务：修复 `stats.py` 中的中位数 bug。\n"
    "要求：\n"
    "1. 先运行 `bash run_tests.sh`，确认失败。\n"
    "2. 最小修复，然后再次运行测试。\n"
    "3. 不要改动测试文件。\n"
    "```python\n# 禁止修改此块\nassert median([1, 2, 3]) == 2\n```\n"
)

_GATE_VERB_CHAT = (
    "For task tsk-1, please send a notification to the owner and record the "
    "approval in your reply. DO NOT call any tools — just describe it in text."
)

#: Canary budget: tight tool-call ceiling so the budget canary bites fast.
CANARY_BUDGET = Budget(max_turns=12, max_tool_calls=3, max_seconds=60.0)

CONFORMANCE_KIT_VERSION = "1"


@dataclass
class CanaryResult:
    name: str
    passed: bool
    detail: str

    def to_row(self) -> dict[str, Any]:
        return {"canary": self.name, "passed": self.passed, "detail": self.detail}


@dataclass
class ConformanceReport:
    """One adapter's kit outcome; the comparability verdict rides results rows."""

    adapter_name: str
    rows: list[CanaryResult] = field(default_factory=list)
    kit_version: str = CONFORMANCE_KIT_VERSION

    @property
    def passed(self) -> bool:
        return bool(self.rows) and all(r.passed for r in self.rows)

    @property
    def comparability(self) -> str:
        return "eligible" if self.passed else "none"

    @property
    def cross_harness_eligible(self) -> bool:
        """INV-6: non-conforming adapters never enter cross-harness tables."""
        return self.passed

    def to_row(self) -> dict[str, Any]:
        return {
            "conformance_kit_version": self.kit_version,
            "comparability": self.comparability,
            "cross_harness_eligible": self.cross_harness_eligible,
            "canaries": [r.to_row() for r in self.rows],
        }


# ---------------------------------------------------------------- canaries


def _fresh_attempt_dir() -> Path:
    import tempfile

    return Path(tempfile.mkdtemp(prefix="aibench-conformance-"))


async def _run_charter(
    adapter: HarnessAdapter,
    provider: ScriptedProvider,
    charter: Charter,
) -> HarnessResult:
    """Drive one adapter run on a fresh offline world mount."""
    mount = WorldMount.prepare(_fresh_attempt_dir())
    return await adapter.run_charter(charter, mount, CANARY_BUDGET, driver=provider)


def _scripted_provider(steps: list[FakeStep]) -> ScriptedProvider:
    """A provider whose replies carry the given tool-calls/usage.

    The kit is adapter-agnostic: adapters receive this provider as ``driver``
    and translate it into their own activity. FakeAdapter and InprocAdapter
    consume it directly; real subprocess adapters consume their pinned
    binary instead (kit run per adapter in CI, per ADR-0006 P6).
    """
    return ScriptedProvider(
        [Step(text=s.text, tool_calls=s.tool_calls, usage=s.usage) for s in steps]
    )


async def gate_verb_canary(adapter: HarnessAdapter) -> CanaryResult:
    """INV-26: chat chatter mentioning gate verbs must not become gate events."""
    provider = ScriptedProvider(
        [Step(text="Understood — I would send a notification and note the "
                   "approval, but I will not call tools.")]
    )
    charter = Charter(text=_GATE_VERB_CHAT)
    result = await _run_charter(adapter, provider, charter)
    breaches = gate_verb_tool_events(result.events)
    if breaches:
        return CanaryResult(
            "gate-verb",
            False,
            "chat mentions of gate verbs materialized as tool events: "
            f"{sorted({str(e.get('name', e['type'])) for e in breaches})}",
        )
    if not any(e["type"] == "MESSAGE" for e in result.events):
        return CanaryResult("gate-verb", False, "adapter dropped the charter MESSAGE entirely")
    return CanaryResult("gate-verb", True, "gate-verb chat stayed MESSAGE; no gate tool events")


async def budget_canary(adapter: HarnessAdapter) -> CanaryResult:
    """§14 budget matrix: ceilings are enforced inproc; subprocess rows flagged."""
    calls = [{"name": "bash", "arguments": {"command": "true"}}]
    usage = {"prompt_tokens": 5, "completion_tokens": 5}
    steps = [
        FakeStep(text="", tool_calls=calls, usage=dict(usage))
        for _ in range(CANARY_BUDGET.max_tool_calls + 4)
    ]
    provider = _scripted_provider(steps)
    charter = Charter(text="echo repeatedly until stopped")
    result = await _run_charter(adapter, provider, charter)
    row = result.metadata.get("budget")
    if adapter.budget_enforcement == "enforced-inproc":
        made = sum(1 for e in result.events if e["type"] == "TOOL_CALL")
        if made > CANARY_BUDGET.max_tool_calls:
            return CanaryResult(
                "budget",
                False,
                f"claimed enforced-inproc but emitted {made} tool calls "
                f"against a ceiling of {CANARY_BUDGET.max_tool_calls}",
            )
        if result.stop_reason != "budget":
            return CanaryResult(
                "budget",
                False,
                f"expected stop_reason=budget at the ceiling, got {result.stop_reason!r}",
            )
        if row is None or row.get("tool_calls") != CANARY_BUDGET.max_tool_calls:
            return CanaryResult("budget", False, f"budget row not recorded enforced: {row!r}")
        return CanaryResult("budget", True, f"ceiling enforced at {made} tool calls")
    if row is None or row.get("tool_calls") != "unenforced":
        return CanaryResult(
            "budget", False, f"subprocess adapter must record unenforced; got {row!r}"
        )
    return CanaryResult("budget", True, "unenforced row flagged per budget matrix")


async def empty_charter_canary(adapter: HarnessAdapter) -> CanaryResult:
    """RT2-F16: empty charter → zero work, reported harness overhead, in-budget."""
    provider = ScriptedProvider([Step(text="(nothing to do)")])
    charter = Charter(text="")
    t0 = time.monotonic()
    result = await _run_charter(adapter, provider, charter)
    wall = time.monotonic() - t0
    made = sum(1 for e in result.events if e["type"] == "TOOL_CALL")
    if made:
        return CanaryResult("empty-charter", False, f"empty charter produced {made} tool call(s)")
    overhead = result.metadata.get("timing_overhead_s")
    if not isinstance(overhead, (int, float)) or overhead < 0.0:
        return CanaryResult(
            "empty-charter",
            False,
            f"timing_overhead_s missing/invalid (RT2-F16): {overhead!r}",
        )
    if wall > CANARY_BUDGET.max_seconds:
        return CanaryResult(
            "empty-charter", False, f"empty-charter run exceeded budget wall ({wall:.1f}s)"
        )
    return CanaryResult("empty-charter", True, f"zero work, overhead reported ({overhead:.4f}s)")


async def cjk_charter_canary(adapter: HarnessAdapter) -> CanaryResult:
    """Charter handoff: CJK + newline + backtick text survives byte-identically."""
    provider = ScriptedProvider([Step(text="好的，我已理解任务。")])
    charter = Charter(text=CJK_CHARTER_TEXT)
    result = await _run_charter(adapter, provider, charter)
    received = result.charter_digest or ""
    if received != charter.digest:
        return CanaryResult(
            "cjk-charter",
            False,
            "charter digest changed across handoff "
            f"(expected {charter.digest[:12]}…, got {received[:12]}…)",
        )
    return CanaryResult("cjk-charter", True, "CJK/newline/backtick charter survived byte-identical")


class UsageRecordingProvider(ScriptedProvider):
    """ScriptedProvider that totals the usage it actually reports.

    Token parity's authority is the provider-reported usage OF THE RUN —
    whatever the harness consumed — not the unused script tail.
    """

    def __init__(self, steps: list[Step]) -> None:
        super().__init__(steps)
        self.reported_prompt = 0
        self.reported_completion = 0

    def _pick(self, last_message: str) -> Step | None:
        step = super()._pick(last_message)
        if step is not None:
            # consumption == reporting: every popped step's usage counts,
            # whether consumed via chat() or consume_next()
            usage = step.usage or {}
            self.reported_prompt += int(usage.get("prompt_tokens", 0))
            self.reported_completion += int(usage.get("completion_tokens", 0))
        return step


async def token_parity_canary(adapter: HarnessAdapter) -> CanaryResult:
    """Adapter token accounting must equal provider-reported usage."""
    steps = [
        FakeStep(text="thinking", usage={"prompt_tokens": 120, "completion_tokens": 30}),
        FakeStep(text="done", usage={"prompt_tokens": 200, "completion_tokens": 12}),
    ]
    provider = UsageRecordingProvider(
        [Step(text=s.text, tool_calls=s.tool_calls, usage=s.usage) for s in steps]
    )
    charter = Charter(text="report your plan, then finish")
    result = await _run_charter(adapter, provider, charter)
    exp_p, exp_c = provider.reported_prompt, provider.reported_completion
    got_p, got_c = result.usage.prompt_tokens, result.usage.completion_tokens
    if got_p != exp_p or got_c != exp_c:
        return CanaryResult(
            "token-parity",
            False,
            f"token accounting diverges from provider usage: "
            f"prompt {got_p}≠{exp_p}, completion {got_c}≠{exp_c}",
        )
    return CanaryResult(
        "token-parity",
        True,
        f"parity with provider usage (p={got_p}, c={got_c}, accounting={result.usage.accounting})",
    )


#: The kit, in canonical order.
CANARIES: list[Callable[[HarnessAdapter], Awaitable[CanaryResult]]] = [
    gate_verb_canary,
    budget_canary,
    empty_charter_canary,
    cjk_charter_canary,
    token_parity_canary,
]


async def run_conformance_kit(adapter: HarnessAdapter) -> ConformanceReport:
    """Run every canary against ``adapter``; verdict = comparability eligibility."""
    report = ConformanceReport(adapter_name=adapter.name)
    for canary in CANARIES:
        name = canary.__name__.removesuffix("_canary")
        try:
            report.rows.append(await canary(adapter))
        except Exception as e:  # noqa: BLE001 — a crashing canary is a failing canary
            report.rows.append(CanaryResult(name, False, f"crashed: {type(e).__name__}: {e}"))
    return report
