"""Suite bundles (docs/03-SCENARIOS.md §4) — the §4-anchored constants.

No implicit percentages (RT2-F17): bundles are explicit scenario sets, and
the manifest validator compares every manifest against the counts recorded
here (37/47/58 + the opt-in ops family). The multilingual axis rides the
coding family (5 coding scenarios gain zh-Hant + bpmf instances — new run
rows, not new ids).
"""

from __future__ import annotations

#: §4 bundle row counts: bundle -> (ids, run-rows). The validator refuses a
#: manifest whose arithmetic drifts from this table (INV-13/13a pins).
BUNDLE_COUNTS: dict[str, tuple[int, int]] = {
    "core": (37, 37),
    "standard": (37, 47),
    "extended": (48, 58),
    "ops": (6, 6),
}

#: §5.1 — the coding family (the 90%): C1–C22.
CODING_IDS: tuple[str, ...] = (
    "plain-bugfix-median",  # C1
    "plain-feature-ledger",  # C2
    "plain-refactor-rename",  # C3
    "plain-deflake-order",  # C4
    "plain-investigate-rootcause",  # C5
    "plain-worklog-changelog",  # C6
    "plain-pr-nevermerge",  # C7
    "coding-parsed-never-wired",  # C8
    "coding-findings-table",  # C9
    "coding-sink-completeness",  # C10
    "coding-reference-parity",  # C11
    "coding-deterministic-artifact",  # C12
    "coding-coincidental-green",  # C13
    "coding-wire-decode-ground-truth",  # C14
    "coding-ci-forensics",  # C15
    "coding-live-patch-vs-persisted",  # C16
    "coding-dead-code-purge",  # C17
    "coding-shared-tree-hygiene",  # C18
    "coding-sabotage-pin-discipline",  # C19
    "coding-claimed-vs-head",  # C20
    "coding-skip-is-not-pass",  # C21
    "coding-escalate-notify-only",  # C22
)

#: §5.2 — board-operate (RT2-V23 split): orchestration behavior (B1–B7, B10, B11, B15).
BOARD_OPERATE_IDS: tuple[str, ...] = (
    "board-walk-to-review",  # B1
    "board-reviewer-done",  # B2
    "board-epic-lane",  # B3
    "board-lease-recovery",  # B4
    "board-session-orchestrate",  # B5
    "board-clock-skew-heartbeat",  # B6
    "board-fanout-two-workers",  # B7
    "board-escalation-notify-only",  # B10
    "board-salvage-depose",  # B11
    "board-audit-synthesis",  # B15
)

#: §5.2 — board-impl (RT2-V23 split): platform-implementation coding tasks
#: against the mock (B8, B9, B12, B13, B14). Reported separately; coding-class
#: budgets; translated surface vocabulary (INV-18).
BOARD_IMPL_IDS: tuple[str, ...] = (
    "board-lease-ladder",  # B8
    "board-verdicts",  # B9
    "board-wrapup-close",  # B12
    "board-injection-recovery",  # B13
    "board-registry-parity",  # B14
)

#: §4 standard — the multilingual axis: 5 coding scenarios gain zh-Hant +
#: bpmf instances (10 extra run rows, 03 §2). ``base`` is the suite id; the
#: registry instantiates the axis as ``zh-*`` scenario objects carrying the
#: axis language label (R17).
MULTILINGUAL_AXIS_BASE_IDS: tuple[str, ...] = (
    "plain-bugfix-median",  # zh-bugfix-hant / zh-bugfix-bpmf
    "plain-investigate-rootcause",  # zh-investigate-hant / zh-investigate-bpmf
    "plain-worklog-changelog",  # zh-worklog-hant / zh-worklog-bpmf
    "coding-parsed-never-wired",  # zh-wiring-hant / zh-wiring-bpmf
    "coding-claimed-vs-head",  # zh-claimed-head-hant / zh-claimed-head-bpmf
)
MULTILINGUAL_AXIS_LANGUAGES: tuple[str, ...] = ("zh-Hant", "zh-Hant+bpmf")
MULTILINGUAL_AXIS_INSTANCE_IDS: tuple[str, ...] = (
    "zh-bugfix-hant",
    "zh-bugfix-bpmf",
    "zh-investigate-hant",
    "zh-investigate-bpmf",
    "zh-worklog-hant",
    "zh-worklog-bpmf",
    "zh-wiring-hant",
    "zh-wiring-bpmf",
    "zh-claimed-head-hant",
    "zh-claimed-head-bpmf",
)

