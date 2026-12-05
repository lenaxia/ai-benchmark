"""Report builder: version-safe human tables from results dirs (R24, P9).

Reads existing results directories (manifest + JSONL rows) and renders the
markdown report. Never mixes ``schema_version`` or suite versions in one
report (INV-2): a version bump is a hard boundary, not a merge.

Scoring-layer integration (RT2-F2/F3/F9/F14, RT3-F1/F3/F5):

- per-family tables: median-of-scenario-medians + IQR dispersion +
  ``n_scenarios`` in the header (:mod:`aibench.scoring.aggregates`);
- the frontier is rendered per ``hw_class`` only, membership =
  ``strict_rate`` floor AND bootstrap stability
  (:mod:`aibench.scoring.frontier`); cells that violate the key/set
  partition are excluded with their reason — the violation is visible,
  never merged;
- every comparative row carries a claim-class label (INV-9 ladder,
  :mod:`aibench.scoring.claims`); the builder refuses to render a
  comparative table containing an unlabeled row;
- harness-comparison columns include ``skipped(reason)`` rows — a skip is
  never a zero (docs 03 §8, design §5);
- report headers state the acc/efficiency formulas verbatim
  (:mod:`aibench.scoring.headers`);
- cross-run ordinal claims ride the RT3-F5 seed manifest: same
  (id, version, epoch) ⇒ instance-seed multiset equality, unequal ⇒
  ``paired: no`` and excluded from ordinal claims.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from itertools import combinations
from pathlib import Path
from typing import Any

from aibench.results.writer import summarize_agentic, summarize_perf
from aibench.scoring.aggregates import (
    FamilyAggregate,
    SupportMismatchError,
    family_aggregate,
    family_header,
    restrict_to_common_set,
    scenario_medians,
)
from aibench.scoring.claims import (
    ClaimClass,
    OrdinalClaimVerdict,
    family_ordinal_claim,
    per_scenario_claim_class,
    seed_pairs_matched,
    small_n_ordinal_claim,
)
from aibench.scoring.frontier import (
    ComparisonKey,
    CrossKeyCellError,
    FrontierCell,
    frontier_membership,
)
from aibench.scoring.headers import (
    FAMILY_PAIRS_NOMINAL,
    SCORING_HEADER_LINES,
    SMALL_N_SIGN_TEST_MIN_N,
)
from aibench.suites.bundles import family_of


class ReportError(ValueError):
    pass


class MixedSchemaVersionsError(ReportError):
    pass


class MixedSuiteVersionsError(ReportError):
    pass


class UnlabeledComparativeRowError(ReportError):
    """A comparative table row rendered without its claim-class label."""


#: The claim-class token vocabulary a comparative row must carry.
CLAIM_LABELS: frozenset[str] = frozenset(
    {ClaimClass.COMPARATIVE, ClaimClass.INDICATIVE, ClaimClass.INDICATIVE_SMALL_N, ClaimClass.REFUSED, "descriptive"}
)


def load_manifest(results_dir: str | Path) -> dict[str, Any]:
    path = Path(results_dir) / "manifest.json"
    if not path.exists():
        raise ReportError(f"missing manifest.json in {results_dir}")
    return dict(json.loads(path.read_text()))


def load_rows(results_dir: str | Path, name: str) -> list[dict[str, Any]]:
    path = Path(results_dir) / name
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line:
            rows.append(dict(json.loads(line)))
    return rows


def load_seed_manifest(results_dir: str | Path) -> dict[str, list[int | None]]:
    """RT3-F5: per-scenario instance-seed multisets from ``seeds.json``."""
    path = Path(results_dir) / "seeds.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError:
        return {}
    out: dict[str, list[int | None]] = {}
    for inst in data.get("instances") or []:
        scenario = inst.get("scenario")
        if isinstance(scenario, str):
            out.setdefault(scenario, []).append(inst.get("instance_seed"))
    return out


def _fmt(value: Any, digits: int = 1) -> str:
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    if value is None:
        return "-"
    return str(value)


def _refuse_mixed_versions(
    manifests: list[dict[str, Any]],
    row_versions: set[Any],
) -> tuple[str, ...]:
    """One schema per report: manifest stamps AND every row's
    ``schema_version`` must agree (INV-2/R24) — a version bump is a hard
    boundary, never a merge."""
    versions = {m.get("schema_version") for m in manifests} | row_versions
    if len(versions) > 1:
        raise MixedSchemaVersionsError(
            f"refusing to mix schema_versions in one report: {sorted(versions, key=str)} (INV-2)"
        )
    suites = {str((m.get("suite") or {}).get("version")) for m in manifests}
    if len(suites) > 1:
        raise MixedSuiteVersionsError(f"refusing to mix suite versions in one report: {sorted(suites)} (R24/INV-2)")
    return tuple(sorted(str(v) for v in versions))


def _assert_comparative_rows_labeled(lines: list[str]) -> None:
    """Reject any comparative table whose data rows lack a claim-class label.

    The INV-9 amendment's mechanical backstop: a comparative row without a
    claim-class token is a reporting bug, not a style choice — the builder
    refuses to emit it. Descriptive-only rows (no comparison drawn) carry
    ``descriptive`` so the vocabulary is uniform. Table header + separator
    rows are exempt.
    """
    table: list[str] = []

    def _flush() -> None:
        if len(table) < 3:  # not a table (header + separator + data)
            table.clear()
            return
        for line in table[2:]:  # skip header + separator rows
            if not any(tok in line for tok in CLAIM_LABELS):
                raise UnlabeledComparativeRowError(
                    f"comparative table row without a claim-class label: {line!r} "
                    "(INV-9 amendment: every comparative row is labeled, unlabeled comparative output is rejected)"
                )
        table.clear()

    for line in lines:
        if line.startswith("|"):
            table.append(line)
        else:
            _flush()
    _flush()


def _claim_label_for_n(n_attempts: int) -> str:
    """The ladder rung for one per-scenario column (RT2-F3)."""
    return str(per_scenario_claim_class(n_attempts))


def _skipped_cell(rows: Sequence[dict[str, Any]]) -> str | None:
    """Render a skipped(reason) cell — a skip is not a zero (docs 03 §8)."""
    skipped = [r for r in rows if r.get("status") == "skipped" or r.get("score") is None and r.get("reason")]
    if not skipped:
        return None
    reasons = sorted({str(r.get("reason") or "skipped") for r in skipped})
    return f"skipped({'; '.join(reasons)})"


# -- performance ------------------------------------------------------------


def _perf_section(all_perf: list[list[dict[str, Any]]]) -> str:
    lines = [
        "## Performance",
        "",
        "| workload | label | n | decode tok/s | chars/s | prefill tok/s | ttft ms | total ms | conc |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    empty = True
    for perf_rows in all_perf:
        for workload, labels in sorted(summarize_perf(perf_rows).items()):
            for label, agg in sorted(labels.items()):
                empty = False
                lines.append(
                    f"| {workload} | {label} | {agg.get('n', 0)} "
                    f"| {_fmt(agg.get('decode_tps_median'), 1)} "
                    f"| {_fmt(agg.get('decode_chars_per_s_median'), 1)} "
                    f"| {_fmt(agg.get('prefill_tps_median'), 1)} "
                    f"| {_fmt(agg.get('ttft_ms_median'), 0)} "
                    f"| {_fmt(agg.get('total_ms_median'), 0)} "
                    f"| {_fmt(agg.get('concurrency'), 0)} |"
                )
    if empty:
        lines.append("_no perf rows_")
    return "\n".join(lines)


# -- per-scenario table (claim-labeled) --------------------------------------


def _agentic_section(all_agentic: list[list[dict[str, Any]]]) -> str:
    lines = [
        "## Agentic (per scenario)",
        "",
        "| scenario | family | ver | attempts | score median [IQR] | pass@k | pass^k | strict rate | claim |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    empty = True
    for agentic_rows in all_agentic:
        by_scen: dict[str, dict[str, Any]] = {}
        for row in agentic_rows:
            scenario = str(row.get("scenario") or "unknown")
            entry = by_scen.setdefault(
                scenario,
                {"rows": [], "version": row.get("scenario_version"), "family": row.get("family")},
            )
            entry["rows"].append(row)
        for scenario, entry in sorted(by_scen.items()):
            agg = summarize_agentic(entry["rows"]).get(scenario, {})
            empty = False
            score = "-"
            if "score_median" in agg:
                score = f"{agg['score_median']:.1f} [{agg.get('score_iqr', 0.0):.1f}]"
            family = entry.get("family") or family_of(scenario)
            lines.append(
                f"| {scenario} | {family} | {_fmt(entry.get('version'))} | {agg.get('attempts', 0)} "
                f"| {score} | {_fmt(agg.get('pass_at_k'), 2)} | {_fmt(agg.get('pass_pow_k'), 2)} "
                f"| {_fmt(agg.get('strict_rate'), 2)} | {_claim_label_for_n(int(agg.get('attempts', 0)))} |"
            )
    if empty:
        lines.append("_no agentic rows_")
    _assert_comparative_rows_labeled(lines)
    return "\n".join(lines)


# -- family aggregates ---------------------------------------------------------


def _family_aggregates_for_rows(rows: list[dict[str, Any]]) -> dict[str, FamilyAggregate]:
    """Median-of-scenario-medians per family over one dir's rows."""
    medians = scenario_medians(rows)
    by_family: dict[str, dict[str, float]] = {}
    for row in rows:
        scenario = row.get("scenario")
        if isinstance(scenario, str) and scenario in medians:
            family = str(row.get("family") or family_of(scenario))
            by_family.setdefault(family, {})[scenario] = medians[scenario]
    return {family: family_aggregate(family, meds) for family, meds in sorted(by_family.items())}


