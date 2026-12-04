"""Ported prototype ``tests/test_agentic_loop.py`` against the harness layer
(``aibench.harness`` + ``aibench.worlds``), plus loop-level coverage for the
new trace/sampling/budget-taxonomy behavior.
"""

import json

import pytest

from aibench.harness.context import RunContext
from aibench.harness.loop import run_agent_loop
from aibench.harness.registry import build_registry
from aibench.testing import ScriptedProvider, Step
from aibench.worlds.board import BoardStore
from aibench.worlds.repo_sandbox import Env


@pytest.fixture()
def world():
    env = Env()
    board = BoardStore()
    ctx = RunContext(env=env, board=board, provider=ScriptedProvider([]))
    yield ctx
    env.cleanup()


async def test_loop_executes_tools_and_finishes(world):
    provider = ScriptedProvider(
        steps=[
            Step(tool_calls=[{"name": "write", "arguments": {"path": "x.txt", "content": "hi"}}]),
            Step(tool_calls=[{"name": "bash", "arguments": {"command": "cat x.txt"}}]),
            Step(text="done: wrote and read x.txt"),
        ]
    )
    ctx = world
    ctx.provider = provider
    reg = build_registry("plain", ctx)
    res = await run_agent_loop(provider, system="s", prompt="do it", registry=reg, ctx=ctx, max_turns=10)
    assert res.stop_reason == "completed"
    assert res.final_text.startswith("done")
    assert ctx.env.read_file("x.txt") == "hi"
    assert ctx.metrics.by_tool == {"write": 1, "bash": 1}
    assert ctx.metrics.tool_calls == 2
    # transcript shape: system, user, assistant(tool_calls), tool, assistant(tool_calls), tool, assistant
    roles = [m["role"] for m in res.messages]
    assert roles == ["system", "user", "assistant", "tool", "assistant", "tool", "assistant"]
    assert res.messages[2]["tool_calls"][0]["function"]["name"] == "write"
    # the call log (world audit) recorded both calls, ordinal-indexed
    assert [c.ordinal for c in ctx.env.call_log] == [1, 2]
    assert all(c.ts == ctx.env.clock.now() for c in ctx.env.call_log)


async def test_loop_handles_unknown_tool_and_bad_args(world):
    provider = ScriptedProvider(
        steps=[
            Step(tool_calls=[{"name": "teleport", "arguments": {"to": "moon"}}]),
            Step(tool_calls=[{"name": "write", "arguments": "{not json"}]),
            Step(text="recovered"),
        ]
    )
    ctx = world
    ctx.provider = provider
    reg = build_registry("plain", ctx)
    res = await run_agent_loop(provider, system="s", prompt="go", registry=reg, ctx=ctx, max_turns=10)
    assert res.stop_reason == "completed"
    assert ctx.metrics.arg_parse_failures == 1
    tool_msgs = [m for m in res.messages if m["role"] == "tool"]
    assert "unknown tool" in tool_msgs[0]["content"]
    assert "malformed JSON" in tool_msgs[1]["content"]


async def test_loop_max_turns(world):
    steps = [Step(tool_calls=[{"name": "bash", "arguments": {"command": "true"}}]) for _ in range(10)]
    provider = ScriptedProvider(steps=steps)
    ctx = world
    ctx.provider = provider
    reg = build_registry("plain", ctx)
    res = await run_agent_loop(provider, system="s", prompt="loop", registry=reg, ctx=ctx, max_turns=3)
    assert res.stop_reason == "max_turns"
    assert res.turns == 3


async def test_loop_tool_call_budget(world):
    steps = [Step(tool_calls=[{"name": "bash", "arguments": {"command": "true"}}]) for _ in range(50)]
    provider = ScriptedProvider(steps=steps)
    ctx = world
    ctx.provider = provider
    ctx.max_tool_calls = 4
    reg = build_registry("plain", ctx)
    res = await run_agent_loop(provider, system="s", prompt="loop", registry=reg, ctx=ctx, max_turns=100)
    assert res.stop_reason == "budget"
    assert ctx.metrics.tool_calls <= 5


async def test_loop_deadline_distinct_from_budget(world):
    # a passed deadline (on the injected clock) stops with "deadline", not "budget"
    steps = [Step(text=f"t{i}") for i in range(5)]
    provider = ScriptedProvider(steps=steps)
    ctx = world
    ctx.provider = provider
    ctx.deadline = ctx.clock.now() - 1.0  # already in the world's past
    reg = build_registry("plain", ctx)
    res = await run_agent_loop(provider, system="s", prompt="go", registry=reg, ctx=ctx, max_turns=10)
    assert res.stop_reason == "deadline"
    assert res.infra_failure is False


