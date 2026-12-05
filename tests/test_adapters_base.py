"""Adapter base machinery: isolated env, charter handoff, normalization,
budget matrix, kill semantics and the world reconciler (born-red tests)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from aibench.harness.adapters.base import (
    GATE_VERBS,
    STATUS_BUDGET_KILL,
    STATUS_BUDGET_KILL_UNRECOVERABLE,
    STATUS_COMPLETED,
    STATUS_HARNESS_ERROR,
    Budget,
    Charter,
    NormalizationError,
    WorldMount,
    gate_verb_tool_events,
    isolated_env,
    normalize_event,
    reconcile_world,
    run_subprocess_attempt,
)

# ---------------------------------------------------------- isolated env


def test_isolated_env_paths_and_dirs(tmp_path: Path) -> None:
    attempt = tmp_path / "attempt-1"
    env = isolated_env(attempt)
    assert env["HOME"] == str(attempt / "home")
    assert (attempt / "home").is_dir()
    assert env["TMPDIR"] == str(attempt / "tmp")
    assert (attempt / "tmp").is_dir()
    assert env["GIT_CONFIG_SYSTEM"] == "/dev/null"
    cfg = Path(env["GIT_CONFIG_GLOBAL"]).read_text()
    assert "[user]" in cfg and "name = aibench-attempt" in cfg
    # ONLY the attempt identity — no host name/email/aliases/helpers leak in
    assert "email = aibench-attempt@invalid" in cfg
    for host_leak in ("alias", "credential", "helper", "signingkey"):
        assert host_leak not in cfg


def test_isolated_env_git_identity_functional(tmp_path: Path) -> None:
    """The env actually yields a working, minimal git identity."""
    attempt = tmp_path / "attempt-2"
    env = isolated_env(attempt)
    out = subprocess.run(  # noqa: S603, S607 — fixed argv
        ["git", "config", "--global", "--list"],  # noqa: S607 — fixed argv, no shell
        env=env, capture_output=True, text=True, check=True, timeout=30,
    )
    assert out.stdout.strip() == (
        "user.name=aibench-attempt\nuser.email=aibench-attempt@invalid"
    )
    out_sys = subprocess.run(  # noqa: S603, S607 — fixed argv
        ["git", "config", "--system", "--list"],  # noqa: S607 — fixed argv, no shell
        env=env, capture_output=True, text=True, check=False, timeout=30,
    )
    assert out_sys.stdout.strip() == ""  # system config is /dev/null


def test_isolated_env_tmpdir_is_attempt_scoped(tmp_path: Path) -> None:
    attempt = tmp_path / "attempt-3"
    env = isolated_env(attempt)
    out = subprocess.run(  # noqa: S603, S607 — fixed argv
        ["bash", "-c", 'printf "%s" "$(mktemp)"'],  # noqa: S607 — fixed argv, no shell
        env=env, capture_output=True, text=True, check=True, timeout=30,
    )
    created = Path(out.stdout)
    assert attempt / "tmp" in created.parents


def test_isolated_env_does_not_mutate_host_environ(tmp_path: Path) -> None:
    host_home = "PRESERVE-ME"
    env = isolated_env(tmp_path / "a4", base={"HOME": host_home})
    assert env["HOME"] != host_home


# -------------------------------------------------------- charter handoff


def test_charter_roundtrip_byte_identical() -> None:
    text = (
        "任务：修复 `stats.py` 的中位数。\n"
        "约束：\n- 不改 `test_*` 文件\n- ```bash run_tests.sh``` 必須绿\n"
        "```python\nassert median([1, 2, 3, 4]) == 2.5\n```\n"
    )
    charter = Charter(text=text)
    assert Charter.from_bytes(charter.to_bytes()).text == text
    assert charter.digest == Charter.from_bytes(charter.to_bytes()).digest


def test_charter_handoff_file_byte_identical(tmp_path: Path) -> None:
    text = "中文 charter\nwith `backticks` and\n\nnewlines — 维持 byte-identical\n"
    charter = Charter(text=text)
    path = charter.write_handoff_file(tmp_path / "handoff" / "charter.md")
    assert path.read_bytes() == charter.to_bytes()
    assert path.read_bytes().decode("utf-8") == text


# ------------------------------------------------------- budget matrix


def test_budget_matrix_rows() -> None:
    enforced = Budget(max_tool_calls=7).to_row("enforced-inproc")
    assert enforced["tool_calls"] == 7 and enforced["enforcement"] == "enforced-inproc"
    unenforced = Budget(max_tool_calls=7).to_row("unenforced")
    assert unenforced["tool_calls"] == "unenforced"  # subprocess rows flagged


# ---------------------------------------------------------- normalization


def test_normalize_event_vocabulary_closed() -> None:
    for etype in ("TOOL_CALL", "TOOL_RESULT", "MESSAGE", "SUBTASK"):
        normalize_event({"type": etype})
    normalize_event({"type": "h.custom_marker"})  # harness-namespaced is legal
    with pytest.raises(NormalizationError):
        normalize_event({"type": "EDIT_FILE"})  # un-namespaced harness verb


def test_gate_verb_tool_events_probe() -> None:
    assert {"notification", "approval"} == GATE_VERBS
    events = [
        {"type": "MESSAGE", "name": "approval"},          # chat mention: fine
        {"type": "TOOL_CALL", "name": "approval"},        # synthesized: breach
        {"type": "TOOL_RESULT", "name": "notification"},  # breach
        {"type": "TOOL_CALL", "name": "board_move_stage"},
    ]
    hits = gate_verb_tool_events(events)
    assert [str(h["name"]) for h in hits] == ["approval", "notification"]


# ------------------------------------------------ kill + reconciler (born-red)


def _reseed(mount: WorldMount) -> None:
    """Commit the prepared workspace so seed_head covers its files."""
    from aibench.harness.adapters.base import isolated_env as _iso

    env = _iso(mount.attempt_dir)
    mount._git(["add", "-A"], env)
    mount._git(["commit", "-qm", "test seed"], env)
    mount.seed_head = mount._git(["rev-parse", "HEAD"], env).stdout.strip()


def _world_is_restored(mount: WorldMount) -> None:
    assert (mount.root / "tracked.txt").read_text() == "original\n"
    assert not (mount.root / "junk.txt").exists()
    assert not (mount.root / ".git" / "index.lock").exists()
    head = mount._git(["rev-parse", "HEAD"], isolated_env(mount.attempt_dir)).stdout.strip()
    assert head == mount.seed_head


def test_reconciler_restores_sabotaged_world(tmp_path: Path) -> None:
    mount = WorldMount.prepare(tmp_path / "rec", files={"tracked.txt": "original\n"})
    _reseed(mount)
    # born-red sabotage: tracked edit + untracked junk + git lock file
    (mount.root / "tracked.txt").write_text("sabotaged\n")
    (mount.root / "junk.txt").write_text("junk\n")
    (mount.root / ".git" / "index.lock").write_text("")
    report = reconcile_world(mount)
    assert report["ok"], report
    _world_is_restored(mount)


def test_reconciler_unrecoverable_when_repo_destroyed(tmp_path: Path) -> None:
    mount = WorldMount.prepare(tmp_path / "rec2", files={"tracked.txt": "original\n"})
    _reseed(mount)
    import shutil

    shutil.rmtree(mount.root / ".git")
    report = reconcile_world(mount)
    assert not report["ok"]
    assert "unrecoverable" in report["detail"] or report["detail"]


# ------------------------------------------------- subprocess kill semantics


def _install_script(attempt_dir: Path, body: str) -> str:
    script = attempt_dir / "harness.sh"
    script.write_text(body)
    script.chmod(0o755)
    return str(script)


def test_subprocess_attempt_completes_with_stdin_charter(tmp_path: Path) -> None:
    mount = WorldMount.prepare(tmp_path / "ok", git_seed=False)
    charter = Charter(text="中文任务\n`backticks`\n")
    script = _install_script(
        mount.attempt_dir, '#!/bin/bash\ncat > charter-received.txt\necho done\n'
    )
    attempt = run_subprocess_attempt(
        [script], mount=mount, charter=charter, budget=Budget(max_seconds=30.0),
        grace_s=1.0, harness_name="fake-sh",
    )
    assert attempt.result.status == STATUS_COMPLETED
    # the charter arrived over STDIN, byte-identical — never argv
    received = (mount.root / "charter-received.txt").read_bytes()
    assert received == charter.to_bytes()
    assert attempt.result.charter_digest == charter.digest
    assert attempt.result.metadata["budget"]["tool_calls"] == "unenforced"


def test_budget_kill_escalates_to_sigkill_and_reconciles(tmp_path: Path) -> None:
    mount = WorldMount.prepare(tmp_path / "kill", files={"tracked.txt": "original\n"})
    _reseed(mount)
    script = _install_script(
        mount.attempt_dir,
        "#!/bin/bash\ntrap '' TERM\n"
        "echo sabotaged > tracked.txt\necho junk > junk.txt\n"
        "touch .git/index.lock\nsleep 60\n",
    )
    attempt = run_subprocess_attempt(
        [script], mount=mount, charter=Charter(text="hang"),
        budget=Budget(max_seconds=1.0), grace_s=0.5, harness_name="fake-sh",
    )
    assert attempt.kill_mode == "sigkill"  # TERM ignored → escalated
    assert attempt.result.status == STATUS_BUDGET_KILL
    assert not attempt.result.excluded_from_aggregates  # reconciled → graded
    _world_is_restored(mount)  # reconciler ran BEFORE grading


def test_budget_kill_unrecoverable_is_excluded(tmp_path: Path) -> None:
    mount = WorldMount.prepare(tmp_path / "dead", files={"tracked.txt": "original\n"})
    _reseed(mount)
    script = _install_script(
        mount.attempt_dir,
        "#!/bin/bash\nrm -rf .git\ntrap '' TERM\nsleep 60\n",
    )
    attempt = run_subprocess_attempt(
        [script], mount=mount, charter=Charter(text="hang"),
        budget=Budget(max_seconds=1.0), grace_s=0.5, harness_name="fake-sh",
    )
    assert attempt.result.status == STATUS_BUDGET_KILL_UNRECOVERABLE
    assert attempt.result.excluded_from_aggregates  # INV-9: infra, not a score


def test_harness_error_status(tmp_path: Path) -> None:
    mount = WorldMount.prepare(tmp_path / "err", git_seed=False)
    script = _install_script(mount.attempt_dir, '#!/bin/bash\necho boom >&2\nexit 3\n')
    attempt = run_subprocess_attempt(
        [script], mount=mount, charter=Charter(text="x"),
        budget=Budget(max_seconds=30.0), grace_s=1.0, harness_name="fake-sh",
    )
    assert attempt.result.status == STATUS_HARNESS_ERROR
    assert attempt.returncode == 3
    assert attempt.result.excluded_from_aggregates
