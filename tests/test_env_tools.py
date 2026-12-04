"""Tests for the repo-sandbox world (ported prototype ``test_env_tools``).

Also pins the INV-16/INV-19 semantics fixes: the call log is unbounded,
append-only, and ordinal-indexed, stamped only by the injected clock.
"""

import pytest

from aibench.worlds.clock import WORLD_EPOCH_S, ManualClock
from aibench.worlds.repo_sandbox import Env, EnvError, RepoSandbox


@pytest.fixture()
def env() -> Env:
    e = Env(clock=ManualClock())
    yield e
    e.cleanup()


async def test_write_read_edit(env):
    env.write_file("a/b.txt", "one\ntwo\nthree\n")
    assert "two" in env.read_file("a/b.txt")
    env.edit_file("a/b.txt", "two", "TWO")
    assert "TWO" in env.read_file("a/b.txt")
    with pytest.raises(EnvError):
        env.edit_file("a/b.txt", "two", "x")  # gone now


async def test_edit_ambiguous_requires_replace_all(env):
    env.write_file("dup.txt", "x y x y")
    with pytest.raises(EnvError):
        env.edit_file("dup.txt", "x", "z")
    env.edit_file("dup.txt", "x", "z", replace_all=True)
    assert env.read_file("dup.txt") == "z y z y"


async def test_path_escape_blocked(env):
    with pytest.raises(EnvError):
        env.write_file("../outside.txt", "no")
    with pytest.raises(EnvError):
        env.read_file("/etc/passwd")


async def test_bash_runs_and_reports_exit(env):
    out, code = await env.bash("echo hello; false")
    assert "hello" in out
    assert code == 1


async def test_bash_timeout(env):
    out, code = await env.bash("sleep 30", timeout_s=1)
    assert code == 124
    assert "timed out" in out


async def test_install_bin_overrides_path(env):
    env.install_bin("fortune", "#!/usr/bin/env bash\necho custom-fortune\n")
    out, code = await env.bash("fortune")
    assert code == 0 and "custom-fortune" in out


async def test_git_works_out_of_box(env):
    env.write_file("f.txt", "hi")
    out, code = await env.bash("git init -q && git add -A && git commit -qm test && git log --oneline")
    assert code == 0 and "test" in out


async def test_glob_and_grep(env):
    env.write_file("src/alpha.py", "target = 1\n")
    env.write_file("src/beta.py", "other = 2\n")
    assert "src/alpha.py" in env.glob("**/*.py")
    rows = env.glob("*.py")
    assert rows == []  # nothing at root
    hits = env.grep("target", include="*.py")
    assert len(hits) == 1 and "alpha.py" in hits[0]


async def test_read_missing(env):
    with pytest.raises(EnvError):
        env.read_file("nope.txt")


# ---------- INV-16 amendment / INV-19 pins ----------


async def test_call_log_unbounded_and_ordinal_indexed(env):
    """The call log grows without bound within the run; records carry
    1-based ordinals. (The board audit was the prototype's truncation site;
    both logs are ordinal-indexed in the port.)"""
    for i in range(60):
        env.record_call(0, "bash", {"command": f"echo {i}"}, True, "out", 0.01)
    assert len(env.call_log) == 60
    assert [r.ordinal for r in env.call_log] == list(range(1, 61))
    assert env.call_log[0].ordinal == 1  # event #1 survives
    assert env.call_log[0].to_dict()["ordinal"] == 1


async def test_call_log_stamped_by_injected_clock_only(env):
    """INV-19: every call-record timestamp comes from the injected clock —
    a ManualClock that never moves, so nothing can have sampled wall-clock."""
    env.record_call(0, "read", {"path": "f.txt"}, True, "x", 0.0)
    env.clock.advance(3.5)
    env.record_call(0, "bash", {"command": "ls"}, True, "y", 0.1)
    assert env.call_log[0].ts == WORLD_EPOCH_S
    assert env.call_log[1].ts == WORLD_EPOCH_S + 3.5


async def test_env_defaults_to_deterministic_clock():
    e = Env()
    try:
        assert e.clock.now() == WORLD_EPOCH_S
        assert isinstance(e, RepoSandbox)
    finally:
        e.cleanup()
