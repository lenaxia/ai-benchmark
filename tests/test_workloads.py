"""Perf workload tests (ported from the prototype, extended for schema v1).

Schema-v1 additions asserted here: every record/row carries ``seed``
(INV-10 seed discipline), ``concurrency`` (R32), and ``estimate_method``
(INV-11 hook).
"""

import json

from aibench.bench.corpus import TokenEstimator
from aibench.bench.workloads import CacheWorkload, DecodeAtContextWorkload, PrefillWorkload
from aibench.testing import ScriptedProvider, Step


def _usage_provider(n: int):
    return ScriptedProvider(steps=[Step(text="1 2 3", usage={
        "prompt_tokens": 100, "completion_tokens": 3, "total_tokens": 103,
        "prompt_tokens_details": {"cached_tokens": 0},
    }) for _ in range(n)])


async def test_decode_workload_labels_and_rows():
    est = TokenEstimator(use_tiktoken=False)
    wl = DecodeAtContextWorkload([100, 200], output_tokens=64, estimator=est)
    provider = _usage_provider(3)  # 2 levels, no warmup
    rows = await wl.run(provider, repeats=1, warmup=0)
    assert [r.label for r in rows] == ["ctx=100", "ctx=200"]
    assert all(r.response.usage.prompt_tokens == 100 for r in rows)
    assert all(r.derived["decode_tps"] is None or r.derived["decode_tps"] > 0 for r in rows)
    # seed discipline + v1 additions (INV-10/R32/INV-11)
    assert [r.seed for r in rows] == [1000 + 100, 1000 + 200]
    assert all(r.concurrency == 1 for r in rows)
    assert all(r.estimate_method == est.method for r in rows)
    row = rows[0].to_row()
    assert row["concurrency"] == 1
    assert row["seed"] == 1100


async def test_prefill_workload():
    est = TokenEstimator(use_tiktoken=False)
    wl = PrefillWorkload([100], max_tokens=8, estimator=est)
    provider = _usage_provider(1)
    rows = await wl.run(provider, repeats=1, warmup=0)
    assert len(rows) == 1
    assert rows[0].target_output_tokens == 8
    assert "prefill_tps" in rows[0].derived
    assert rows[0].seed == 2000 + 100
    assert rows[0].estimate_method == est.method


async def test_cache_workload_phases_and_speedup():
    est = TokenEstimator(use_tiktoken=False)

    class FlakyUsage(ScriptedProvider):
        def __init__(self):
            super().__init__(steps=[])

        async def chat(self, **kw):
            self.i = getattr(self, "i", 0) + 1
            cold = self.i <= 2  # first miss + warmup are cold, then warm
            self._n = 0
            self.steps = [Step(text="ok", usage={
                "prompt_tokens": 120,
                "completion_tokens": 2,
                "prompt_tokens_details": {"cached_tokens": 0 if cold else 110},
            })]
            return await super().chat(**kw)

    wl = CacheWorkload(prefix_tokens=60, estimator=est)
    rows = await wl.run(FlakyUsage(), repeats=2, warmup=1)
    phases = [r.derived["phase"] for r in rows]
    # warmup=1 + 2 misses, then 1 hit_warmup + 2 hits
    assert phases == ["miss", "miss", "miss", "hit_warmup", "hit", "hit"]
    hit_rows = [r for r in rows if r.derived["phase"] == "hit"]
    assert all(r.response.usage.cached_tokens == 110 for r in hit_rows)
    assert all("warm_ttft_median_ms" in r.derived for r in rows)
    # seed discipline: miss salt 7000+rep, shared hit prefix 7000
    assert [r.seed for r in rows if r.derived["phase"] == "miss"] == [7000, 7001, 7002]
    assert all(r.seed == 7000 for r in rows if r.derived["phase"].startswith("hit"))
    assert all(r.estimate_method == est.method for r in rows)


async def test_cache_miss_prefixes_unique_hit_prefixes_identical():
    est = TokenEstimator(use_tiktoken=False)
    wl = CacheWorkload(prefix_tokens=50, estimator=est)
    captured = []

    class Capture(ScriptedProvider):
        async def chat(self, *, messages, **kw):
            captured.append(messages[0]["content"])
            return await super().chat(messages=messages, **kw)

    provider = Capture(steps=[])
    for _ in range(6):
        provider.steps.append(Step(text="ok"))
    await wl.run(provider, repeats=2, warmup=1)
    # the three miss prompts must differ in their prefix
    misses = captured[:3]
    assert len({m[:80] for m in misses}) == 3
    # the three hit prompts must share their prefix (byte-identical head)
    hits = captured[3:]
    assert len({h[:80] for h in hits}) == 1
    assert hits[0][:80] == hits[1][:80] == hits[2][:80]


async def test_runner_writes_s2_perf_rows(tmp_path):
    """run_perf_suite → ResultsWriter: rows land in perf.jsonl with the v1
    additions, clean ``non_comparable`` flags (R32/INV-11 wiring)."""
    from aibench.bench.runner import run_perf_suite
    from aibench.config import RunConfig
    from aibench.results import ResultsWriter, build_manifest

    cfg = RunConfig()
    cfg.perf.decode.context_levels = [100]
    cfg.perf.prefill.enabled = False
    cfg.perf.cache.enabled = False
    cfg.perf.repeats = 1
    cfg.perf.warmup = 0
    manifest = build_manifest(
        run_name="perf-smoke",
        config_echo={"run_name": "perf-smoke"},
        code_hash="test",
        suite={"name": "perf", "version": 1, "birth_date": "2026-12-04"},
        model={"name": "fake-model"},
        engine={},
        endpoint={},
        sampling={"mode": "server-default"},
        hardware={"source": "auto"},
        harness={"name": "bench"},
        started_at="2026-12-04T00:00:00+00:00",
    )
    writer = ResultsWriter(tmp_path, "perf-smoke", manifest=manifest)
    provider = _usage_provider(1)
    rows = await run_perf_suite(cfg, provider, writer, clock=lambda: "2026-12-04T00:00:01+00:00")

    assert len(rows) == 1
    row = rows[0]
    assert row["workload"] == "decode"
    assert row["label"] == "ctx=100"
    assert row["concurrency"] == 1
    assert row["seed"] == 1000 + 100
    assert row["estimate_method"] == TokenEstimator(chars_per_token=4.0).method
    assert row["started_at"] == "2026-12-04T00:00:01+00:00"
    assert row["finished_at"] == "2026-12-04T00:00:01+00:00"
    lines = (writer.dir / "perf.jsonl").read_text().splitlines()
    assert len(lines) == 1
    persisted = json.loads(lines[0])
    assert persisted["non_comparable"] == []
    assert persisted["run_id"] == writer.run_id
    assert persisted["schema_version"] == 1
    assert persisted["concurrency"] == 1
    assert persisted["started_at"] and persisted["finished_at"]

