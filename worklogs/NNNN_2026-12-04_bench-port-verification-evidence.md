# Bench port verification evidence — tsk-wayward-cliff-invokes

Worker claim: 2f90463d-10b8-455d-81ea-d1d8e9dce0cd @ in_progress, 2026-12-04.
Scope: final verification pass on the salvaged port of
`ai-benchmarks/aibench/bench/{corpus,workloads/*,runner}.py` →
`ai-benchmark/aibench/bench/` (runner wired to the s2 results writers).
The port itself landed in the prior attempt; this pass closes the escalation
gaps. Nothing pushed to remote.

## Escalation gap 1: ruff — FIXED

Before: `ruff check aibench tests` → 2 × I001 (import-sort); one in
`aibench/harness/tools/plain.py` (cross-module import order:
`aibench.worlds.repo_sandbox` sorted before `aibench.harness.tools.base`).

Fix applied: `python3 -m ruff check aibench tests --fix` → `2 fixed, 0 remaining`.
Second finding in an s5-owned harness file; fixed here per the salvage note
(the repos converge).

After (repo-wide):
```
$ python3 -m ruff check .
All checks passed!
exit=0
```

## Escalation gap 2: live-tree verification

```
$ python3 -m pytest tests/test_workloads.py tests/test_corpus.py -v
8 passed in 0.18s
```
Covers: decode/prefill/cache workload shapes, seed discipline
(decode 1000+level, prefill 2000+level, cache 7000+salt), seeded-filler
byte-reproducibility, cache phase sequence miss×3 → hit_warmup → hit×2,
unique miss prefixes / byte-identical hit prefixes, cache speedup medians.

```
$ python3 -m mypy aibench/bench
Success: no issues found in 8 source files
```

## concurrency + estimate_method on every timing row (R32 / INV-11)

- `aibench/bench/workloads/base.py:29-31` — `Perf.concurrency` (R32:
  sequential v0.1 = 1) and `Perf.estimate_method` (INV-11 hook) fields,
  emitted in the row dict (lines 56-57).
- `aibench/bench/runner.py:92` — runner stamps `rec.concurrency =
  perf.concurrency` on every row (documented invariant, lines 5-8).
- `workloads/{decode,prefill,cache}.py` — each sets
  `estimate_method=self.estimator.method` on its perf row.
- zh corpus intentionally NOT implemented here (INV-11 hook only — later work).

## Criteria status at hand-off

Criteria 1-3 met (ported + green). Criterion 4 (mypy strict + ruff clean)
verified green above; the check-off is left to the reviewer per ruling
2026-10-27 (workers do not self-certify criteria boxes).

## Reviewer re-verification — in_review claim, 2026-12-04

Independent re-run against the live tree by the in_review reviewer claim
(persona e21960ed, claim token 9eb48d43). Ruff I001 fixes confirmed landed
(`aibench/harness/tools/plain.py:10-11` — `aibench.harness.tools.base` now
correctly precedes `aibench.worlds.repo_sandbox`).

```
$ python3 -m ruff check .
All checks passed!
$ python3 -m pytest -q tests/test_workloads.py tests/test_corpus.py
........                                                                 [100%]  (8 passed)
$ python3 -m mypy aibench/bench
Success: no issues found in 8 source files
```

Row-shape evidence re-checked by inspection: `base.py:56-57` emits
`concurrency`/`estimate_method` in every perf row; runner stamps
`perf.concurrency` (runner.py:92); cache assertions live at
`tests/test_workloads.py:73` (phase sequence), `:78-79` (seed discipline),
`:99-103` (prefix uniqueness / byte-identical hits).

Verdict: approve — all 4 criteria met. Criterion 4 box checked by the
reviewer per the #1946 reviewer grant.
