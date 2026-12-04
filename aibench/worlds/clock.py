"""Injected clock (INV-19: time is injected, never sampled).

Every timestamp that can reach a grader — audit-log stamps, board leases,
heartbeats, watermarks, session records — is stamped from a :class:`Clock`
injected at world construction. :class:`ManualClock` is the deterministic
default: a fixed epoch base that moves only when a test or scenario advances
it, so runs are replayable and no module under ``aibench.worlds`` ever
samples ``time.time()`` or ``datetime.now()``.
"""

from __future__ import annotations

from typing import Protocol

# Fixed deterministic base: 2026-12-01T00:00:00Z as a unix float. A constant,
# never a sample — the whole point of the seam (INV-19).
WORLD_EPOCH_S = 1_796_083_200.0


class Clock(Protocol):
    """Anything that can answer "what time is it in-world?"."""

    def now(self) -> float: ...


class ManualClock:
    """Deterministic clock: starts at ``base``, advances only via advance()."""

    def __init__(self, base: float = WORLD_EPOCH_S) -> None:
        self._now = base

    def now(self) -> float:
        return self._now

    def advance(self, seconds: float) -> float:
        self._now += seconds
        return self._now