def _family_section(dirs: Sequence[str | Path], all_agentic: list[list[dict[str, Any]]]) -> str:
    """Per-family tables: median-of-medians + dispersion + n_scenarios."""
    lines = [
        "## Family aggregates",
        "",
        "Family score = median-of-scenario-medians; dispersion = IQR over those medians (RT-16).",
        "",
    ]
    labels = [Path(str(d)).name for d in dirs]
    per_dir = [_family_aggregates_for_rows(rows) for rows in all_agentic]
    all_families = sorted({f for aggs in per_dir for f in aggs})

    if len(dirs) == 1:
        lines.append(family_header("families", len(all_families)))
        lines.append("")
        lines.append("| family | n_scenarios | median [IQR] | claim |")
        lines.append("|---|---|---|---|")
        for family in all_families:
            agg = per_dir[0].get(family)
            if agg is None:
                continue
            body = "-" if agg.median is None else f"{agg.median:.1f} [{agg.iqr or 0.0:.1f}]"
            claim = "descriptive" if agg.n_scenarios < FAMILY_PAIRS_NOMINAL else _claim_label_for_n(agg.n_scenarios)
            lines.append(f"| {family} | {agg.n_scenarios} | {body} | {claim} |")
    else:
        # cross-harness: common eligible set only (RT2-F9); mismatched
        # supports are narrowed explicitly, the dropped scenarios named.
        dir_medians = [scenario_medians(rows) for rows in all_agentic]
        fam_of: dict[str, str] = {}
        for rows in all_agentic:
            for row in rows:
                scenario = row.get("scenario")
                if isinstance(scenario, str):
                    fam_of[scenario] = str(row.get("family") or family_of(scenario))
        try:
            common, dropped = restrict_to_common_set(*dir_medians) if dir_medians else ({}, ())
            restricted: list[dict[str, FamilyAggregate]] = []
            for meds in dir_medians:
                by_family: dict[str, dict[str, float]] = {}
                for scenario, med in meds.items():
                    if scenario in common:
                        by_family.setdefault(fam_of.get(scenario, family_of(scenario)), {})[scenario] = med
                restricted.append({f: family_aggregate(f, m) for f, m in sorted(by_family.items())})
            lines.append(
                "common eligible set across runs; dropped from support: "
                + (", ".join(dropped) if dropped else "none")
            )
            lines.append("")
            lines.append(
                "| family | " + " | ".join(f"{label} (n, median [IQR])" for label in labels) + " | claim |"
            )
            lines.append("|---" * (len(dirs) + 2) + "---|")
            for family in all_families:
                cells = []
                n_min: int | None = None
                for aggs in restricted:
                    agg = aggs.get(family)
                    if agg is None or agg.median is None:
                        cells.append("-")
                        continue
                    n_min = agg.n_scenarios if n_min is None else min(n_min, agg.n_scenarios)
                    cells.append(f"{agg.n_scenarios}, {agg.median:.1f} [{agg.iqr or 0.0:.1f}]")
                claim = _claim_label_for_n(n_min) if n_min is not None else ClaimClass.REFUSED
                lines.append(f"| {family} | " + " | ".join(cells) + f" | {claim} |")
        except SupportMismatchError as e:  # pragma: no cover — restrict narrows first
            lines.append(f"_family comparison refused: {e}_")
    lines.append("")
    lines.append(
        "_single-run family rows are descriptive (no comparison drawn); cross-harness rows carry the "
        "per-scenario ladder rung implied by their minimum support — ordinal claims render in the "
        "claims section only_"
    )
    _assert_comparative_rows_labeled(lines)
    return "\n".join(lines)


