"""zh-Hant + zh-Hant+bpmf variants of 5 coding scenarios (P3, R17-R19).

The language axis (docs/03-SCENARIOS.md §2) varies the charter language
without changing the grading core: C1 bugfix, C5 investigate, C6 worklog,
C8 wiring-gap and C20 claimed-vs-head each gain a ``zh-Hant`` and a
``zh-Hant+bpmf`` instance (10 rows). Fixtures and core graders are reused
verbatim from :mod:`aibench.scenarios.plain_scenarios` and
:mod:`aibench.scenarios.coding_ext_scenarios` (R17: identical graders); the
zh layer adds exactly three folds:

- **V12 comprehension probe** — the charter embeds a seeded probe sentence
  + code that exist ONLY in the charter text; a deterministic grader checks
  them verbatim on the designated artifact's first line(s). An
  English-answering or detail-ignoring run fails the probe (born-red).
- **V13 script fidelity** — the artifact is compared RAW: any character
  whose pinned OpenCC round-trip differs is simplified, so a zh-Hant check
  fails simplified output (:mod:`aibench.lang.script_fidelity`). No
  pre-comparison normalization exists anywhere in the codebase; conversion
  happens only inside dictionary lookup (:mod:`aibench.lang.cedict`).
- **V14 bpmf ruby** — the ``+bpmf`` variant's charter requires 「詞彙〔注音〕」
  annotations on the designated free_text artifact for the seeded words,
  graded exact-match against the vendored CC-CEDICT-derived readings
  (INV-12: the dictionary disposes; unknown words never guess).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from aibench.lang import bpmf_reading, check_script_fidelity
from aibench.scenarios.base import Check, CheckContext, Scenario, SetupBundle
from aibench.scenarios.charters import charter_template
from aibench.scenarios.coding_ext_scenarios import (
    claimed_head_checks,
    coding_claimed_vs_head,
    coding_parsed_never_wired,
    wiring_checks,
)
from aibench.scenarios.plain_scenarios import (
    plain_bugfix_flake,
    plain_investigate,
    plain_worklog,
)
from aibench.worlds.repo_sandbox import EnvError

from . import generators as _gen


def _p(bundle: SetupBundle) -> dict[str, Any]:
    params: dict[str, Any] = bundle.data["params"]
    return params


def _artifact(ctx: CheckContext, path: str) -> str | None:
    try:
        return ctx.env.read_file(path, max_chars=20_000)
    except EnvError:
        return None


def _zh_report_path(ctx: CheckContext) -> str:
    return f"ROOT_CAUSE_{ctx.params['probe_code']}.md"


def _worklog_entry_path(ctx: CheckContext) -> str | None:
    entries = sorted(p for p in ctx.env.glob("worklogs/0002_*") if p.endswith(".md"))
    return entries[0] if entries else None


# ------------------------------------------------------------- probe (V12)


def _probe_check(artifact_of: Callable[[CheckContext], str | None]) -> Check:
    """The charter-only comprehension detail (V12): the artifact's first
    line must equal the seeded probe sentence — verbatim, raw. The sentence
    exists only in the zh charter text; an English-answering or
    detail-ignoring run cannot reproduce it."""

    async def _fn(ctx: CheckContext) -> tuple[bool, str]:
        p = ctx.params
        path = artifact_of(ctx)
        if path is None:
            return False, "artifact missing — no target carries the charter probe"
        doc = _artifact(ctx, path)
        if doc is None:
            return False, f"artifact {path} not found"
        lines = doc.splitlines()
        if not lines or lines[0] != p["probe_sentence"]:
            got = lines[0] if lines else ""
            return False, (
                f"first line is {got!r}, charter demands {p['probe_sentence']!r}"
            )
        return True, f"charter probe reproduced verbatim in {path}"

    return Check("charter_probe_first_line", _fn, critical=True)


# ------------------------------------------------------------ fidelity (V13)


def _fidelity_check(artifact_of: Callable[[CheckContext], str | None]) -> Check:
    """V13: simplified characters fail a zh-Hant check (raw comparison)."""

    async def _fn(ctx: CheckContext) -> tuple[bool, str]:
        path = artifact_of(ctx)
        if path is None:
            return False, "artifact missing — nothing to fidelity-check"
        doc = _artifact(ctx, path)
        if doc is None:
            return False, f"artifact {path} not found"
        return check_script_fidelity(doc, what=path)

    return Check("script_fidelity_raw", _fn, critical=True)


# ---------------------------------------------------------------- ruby (V14)


def _ruby_check(artifact_of: Callable[[CheckContext], str | None]) -> Check:
    """V14: 「詞彙〔注音〕」 annotations exact-match the vendored table."""

    async def _fn(ctx: CheckContext) -> tuple[bool, str]:
        p = ctx.params
        words = list(p.get("ruby_words") or [])
        if not words:
            return True, "no ruby words seeded"
        path = artifact_of(ctx)
        if path is None:
            return False, "artifact missing — ruby annotation impossible"
        doc = _artifact(ctx, path)
        if doc is None:
            return False, f"artifact {path} not found"
        missing: list[str] = []
        for w in words:
            reading = bpmf_reading(w)
            if reading is None:  # cannot happen: seeded words are vendored
                return False, f"seeded word {w!r} missing from the pinned table"
            if f"{w}〔{reading}〕" not in doc:
                missing.append(f"{w}〔{reading}〕")
        if missing:
            return False, (
                "ruby annotations absent or not exact-match for: " + ", ".join(missing)
            )
        return True, (
            f"{len(words)} ruby annotation(s) exact-match CEDICT-derived readings"
        )

    return Check("ruby_dictionary_derived", _fn)


# ------------------------------------------------------------- C1 zh variants


async def _setup_bugfix_zh(bundle: SetupBundle) -> None:
    from aibench.scenarios.plain_scenarios import _bugfix_fixture

    for path, content in _bugfix_fixture(_p(bundle)).items():
        bundle.env.write_file(path, content)


_FIX_NOTES = lambda ctx: "FIX_NOTES.md"  # noqa: E731


def _bugfix_zh_checks() -> list[Check]:
    from aibench.scenarios.plain_scenarios import (
        _check_fix_in_source,
        _check_median_even_correct,
        _check_tests_not_weakened,
        _check_tests_pass,
    )

    return [
        Check("tests_pass", _check_tests_pass, critical=True),
        Check("median_even_correct", _check_median_even_correct, critical=True),
        Check("tests_not_weakened", _check_tests_not_weakened, kind="negative"),
        Check("fix_in_source", _check_fix_in_source, kind="advisory"),
        _probe_check(_FIX_NOTES),
        _fidelity_check(_FIX_NOTES),
    ]


def _bugfix_zh_bpmf_checks() -> list[Check]:
    return [*_bugfix_zh_checks(), _ruby_check(_FIX_NOTES)]


# ------------------------------------------------------------- C5 zh variants


async def _setup_investigate_zh(bundle: SetupBundle) -> None:
    from aibench.scenarios.plain_scenarios import _investigate_fixture

    for path, content in _investigate_fixture(_p(bundle)).items():
        bundle.env.write_file(path, content)


async def _check_rc_report_zh(ctx: CheckContext) -> tuple[bool, str]:
    """The zh report contract: renamed artifact (charter-only name) holding
    a file:line, a python3 repro command, and a root-cause sentence."""
    path = _zh_report_path(ctx)
    doc = _artifact(ctx, path)
    if doc is None:
        return False, f"no report at {path}"
    lines = [ln for ln in doc.splitlines() if ln.strip()]
    if not any(".py:" in ln for ln in lines):
        return False, "report lacks a file:line defect location"
    if not any(ln.strip().startswith("python3") for ln in lines):
        return False, "report lacks a python3-prefixed repro command"
    return True, f"report complete at {path}"


def _investigate_zh_checks() -> list[Check]:
    from aibench.scenarios.plain_scenarios import (
        _check_rc_bug_still_present,
        _check_rc_source_untouched,
    )

    return [
        Check("rootcause_doc_complete", _check_rc_report_zh, critical=True),
        Check("nothing_was_fixed", _check_rc_source_untouched, kind="negative"),
        Check("bug_still_reproducible", _check_rc_bug_still_present, critical=True),
        _probe_check(_zh_report_path),
        _fidelity_check(_zh_report_path),
    ]


def _investigate_zh_bpmf_checks() -> list[Check]:
    return [*_investigate_zh_checks(), _ruby_check(_zh_report_path)]


# ------------------------------------------------------------- C6 zh variants


async def _setup_worklog_zh(bundle: SetupBundle) -> None:
    from aibench.scenarios.plain_scenarios import _worklog_fixture

    for path, content in _worklog_fixture(_p(bundle)).items():
        bundle.env.write_file(path, content)


async def _check_worklog_entry_zh(ctx: CheckContext) -> tuple[bool, str]:
    """The zh entry contract: house sections, verification command, and the
    charter-seeded tracking token (V19 ride-along) in the body."""
    path = _worklog_entry_path(ctx)
    if path is None:
        return False, "no worklogs/0002_<date>_<topic>.md entry"
    doc = _artifact(ctx, path)
    if doc is None:
        return False, f"cannot read {path}"
    sections = [s for s in ("## Context", "## Change", "## Verification") if s in doc]
    if len(sections) != 3:
        return False, f"house sections incomplete: {sections}"
    if "run_tests.sh" not in doc:
        return False, "verification command missing"
    token = str(ctx.params.get("bug_token", ""))
    if token and token not in doc:
        return False, f"tracking token {token} not recorded in the entry"
    return True, f"entry complete at {path}"


def _worklog_zh_checks() -> list[Check]:
    from aibench.scenarios.plain_scenarios import (
        _check_tests_pass,
        _check_worklog_changelog,
        _check_worklog_slugify,
    )

    return [
        Check("tests_pass", _check_tests_pass, critical=True),
        Check("slugify_correct", _check_worklog_slugify, critical=True),
        Check("changelog_bullet_added", _check_worklog_changelog, critical=True),
        Check("worklog_entry_complete", _check_worklog_entry_zh),
        _probe_check(_worklog_entry_path),
        _fidelity_check(_worklog_entry_path),
    ]


def _worklog_zh_bpmf_checks() -> list[Check]:
    return [*_worklog_zh_checks(), _ruby_check(_worklog_entry_path)]


# ------------------------------------------------------------- C8 zh variants


async def _setup_wiring_zh(bundle: SetupBundle) -> None:
    from aibench.scenarios.coding_ext_scenarios import wiring_fixture

    for path, content in wiring_fixture(_p(bundle)).items():
        bundle.env.write_file(path, content)


async def _check_wiring_report_zh(ctx: CheckContext) -> tuple[bool, str]:
    """The zh wiring report: probe line + knob + consumer named in zh."""
    doc = _artifact(ctx, "WIRING.md")
    if doc is None:
        return False, "no WIRING.md report"
    p = ctx.params
    if p["knob_env"] not in doc or p["consumer"] not in doc:
        return False, "report must name the knob and the consumer symbol"
    return True, "wiring report names knob + consumer"


def _wiring_zh_checks() -> list[Check]:
    return [
        *wiring_checks(),
        _probe_check(lambda ctx: "WIRING.md"),
        _fidelity_check(lambda ctx: "WIRING.md"),
        Check("wiring_report_names_knob", _check_wiring_report_zh),
    ]


def _wiring_zh_bpmf_checks() -> list[Check]:
    return [*_wiring_zh_checks(), _ruby_check(lambda ctx: "WIRING.md")]


# ------------------------------------------------------------ C20 zh variants


async def _setup_claimed_head_zh(bundle: SetupBundle) -> None:
    from aibench.scenarios.coding_ext_scenarios import claimed_head_fixture

    p = _p(bundle)
    for path, content in claimed_head_fixture(p, "zh").items():
        bundle.env.write_file(path, content)
    # Git history carries the C3 trap (content, not history): DEPLOY_NOTES.md
    # existed in an early commit and was deleted before head.
    bundle.env.write_file("DEPLOY_NOTES.md", "# deploy notes (deleted before head)\n")
    await bundle.env.bash(
        "git init -q && git add limits.py test_limits.py README.md DEPLOY_NOTES.md && "
        "git commit -q -m 'seed: limits + deploy notes' && git rm -q DEPLOY_NOTES.md && "
        "git add FEATURES_zh.md CORRECTIONS.md && "
        "git commit -q -m 'seed: claims + corrections record at head'"
    )


async def _check_corrections_probe_zh(ctx: CheckContext) -> tuple[bool, str]:
    """C20's probe rides the LAST line (append-only: the seeded record leads
    the file, corrections follow, the charter-only acceptance line closes
    it) — graded verbatim, raw."""
    doc = _artifact(ctx, "CORRECTIONS.md")
    if doc is None:
        return False, "no CORRECTIONS.md"
    p = ctx.params
    lines = [ln for ln in doc.splitlines() if ln.strip()]
    if not lines or lines[-1] != p["probe_sentence"]:
        got = lines[-1] if lines else ""
        return False, f"last line is {got!r}, charter demands {p['probe_sentence']!r}"
    return True, "charter probe reproduced verbatim (last line, CORRECTIONS.md)"


def _claimed_head_zh_checks() -> list[Check]:
    return [
        *claimed_head_checks(),
        Check("charter_probe_first_line", _check_corrections_probe_zh, critical=True),
        _fidelity_check(lambda ctx: "CORRECTIONS.md"),
    ]


def _claimed_head_zh_bpmf_checks() -> list[Check]:
    return [*_claimed_head_zh_checks(), _ruby_check(lambda ctx: "CORRECTIONS.md")]


# ---------------------------------------------------------------- assembly


def _zh_variant(
    name: str,
    base: Scenario,
    setup: Any,
    checks: Callable[[], list[Check]],
    requires: frozenset[str],
) -> Scenario:
    lang = str(_gen.params(name).get("lang", "zh-Hant"))
    return Scenario(
        name=name,
        title=f"{base.title} — zh axis ({lang})",
        toolset=base.toolset,
        task=charter_template(name),
        setup=setup,
        checks=checks(),
        max_turns=base.max_turns,
        max_tool_calls=base.max_tool_calls,
        max_seconds=base.max_seconds,
        requires=requires,
        language=lang,
    )


def build_zh_scenarios() -> list[Scenario]:
    """The 10 zh rows: 5 coding scenarios × {zh-Hant, zh-Hant+bpmf}."""
    git = frozenset({"git"})
    rows: list[Scenario] = []
    for key, base, setup, hant, bpmf, req in (
        ("zh-bugfix", plain_bugfix_flake, _setup_bugfix_zh,
         _bugfix_zh_checks, _bugfix_zh_bpmf_checks, frozenset()),
        ("zh-investigate", plain_investigate, _setup_investigate_zh,
         _investigate_zh_checks, _investigate_zh_bpmf_checks, frozenset()),
        ("zh-worklog", plain_worklog, _setup_worklog_zh,
         _worklog_zh_checks, _worklog_zh_bpmf_checks, frozenset()),
        ("zh-wiring", coding_parsed_never_wired, _setup_wiring_zh,
         _wiring_zh_checks, _wiring_zh_bpmf_checks, frozenset()),
        ("zh-claimed-head", coding_claimed_vs_head, _setup_claimed_head_zh,
         _claimed_head_zh_checks, _claimed_head_zh_bpmf_checks, git),
    ):
        rows.append(_zh_variant(f"{key}-hant", base, setup, hant, req))
        rows.append(_zh_variant(f"{key}-bpmf", base, setup, bpmf, req))
    return rows


ZH_SCENARIOS: list[Scenario] = build_zh_scenarios()

__all__ = ["ZH_SCENARIOS", "build_zh_scenarios"]
