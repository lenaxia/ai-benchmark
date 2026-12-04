"""Report builder: version-safe human tables from results dirs (R24).

Reads existing results directories (manifest + JSONL rows) and renders the
markdown report. Never mixes ``schema_version`` or suite versions in one
report (INV-2): a version bump is a hard boundary, not a merge.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from aibench.results.writer import summarize_agentic, summarize_perf


class ReportError(ValueError):
    pass


class MixedSchemaVersionsError(ReportError):
    pass


class MixedSuiteVersionsError(ReportError):
    pass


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


def _perf_section(all_perf: list[list[dict[str, Any]]]) -> str:
    lines = [
        "## Performance",
        "",
        "| workload | label | n | decode tok/s | prefill tok/s | ttft ms | total ms | conc |",
        "|---|---|---|---|---|---|---|---|",
    ]
    empty = True
    for perf_rows in all_perf:
        for workload, labels in sorted(summarize_perf(perf_rows).items()):
            for label, agg in sorted(labels.items()):
                empty = False
                lines.append(
                    f"| {workload} | {label} | {agg.get('n', 0)} "
                    f"| {_fmt(agg.get('decode_tps_median'), 1)} "
                    f"| {_fmt(agg.get('prefill_tps_median'), 1)} "
                    f"| {_fmt(agg.get('ttft_ms_median'), 0)} "
                    f"| {_fmt(agg.get('total_ms_median'), 0)} "
                    f"| {_fmt(agg.get('concurrency'), 0)} |"
                )
    if empty:
        lines.append("_no perf rows_")
    return "\n".join(lines)


def _agentic_section(all_agentic: list[list[dict[str, Any]]]) -> str:
    lines = [
        "## Agentic",
        "",
        "| scenario | ver | attempts | score median [IQR] | pass@k | pass^k | strict rate | wall s | tokens |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    empty = True
    for agentic_rows in all_agentic:
        by_scen: dict[str, dict[str, Any]] = {}
        for row in agentic_rows:
            scenario = str(row.get("scenario") or "unknown")
            version = row.get("scenario_version")
            entry = by_scen.setdefault(scenario, {"rows": [], "version": version})
            entry["rows"].append(row)
        for scenario, entry in sorted(by_scen.items()):
            agg = summarize_agentic(entry["rows"]).get(scenario, {})
            empty = False
            score = "-"
            if "score_median" in agg:
                score = f"{agg['score_median']:.1f} [{agg.get('score_iqr', 0.0):.1f}]"
            lines.append(
                f"| {scenario} | {_fmt(entry.get('version'))} | {agg.get('attempts', 0)} "
                f"| {score} | {_fmt(agg.get('pass_at_k'), 2)} | {_fmt(agg.get('pass_pow_k'), 2)} "
                f"| {_fmt(agg.get('strict_rate'), 2)} | {_fmt(agg.get('wall_median_s'))} "
                f"| {_fmt(agg.get('tokens_median'), 0)} |"
            )
    if empty:
        lines.append("_no agentic rows_")
    return "\n".join(lines)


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


def build_report(results_dirs: str | Path | Sequence[str | Path]) -> str:
    """Render the markdown report over one or more same-schema results dirs."""
    if isinstance(results_dirs, (str, Path)):
        results_dirs = [results_dirs]
    if not results_dirs:
        raise ReportError("no results dirs given")
    manifests = [load_manifest(d) for d in results_dirs]
    all_perf = [load_rows(d, "perf.jsonl") for d in results_dirs]
    all_agentic = [load_rows(d, "agentic.jsonl") for d in results_dirs]
    row_versions = {
        r["schema_version"]
        for rows in (*all_perf, *all_agentic)
        for r in rows
        if isinstance(r.get("schema_version"), (int, str))
    }
    schema_versions = _refuse_mixed_versions(manifests, row_versions)

    lines = [f"# aibench report — schema v{'.'.join(schema_versions)}", ""]
    for d, m in zip(results_dirs, manifests, strict=True):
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
        lines.append(f"- hardware: source={hardware.get('source')}")
        lines.append(
            f"- suite: {suite.get('name')} v{suite.get('version')}"
            f" ({len(suite.get('scenario_versions') or {})} scenarios),"
            f" window {m.get('started_at')} → {m.get('finished_at')}"
        )
        lines.append(f"- provenance gaps: {len(gaps)}")
        lines.append("")
    lines.append(_perf_section(all_perf))
    lines.append("")
    lines.append(_agentic_section(all_agentic))
    lines.append("")
    lines.append(_flags_section(all_agentic, all_perf))
    lines.append("")
    lines.append(
        "_score comparisons are within-scenario only; cross-scenario and cross-key"
        " claims require the paired-seed + claim-class machinery (INV-2a, INV-27)._"
    )
    return "\n".join(lines) + "\n"