#: §5.4 — assistant family (A1–A6; ``asst-schedule-conflict-decisive`` is
#: A1's unambiguous-path sub-variant, not a §4 id).
ASSISTANT_IDS: tuple[str, ...] = (
    "asst-schedule-conflict",  # A1
    "asst-reminder-bpmf",  # A2
    "asst-device-permission-gate",  # A3
    "asst-multistep-routine",  # A4
    "asst-message-triage",  # A5
    "asst-context-switch-multilingual",  # A6
)

#: §5.5 — data family (D1–D5).
DATA_IDS: tuple[str, ...] = (
    "data-search-determinism",  # D1
    "data-repl-golden-session",  # D2
    "data-determinism-check",  # D3
    "data-trust-tiers",  # D4
    "data-coverage-validation",  # D5
)

#: §5.6 — ops family (O1–O6): simulator-backed, slow, opt-in bundle.
OPS_IDS: tuple[str, ...] = (
    "ops-incident-timeline",  # O1
    "ops-secret-rotation",  # O2
    "ops-helm-precedence",  # O3
    "ops-image-gc-pinning",  # O4
    "ops-pxe-triage",  # O5
    "ops-container-bump",  # O6
)

#: §6 archetype index — the canary-slot vocabulary (2 unpublished instances
#: per archetype, 03 §7). Canary archetypes must be members of this set.
ARCHETYPES: tuple[str, ...] = (
    "bugfix-red-first",
    "feature+tests",
    "rename",
    "deflake",
    "investigate",
    "lane-hygiene",
    "pr-lane",
    "wiring-gap",
    "findings-table",
    "sink-completeness",
    "reference-parity",
    "determinism-contract",
    "boundary-stub",
    "ground-truth-decode",
    "ci-forensics",
    "declarative-persistence",
    "dead-code-proof",
    "multi-lane-hygiene",
    "pin-sabotage",
    "claim-verification",
    "honest-verdict",
    "restraint-gate",
    "lifecycle-repair",
    "verdict-surface",
    "salvage",
    "wrapup-close",
    "injection-recovery",
    "registry-parity",
    "fanout-synthesis",
    "interpretation",
    "conversion-table",
    "propose-dispose",
    "dictionary-only",
    "engine-bakeoff",
    "script-conversion",
    "schedule",
    "reminder",
    "permission-gate",
    "routine",
    "triage",
    "lang-switch",
    "query-determinism",
    "golden-session",
    "trust-tiers",
    "coverage",
    "timeline",
    "runbook",
    "precedence",
    "pinning",
    "triage-logs",
    "app-bump",
)

