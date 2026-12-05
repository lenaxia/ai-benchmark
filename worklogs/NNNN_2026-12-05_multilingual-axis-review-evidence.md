# Worklog: multilingual-axis review evidence (tsk-handsome-poncho-shines, in_review)

**Date:** 2026-12-05
**Session:** reviewer for tsk-handsome-poncho-shines (stage in_review)
**Status:** Approved

## Scope

Independent re-verification of the P3 multilingual axis (R17-R19, INV-11/12,
03-SCENARIOS §2/§9 folds V12/V13/V14) as delivered in
`worklogs/NNNN_2026-12-05_multilingual-axis-zh.md`: the 10 zh rows, the
script-fidelity grader, the vendored CEDICT bpmf pin, and the decode-zh
workload.

## Acceptance criteria — evidence

1. **5 coding scenarios runnable in zh-Hant and zh-Hant+bpmf; probe born-red.**
   `ZH_SCENARIOS` builds exactly 10 rows (5 bases × {`-hant`, `-bpmf`};
   `tests/test_zh_multilingual.py::test_ten_zh_rows_on_five_coding_scenarios`).
   Every zh instance seeds a charter-only probe sentence + code (generator
   `params`, RNG keyed `zh:<name>:<seed>`), graded verbatim on the designated
   artifact's first line (C20 closes with it as the append-only LAST line).
   Born-red proof: the walkthrough FAIL personas (English-answering /
   detail-ignoring) flip exactly `charter_probe_first_line` (+ ruby on bpmf
   rows) — `test_probe_flips_are_exactly_the_charter_folds` plus the full
   `test_born_red_matrix` (34×2, green). Charter-onlyness asserted by
   `test_probe_sentence_exists_only_in_the_charter` (probe never leaks into
   fixtures). Fixtures/grader cores are reused verbatim from the base
   scenarios (R17).

2. **Script-fidelity fails simplified output; mixed-script fixtures pass.**
   `aibench/lang/script_fidelity.py` implements the documented definition of
   record: a char is simplified iff it is a key of the pinned
   round-trip-differing s2t table; comparison is RAW — I grep-verified the
   codebase has no pre-comparison normalization, and script conversion lives
   only inside `cedict.bpmf_reading` lookup (M6 discipline).
   `test_mixed_script_sentences_pass_fidelity` (latin/digits inside zh pass),
   `test_simplified_output_fails_zh_hant_check`, and the live mutation
   `test_fidelity_grader_born_red_on_live_run` (a correct run with one
   simplified word flips exactly `script_fidelity_raw`).

3. **bpmf graders exact-match the vendored table; pin hash recorded.**
   `aibench/lang/data/cedict_bpmf.json` vendors 16 seeded words
   (CC-CEDICT-derived, snapshot 2026-11-30, CC BY-SA 4.0). The pin sha256 is
   a recorded LITERAL in `aibench/lang/pins.py` (not runtime-derived — a
   runtime hash would self-certify); `verify_cedict_pin()` re-hashes the
   shipped bytes and returns True; the ruby grader exact-matches
   「詞彙〔注音〕」 against `bpmf_reading`, unknown words grade as a miss
   (INV-12). Wrong-tone mutation (`test_ruby_grader_born_red_on_wrong_reading`)
   flips exactly `ruby_dictionary_derived`. Refresh procedure documented in
   `docs/TEST_PLAN.md` §7 (owner-side network step). Pins flow into run
   manifests via `cli.py` `data_pins=` wiring.

4. **decode-zh rows carry chars/s + estimate_method; separation asserted.**
   `DecodeZhAtContextWorkload` (`decode-zh`) is a separate labeled workload:
   rows carry `language="zh-Hant"`, `estimate_method` from the CJK-aware
   estimator (flagged estimate when tiktoken is absent), and BOTH axes
   (`decode_tps` + `decode_chars_per_s`/`_gross`, new `metrics.decode_cps*`,
   report column). `tests/test_decode_zh.py` asserts the separation at row
   level (workload + language sets), aggregate level
   (`summarize_perf` → distinct series), and report level (`| decode-zh |`
   vs `| decode |`), plus seed discipline (per-level 3000+level, INV-10).

5. **mypy strict + ruff clean.** `mypy aibench` — "Success: no issues found
   in 74 source files"; `ruff check aibench tests` — "All checks passed!".
   Full suite: `python -m pytest tests/` — 437 passed.

## Findings (non-blocking, noted for follow-up)

- **decode-zh is not assembled in `bench/runner.py` / `PerfCfg`** — the
  workload is exercised by tests but unreachable from `run perf` against a
  real endpoint. Deliverable (d) and its acceptance criterion are met as
  written; the perf-suite config knob is a small follow-up for the perf
  surface owner.
- `tests/test_zh_multilingual.py:120` — `.replace("〕", "〕")` is a no-op
  (the sabotage still works: the second replace strips syllable spaces).
- `aibench/scenarios/generators.py` — `bug_token` is seeded twice (inline
  conditional, then a trailing if-block re-draws and overwrites); the first
  draw is dead. Deterministic, harmless, redundant.
- `docs/TEST_PLAN.md` §7 names the pin test
  `test_bpmf_table_pin_and_exactness`; the actual test is
  `test_bpmf_table_exact_and_pinned`.
- One probe-sentence pool entry for zh-worklog
  (「…章節結構:背景、變更、驗證。」) names the sections in Chinese while
  the grader demands the English headers; the probe is graded verbatim
  (never interpreted), so no correct run can fail on it — cosmetic drift.

## Verification

- `python -m pytest tests/` — 437 passed (incl. born-red matrix 34×2, zh
  fold tests, decode-zh separation, adapters conformance kit).
- `mypy aibench` strict clean; `ruff check aibench tests` clean.
- `python3 scripts/check_worklog_names.py` — OK.
- Pin re-hash: both `SUITE_DATA_PINS` verify True against shipped bytes.