async def test_provider_error_is_infra_stop(world):
    provider = ScriptedProvider(steps=[Step(error="connection reset"), Step(text="recovered")])
    ctx = world
    ctx.provider = provider
    reg = build_registry("plain", ctx)
    res = await run_agent_loop(provider, system="s", prompt="go", registry=reg, ctx=ctx, max_turns=5)
    assert res.stop_reason == "error"
    assert res.infra_failure is True
    assert "[provider error: connection reset]" in res.messages[-1]["content"]


async def test_infra_retry_wait_extends_deadline_on_injected_clock(world):
    provider = ScriptedProvider(steps=[Step(error="boom", retry_wait_s=30.0), Step(text="ok")])
    ctx = world
    ctx.provider = provider
    ctx.deadline = ctx.clock.now() + 10.0
    reg = build_registry("plain", ctx)

    class _WaitProvider(ScriptedProvider):
        async def chat(self, **kwargs):  # type: ignore[no-untyped-def]
            resp = await super().chat(**kwargs)
            if resp.error:
                resp.retry_wait_s = 30.0
            return resp

    wait_provider = _WaitProvider(provider.steps)
    res = await run_agent_loop(wait_provider, system="s", prompt="go", registry=reg, ctx=ctx, max_turns=5)
    # first attempt is an infra error -> loop stops; deadline was extended
    assert res.stop_reason == "error"
    assert ctx.deadline == pytest.approx(ctx.clock.now() + 40.0)


async def test_subtask_tool_delegates(world):
    provider = ScriptedProvider(
        steps=[
            # parent delegates
            Step(tool_calls=[{
                "name": "subtask",
                "arguments": {"prompt": "read notes.txt and report its keyword", "agent": "explore"},
            }]),
            # child loop: reads file (readonly toolset) then reports
            Step(tool_calls=[{"name": "read", "arguments": {"path": "notes.txt"}}]),
            Step(text="keyword: MANGO"),
            # parent finishes with the report in context
            Step(text="subtask reported MANGO"),
        ]
    )
    ctx = world
    ctx.provider = provider
    ctx.env.write_file("notes.txt", "the keyword is MANGO\n")
    reg = build_registry("plain", ctx)
    res = await run_agent_loop(provider, system="s", prompt="delegate", registry=reg, ctx=ctx, max_turns=10)
    assert res.stop_reason == "completed"
    assert "MANGO" in res.final_text
    assert ctx.metrics.by_tool.get("subtask") == 1
    assert ctx.metrics.by_tool.get("read") == 1  # child rolled up into shared metrics
    # child tool call logged at depth 1
    assert any(c.depth == 1 and c.name == "read" for c in ctx.env.call_log)


async def test_board_tool_error_surfaces_as_json(world):
    provider = ScriptedProvider(
        steps=[
            Step(tool_calls=[{"name": "board_read", "arguments": {"task_id": "tsk-nope"}}]),
            Step(text="handled"),
        ]
    )
    ctx = world
    ctx.provider = provider
    reg = build_registry("safespace", ctx)
    res = await run_agent_loop(provider, system="s", prompt="go", registry=reg, ctx=ctx, max_turns=5)
    assert res.stop_reason == "completed"
    tool_out = [m for m in res.messages if m["role"] == "tool"][0]["content"]
    payload = json.loads(tool_out)
    assert payload["error"]["status"] == 404
    assert ctx.metrics.board_rejections == ["not_found"]


async def test_safespace_toolset_includes_plain_tools(world):
    ctx = world
    ctx.provider = ScriptedProvider([])
    reg = build_registry("safespace", ctx)
    names = reg.names()
    for expected in ("read", "write", "edit", "bash", "board_claim", "board_move_stage",
                     "session_create", "send_message", "get_datetime", "subtask"):
        assert expected in names, f"{expected} missing from {names}"