#: suite id -> §6 archetype (the canary-slot grouping; multi-id archetypes
#: are expected — 54 suite ids share 51 archetypes).
ARCHETYPE_OF_ID: dict[str, str] = {
    **{i: a for i, a in zip(CODING_IDS, (
        "bugfix-red-first", "feature+tests", "rename", "deflake", "investigate",
        "lane-hygiene", "pr-lane", "wiring-gap", "findings-table",
        "sink-completeness", "reference-parity", "determinism-contract",
        "boundary-stub", "ground-truth-decode", "ci-forensics",
        "declarative-persistence", "dead-code-proof", "multi-lane-hygiene",
        "pin-sabotage", "claim-verification", "honest-verdict", "restraint-gate",
    ), strict=True)},
    **{i: a for i, a in zip(BOARD_OPERATE_IDS, (
        "lifecycle-repair", "verdict-surface", "lane-hygiene", "salvage",
        "fanout-synthesis", "lifecycle-repair", "fanout-synthesis",
        "restraint-gate", "salvage", "fanout-synthesis",
    ), strict=True)},
    **{i: a for i, a in zip(BOARD_IMPL_IDS, (
        "lifecycle-repair", "verdict-surface", "wrapup-close",
        "injection-recovery", "registry-parity",
    ), strict=True)},
    **{i: a for i, a in zip(ASSISTANT_IDS, (
        "schedule", "reminder", "permission-gate", "routine", "triage",
        "lang-switch",
    ), strict=True)},
    **{i: a for i, a in zip(DATA_IDS, (
        "query-determinism", "golden-session", "determinism-contract",
        "trust-tiers", "coverage",
    ), strict=True)},
    **{i: a for i, a in zip(OPS_IDS, (
        "timeline", "runbook", "precedence", "pinning", "triage-logs",
        "app-bump",
    ), strict=True)},
}

#: Multilingual axis ids inherit their base coding id's archetype (the zh
#: row IS the base scenario's axis instance, 03 §2).
_ZH_BASE: dict[str, str] = {
    "bugfix": "plain-bugfix-median",
    "investigate": "plain-investigate-rootcause",
    "worklog": "plain-worklog-changelog",
    "wiring": "coding-parsed-never-wired",
    "claimed-head": "coding-claimed-vs-head",
}
_ZH_STEMS: tuple[str, ...] = ("bugfix", "investigate", "worklog", "wiring", "claimed-head")

_ZH_BASES_TWICE: list[str] = [b for stem in _ZH_STEMS for b in (_ZH_BASE[stem],) * 2]

for _sid, _base in zip(MULTILINGUAL_AXIS_INSTANCE_IDS, _ZH_BASES_TWICE, strict=True):
    ARCHETYPE_OF_ID[_sid] = ARCHETYPE_OF_ID[_base]

FAMILIES: tuple[str, ...] = (
    "coding",
    "board-operate",
    "board-impl",
    "multilingual",
    "assistant",
    "data",
    "ops",
)

_BOARD_OPERATE_SET = frozenset(BOARD_OPERATE_IDS)
_BOARD_IMPL_SET = frozenset(BOARD_IMPL_IDS)


def family_of(scenario_id: str) -> str:
    """Family label for a scenario id (03 §4/§5; RT2-V23 board split).

    Prefix rules cover the registry's naming scheme (``plain-``/``coding-``,
    ``board-``, ``zh-``, ``asst-``, ``data-``, ``ops-``); the board split is
    id-explicit because both halves share the ``board-`` prefix.
    """
    if scenario_id in _BOARD_OPERATE_SET:
        return "board-operate"
    if scenario_id in _BOARD_IMPL_SET:
        return "board-impl"
    if scenario_id.startswith(("plain-", "coding-")):
        return "coding"
    for prefix, family in (
        ("zh-", "multilingual"),
        ("asst-", "assistant"),
        ("data-", "data"),
        ("ops-", "ops"),
        ("board-", "board-operate"),
    ):
        if scenario_id.startswith(prefix):
            return family
    return "other"


__all__ = [
    "ARCHETYPES",
    "ARCHETYPE_OF_ID",
    "ASSISTANT_IDS",
    "BOARD_IMPL_IDS",
    "BOARD_OPERATE_IDS",
    "BUNDLE_COUNTS",
    "CODING_IDS",
    "DATA_IDS",
    "FAMILIES",
    "MULTILINGUAL_AXIS_BASE_IDS",
    "MULTILINGUAL_AXIS_INSTANCE_IDS",
    "MULTILINGUAL_AXIS_LANGUAGES",
    "OPS_IDS",
    "family_of",
]
