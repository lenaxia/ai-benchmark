"""Offline testing helpers.

:class:`ScriptedProvider` replays a pre-written sequence of assistant turns
so the whole loop / tool / board machinery can be exercised deterministically
without a server — useful for CI and for validating custom scenarios.

It is registered as the provider type ``scripted`` (and tolerates the
standard ``create_provider`` kwargs) so configs can select it directly:
``provider: {type: scripted}`` drives the whole CLI offline (R28).
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from aibench.metrics import StreamTracker
from aibench.providers.base import Provider, register_provider
from aibench.types import ChatResponse, Message, ToolCall, ToolSchema, Usage


@dataclass
class Step:
    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    # {"name": ..., "arguments": <json-str-or-dict>}
    usage: dict[str, Any] | None = None
    error: str | None = None
    finish_reason: str | None = None
    # When set, this step fires only when `match` is a substring of the last
    # message's serialized content — enables deterministic scripts across
    # concurrently-running loops (parent vs worker sessions). Match steps fire
    # once; non-match steps fire FIFO.
    match: str | None = None
    # Infra backoff hint carried on the response (loop.py extends the run's
    # deadline by this amount so infra waits never consume scenario budget).
    retry_wait_s: float = 0.0


@register_provider("scripted")
class ScriptedProvider(Provider):
    name = "scripted"

    def __init__(
        self,
        steps: list[Step] | list[dict[str, Any]] | None = None,
        script_steps: list[dict[str, Any]] | None = None,
        **_: Any,
    ) -> None:
        # tolerates/ignores the standard provider kwargs (base_url, model,
        # ...) so create_provider("scripted", **provider_cfg) works offline;
        # ``script_steps`` is the YAML-config surface (R28 offline runs)
        raw = steps if steps is not None else (script_steps or [])
        self.steps: list[Step] = [s if isinstance(s, Step) else Step(**s) for s in raw]
        self.calls: list[dict[str, Any]] = []
        self._n = 0

    def _pick(self, last_message: str) -> Step | None:
        """Match-step firing: FIFO head if it has no match; otherwise the
        first remaining match-step whose substring fits the last message."""
        for i, step in enumerate(self.steps):
            if step.match is None:
                return self.steps.pop(i)
        for i, step in enumerate(self.steps):
            if step.match and step.match in last_message:
                return self.steps.pop(i)
        return None

    def consume_next(self, last_message: str = "") -> Step | None:
        """Public one-step consumption for driver-style harnesses (adapters
        that walk the script themselves instead of calling ``chat``). The
        step is popped exactly as ``chat`` would pop it, so consumers that
        count usage at consumption time (e.g. the conformance kit's
        recording provider) stay consistent across both driving styles."""
        return self._pick(last_message)

    async def chat(
        self,
        *,
        messages: list[Message],
        tools: list[ToolSchema] | None = None,
        tool_choice: Any | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        extra_body: dict[str, Any] | None = None,
    ) -> ChatResponse:
        self.calls.append(
            {
                "messages": messages,
                "tools": tools,
                "temperature": temperature,
                "extra_body": extra_body,
                "n": self._n,
            }
        )
        idx = self._n
        self._n += 1
        last_content = str(messages[-1].get("content")) if messages else ""
        step = self._pick(last_content)
        if step is None:
            step = Step(text="(scripted end)")

        tracker = StreamTracker()
        time.sleep(0.001)
        if step.text:
            tracker.on_token()
        usage = Usage.from_openai(step.usage)
        calls = []
        for i, tc in enumerate(step.tool_calls):
            args = tc.get("arguments", "{}")
            if not isinstance(args, str):
                args = json.dumps(args)
            calls.append(ToolCall(id=tc.get("id", f"call_{idx}_{i}"), name=tc["name"], arguments=args))
            tracker.on_token()
        return ChatResponse(
            text=step.text,
            tool_calls=calls,
            finish_reason=step.finish_reason or ("tool_calls" if calls else "stop"),
            usage=usage,
            timing=tracker.snapshot(),
            error=step.error,
            retry_wait_s=step.retry_wait_s,
            completion_tokens_observed=max(1, len(step.text.split())),
            prompt_tokens_estimated=sum(len(str(m.get("content") or "").split()) for m in messages),
        )

    async def close(self) -> None:
        pass