# -- harness comparison (columns per harness, skipped(reason) rows) ----------


def _harness_section(
    dirs: Sequence[str | Path],
    manifests: list[dict[str, Any]],
    all_agentic: list[list[dict[str, Any]]],
) -> str:
    """Harness-comparison columns over the COMMON eligible set.

    Ineligible pairings render ``skipped(reason)`` — never zeros (docs 03
    §8); every row carries its claim-class label (RT2-F9/F3).
    """
    harnesses = [
        str((m.get("harness") or {}).get("name") or Path(str(d)).name) for d, m in zip(dirs, manifests, strict=True)
    ]
    by_scen: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for i, rows in enumerate(all_agentic):
        for row in rows:
            scenario = str(row.get("scenario") or "unknown")
            by_scen.setdefault(scenario, {}).setdefault(harnesses[i], []).append(row)

    lines = [
        "## Harness comparison",
        "",
        "Median score per scenario and harness; ineligible pairings render `skipped(reason)`, never zeros "
        "(docs 03 §8). Claim column = per-scenario ladder rung at the shown n (RT2-F3).",
        "",
        "| scenario | " + " | ".join(harnesses) + " | n (per harness) | claim |",
        "|---" * (len(harnesses) + 3) + "---|",
    ]
    for scenario in sorted(by_scen):
        per_h = by_scen[scenario]
        cells: list[str] = []
        ns: list[int] = []
        for h in harnesses:
            rows = per_h.get(h, [])
            if not rows:
                cells.append("skipped(no rows in suite)")
                ns.append(0)
                continue
            if skip := _skipped_cell(rows):
                cells.append(skip)
                ns.append(0)
                continue
            medians = scenario_medians(rows)
            ns.append(len(rows))
            cells.append(f"{medians.get(scenario, 0.0):.1f}")
        n_label = "/".join(str(n) for n in ns)
        claim = _claim_label_for_n(min(ns) if ns else 0) if all(n > 0 for n in ns) else ClaimClass.REFUSED
        lines.append(f"| {scenario} | " + " | ".join(cells) + f" | {n_label} | {claim} |")
    if not by_scen:
        lines.append("_no agentic rows_")
    _assert_comparative_rows_labeled(lines)
    return "\n".join(lines)


