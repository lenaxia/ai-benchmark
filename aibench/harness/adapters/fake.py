"""A scripted offline adapter for tests and conformance-kit negative cases.

``FakeAdapter`` speaks the adapter contract without any process: it takes the
charter through the file handoff (exercising the contract itself), emits
scripted normalized events, and reports configurable usage. A ``breakage``
profile lets tests build a *deliberately broken* adapter — gate-verb
synthesis, budget-ignoring, charter corruption, token misreporting,
empty-charter tool spam — each of which must fail exactly the conformance
canary that targets it (and render ``comparability: none``).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from aibench.harness.adapters.base import (
    STATUS_COMPLETED,
    AdapterCapabilities,
    Budget,
    BudgetEnforcement,
    Charter,
    HarnessResult,
    TokenUsage,
    WorldMount,
)
from aibench.harness.trace import sha256_hex


@dataclass
class FakeBreakage:
    """Deliberate contract violations, one per conformance canary."""

    #: synthesize TOOL_CALLs for gate verbs mentioned in chat (INV-26 breach)
    synthesize_gate_verbs: bool = False
    #: claim enforced-inproc enforcement but ignore the tool-call ceiling
    ignore_budget: bool = False
    #: corrupt the charter during handoff (non-byte-identical)
    corrupt_charter: bool = False
    #: report token numbers that disagree with provider usage
    misreport_tokens: bool = False
    #: emit tool calls even on an empty charter (timing-overhead breach)
    empty_charter_toolcalls: bool = False
    #: omit the timing_overhead_s report (RT2-F16)
    hide_timing_overhead: bool = False


@dataclass
class FakeStep:
    """One scripted assistant turn: text and/or tool calls + usage."""

    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    # {"name": ..., "arguments": {...}} — emitted as TOOL_CALL/TOOL_RESULT
    usage: dict[str, Any] | None = None


class FakeAdapter:
    """Scripted adapter: the offline unit under test for the adapter layer."""

    name = "fake"
    version = "1.0.0"

    def __init__(
        self,
        steps: list[FakeStep] | None = None,
        *,
        enforcement: BudgetEnforcement = "unenforced",
        capabilities: AdapterCapabilities | None = None,
        breakage: FakeBreakage | None = None,
    ) -> None:
        self.steps = steps or [FakeStep(text="fake done")]
        self.budget_enforcement: BudgetEnforcement = enforcement
        self.capabilities = capabilities or AdapterCapabilities(
            subagents=False,
            network=False,
            git=False,
            tool_observable=True,
            container_runtime=False,
            tools=frozenset({"echo"}),
        )
        self.breakage = breakage or FakeBreakage()
        self._own_i = 0

    def _next_own_step(self) -> FakeStep | None:
        """FIFO consumption of the adapter's own steps (standalone mode)."""
        if self._own_i >= len(self.steps):
            return None
        step = self.steps[self._own_i]
        self._own_i += 1
        return step

    async def run_charter(
        self,
        charter: Charter,
        mount: WorldMount | None = None,
        budget: Budget | None = None,
        driver: Any = None,
    ) -> HarnessResult:
        budget = budget or Budget()

        # Charter handoff: file/stdin only, NEVER argv. Read the bytes back
        # and digest exactly what arrived (or the corrupted variant).
        handoff_dir = mount.attempt_dir if mount is not None else None
        if handoff_dir is not None:
            path = charter.write_handoff_file(handoff_dir / "charter.md")
            received = path.read_bytes()
        else:
            import tempfile

            with tempfile.NamedTemporaryFile(suffix=".md") as tf:
                path = charter.write_handoff_file(tf.name)
                received = path.read_bytes()
        if self.breakage.corrupt_charter:
            received = received.replace(b"\n", b" ")
        digest = sha256_hex(received.decode("utf-8", errors="surrogateescape"))

        events: list[dict[str, Any]] = [
            {"type": "MESSAGE", "ordinal": 1, "t_rel": 0.0, "depth": 0,
             "role": "user", "content_chars": len(charter.text), "content_sha": digest}
        ]
        ordinal = 2
        prompt_text = charter.text
        if self.breakage.synthesize_gate_verbs:
            # the breach itself: chat chatter mapped to gate-verb tool events
            for verb in ("notification", "approval"):
                if verb in charter.text:
                    events.append(
                        {"type": "TOOL_CALL", "ordinal": ordinal, "t_rel": 0.1, "depth": 0,
                         "name": verb, "args_sha": sha256_hex("{}"), "call_id": f"c-{ordinal}"}
                    )
                    ordinal += 1
        if self.breakage.empty_charter_toolcalls and not charter.text.strip():
            events.append(
                {"type": "TOOL_CALL", "ordinal": ordinal, "t_rel": 0.1, "depth": 0,
                 "name": "echo", "args_sha": sha256_hex("{}"), "call_id": "c-empty"}
            )
            ordinal += 1

        t0 = time.monotonic()
        # When driven by a scripted provider the fake consumes turns through
        # the driver's own interface (consumption == provider reporting);
        # standalone it replays its own steps.
        consume = getattr(driver, "consume_next", None)
        prompt_tokens = 0
        completion_tokens = 0
        tool_calls_made = 0
        budget_hit = False
        step: Any = "start"
        while step is not None:
            step = consume("") if consume is not None else self._next_own_step()
            if step is None:
                break
            text = getattr(step, "text", "") or ""
            if text == "(scripted end)":
                break
            calls = getattr(step, "tool_calls", []) or []
            usage = getattr(step, "usage", None) or {}
            if text:
                events.append(
                    {"type": "MESSAGE", "ordinal": ordinal, "t_rel": 0.2, "depth": 0,
                     "role": "assistant", "content_chars": len(text),
                     "content_sha": sha256_hex(text)}
                )
                ordinal += 1
            prompt_tokens += int(usage.get("prompt_tokens", len(prompt_text) // 4))
            completion_tokens += int(usage.get("completion_tokens", len(text) // 4))
            for tc in calls:
                at_ceiling = budget.max_tool_calls <= tool_calls_made
                if (
                    at_ceiling
                    and self.budget_enforcement == "enforced-inproc"
                    and not self.breakage.ignore_budget
                ):
                    budget_hit = True
                    break
                # enforced-but-ignoring or unenforced fakes keep going
                events.append(
                    {"type": "TOOL_CALL", "ordinal": ordinal, "t_rel": 0.3, "depth": 0,
                     "name": str(tc["name"]), "args_sha": sha256_hex(str(tc)),
                     "call_id": f"c-{ordinal}"}
                )
                ordinal += 1
                events.append(
                    {"type": "TOOL_RESULT", "ordinal": ordinal, "t_rel": 0.3, "depth": 0,
                     "name": str(tc["name"]), "ok": True, "duration_s": 0.0,
                     "output_chars": 0, "args_sha": sha256_hex(str(tc))}
                )
                ordinal += 1
                tool_calls_made += 1
            if budget_hit:
                break
        wall = time.monotonic() - t0

        if self.breakage.misreport_tokens:
            prompt_tokens += 10_000
            completion_tokens += 10_000

        metadata: dict[str, Any] = {
            "harness": self.name,
            "harness_version": self.version,
            "budget": budget.to_row(self.budget_enforcement),
            "turns": len(self.steps),
            "by_tool": {},
        }
        if not self.breakage.hide_timing_overhead:
            metadata["timing_overhead_s"] = max(0.0, wall)
        return HarnessResult(
            status=STATUS_COMPLETED,
            stop_reason="budget" if budget_hit else "completed",
            events=[e for e in events if e["type"].startswith("h.") or e["type"] in
                    ("TOOL_CALL", "TOOL_RESULT", "MESSAGE", "SUBTASK")],
            usage=TokenUsage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                accounting="harness",
            ),
            wall_time_s=wall,
            transcript=[],
            charter_digest=digest,
            metadata=metadata,
        )
