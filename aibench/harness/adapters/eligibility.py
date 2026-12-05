"""Scenario x adapter eligibility matrix (design §5/§14, docs 03 §7).

Scenarios declare what they NEED (``requires`` tags + ``requires_tools``
pins); adapters declare what they HAVE (:class:`AdapterCapabilities`).
Ineligible pairings render ``skipped(reason)`` rows — **never zeros** — so
support changes stay loud and cross-harness tables cannot silently average
over missing capability (docs 03: "board-family and process-order scenarios
are ``skipped(reason)``, never zeros").

The matrix is versioned (:data:`ELIGIBILITY_MATRIX_VERSION` + a content
digest): any capability or scenario-support change moves the digest, and a
version bump is the loud signal that published eligibility changed
(ADR-0006's "eligibility published upfront" discipline).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from aibench.harness.trace import sha256_hex

if TYPE_CHECKING:
    from aibench.harness.adapters.base import AdapterCapabilities

#: The scenario ``requires`` tag vocabulary.
REQUIRES_TAGS = ("subagents", "network", "git", "tool-observable", "container-runtime")

#: Map a requires-tag to the AdapterCapabilities field it consults.
TAG_TO_CAPABILITY: dict[str, str] = {
    "subagents": "subagents",
    "network": "network",
    "git": "git",
    "tool-observable": "tool_observable",
    "container-runtime": "container_runtime",
}

#: Bump on ANY change to adapter capabilities or scenario requires-tags —
#: published eligibility must move loudly, not silently (ADR-0006).
#: v2: board-walk-to-review + board-epic-lane declare ``tool-observable``
#: (their graders ride board-audit event order), closing the board family
#: under subprocess adapters (ADR-0006 coding-subset scope).
#: v3: P3 multilingual axis (+10 zh-Hant / zh-Hant+bpmf coding rows) and the
#: C8/C20 coding-ext scenarios join the library; C20 variants declare
#: ``git``. Published per-harness expected-eligibility lists move with this
#: bump (aider +12 content-graded rows; TEST_PLAN §1 tables updated).
ELIGIBILITY_MATRIX_VERSION = "3"


class _ScenarioLike(Protocol):
    """The slice of Scenario eligibility reads (keeps this module import-light)."""

    name: str
    requires: frozenset[str]
    requires_tools: dict[str, str]


@dataclass(frozen=True)
class Requires:
    """A scenario's declared needs, parsed from its tags + tool pins."""

    tags: frozenset[str] = frozenset()
    tools: dict[str, str] = field(default_factory=dict)

    @classmethod
    def of(cls, scenario: _ScenarioLike) -> Requires:
        unknown = set(scenario.requires) - set(REQUIRES_TAGS)
        if unknown:
            raise ValueError(
                f"scenario {scenario.name}: unknown requires tags {sorted(unknown)}; "
                f"vocabulary is {REQUIRES_TAGS} (+ requires_tools for tool pins)"
            )
        return cls(tags=frozenset(scenario.requires), tools=dict(scenario.requires_tools))


@dataclass(frozen=True)
class Eligibility:
    """One pairing's verdict: eligible, or skipped with the reason."""

    eligible: bool
    reason: str | None = None

    @property
    def skipped(self) -> bool:
        return not self.eligible


def check_eligibility(scenario: _ScenarioLike, capabilities: AdapterCapabilities) -> Eligibility:
    """Match a scenario's requires against an adapter's capabilities.

    Any unmet tag or absent tool pin yields a skipped verdict whose reason
    names scenario, adapter-side gap and the specific requirement — the row
    carries that reason forward verbatim.
    """
    req = Requires.of(scenario)
    for tag in sorted(req.tags):
        cap_field = TAG_TO_CAPABILITY[tag]
        if not getattr(capabilities, cap_field):
            return Eligibility(
                eligible=False,
                reason=f"scenario requires {tag}; adapter lacks capability {cap_field}",
            )
    for tool, pin in sorted(req.tools.items()):
        if tool not in capabilities.tools:
            return Eligibility(
                eligible=False,
                reason=f"scenario requires tool {tool!r} (pin {pin!r}); adapter does not expose it",
            )
    return Eligibility(eligible=True)


def skipped_row(
    scenario: _ScenarioLike,
    adapter_name: str,
    eligibility: Eligibility,
) -> dict[str, Any]:
    """The results-row rendering of an ineligible pairing.

    ``score``/``passed`` are ``None`` — a skip is NOT a zero: it must not
    drag a cross-harness mean down, it must be excluded (and visibly
    reasoned) instead.
    """
    reason = eligibility.reason or "skipped"
    return {
        "scenario": scenario.name,
        "adapter": adapter_name,
        "status": "skipped",
        "score": None,
        "passed": None,
        "passed_strict": None,
        "reason": reason,
    }


def matrix_row(adapter_name: str, capabilities: AdapterCapabilities) -> dict[str, Any]:
    return {"adapter": adapter_name, "capabilities": capabilities.to_row()}


def render_matrix(
    adapters: list[tuple[str, AdapterCapabilities]],
    scenarios: list[_ScenarioLike],
) -> dict[str, Any]:
    """The versioned eligibility matrix: adapter capabilities x scenario verdicts.

    ``digest`` is a SHA-256 over the canonical matrix content — a support
    change anywhere moves it. Consumers compare digests (and the
    :data:`ELIGIBILITY_MATRIX_VERSION`) across runs so eligibility shifts
    are loud, never silent.
    """
    rows = [matrix_row(name, caps) for name, caps in adapters]
    cells = [
        {
            "scenario": s.name,
            "adapter": name,
            **(
                {"status": "eligible"}
                if (e := check_eligibility(s, caps)).eligible
                else {"status": "skipped", "reason": e.reason}
            ),
        }
        for name, caps in adapters
        for s in scenarios
    ]
    body = {"version": ELIGIBILITY_MATRIX_VERSION, "adapters": rows, "cells": cells}
    return {
        **body,
        "digest": sha256_hex(json.dumps(body, sort_keys=True, separators=(",", ":"))),
    }


# The wire shape ``requires_of`` aliases for scenario authors.
requires_of = Requires.of