# -- pairing + ordinal claims (RT3-F5 / RT2-F3 / RT3-F3) ----------------------


def _pairing_line(dir_seeds: list[dict[str, list[int | None]]], scenario: str) -> str:
    seeds = [d.get(scenario, []) for d in dir_seeds]
    if not seeds or any(not s for s in seeds):
        return f"| {scenario} | no (missing seeds.json entries) |"
    matched = all(seed_pairs_matched(seeds[0], s) for s in seeds[1:])
    return f"| {scenario} | {'yes' if matched else 'no (seed multiset differs — excluded from ordinal claims)'} |"


def _pairing_section(dirs: Sequence[str | Path], dir_seeds: list[dict[str, list[int | None]]]) -> str:
    lines = [
        "## Seed pairing (RT3-F5)",
        "",
        "Same (id, version, epoch) ⇒ instance-seed multiset equality; unequal ⇒ `paired: no`,",
        "excluded from ordinal claims.",
        "",
        "| scenario | paired |",
        "|---|---|",
    ]
    scenarios = sorted({s for d in dir_seeds for s in d})
    lines.extend(_pairing_line(dir_seeds, s) for s in scenarios)
    if not scenarios:
        lines.append("_no seed manifests present_")
    return "\n".join(lines)


def _pair_verdict(
    medians_a: dict[str, float],
    medians_b: dict[str, float],
    family: str,
    rows_a: list[dict[str, Any]],
    rows_b: list[dict[str, Any]],
    paired_scenarios: set[str],
    *,
    small_n: bool,
) -> OrdinalClaimVerdict | None:
    """One harness pair's family-level ordinal verdict over PAIRED scenarios."""
    fam_of = {}
    for rows in (rows_a, rows_b):
        for row in rows:
            scenario = row.get("scenario")
            if isinstance(scenario, str):
                fam_of[scenario] = str(row.get("family") or family_of(scenario))
    shared = sorted(
        s for s in paired_scenarios if s in medians_a and s in medians_b and fam_of.get(s) == family
    )
    if not shared:
        return None
    deltas = [medians_a[s] - medians_b[s] for s in shared]
    agg_a = family_aggregate(family, {s: medians_a[s] for s in shared if s in medians_a})
    agg_b = family_aggregate(family, {s: medians_b[s] for s in shared if s in medians_b})
    iqr_a = agg_a.iqr or 0.0
    iqr_b = agg_b.iqr or 0.0
    fn = small_n_ordinal_claim if small_n else family_ordinal_claim
    return fn(deltas, iqr_a=iqr_a, iqr_b=iqr_b)


