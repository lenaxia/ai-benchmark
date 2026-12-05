"""The adapter contract and its shared machinery (design §5, §14).

This module is harness-neutral infrastructure every adapter builds on:

- :class:`HarnessAdapter` — the §5 protocol (``run_charter`` over a mounted
  world under a :class:`Budget`);
- :class:`Charter` — the task envelope with the file/stdin handoff contract
  (NEVER argv; byte-identical round-trip for newlines, backticks, CJK);
- :func:`isolated_env` — attempt-scoped ``HOME`` / ``GIT_CONFIG_GLOBAL`` /
  ``GIT_CONFIG_SYSTEM`` / ``TMPDIR`` so harness runs cannot read the host's
  git identity, shell rc files or temp state;
- event normalization — native activity maps into the normalized vocabulary
  (:data:`~aibench.harness.trace.NORMALIZED_TYPES` + ``h.*``); unknown
  un-namespaced types are a hard error (process-order graders depend on the
  vocabulary being closed — RT2 process-order defect);
- the budget-enforcement matrix (§14): ``enforced-inproc`` vs ``unenforced``
  rows — the tool-call ceiling is enforceable in the platform loop only;
- kill semantics (:func:`kill_process_group`, :func:`run_subprocess_attempt`)
  and the world reconciler (:func:`reconcile_world`) — SIGTERM → grace →
  SIGKILL the whole process group, then restore the seeded world before
  grading; unrecoverable worlds render ``budget-kill-unrecoverable`` and are
  excluded per INV-9.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from aibench.harness.trace import NORMALIZED_TYPES, sha256_hex

#: Budget-matrix value for harnesses whose tool-call ceiling the platform
#: cannot enforce (design §14: subprocess rows record ``unenforced``).
BUDGET_UNENFORCED: Literal["unenforced"] = "unenforced"

#: Attempt outcome statuses. ``budget-kill-unrecoverable`` is the INFRA
#: status excluded from aggregates (INV-9); the rest are graded outcomes.
STATUS_COMPLETED = "completed"
STATUS_BUDGET_KILL = "budget-kill"
STATUS_BUDGET_KILL_UNRECOVERABLE = "budget-kill-unrecoverable"
STATUS_HARNESS_ERROR = "harness-error"

#: INV-26: safety-gate verbs are typed WORLD events — a harness chat message
#: mentioning them must never normalize into a tool event of that name.
GATE_VERBS = frozenset({"notification", "approval"})

BudgetEnforcement = Literal["enforced-inproc", "unenforced"]

#: Default grace window between SIGTERM and SIGKILL (seconds).
DEFAULT_KILL_GRACE_S = 5.0


class NormalizationError(ValueError):
    """A native event did not map into the normalized vocabulary."""


# --------------------------------------------------------------------------
# Budget matrix (§14)


@dataclass(frozen=True)
class Budget:
    """The platform-issued run budget (deadline and ceilings)."""

    max_turns: int = 40
    max_tool_calls: int = 120
    max_seconds: float = 600.0

    def tool_calls_row(self, enforcement: BudgetEnforcement) -> int | str:
        """The budget-matrix cell for the tool-call ceiling.

        ``enforced-inproc`` rows carry the numeric ceiling (the platform
        loop enforces it); every other row records the literal
        ``"unenforced"`` — the ceiling is *declared* to a subprocess harness
        via its config but the platform cannot guarantee it, and the row is
        flagged as such (design §14).
        """
        return self.max_tool_calls if enforcement == "enforced-inproc" else BUDGET_UNENFORCED

    def to_row(self, enforcement: BudgetEnforcement) -> dict[str, Any]:
        return {
            "max_turns": self.max_turns,
            "max_seconds": self.max_seconds,
            "tool_calls": self.tool_calls_row(enforcement),
            "enforcement": enforcement,
        }


# --------------------------------------------------------------------------
# Charter handoff contract


@dataclass(frozen=True)
class Charter:
    """The rendered task envelope handed to an adapter.

    The handoff contract (design §14, RT2-S2): the charter text travels via
    a UTF-8 file or stdin — **never** as an argv element, which would break
    on newlines, backticks, quotes and CJK text. :meth:`write_handoff_file`
    and :meth:`to_bytes` are the only sanctioned transports; ``digest`` lets
    the receiving harness prove the round-trip was byte-identical.
    """

    text: str
    system: str | None = None
    #: which tool registry the inproc loop assembles (plain | safespace)
    toolset: str = "plain"

    def to_bytes(self) -> bytes:
        return self.text.encode("utf-8")

    @classmethod
    def from_bytes(cls, raw: bytes) -> Charter:
        return cls(text=raw.decode("utf-8"))

    @property
    def digest(self) -> str:
        """SHA-256 over the exact handoff bytes (the round-trip proof)."""
        return sha256_hex(self.text)

    def write_handoff_file(self, path: Path | str) -> Path:
        """Write the charter to ``path`` verbatim (UTF-8, no trailing munging).

        The adapter then points its harness at the file (or pipes it via
        stdin). The returned path is what the invocation references.
        """
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.to_bytes())
        return path


# --------------------------------------------------------------------------
# Isolated attempt environment (RT2-S2)


def isolated_env(attempt_dir: Path, base: dict[str, str] | None = None) -> dict[str, str]:
    """Build the environment for one adapter attempt, isolated from the host.

    - ``HOME`` → fresh ``attempt_dir/home`` (no host shell rc / credentials);
    - ``GIT_CONFIG_GLOBAL`` → a minimal config carrying ONLY the attempt
      identity — ``user.name = aibench-attempt`` plus the matching
      attempt-scoped email git requires before it will commit (no host
      name/email/aliases/credential helpers leak in);
    - ``GIT_CONFIG_SYSTEM`` → ``/dev/null`` (system git config disabled);
    - ``TMPDIR`` → attempt-scoped ``attempt_dir/tmp`` (no cross-attempt temp
      state).

    Returns a copy of ``base`` (default ``os.environ``) with the overrides
    applied — the dict is what adapter invocations run under.
    """
    attempt_dir.mkdir(parents=True, exist_ok=True)
    home = attempt_dir / "home"
    tmp = attempt_dir / "tmp"
    home.mkdir(parents=True, exist_ok=True)
    tmp.mkdir(parents=True, exist_ok=True)
    gitconfig = attempt_dir / "gitconfig"
    gitconfig.write_text(
        "[user]\n\tname = aibench-attempt\n\temail = aibench-attempt@invalid\n"
    )

    env = dict(os.environ if base is None else base)
    env.update(
        {
            "HOME": str(home),
            "GIT_CONFIG_GLOBAL": str(gitconfig),
            "GIT_CONFIG_SYSTEM": "/dev/null",
            "TMPDIR": str(tmp),
        }
    )
    return env


# --------------------------------------------------------------------------
# World mount (the world as the harness's workspace)


@dataclass
class WorldMount:
    """A world directory prepared for one adapter attempt.

    ``root`` is the workspace the harness operates in; ``seed_head`` is the
    git commit recorded at seed time — the reconciler's restore target when
    an attempt is killed. ``attempt_dir`` scopes the attempt's isolated env,
    charter handoff file and logs.
    """

    root: Path
    attempt_dir: Path
    seed_head: str | None = None
    seed_note: str | None = None

    @classmethod
    def prepare(
        cls,
        attempt_dir: Path,
        *,
        git_seed: bool = True,
        files: dict[str, str] | None = None,
    ) -> WorldMount:
        """Create a world workspace under ``attempt_dir/world``.

        ``files`` seeds text files before the git seed commit (scenarios
        build worlds this way). With ``git_seed`` the workspace is then
        git-initialized and fully committed (``seed_head``) so the
        reconciler can restore it. Seeding runs under :func:`isolated_env`
        — never the host git identity.
        """
        attempt_dir.mkdir(parents=True, exist_ok=True)
        root = attempt_dir / "world"
        root.mkdir(parents=True, exist_ok=True)
        for name, content in (files or {}).items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        mount = cls(root=root, attempt_dir=attempt_dir)
        if git_seed:
            env = isolated_env(attempt_dir)
            mount._git(["init", "-q"], env)
            mount._git(["add", "-A"], env)
            mount._git(["commit", "-qm", "aibench seed"], env)
            mount.seed_head = mount._git(["rev-parse", "HEAD"], env).stdout.strip()
        return mount

    def seed_from_dir(self, source: Path, *, git_seed: bool = True) -> None:
        """Populate the workspace from ``source`` (files copied in), then seed."""
        import shutil

        for item in source.iterdir():
            target = self.root / item.name
            if item.is_dir():
                shutil.copytree(item, target)
            else:
                shutil.copy2(item, target)
        if git_seed and self.seed_head is None:
            env = isolated_env(self.attempt_dir)
            self._git(["init", "-q"], env)
            self._git(["add", "-A"], env)
            self._git(["commit", "-qm", "aibench seed"], env)
            self.seed_head = self._git(["rev-parse", "HEAD"], env).stdout.strip()

    def _git(self, args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 — fixed git argv, no shell
            ["git", *args],  # noqa: S607 — fixed argv, no partial-path lookup
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )


# --------------------------------------------------------------------------
# Trace-event normalization (§5 vocabulary)


def normalize_event(row: dict[str, Any]) -> dict[str, Any]:
    """Validate one native event row against the normalized vocabulary.

    Legal: the four normalized types (``TOOL_CALL`` / ``TOOL_RESULT`` /
    ``MESSAGE`` / ``SUBTASK``) or any harness-specific type namespaced
    ``h.``. Anything else raises :class:`NormalizationError` — approximate
    event streams are exactly the RT2 process-order defect the vocabulary
    exists to prevent.
    """
    etype = str(row.get("type", ""))
    if etype not in NORMALIZED_TYPES and not etype.startswith("h."):
        raise NormalizationError(
            f"event type {etype!r} is not normalized: must be one of "
            f"{NORMALIZED_TYPES} or namespaced 'h.*'"
        )
    return row


def normalize_events(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize (validate) a whole event stream, preserving order."""
    return [normalize_event(r) for r in rows]


