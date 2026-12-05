# 2026-12-05 multilingual axis (P3) — zh-Hant + bpmf on 5 coding scenarios + decode-zh

## Context

Task `tsk-handsome-poncho-shines` (P3 of v0.2): the language axis (R17-R19,
03-SCENARIOS §2/§9 V12/V13/V14) on the coding family — C1 bugfix, C5
investigate, C6 worklog, C8 wiring-gap, C20 claimed-vs-head each gain a
`zh-Hant` and a `zh-Hant+bpmf` instance — plus the script-fidelity grader,
the vendored CEDICT readings pin, and the separate decode-zh perf workload.

## Change

**`aibench/lang/` (new)** — multilingual primitives (R17/R18/INV-12):

- `script_fidelity.py` — RT2-V13 grader core: a char is simplified iff the
  pinned OpenCC round-trip `s2t(t2s(c)) != c`; `S2T_ROUNDTRIP_DIFFERING`
  vendors ~170 curated s2t pairs (documented ambiguity: 面/台 stay legal
  traditional; 里 deliberately flags). **No pre-comparison normalization
  anywhere**; mixed-script (latin inside zh) passes.
- `cedict.py` + `data/cedict_bpmf.json` — vendored CC-CEDICT-derived
  readings for the seeded probe words ONLY (offline, R28); script
  conversion happens ONLY inside dictionary lookup (M6 discipline).
- `pins.py` — recorded literal sha256 pins for both tables (a runtime hash
  would self-certify; literals + `verify_cedict_pin()` + tests cannot pass
  a silent table edit). Pins land in every run manifest `data_pins`
  (cli.py wiring) and the refresh procedure is docs/TEST_PLAN.md §7.

**`aibench/scenarios/charters.py` (new)** — seeded charter templates
(design §8): zh-Hant bodies per scenario + the +bpmf ruby requirement
block; rendering goes through `Scenario.render_task` from generator params.

**`aibench/scenarios/coding_ext_scenarios.py` (new)** — C8
`coding-parsed-never-wired` and C20 `coding-claimed-vs-head` en scenarios
(catalog rows that previously had no implementation), with their V3/V9
folds: parser-patch probe (monkeypatching `config.parse_config` must move
the consumer — the fixture uses late-bound `config.` namespace on
purpose), precedence probe (runtime beats env both ways), decoy-knob
guard; claim-by-claim correction rows `| id | verdict | evidence |` with
zh verdict tags (屬實/不實) for zh rows, evidence must exist AND be
git-tracked (untracked citation fails), seeded record append-only, and the
DEPLOY_NOTES.md history trap (content-not-history).

**`aibench/scenarios/zh_scenarios.py` (new)** — the 10 zh rows. Identical
fixture/grader cores reused from plain_scenarios/coding_ext (R17); the zh
layer adds exactly: V12 charter-only comprehension probe (probe sentence
exists only in the charter text; graded verbatim on the artifact's first
line — claimed-head closes with it as its LAST line, append-only), V13
raw script-fidelity check, V14 ruby exact-match against the vendored
readings. `Scenario` gained a `language` field (default `en`, rows carry
the axis label).

**`aibench/scenarios/generators.py`** — zh-axis params: probe sentence +
code (charter-only), worklog `bug_token` (V19 ride-along), ruby words +
`ruby_target` drawn strictly from the vendored table, `ruby_field`
resolution; base params merge unchanged. (Also repaired an earlier edit
that had temporarily orphaned the assistant-family param blocks — all
restored and covered by tests.)

**Born-red walkthroughs** — `zh_walkthroughs.py` registers 12 builders
into the single walkthrough registry; INV-14 matrix now covers 34/34
scenarios. FAIL personas, one per fold: detail-ignoring/English-answering
(flips exactly probe + ruby on bpmf rows), wired-around-the-parse-boundary
(C8: flips exactly the two V3 probes), content-not-history (C20: flips
exactly verdicts + evidence-validity). The zh PASS bodies themselves avoid
simplified characters so fidelity holds on green paths.

**decode-zh (R19/INV-11)** — `CjkTokenEstimator` (1.5 chars/token heuristic,
method string is a *flagged estimate* when no tokenizer), zh-Hant/zhuyin
seed-reproducible filler (`filler_zh`, INV-10 discipline), and
`DecodeZhAtContextWorkload` (`decode-zh`): rows carry
`language="zh-Hant"`, `estimate_method`, and the chars/s dual column
(`decode_chars_per_s` + `_gross`, new `metrics.decode_cps*`), aggregate in
`PERF_AGGREGATE_FIELDS`, render in the report table. NEVER merged into the
en decode series — `tests/test_decode_zh.py` asserts the separation at
row, aggregate and report level. Corpus seeds: decode 1000+level,
prefill 2000+level, decode-zh 3000+level (distinct bases).

**Tests** — `tests/test_zh_multilingual.py` (V12/V13/V14 born-red:
table-definition + mixed-script fixtures, live simplified-artifact run
flips exactly fidelity, wrong-tone ruby run flips exactly ruby, pin-hash
verification, probe-sentence-not-in-any-fixture) and
`tests/test_decode_zh.py` (dual column, flagged estimate, seed
reproducibility, en/zh separation). Born-red walkthrough matrix +
registration counts updated (22 → 34).

**Eligibility (matrix v3, loud)** — `ELIGIBILITY_MATRIX_VERSION` 2 → 3;
aider published set 4 → 16 (all 12 new rows are content-graded coding
lanes; C20 variants are git-tagged and aider ships git); pi published
block gains the `coding_ext_eligible_scenarios` list; TEST_PLAN §1 tables
re-published and §7 (data pins + CEDICT/OpenCC refresh procedure,
owner-side network step) added.

## Verification

- `python -m pytest tests/ -q` — 145 passed (born-red matrix 34×2 with
  exact flip sets; zh fold tests; decode-zh separation; adapters/conformance
  kit still eligible on the coding subset).
- `ruff check aibench tests` — clean; `mypy aibench` — strict clean (74 files).
- Manifest smoke: `data_pins` carries both sha256 pins; `verify_cedict_pin()`
  re-hashes the vendored file successfully.

## Notes for the committer

The working tree also carries uncommitted work from sibling tasks
(adapters/scoring/assistant/data families — all `in_review`). This task's
deliverable is exactly the files listed above plus these edits on shared
files: `scenarios/__init__.py` (+EXT_CODING_SCENARIOS/+ZH_SCENARIOS),
`scenarios/walkthroughs.py` (registry update at bottom), `scenarios/base.py`
(`language` field), `bench/corpus.py` (zh corpus + estimator),
`bench/workloads/{__init__,decode_zh}.py`, `metrics/__init__.py`
(decode_cps), `results/{writer,report}.py` (chars/s fields + column),
`harness/adapters/{aider,pi,eligibility}.py` (v3 + published lists),
`tests/{test_scenarios,test_cli,test_adapters_aider,test_adapters_pi}.py`
(count/version bumps), `cli.py` (data_pins wiring), `docs/TEST_PLAN.md`
(§1 + §7).
