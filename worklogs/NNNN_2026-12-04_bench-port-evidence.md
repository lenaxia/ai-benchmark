# Bench port evidence — tsk-wayward-cliff-invokes

Implementer claim: 2f90463d-10b8-455d-81ea-d1d8e9dce0cd @ in_progress→in_review,
2026-12-04. Scope: port `ai-benchmarks/aibench/bench/{corpus.py,runner.py,
workloads/{base,decode,prefill,cache}.py}` → `ai-benchmark/aibench/bench/`,
runner wired to the s2 results writers. Nothing pushed to remote.

## Acceptance criteria — evidence

1. **pytest green (ported)** — `pytest -q tests/test_workloads.py
   tests/test_corpus.py` → `8 passed`. Full suite: `94 passed in 18.32s`.

2. **perf.jsonl row shape (schema v1)** —
   `tests/test_workloads.py::test_runner_writes_s2_perf_rows` writes a real
   `ResultsWriter` tree and asserts the persisted row carries
   workload/label/targets/usage/timing/derived **plus** `concurrency` (R32)
   and `estimate_method` (INV-11 hook), with clean `non_comparable` flags
   (the writer's PERF_IDENTITY/PERF_TYPED gates: `seed` int-or-null,
   `concurrency` int, `started_at`/`finished_at` stamped). Manual row dump
   in session transcript confirms: `seed: 3048, concurrency: 1,
   estimate_method: 'chars-per-token:4', non_comparable: []`.

3. **Cache phase sequence + prefix discipline** —
   `test_cache_workload_phases_and_speedup` asserts the exact phase list
   `["miss", "miss", "miss", "hit_warmup", "hit", "hit"]` (warmup=1,
   repeats=2), cached_tokens=110 on scored hits, medians present;
   `test_cache_miss_prefixes_unique_hit_prefixes_identical` asserts the
   three miss prompts differ in their 80-char prefix (UUID-salted) and the
   three hit prompts share a byte-identical prefix. Seed discipline
   asserted: decode `1000+level`, prefill `2000+level`, cache miss
   `7000+rep` / hits `7000`; byte-reproducible seeded filler stays covered
   by `tests/test_corpus.py::test_unique_fillers_differ_in_prefix`
   (`seeded_a == seeded_b`, ported verbatim).

4. **mypy strict + ruff** — `python -m mypy` → `Success: no issues found in
   37 source files`; `ruff check aibench/bench tests/` → `All checks
   passed!`. Note: `ruff check .` at tree level reports 2 pre-existing
   I001 errors in `aibench/harness/tools/plain.py` — that file belongs to
   the harness workstream (untracked), untouched by this task.

## Key Decisions

- **Runner is perf-only.** The prototype's `run_agentic_suite` imports
  `aibench.agentic.*`, which does not exist in the target layout (scenarios/
  harness land with a later milestone). Porting it would be dead code that
  breaks imports/mypy; deferred and noted in the runner module docstring.
- **`estimate_method` semantics (INV-11 hook).** `TokenEstimator.method`
  returns `tiktoken:cl100k_base` or `chars-per-token:<c>` — the heuristic
  is an estimate by name. The zh tokenizer heuristic (design §6/§8) lands
  with the zh corpus, per task instruction (explicitly out of scope here).
- **`concurrency` stamped by the runner, not the workload.** It is a
  scheduling property (how requests were driven), so `run_perf_suite` sets
  `rec.concurrency = perf.concurrency` on every record; sequential v0.1
  records stay at the default 1 (R32).
- **`started_at`/`finished_at` are runner-stamped provenance** (INV-1
  wall-clock date), injectable via the `clock` callable parameter for
  deterministic tests; no measurement derives from them (latencies are
  perf_counter deltas in the provider stream tracker, INV-19 letter kept:
  the writer itself never samples time).
- **Cache rows carry `seed`**: miss rows `7000+rep` (0-based across
  warmup+repeats), hit rows `7000` — the corpus seed of the underlying word
  stream even though unique=True adds a non-reproducible UUID prefix by
  design (that is the point of the miss phase).

## Tests Run

- `python -m pytest -q tests/test_workloads.py tests/test_corpus.py` → 8 passed
- `python -m pytest` → 94 passed in 18.32s
- `python -m mypy` → Success: no issues found in 37 source files
- `python -m ruff check aibench/bench tests/` → All checks passed!

## Next Steps

- zh context-level corpus (mixed zh-Hant/zhuyin filler) + per-model
  tokenizer heuristic with `estimate_method` recorded (design §6/§8, RT2
  multilingual fold) — the INV-11 hook is in place for it.
- R32 remainder: prefix-cache reset between scored iterations
  (`POST /reset_prefix_cache`), warmup-to-stable-ITL, KV-capacity
  validation; concurrent driver can now reuse `perf.concurrency` without a
  schema break.
- Agentic suite runner when scenarios/harness milestone lands.

## Files Modified

- `aibench/bench/corpus.py` (added `TokenEstimator.method` property)
- `aibench/bench/__init__.py` (full exports incl. workloads)
- `aibench/bench/workloads/__init__.py` (new)
- `aibench/bench/workloads/base.py` (new)
- `aibench/bench/workloads/decode.py` (new)
- `aibench/bench/workloads/prefill.py` (new)
- `aibench/bench/workloads/cache.py` (new)
- `aibench/bench/runner.py` (new)
- `tests/test_workloads.py` (new)