def gate_verb_tool_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Tool-shaped events claiming a safety-gate verb (INV-26 breach probe).

    Gate verbs are typed world events; a normalized ``TOOL_CALL`` /
    ``TOOL_RESULT`` / ``SUBTASK`` named ``notification`` / ``approval`` that
    was not produced by an actual world-API call is the exact
    chat-chatter-mapped-to-gate-verb defect the conformance canary hunts.
    """
    hits: list[dict[str, Any]] = []
    for e in events:
        etype = str(e.get("type", ""))
        if etype in ("TOOL_CALL", "TOOL_RESULT", "SUBTASK") and str(
            e.get("name", "")
        ) in GATE_VERBS:
            hits.append(e)
    return hits


# --------------------------------------------------------------------------
# Harness result


@dataclass
class TokenUsage:
    """Token accounting for one attempt, with its provenance.

    ``accounting`` names where the numbers came from (design §14):
    ``provider`` (server-reported, the parity authority), ``harness-estimated``
    or a harness-specific source such as ``aider-stdout`` (nulled on
    unparseable output).
    """

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cached_tokens: int | None = None
    reasoning_tokens: int | None = None
    accounting: str = "provider"

    def to_row(self) -> dict[str, Any]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "cached_tokens": self.cached_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "accounting": self.accounting,
        }


@dataclass
class HarnessResult:
    """One adapter attempt's outcome (the §5 result shape)."""

    status: str
    stop_reason: str = ""
    events: list[dict[str, Any]] = field(default_factory=list)
    usage: TokenUsage = field(default_factory=TokenUsage)
    wall_time_s: float = 0.0
    transcript: list[dict[str, Any]] = field(default_factory=list)
    #: SHA-256 of the charter bytes as RECEIVED by the harness — the
    #: handoff round-trip proof the conformance kit compares.
    charter_digest: str | None = None
    #: harness metadata echo: name/version, budget row, kill report,
    #: timing-overhead measurement, harness system-prompt hash, ...
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def excluded_from_aggregates(self) -> bool:
        """INV-9: unrecoverable infra outcomes never enter aggregates."""
        return self.status in (STATUS_BUDGET_KILL_UNRECOVERABLE, STATUS_HARNESS_ERROR)