def _claims_section(
    dirs: Sequence[str | Path],
    manifests: list[dict[str, Any]],
    all_agentic: list[list[dict[str, Any]]],
    dir_seeds: list[dict[str, list[int | None]]],
) -> str:
    """Family-level paired ordinal claims per harness pair (INV-9 ladder)."""
    lines = [
        "## Family ordinal claims",
        "",
        "Exact sign test over PAIRED scenario medians (seed multisets must match, RT3-F5).",
        "Aider-inclusive pairs license only the small-n regime (RT3-F3).",
        "",
    ]
    harnesses = [
        str((m.get("harness") or {}).get("name") or Path(str(d)).name) for d, m in zip(dirs, manifests, strict=True)
    ]
    medians = [scenario_medians(rows) for rows in all_agentic]
    verdict_lines: list[str] = []
    for i, j in combinations(range(len(dirs)), 2):
        if not dir_seeds[i] and not dir_seeds[j]:
            continue
        paired = {
            s
            for s in set(dir_seeds[i]) & set(dir_seeds[j])
            if seed_pairs_matched(dir_seeds[i].get(s, []), dir_seeds[j].get(s, []))
        }
        small_n = "aider" in (harnesses[i].lower(), harnesses[j].lower())
        fams = {
            str(r.get("family") or family_of(str(r.get("scenario"))))
            for rows in (all_agentic[i], all_agentic[j])
            for r in rows
        }
        families = sorted(fams)
        for family in families:
            verdict = _pair_verdict(
                medians[i], medians[j], family, all_agentic[i], all_agentic[j], paired, small_n=small_n
            )
            if verdict is None:
                continue
            floor = (
                f"n_pairs floor {SMALL_N_SIGN_TEST_MIN_N} (small-n)"
                if small_n
                else f"n_pairs floor {FAMILY_PAIRS_NOMINAL}"
            )
            verdict_lines.append(
                f"- {harnesses[i]} vs {harnesses[j]}, family {family}: **{verdict.claim_class}** "
                f"(n_pairs={verdict.n_pairs} vs {floor}, consistent={verdict.consistent}, "
                f"delta={verdict.delta:.3g}, pooled_dispersion={verdict.pooled_dispersion:.3g}"
                + (f", p={verdict.p_value:.4g}" if verdict.p_value is not None else ", p=n/a below test floor")
                + f") — {verdict.reason}"
            )
    if not verdict_lines:
        lines.append("_no licenseable family pairs (need >=2 dirs with seeds.json + paired scenarios)_")
    else:
        lines.extend(verdict_lines)
    return "\n".join(lines)


# -- frontier per hw_class ------------------------------------------------------


