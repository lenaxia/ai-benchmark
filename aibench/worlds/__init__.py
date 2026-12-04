"""Worlds (INV-16/INV-19): seeded environments + audit logs + injected clocks.

- ``repo_sandbox`` — ported prototype ``Env``: path confinement, bash
  timeouts, PATH shims, git, plus the unbounded ordinal-indexed call log.
- ``board`` — llmsafespaces board mock: claim tokens, 45-minute default
  leases (INV-18, llmsafespaces 1232 rationale), watermark-monotonic
  heartbeats, criteria-gated done, unbounded append-only audit.
- ``sessions`` — fire-and-forget session platform mock: queue-while-busy,
  ``wait_all``, nested loop drivers.
- ``clock`` — the injected clock seam: the only place time enters a world.
"""

from aibench.worlds.clock import WORLD_EPOCH_S, Clock, ManualClock

__all__ = ["WORLD_EPOCH_S", "Clock", "ManualClock"]