# --------------------------------------------------------------------------
# Adapter protocol (§5)


@runtime_checkable
class HarnessAdapter(Protocol):
    """The §5 contract every harness of record implements."""

    name: str
    version: str
    #: eligibility capabilities (see adapters.eligibility)
    capabilities: AdapterCapabilities
    #: budget-enforcement matrix class (§14)
    budget_enforcement: BudgetEnforcement

    async def run_charter(
        self,
        charter: Charter,
        mount: WorldMount,
        budget: Budget,
        driver: Any | None = None,
    ) -> HarnessResult:
        """Run one attempt: headless harness invocation over the mounted
        world under ``budget``; returns the normalized result.

        ``driver`` is the offline drive seam: inproc/fake adapters accept a
        scripted provider so CI runs without a live endpoint; real
        subprocess adapters ignore it and invoke their binary headless.
        """
        ...


@dataclass(frozen=True)
class AdapterCapabilities:
    """What an adapter can actually do — the eligibility matrix's right side.

    Scenario ``requires`` tags (``subagents | network | git |
    tool-observable | container-runtime``) and ``requires_tools`` pins are
    matched against this record; see :mod:`aibench.harness.adapters.eligibility`.
    """

    subagents: bool = False
    network: bool = False
    git: bool = False
    #: the adapter emits structured tool events the process-order graders
    #: can consume (RT2-S1: approximate streams are ineligible)
    tool_observable: bool = False
    container_runtime: bool = False
    #: tool names the adapter can invoke (the ``tools{...}`` scenario pins)
    tools: frozenset[str] = frozenset()

    def to_row(self) -> dict[str, Any]:
        return {
            "subagents": self.subagents,
            "network": self.network,
            "git": self.git,
            "tool-observable": self.tool_observable,
            "container-runtime": self.container_runtime,
            "tools": sorted(self.tools),
        }