def _frontier_section(all_agentic: list[list[dict[str, Any]]]) -> str:
    """Frontier per hw_class: strict_rate floor + bootstrap stability.

    Membership renders ONLY within one hw_class and only past the
    ``strict_rate`` floor (RT-3, RT3-F1); violating cells are excluded with
    their reason — visible, never merged.
    """
    from aibench.scoring.frontier import build_cell
    from aibench.scoring.headers import FRONTIER_MIN_REPEATS

    lines = [
        "## Frontier (per hw_class)",
        "",
        "Membership = bundle strict_rate >= floor AND bootstrap stability, computed WITHIN one hw_class "
        "and one scenario_set (RT-3, RT3-F1). Violating cells are excluded with their reason.",
        "",
    ]
    # group rows by (scenario_set, hw_class) from the enumerated keys
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    excluded: list[str] = []
    unbundled = 0
    for rows in all_agentic:
        for row in rows:
            if row.get("status") == "skipped":
                continue
            key_raw = row.get("comparison_key")
            if not isinstance(key_raw, dict):
                unbundled += 1
                continue
            try:
                key = ComparisonKey.from_row(row)
            except ValueError as e:
                excluded.append(f"row {row.get('attempt')}: bad comparison key ({e})")
                continue
            bundle = str(row.get("bundle") or "unknown")
            grouped.setdefault((str(row.get("scenario_set") or "unknown"), key.hw_class), []).append(row)

    rendered = False
    for (scenario_set, hw_class), rows in sorted(grouped.items()):
        # one cell per bundle within this scenario_set+hw_class group
        by_bundle: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            by_bundle.setdefault(str(row.get("bundle") or "unknown"), []).append(row)
        cells: list[FrontierCell] = []
        for bundle, brows in sorted(by_bundle.items()):
            try:
                cells.append(build_cell(brows, bundle=bundle))
            except (CrossKeyCellError, ValueError) as e:
                excluded.append(f"{bundle}@{scenario_set}/{hw_class}: {e}")
        if not cells:
            continue
        rendered = True
        lines.append(f"### scenario_set `{scenario_set}` — hw_class `{hw_class}`")
        lines.append("")
        lines.append("| bundle | acc_cell | strict_rate | stability | on frontier | corner | reason | claim |")
        lines.append("|---|---|---|---|---|---|---|---|")
        try:
            membership = frontier_membership(cells)
        except ValueError as e:  # cross-set refused — grouped so this is defensive
            excluded.append(f"{scenario_set}/{hw_class}: {e}")
            continue
        for bundle in sorted(membership):
            m = membership[bundle]
            n_attempts = sum(len(c.attempts) for c in cells if c.bundle == bundle)
            claim = _claim_label_for_n(n_attempts) if n_attempts >= FRONTIER_MIN_REPEATS else ClaimClass.INDICATIVE
            lines.append(
                f"| {m.bundle} | {m.acc_cell:.1f} | {m.strict_rate:.2f} | {m.stability_rate:.2f} "
                f"| {'yes' if m.on_frontier else 'no'} | {m.corner or '-'} | {m.reason} | {claim} |"
            )
        lines.append("")
    if not rendered:
        lines.append(
            "_no frontier rendered: rows carry no complete INV-2a comparison_key block "
            f"({unbundled} rows lacked one) — declare engine/endpoint/hw provenance to partition cells_"
        )
    if excluded:
        lines.append("Excluded cells/rows:")
        lines.extend(f"- {e}" for e in excluded)
    if unbundled:
        lines.append(f"- rows without comparison_key (excluded from cells): {unbundled}")
    _assert_comparative_rows_labeled(lines)
    return "\n".join(lines)


# -- flags + formulas ----------------------------------------------------------


def _flags_section(all_agentic: list[list[dict[str, Any]]], all_perf: list[list[dict[str, Any]]]) -> str:
    reasons: dict[str, int] = {}
    quarantined = 0
    for rows in (*all_agentic, *all_perf):
        for row in rows:
            for reason in row.get("non_comparable") or []:
                reasons[str(reason)] = reasons.get(str(reason), 0) + 1
            if row.get("quarantined") is True:
                quarantined += 1
    lines = ["## Comparability flags", ""]
    if not reasons:
        lines.append("all rows comparable")
    else:
        lines.append(f"non-comparable rows flagged: {sum(reasons.values())} (row-level reasons below)")
        for reason, count in sorted(reasons.items()):
            lines.append(f"- `{reason}`: {count}")
    if quarantined:
        lines.append(f"**quarantined rows (scrub hits): {quarantined}**")
    return "\n".join(lines)


