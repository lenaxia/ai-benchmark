"""Perf suite runner: assemble workloads from config, execute, collect rows.

Wired to the schema-v1 results writers (``aibench.results.writer``): rows
are stamped ``schema_version``/``run_id`` there, and the writer validates
``seed``/``concurrency`` presence on every perf row.

The runner is sequential for v0.1 (R32: timing rows at concurrency 1 per
endpoint); ``perf.concurrency`` is recorded on every row so a later
concurrent driver slots in without a schema break. Timestamps are caller-
supplied provenance only (INV-1 wall-clock date, INV-19: no measurement
comes from them — latency numbers are perf_counter deltas captured by the
provider stream tracker). The agentic suite runner lands with the
harness/scenarios milestone; this module covers the perf suite only.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from aibench.bench.corpus import TokenEstimator
from aibench.bench.workloads import (
    CacheWorkload,
    DecodeAtContextWorkload,
    PrefillWorkload,
    Workload,
)
from aibench.config import PerfCfg, RunConfig
from aibench.providers.base import Provider
from aibench.results.writer import ResultsWriter


def _stamp(clock: Callable[[], str] | None) -> str:
    """ISO timestamp for row provenance; injectable for deterministic tests."""
    if clock is not None:
        return clock()
    return datetime.now(UTC).isoformat()


def _assemble_workloads(perf: PerfCfg, estimator: TokenEstimator) -> list[Workload]:
    workloads: list[Workload] = []
    if perf.decode.enabled:
        workloads.append(
            DecodeAtContextWorkload(
                perf.decode.context_levels,
                output_tokens=perf.decode.output_tokens,
                estimator=estimator,
                temperature=perf.temperature,
            )
        )
    if perf.prefill.enabled:
        workloads.append(
            PrefillWorkload(
                perf.prefill.prompt_levels,
                max_tokens=perf.prefill.max_tokens,
                estimator=estimator,
                temperature=perf.temperature,
            )
        )
    if perf.cache.enabled:
        workloads.append(
            CacheWorkload(
                prefix_tokens=perf.cache.prefix_tokens,
                estimator=estimator,
                temperature=perf.temperature,
            )
        )
    return workloads


async def run_perf_suite(
    cfg: RunConfig,
    provider: Provider,
    writer: ResultsWriter,
    *,
    clock: Callable[[], str] | None = None,
) -> list[dict[str, Any]]:
    perf = cfg.perf
    estimator = TokenEstimator(chars_per_token=perf.chars_per_token)
    workloads = _assemble_workloads(perf, estimator)

    all_rows: list[dict[str, Any]] = []
    for wl in workloads:
        repeats = perf.cache.repeats if isinstance(wl, CacheWorkload) else perf.repeats
        warmup = perf.cache.warmup if isinstance(wl, CacheWorkload) else perf.warmup
        started = _stamp(clock)
        records = await wl.run(provider, repeats, warmup)
        finished = _stamp(clock)
        rows: list[dict[str, Any]] = []
        for rec in records:
            rec.concurrency = perf.concurrency
            rec.started_at = started
            rec.finished_at = finished
            rows.append(rec.to_row())
        writer.write_perf_rows(rows)
        all_rows.extend(rows)
        ok = sum(1 for r in rows if not r.get("error"))
        print(f"  [perf:{wl.name}] {ok}/{len(rows)} requests ok")
    return all_rows