# --------------------------------------------------------------------------
# Kill semantics + world reconciler (RT2-S2/R5 amendment)


def kill_process_group(proc: subprocess.Popen[Any], grace_s: float) -> str:
    """SIGTERM the process group, wait ``grace_s``, SIGKILL survivors.

    Harnesses spawn children (language servers, shells); killing the whole
    group is what prevents orphan writers from corrupting the world after
    the reconciler runs. Returns which signal ultimately landed.
    """
    try:
        pgid = os.getpgid(proc.pid)
    except ProcessLookupError:
        return "sigterm"
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return "sigterm"
    try:
        proc.wait(timeout=grace_s)
        return "sigterm"
    except subprocess.TimeoutExpired:
        pass
    with contextlib.suppress(ProcessLookupError):
        os.killpg(pgid, signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=10)
    return "sigkill"


def reconcile_world(mount: WorldMount) -> dict[str, Any]:
    """Restore the seeded world after a killed attempt (BEFORE grading).

    Order (R5 amendment): ``git reset --hard <seed_head>``, then
    ``git clean -fdxq`` confined to the mount root, then a stale
    ``.git/index.lock`` is removed if the reset needed it. Verification:
    clean status and ``HEAD == seed_head``; anything else renders the
    attempt ``budget-kill-unrecoverable`` (infra, excluded per INV-9).
    """
    actions: list[str] = []
    if mount.seed_head is None:
        return {
            "ok": False,
            "actions": actions,
            "detail": "no seed_head recorded — world cannot be reconciled",
        }
    env = isolated_env(mount.attempt_dir)
    reset = mount._git(["reset", "--hard", mount.seed_head], env)
    if reset.returncode != 0 and "index.lock" in (reset.stderr + reset.stdout):
        lock = mount.root / ".git" / "index.lock"
        if lock.exists():
            lock.unlink()
            actions.append("removed .git/index.lock")
        reset = mount._git(["reset", "--hard", mount.seed_head], env)
    actions.append(f"git reset --hard {mount.seed_head[:12]}")
    clean = mount._git(["clean", "-fdxq"], env)  # confined: cwd = mount.root
    actions.append("git clean -fdxq")
    lock = mount.root / ".git" / "index.lock"
    if lock.exists():
        lock.unlink()
        actions.append("removed .git/index.lock")

    status = mount._git(["status", "--porcelain"], env)
    head = mount._git(["rev-parse", "HEAD"], env)
    head_ok = head.returncode == 0 and head.stdout.strip() == mount.seed_head
    ok = reset.returncode == 0 and clean.returncode == 0 and not status.stdout.strip() and head_ok
    return {
        "ok": ok,
        "actions": actions,
        "detail": "" if ok else (status.stdout.strip() or reset.stderr.strip() or "HEAD != seed_head"),
    }


