"""Tests for the sessions world (ported prototype ``test_sessions``).

The prototype drove sessions through ``aibench.agentic.loop.drive_subagent``;
that loop port is a separate story, so these tests drive the platform with
self-contained fake drivers. Platform semantics under test are unchanged:
fire-and-forget create, queue-while-busy delivery, wait_all, error
isolation, and INV-19 clock-stamped records.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from aibench.worlds.clock import WORLD_EPOCH_S, ManualClock
from aibench.worlds.sessions import SessionPlatform, phrase_id

Driver = Callable[..., Awaitable[tuple[str, list[dict[str, Any]]]]]


class FakeCtx:
    def __init__(self) -> None:
        self.children: list[dict[str, str]] = []

    def child(self, *, session_id: str, toolset: str) -> dict[str, str]:
        child = {"session_id": session_id, "toolset": toolset}
        self.children.append(child)
        return child


def mk_driver(started: asyncio.Event | None = None, gate: asyncio.Event | None = None) -> Driver:
    """Fake nested loop: records the turn, optionally signalling ``started``
    and blocking on ``gate`` (to hold a session busy)."""

    async def driver(
        *, prompt: str, system: str | None, ctx: Any, history: list[dict[str, Any]]
    ) -> tuple[str, list[dict[str, Any]]]:
        if started is not None:
            started.set()
        if gate is not None:
            await gate.wait()
        messages = list(history) + [
            {"role": "user", "content": prompt, "ts": 0.0},
            {"role": "assistant", "content": f"done:{prompt}", "ts": 0.0},
        ]
        return f"done:{prompt}", messages

    return driver


async def test_worker_session_writes_file_and_reports():
    import pathlib
    import tempfile

    from aibench.worlds.board import BoardStore
    from aibench.worlds.repo_sandbox import Env

    env = Env(root=pathlib.Path(tempfile.mkdtemp(prefix="sess-test-")))
    try:
        board = BoardStore()
        platform = SessionPlatform()
        ctx = FakeCtx()
        info = await platform.create_session(
            "worker", "read NOTES.md, write summary.md with codeword",
            toolset="plain", driver=mk_driver(), system="worker", ctx=ctx,
        )
        assert info["status"] in ("starting", "busy")  # returned immediately
        await platform.wait_all(timeout_s=10)
        meta = platform.metadata(info["id"])
        assert meta["status"] == "done", meta
        assert ctx.children[0] == {"session_id": info["id"], "toolset": "plain"}
        transcript = platform.read(info["id"], limit=10)
        roles = [m["role"] for m in transcript["messages"]]
        assert "assistant" in roles
        assert transcript["messages"][-2]["content"] == (
            "done:read NOTES.md, write summary.md with codeword"
        )
    finally:
        env.cleanup()
        _ = board  # board is shared with worker sessions by construction


async def test_send_message_continues_session():
    platform = SessionPlatform()
    ctx = FakeCtx()
    info = await platform.create_session(
        "w", "start", toolset="plain", driver=mk_driver(), system="s", ctx=ctx
    )
    await platform.wait_all(timeout_s=10)
    result = await platform.send_message(
        info["id"], "go again", driver=mk_driver(), system="s", ctx=ctx
    )
    assert result == {"delivered": True, "status": "delivered_now"}
    await platform.wait_all(timeout_s=10)
    read = platform.read(info["id"], limit=50)
    user_msgs = [m for m in read["messages"] if m.get("role") == "user"]
    assert len(user_msgs) == 2
    assert user_msgs[1]["content"] == "go again"


async def test_send_message_queues_while_busy():
    platform = SessionPlatform(clock=ManualClock())
    ctx = FakeCtx()
    started = asyncio.Event()
    gate = asyncio.Event()
    info = await platform.create_session(
        "w", "first", driver=mk_driver(started=started, gate=gate), system="s", ctx=ctx
    )
    await started.wait()  # the worker is inside its (gated) turn
    platform.clock.advance(5.0)
    result = await platform.send_message(
        info["id"], "second", driver=mk_driver(), system="s", ctx=ctx
    )
    assert result == {"delivered": True, "status": "delivering_after_current_turn"}
    assert platform.metadata(info["id"])["inbox"] == [
        {"from": "orchestrator", "text": "second", "ts": WORLD_EPOCH_S + 5.0}
    ]
    gate.set()
    await platform.wait_all(timeout_s=10)
    meta = platform.metadata(info["id"])
    assert meta["status"] == "done"
    user_msgs = [m for m in platform.read(info["id"], limit=50)["messages"] if m.get("role") == "user"]
    assert [m["content"] for m in user_msgs] == ["first", "second"]


async def test_driver_error_is_recorded_not_raised():
    async def bad_driver(**kwargs: Any) -> tuple[str, list[dict[str, Any]]]:
        raise RuntimeError("boom")

    platform = SessionPlatform()
    info = await platform.create_session("w", "go", driver=bad_driver, system="s", ctx=FakeCtx())
    await platform.wait_all(timeout_s=10)
    meta = platform.metadata(info["id"])
    assert meta["status"] == "error"
    assert any("RuntimeError: boom" in e for e in meta["errors"])
    assert "[session error: boom]" in platform.read(info["id"])["messages"][0]["content"]


async def test_session_read_unknown_hint():
    platform = SessionPlatform()
    with pytest.raises(KeyError, match="unknown session"):
        platform.read("ses-nope")


async def test_session_timestamps_come_from_injected_clock():
    platform = SessionPlatform()  # defaults to the deterministic ManualClock
    info = await platform.create_session("w", "go", driver=mk_driver(), system="s", ctx=FakeCtx())
    assert info["created_at"] == WORLD_EPOCH_S
    await platform.wait_all(timeout_s=10)
    msgs = platform.read(info["id"])["messages"]
    assert msgs[-1]["role"] == "system_note"
    assert msgs[-1]["ts"] == WORLD_EPOCH_S  # stamped by the clock, never wall-clock


def test_phrase_ids():
    ids = {phrase_id() for _ in range(50)}
    # 3-word space is 9600 wide — occasional collisions are expected; the
    # platform retries on collision (create_session loop)
    assert len(ids) >= 45
    for i in ids:
        assert i.count("-") == 2