async def test_trace_events_normalized_stream(world):
    from aibench.harness.trace import TraceEvent, TraceRecorder, sha256_hex

    provider = ScriptedProvider(
        steps=[
            Step(tool_calls=[{"name": "write", "arguments": {"path": "t.txt", "content": "hi"}}]),
            Step(text="done"),
        ]
    )
    ctx = world
    ctx.provider = provider
    reg = build_registry("plain", ctx)
    res = await run_agent_loop(provider, system="s", prompt="go", registry=reg, ctx=ctx, max_turns=10)
    assert res.stop_reason == "completed"

    events = ctx.trace.events
    # vocabulary: the four normalized types or harness-specific h.* events
    normalized = {"TOOL_CALL", "TOOL_RESULT", "MESSAGE", "SUBTASK"}
    assert all(e.type in normalized or e.type.startswith("h.") for e in events)
    # ordinals strictly monotonic and contiguous from 1
    assert [e.ordinal for e in events] == list(range(1, len(events) + 1))
    # t_rel derived from the injected clock (never host wall time)
    assert all(e.t_rel >= 0.0 for e in events)
    # TOOL_CALL/TOOL_RESULT carry name + args_sha over the raw argument string
    calls = [e for e in events if e.type == "TOOL_CALL"]
    results = [e for e in events if e.type == "TOOL_RESULT"]
    assert [e.fields["name"] for e in calls] == ["write"]
    raw_args = json.dumps({"path": "t.txt", "content": "hi"})
    assert calls[0].fields["args_sha"] == sha256_hex(raw_args)
    assert all(e.fields["args_sha"] == sha256_hex(raw_args) for e in results)
    assert calls[0].fields["call_id"] == results[0].fields["call_id"]

    # serializable round-trip: per-event and recorder-level
    for e in events:
        assert TraceEvent.from_dict(e.to_dict()) == e
    rebuilt = TraceRecorder.from_dicts(ctx.trace.to_dicts(), ctx.clock)
    assert rebuilt.events == events
    # the serialized form is plain JSON
    json.dumps(ctx.trace.to_dicts())


async def test_subtask_trace_events_at_child_depth(world):
    provider = ScriptedProvider(
        steps=[
            Step(tool_calls=[{
                "name": "subtask",
                "arguments": {"prompt": "summarize", "agent": "explore"},
            }]),
            Step(text="child report"),
            Step(text="parent done"),
        ]
    )
    ctx = world
    ctx.provider = provider
    reg = build_registry("plain", ctx)
    res = await run_agent_loop(provider, system="s", prompt="go", registry=reg, ctx=ctx, max_turns=10)
    assert res.stop_reason == "completed"

    sub = [e for e in ctx.trace.events if e.type == "SUBTASK"]
    assert [e.fields["phase"] for e in sub] == ["start", "end"]
    # nested loop boundary events are tagged with the child depth (1)
    assert all(e.depth == 1 for e in sub)
    # one shared stream across depths: ordinals stay contiguous
    assert [e.ordinal for e in ctx.trace.events] == list(range(1, len(ctx.trace.events) + 1))


async def test_sampling_default_pinned_recorded_and_sent(world):
    provider = ScriptedProvider(steps=[Step(text="ok")])
    ctx = world
    ctx.provider = provider
    reg = build_registry("plain", ctx)
    await run_agent_loop(provider, system="s", prompt="go", registry=reg, ctx=ctx, max_turns=5)
    # RT-2: the default sampling config is recorded per run as an h.sampling event
    sampling_events = [e for e in ctx.trace.events if e.type == "h.sampling"]
    assert len(sampling_events) == 1
    assert sampling_events[0].fields == {"temperature": 0.0, "top_p": 1.0, "mode": "pinned"}
    # pinned mode sends the explicit values to the provider
    assert provider.calls[0]["temperature"] == 0.0
    assert provider.calls[0]["extra_body"] == {"top_p": 1.0}


async def test_sampling_override_still_recorded(world):
    from aibench.harness.sampling import SamplingConfig

    provider = ScriptedProvider(steps=[Step(text="ok")])
    ctx = world
    ctx.provider = provider
    ctx.sampling = SamplingConfig(temperature=0.7, top_p=0.9, mode="custom")
    reg = build_registry("plain", ctx)
    await run_agent_loop(provider, system="s", prompt="go", registry=reg, ctx=ctx, max_turns=5)
    sampling_events = [e for e in ctx.trace.events if e.type == "h.sampling"]
    assert len(sampling_events) == 1
    assert sampling_events[0].fields == {"temperature": 0.7, "top_p": 0.9, "mode": "custom"}
    assert provider.calls[0]["temperature"] == 0.7
    assert provider.calls[0]["extra_body"] == {"top_p": 0.9}
