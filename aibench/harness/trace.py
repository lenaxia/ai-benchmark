"""Normalized TraceEvent stream (design §5) — the adapter-neutral substrate.

Every adapter (inproc now; opencode/pi/aider later) normalizes its native
activity into this vocabulary so process-order graders (red-before-edit,
evidence-before-flag, sibling-file safety) consume ONE event language:

- ``TOOL_CALL   {name, args_sha, ordinal, t_rel, depth, call_id}``
- ``TOOL_RESULT {name, args_sha, ok, duration_s, output_chars, ...}``
- ``MESSAGE     {role, content_chars, content_sha, ...}``
- ``SUBTASK     {phase, session_id, toolset, ...}`` (nested loop boundaries)
- ``h.*``       harness-specific events (inproc: ``h.loop_start``, ``h.turn``,
  ``h.stop``, ``h.sampling``)

Ordinals are strictly monotonic over the shared recorder (parent and every
nested child loop append to the same stream, tagged with their loop depth).
``t_rel`` is elapsed seconds from recorder creation, derived from the injected
world clock (INV-19) — never host wall-clock time. Events are plain JSON-
serializable dicts after :meth:`TraceEvent.to_dict` and round-trip through
:meth:`TraceEvent.from_dict`.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from aibench.worlds.clock import Clock

#: The four normalized event types; everything else must be namespaced ``h.``.
NORMALIZED_TYPES = ("TOOL_CALL", "TOOL_RESULT", "MESSAGE", "SUBTASK")

_EVENT_KEYS = ("type", "ordinal", "t_rel", "depth")


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class TraceEvent:
    """One normalized event: envelope (type/ordinal/t_rel/depth) + payload."""

    type: str
    ordinal: int
    t_rel: float
    depth: int
    fields: dict[str, Any] = field(default_factory=dict)

    @property
    def is_harness_specific(self) -> bool:
        return self.type.startswith("h.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "ordinal": self.ordinal,
            "t_rel": self.t_rel,
            "depth": self.depth,
            **self.fields,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TraceEvent:
        rest = {k: v for k, v in data.items() if k not in _EVENT_KEYS}
        return cls(
            type=str(data["type"]),
            ordinal=int(data["ordinal"]),
            t_rel=float(data["t_rel"]),
            depth=int(data["depth"]),
            fields=rest,
        )


class TraceRecorder:
    """Append-only normalized event stream; one per run, shared by all depths."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._t0 = clock.now()
        self.events: list[TraceEvent] = []

    def emit(self, event_type: str, depth: int, **fields: Any) -> TraceEvent:
        event = TraceEvent(
            type=event_type,
            ordinal=len(self.events) + 1,
            t_rel=self._clock.now() - self._t0,
            depth=depth,
            fields=dict(fields),
        )
        self.events.append(event)
        return event

    def to_dicts(self) -> list[dict[str, Any]]:
        return [e.to_dict() for e in self.events]

    @classmethod
    def from_dicts(cls, rows: list[dict[str, Any]], clock: Clock) -> TraceRecorder:
        """Rebuild a recorder from its serialized form (grader/test path)."""
        rec = cls(clock)
        rec.events = [TraceEvent.from_dict(r) for r in rows]
        return rec
