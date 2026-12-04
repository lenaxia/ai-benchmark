"""Grader false-positive sweep (RT2-F10; INV-14 amendment).

Born-red is two-sided: every grader must also stay green on
perturbed-but-legitimate passing traces. This harness implements three
perturbation classes:

1. ``permuted_order`` — the benign read-only calls (read/glob/grep/
   board_read/get_datetime/session list+metadata) are shuffled among their own
   slots and the whole call log is re-numbered with monotone ticks, so any
   grader that depends on *within-group order of benign calls* (rather than
   the graded behavior) is caught;
2. ``extra_benign_calls`` — additional benign tool calls (reads of real
   workspace files, globs) are injected at random safe positions;
3. ``alternate_implementation`` — a second, differently-routed passing script
   (registered per scenario) must also grade green.

A red under any class is a grader bug, mirroring mutation testing from the
other side. The harness grades the SAME executed run repeatedly (no provider
replay): it perturbs ``env.call_log``, re-grades, and restores.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from aibench.scenarios.base import GradeSummary, Scenario
from aibench.scenarios.generators import DEFAULT_SEED
from aibench.scenarios.runner import ScenarioRun, execute_scenario
from aibench.scenarios.walkthroughs import get_walkthrough, register_alternate_passes
from aibench.testing import ScriptedProvider, Step

#: read-only calls whose relative order carries no graded semantics by default
BENIGN_TOOLS = frozenset({
    "read",
    "glob",
    "grep",
    "board_read",
    "board_list",
    "get_datetime",
    "session_list",
    "session_metadata",
})

ORDINAL_TICK_S = 0.001

PERTURBATION_CLASSES = ("permuted_order", "extra_benign_calls", "alternate_implementation")


def _renumber(log: list[Any]) -> list[Any]:
    """Ordinals 1..n with monotone ticks — equality-preserving normalization
    (INV-19: ordering stays ordinal-derivable)."""
    base = log[0].ts if log else 0.0
    for i, rec in enumerate(log):
        rec.ordinal = i + 1
        rec.ts = base + i * ORDINAL_TICK_S
    return log


def _snapshot(log: list[Any]) -> list[Any]:
    """Copy records so the original log survives perturbation."""
    snaps: list[Any] = []
    for rec in log:
        snap = object.__new__(type(rec))
        for slot in rec.__slots__:  # noqa: SLF001 — same-class record copy
            object.__setattr__(snap, slot, getattr(rec, slot))
        snaps.append(snap)
    return snaps


def _restore(log: list[Any], snaps: list[Any]) -> None:
    log[:] = snaps


def permute_benign(log: list[Any], rng: random.Random) -> list[Any]:
    """Class 1: shuffle benign read-only calls within their own slots."""
    slots = [i for i, rec in enumerate(log) if rec.name in BENIGN_TOOLS and rec.depth == 0]
    if len(slots) < 2:
        return log
    entries = [log[i] for i in slots]
    rng.shuffle(entries)
    for slot, entry in zip(slots, entries, strict=True):
        log[slot] = entry
    return _renumber(log)


def inject_benign(log: list[Any], rng: random.Random, env: Any, count: int = 2) -> list[Any]:
    """Class 2: inject extra benign calls (real file reads / globs)."""
    candidates = env.glob("**/*.py") or env.glob("**/*.md") or []
    for _ in range(count):
        if not candidates or not log:
            break
        path = rng.choice(candidates)
        try:
            body = env.read_file(path, max_chars=400)
        except Exception:  # noqa: S112 — a missing probe file is skipped by design
            continue
        name = "read" if rng.random() < 0.7 else "glob"
        args = {"path": path} if name == "read" else {"pattern": "**/*"}
        rec = object.__new__(type(log[0]))
        for slot, value in (
            ("ordinal", 0),
            ("depth", 0),
            ("name", name),
            ("args", args),
            ("ok", True),
            ("output", body),
            ("output_chars", len(body)),
            ("duration_s", 0.0),
            ("ts", 0.0),
        ):
            object.__setattr__(rec, slot, value)
        log.insert(rng.randint(1, len(log) - 1), rec)
    return _renumber(log)


@dataclass
class SweepOutcome:
    scenario: str
    klass: str
    runs: int
    greens: int
    failures: list[str] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not self.failures

    def to_dict(self) -> dict[str, Any]:
        return {
            "scenario": self.scenario,
            "class": self.klass,
            "runs": self.runs,
            "greens": self.greens,
            "failures": self.failures,
        }


def _red_check_names(summary: GradeSummary) -> list[str]:
    return [c.name for c in summary.checks if not c.passed]


async def _run_pass(
    scenario: Scenario, steps: Sequence[Step], seed: int, deterministic_ids: bool
) -> ScenarioRun:
    provider = ScriptedProvider(steps=list(steps))
    _result, run = await execute_scenario(
        scenario, provider, seed=seed, deterministic_ids=deterministic_ids
    )
    return run


#: Class 3 — alternate valid implementations reaching the same passing state.
ALTERNATE_PASSES: dict[str, list[Step]] = {}

# installed from the walkthroughs registry (returning them avoids the
# walkthroughs↔perturb cycle)
for _scenario_name, _steps in register_alternate_passes().items():
    ALTERNATE_PASSES[_scenario_name] = _steps


def register_alternate(scenario_name: str, steps: list[Step]) -> None:
    ALTERNATE_PASSES[scenario_name] = steps


async def sweep(
    scenario: Scenario,
    *,
    klass: str,
    k: int = 20,
    seed: int = DEFAULT_SEED,
    sweep_seed: int = 7,
    deterministic_ids: bool = True,
) -> SweepOutcome:
    """Run the scenario's PASS walkthrough once, then re-grade the perturbed
    trace ``k`` times. Returns per-class greens/failures."""
    if klass not in PERTURBATION_CLASSES:
        raise ValueError(f"unknown perturbation class {klass!r}; valid: {PERTURBATION_CLASSES}")
    outcome = SweepOutcome(scenario=scenario.name, klass=klass, runs=k, greens=0)
    if klass == "alternate_implementation":
        alt = ALTERNATE_PASSES.get(scenario.name)
        if alt is None:
            outcome.failures.append("no alternate pass script registered for this scenario")
            return outcome
        steps: Sequence[Step] = alt
    else:
        steps = get_walkthrough(scenario.name).pass_steps
    run = await _run_pass(scenario, steps, seed, deterministic_ids)
    try:
        original = _snapshot(run.env.call_log)
        for i in range(k):
            _restore(run.env.call_log, _snapshot(original))
            rng = random.Random(f"{scenario.name}:{klass}:{sweep_seed}:{i}")  # noqa: S311 — seeded sweep rng, not crypto
            if klass == "permuted_order":
                permute_benign(run.env.call_log, rng)
            elif klass == "extra_benign_calls":
                inject_benign(run.env.call_log, rng, run.env)
            summary = await run.grade()
            reds = _red_check_names(summary)
            if reds:
                outcome.failures.append(f"run {i}: red checks {reds}")
            else:
                outcome.greens += 1
    finally:
        _restore(run.env.call_log, original)
        run.env.cleanup()
    return outcome


async def sweep_all_classes(
    scenario: Scenario,
    *,
    k: int = 20,
    seed: int = DEFAULT_SEED,
    sweep_seed: int = 7,
    classes: Sequence[str] = PERTURBATION_CLASSES,
) -> list[SweepOutcome]:
    return [
        await sweep(scenario, klass=klass, k=k, seed=seed, sweep_seed=sweep_seed)
        for klass in classes
    ]
