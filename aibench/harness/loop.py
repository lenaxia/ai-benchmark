"""The agentic tool loop (the inproc harness core): model turns, tool
execution, budgets, per-turn metrics (including cached-token accounting —
agentic loops re-send the whole conversation, so prefix-cache behaviour is a
first-class measurement).

Ported from the prototype ``agentic/loop.py`` with harness-layer additions:

- normalized trace events (MESSAGE / TOOL_CALL / TOOL_RESULT / SUBTASK / h.*)
  emitted alongside the call log onto the shared recorder;
- RT-2 sampling: temperature/top_p sent per ``ctx.sampling`` (default
  temperature=0, top_p=1, pinned) and recorded as an ``h.sampling`` event;
- budget taxonomy: ``stop_reason`` distinguishes the tool-call ceiling
  (``budget``) from a passed deadline on the injected clock (``deadline``);
- error taxonomy: ``stop_reason="error"`` is an INFRA failure (provider
  error) and is retried per runner config; behavioral failures are never
  auto-retried.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from aibench.harness.tools.base import ToolRegistry
from aibench.harness.trace import sha256_hex
from aibench.types import ChatResponse, Message

if TYPE_CHECKING:
    from aibench.harness.context import RunContext
    from aibench.providers.base import Provider


@dataclass
class LoopResult:
    final_text: str = ""
    messages: list[Message] = field(default_factory=list)
    # completed|max_turns|budget|deadline|error — "error" is infra-only
    stop_reason: str = "completed"
    turns: int = 0

    @property
    def infra_failure(self) -> bool:
        """True when the stop was an infra (provider) error, retriable per config."""
        return self.stop_reason == "error"


def _assistant_message(resp: ChatResponse) -> Message:
    msg: Message = {"role": "assistant", "content": resp.text if resp.text else None}
    if resp.tool_calls:
        msg["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.name, "arguments": tc.arguments},
            }
            for tc in resp.tool_calls
        ]
    return msg


def _message_text(msg: Message) -> str:
    content = msg.get("content")
    if isinstance(content, str):
        return content
    if content is None:
        return ""
    return json.dumps(content, sort_keys=True, default=str)


def _emit_message(ctx: RunContext, msg: Message) -> None:
    text = _message_text(msg)
    fields: dict[str, Any] = {
        "role": str(msg.get("role")),
        "content_chars": len(text),
        "content_sha": sha256_hex(text),
    }
    if "name" in msg:
        fields["name"] = str(msg["name"])
    ctx.trace.emit("MESSAGE", ctx.depth, **fields)


def _record_turn(ctx: RunContext, resp: ChatResponse, tag: str, turn: int) -> None:
    usage = resp.usage
    row = {
        "depth": ctx.depth,
        "tag": tag,
        "turn": turn,
        "ttft_ms": resp.timing.ttft_ms,
        "total_ms": resp.timing.total_ms,
        "prompt_tokens": usage.prompt_tokens if usage else None,
        "completion_tokens": usage.completion_tokens if usage else None,
        "cached_tokens": usage.cached_tokens if usage else None,
        "reasoning_tokens": usage.reasoning_tokens if usage else None,
        "tool_calls": len(resp.tool_calls),
    }
    ctx.metrics.per_turn.append(row)
    if usage:
        ctx.metrics.prompt_tokens += usage.prompt_tokens or 0
        ctx.metrics.completion_tokens += usage.completion_tokens or 0
        ctx.metrics.cached_tokens += usage.cached_tokens or 0
        ctx.metrics.reasoning_tokens += usage.reasoning_tokens or 0


async def run_agent_loop(
    provider: Provider,
    *,
    system: str,
    prompt: str | None = None,
    history: list[Message] | None = None,
    registry: ToolRegistry,
    ctx: RunContext,
    max_turns: int = 40,
    tag: str = "main",
) -> LoopResult:
    """Run one agent conversation until it stops calling tools or hits a limit.

    Either ``prompt`` (fresh conversation) or ``history`` (continuation, in
    which case ``prompt`` is appended as the next user message) must be given.
    """
    if history:
        messages = list(history)
        if prompt is not None:
            messages.append({"role": "user", "content": prompt})
            _emit_message(ctx, messages[-1])
    else:
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt or ""},
        ]
        for m in messages:
            _emit_message(ctx, m)

    result = LoopResult(messages=messages)
    ctx.trace.emit("h.loop_start", ctx.depth, tag=tag, max_turns=max_turns)
    ctx.trace.emit("h.sampling", ctx.depth, **ctx.sampling.to_dict())
    for turn in range(1, max_turns + 1):
        if not ctx.budget_left():
            result.stop_reason = ctx.budget_exhausted_reason
            break
        result.turns = turn
        ctx.metrics.turns += 1
        # RT-2: pinned/custom send explicit temperature+top_p; provider-default
        # defers to the server. Either way ctx.sampling is recorded per run.
        temperature = ctx.sampling.temperature if ctx.sampling.sends_explicit else None
        extra_body = {"top_p": ctx.sampling.top_p} if ctx.sampling.sends_explicit else None
        resp = await provider.chat(
            messages=messages,
            tools=registry.schemas(),
            temperature=temperature,
            extra_body=extra_body,
        )
        _record_turn(ctx, resp, tag, turn)
        ctx.trace.emit(
            "h.turn",
            ctx.depth,
            tag=tag,
            turn=turn,
            ok=resp.ok,
            tool_calls=len(resp.tool_calls),
        )

        if resp.retry_wait_s and ctx.deadline is not None:
            # infra waits must not consume the scenario's wall budget
            ctx.deadline += resp.retry_wait_s
        if not resp.ok:
            result.stop_reason = "error"
            messages.append(
                {"role": "assistant", "content": f"[provider error: {resp.error}]"}
            )
            _emit_message(ctx, messages[-1])
            break

        messages.append(_assistant_message(resp))
        _emit_message(ctx, messages[-1])
        for tc in resp.tool_calls:
            ctx.metrics.by_tool[tc.name] = ctx.metrics.by_tool.get(tc.name, 0) + 1
            outcome = await registry.execute(tc.name, tc.arguments, ctx, call_id=tc.id)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "name": tc.name,
                    "content": outcome.output,
                }
            )
            _emit_message(ctx, messages[-1])
            if not ctx.budget_left():
                result.stop_reason = ctx.budget_exhausted_reason
                return _finish(result, messages, ctx)

        if not resp.tool_calls:
            result.final_text = resp.text
            result.stop_reason = "completed"
            return _finish(result, messages, ctx)

    else:
        result.stop_reason = "max_turns"
    return _finish(result, messages, ctx)


def _finish(result: LoopResult, messages: list[Message], ctx: RunContext) -> LoopResult:
    ctx.trace.emit(
        "h.stop",
        ctx.depth,
        reason=result.stop_reason,
        turns=result.turns,
        tool_calls=ctx.metrics.tool_calls,
    )
    result.messages = messages
    return result


async def drive_subagent(
    provider: Provider | None = None,
    *,
    prompt: str,
    system: str | None,
    ctx: RunContext,
    history: list[Message] | None = None,
    registry: ToolRegistry | None = None,
) -> tuple[str, list[Message]]:
    """Loop driver used by session_create / send_message / subtask.

    Builds its own registry for the child toolset and runs a bounded loop.
    ``provider`` defaults to the one on ``ctx`` (shared benchmark model).
    Emits the normalized SUBTASK boundary events for the nested loop.
    """
    from aibench.harness.registry import build_registry

    reg = registry or build_registry(ctx.toolset, ctx)
    ctx.trace.emit(
        "SUBTASK",
        ctx.depth,
        phase="start",
        session_id=ctx.session_id,
        toolset=ctx.toolset,
    )
    res = await run_agent_loop(
        provider or ctx.provider,
        system=system or "",
        prompt=prompt,
        history=history,
        registry=reg,
        ctx=ctx,
        max_turns=ctx.subagent_max_turns,
        tag=f"session:{ctx.session_id}",
    )
    ctx.trace.emit(
        "SUBTASK",
        ctx.depth,
        phase="end",
        session_id=ctx.session_id,
        stop_reason=res.stop_reason,
    )
    return res.final_text, res.messages