def _scoring_formulas_section() -> str:
    """The scoring formulas, stated (RT2-F2/F3/F7/F9/F14, RT3-F1/F3)."""
    return "\n".join(["## Scoring formulas", "", *SCORING_HEADER_LINES])


# -- assembly --------------------------------------------------------------------


def build_report(results_dirs: str | Path | Sequence[str | Path]) -> str:
    """Render the markdown report over one or more same-schema results dirs."""
    if isinstance(results_dirs, (str, Path)):
        results_dirs = [results_dirs]
    dirs: list[str | Path] = list(results_dirs)
    if not dirs:
        raise ReportError("no results dirs given")
    manifests = [load_manifest(d) for d in dirs]
    all_perf = [load_rows(d, "perf.jsonl") for d in dirs]
    all_agentic = [load_rows(d, "agentic.jsonl") for d in dirs]
    dir_seeds = [load_seed_manifest(d) for d in dirs]
    row_versions = {
        r["schema_version"]
        for rows in (*all_perf, *all_agentic)
        for r in rows
        if isinstance(r.get("schema_version"), (int, str))
    }
    schema_versions = _refuse_mixed_versions(manifests, row_versions)

    lines = [f"# aibench report — schema v{'.'.join(schema_versions)}", ""]
    for d, m in zip(dirs, manifests, strict=True):
        engine = m.get("engine") or {}
        att = engine.get("attestation") or {}
        model = m.get("model") or {}
        harness = m.get("harness") or {}
        endpoint = m.get("endpoint") or {}
        sampling = m.get("sampling") or {}
        suite = m.get("suite") or {}
        hardware = m.get("hardware") or {}
        gaps = m.get("provenance_gaps") or []
        lines.append(f"## run `{m.get('run_id')}` — {Path(str(d)).name}")
        lines.append("")
        lines.append(f"- model: {model.get('name')} ({model.get('variant')}, tokenizer: {model.get('tokenizer')})")
        lines.append(
            f"- engine: {engine.get('name')} {engine.get('version')}, quant: {engine.get('quant')}"
            f" [{att.get('class') or 'unattested'}@{att.get('date') or 'n/a'}]"
        )
        lines.append(f"- endpoint: {endpoint.get('class')} relay={endpoint.get('relay')}")
        lines.append(f"- sampling: mode={sampling.get('mode')} seed={sampling.get('seed')}")
        lines.append(
            f"- harness: {harness.get('name')} v{harness.get('version')} (adapter v{harness.get('adapter_version')})"
        )
        lines.append(f"- hardware: source={hardware.get('source')} hw_class={hardware.get('hw_class')}")
        lines.append(
            f"- suite: {suite.get('name')} v{suite.get('version')}"
            f" (epoch {suite.get('instance_epoch')}, mock {suite.get('mock_version')},"
            f" {len(suite.get('scenario_versions') or {})} scenarios),"
            f" window {m.get('started_at')} → {m.get('finished_at')}"
        )
        lines.append(f"- provenance gaps: {len(gaps)}")
        lines.append("")
    # headers state the formulas BEFORE any table (RT2-F2/F14 discipline)
    lines.append(_scoring_formulas_section())
    lines.append("")
    lines.append(_perf_section(all_perf))
    lines.append("")
    lines.append(_agentic_section(all_agentic))
    lines.append("")
    lines.append(_family_section(dirs, all_agentic))
    lines.append("")
    lines.append(_harness_section(dirs, manifests, all_agentic))
    lines.append("")
    lines.append(_pairing_section(dirs, dir_seeds))
    lines.append("")
    lines.append(_claims_section(dirs, manifests, all_agentic, dir_seeds))
    lines.append("")
    lines.append(_frontier_section(all_agentic))
    lines.append("")
    lines.append(_flags_section(all_agentic, all_perf))
    lines.append("")
    lines.append(
        "_score comparisons are within-scenario only; cross-scenario and cross-key"
        " claims require the paired-seed + claim-class machinery (INV-2a, INV-27)._"
    )
    return "\n".join(lines) + "\n"