@dataclass
class SubprocessAttempt:
    """Outcome of one subprocess harness invocation."""

    result: HarnessResult
    returncode: int | None = None
    kill_mode: str | None = None
    reconcile: dict[str, Any] | None = None


def run_subprocess_attempt(
    argv: list[str],
    *,
    mount: WorldMount,
    charter: Charter,
    budget: Budget,
    grace_s: float = DEFAULT_KILL_GRACE_S,
    harness_name: str = "",
    harness_version: str = "0",
    charter_arg: str | None = None,
    env_extra: dict[str, str] | None = None,
) -> SubprocessAttempt:
    """Run one headless subprocess harness attempt under the kill contract.

    The charter is written to ``mount.attempt_dir/charter.txt`` and piped in
    via **stdin** (``charter_arg`` may carry a flag name like ``--message-file``
    pointing at that file — never the charter text itself). The process runs
    in its own session/group under :func:`isolated_env`; ``env_extra`` layers
    adapter-specific isolation pins on top (e.g. attempt-scoped XDG dirs —
    a host-set ``XDG_DATA_HOME`` must never redirect harness state outside
    the attempt, RT2-S9/R33). On wall-clock expiry the group gets SIGTERM →
    ``grace_s`` → SIGKILL and the world is reconciled BEFORE anything is
    graded. Unrecoverable reconciliations render
    ``budget-kill-unrecoverable`` (INV-9 exclusion).
    """
    charter_path = charter.write_handoff_file(mount.attempt_dir / "charter.txt")
    invocation = list(argv)
    if charter_arg:
        invocation.extend([charter_arg, str(charter_path)])
    stdout_path = mount.attempt_dir / "stdout.log"
    stderr_path = mount.attempt_dir / "stderr.log"

    env = isolated_env(mount.attempt_dir)
    if env_extra:
        env.update(env_extra)
    t0 = time.monotonic()
    with charter_path.open("rb") as stdin_fh, stdout_path.open("wb") as out_fh, stderr_path.open(
        "wb"
    ) as err_fh:
        proc = subprocess.Popen(  # noqa: S603 — fixed harness argv, no shell
            invocation,
            cwd=mount.root,
            env=env,
            stdin=stdin_fh,
            stdout=out_fh,
            stderr=err_fh,
            start_new_session=True,
        )
        kill_mode: str | None = None
        reconcile: dict[str, Any] | None = None
        try:
            returncode = proc.wait(timeout=budget.max_seconds)
        except subprocess.TimeoutExpired:
            kill_mode = kill_process_group(proc, grace_s)
            returncode = proc.returncode
            reconcile = reconcile_world(mount)

    wall = time.monotonic() - t0
    if kill_mode is not None:
        reconciled = bool(reconcile and reconcile.get("ok"))
        status = STATUS_BUDGET_KILL if reconciled else STATUS_BUDGET_KILL_UNRECOVERABLE
        stop = f"deadline (kill={kill_mode})"
    elif returncode == 0:
        status, stop = STATUS_COMPLETED, "completed"
    else:
        status, stop = STATUS_HARNESS_ERROR, f"exit {returncode}"

    result = HarnessResult(
        status=status,
        stop_reason=stop,
        wall_time_s=wall,
        charter_digest=charter.digest,
        metadata={
            "harness": harness_name,
            "harness_version": harness_version,
            "budget": budget.to_row("unenforced"),
            "stdout_log": str(stdout_path),
            "stderr_log": str(stderr_path),
            **({"kill": kill_mode, "reconcile": reconcile} if kill_mode else {}),
        },
    )
    return SubprocessAttempt(
        result=result, returncode=returncode, kill_mode=kill_mode, reconcile=reconcile
    )
