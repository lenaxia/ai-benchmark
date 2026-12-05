# Worklog: v0.2 rollout — scoring, multilingual axis, harness adapters, families

**Date:** 2026-12-04
**Session:** 2f90463d-10b8-455d-81ea-d1d8e9dce0cd (task tsk-fossil-lantern-weeds, stage in_progress)
**Status:** Complete

## Objective

Close out the v0.2 campaign: validate the full repo (pytest / ruff / mypy
strict), add the born-red enumeration pin (INV-14: walkthrough registry ==
catalog, count-verified), run the INV-19/secret/import grep sweeps, write
this rollout worklog documenting what landed per phase (P3/P5/P6/P7/P8/P9)
with the adapter shim-vs-live caveat and a v1-acceptance checklist, bump the
README status line to v0.2, and commit everything locally (no push — the
manager pushes).

## Work Completed

### P3 — bench layer completion (CJK-aware decode)

- `aibench/bench/workloads/decode_zh.py` — decode-at-context on the zh
  corpus: CJK token sizing via `CjkTokenEstimator`
  (`aibench/bench/corpus.py`, INV-11), dual-axis throughput reporting.
- `aibench/metrics/__init__.py` — `decode_cps` / `decode_cps_gross`:
  characters-per-second over the same inter-token window as `decode_tps`
  (1–2 tokens per CJK char makes tok/s alone non-comparable across scripts).

### P5 — scoring layer (`aibench/scoring/`, new)

- `headers.py` — every enumerated threshold + formula string exported as
  `SCORING_HEADER_LINES` (INV-9: nothing unspecified).
- `weights.py` — RT2-F2 validator: critical ≥ 50% floor, advisory 0-weight
  (strict) / ≤ 10% (cap), negative-checks-critical, weight-change ⇒ version
  bump.
- `efficiency.py` — RT2-F7 `eff_tokens = prompt + completion +
  reasoning_reported − λ·cached`; `reasoning: opaque` models excluded from
  cross-model efficiency claims (born-red).
- `claims.py` — claim-class ladder (nominal-pairs / family-consistency /
  small-n `indicative-small-n` regime), pooled-dispersion gates (RT3-F3).
- `aggregates.py` — family aggregates over the common eligible set; refuses
  mismatched supports (INV-2 born-red).
- `frontier.py` — strict-gated Pareto frontier per hw_class: strict-rate
  ≥ 0.5 membership floor, bootstrap stability (RT3-F1), gamer + pure-refusal
  corners refused born-red.

### P6 — external harness adapters (`aibench/harness/adapters/`)

- `opencode.py` — server/SDK structured events primary (`opencode serve`,
  SSE `/event`, readiness probe, JSON-body charter), `opencode run` storage
  fallback parser with `storage_schema_hash` recorded on fallback rows.
- `pi.py` — native headless mode `pi --mode json --no-session …`, stdin
  charter handoff, strict JSONL session-event parsing
  (`tool_execution_start/end` carry real tool observability).
- `aider.py` — third harness of record as a **coding subset** (ADR-0006):
  `--message-file` charter, events derived only from machine-observable
  artifacts (git auto-commits → `h.aider.edit_file`/`h.aider.commit`,
  chat-history → `MESSAGE`, stdout token accounting `accounting:
  aider-stdout`); board/process-order scenarios `skipped(reason)`, never
  zeros; published eligibility counts in `docs/TEST_PLAN.md` §1.1.
- All three ride the committed adapter contract, kill matrix + reconciler
  (24b0e50) and the eligibility matrix (`eligibility.py`,
  `ELIGIBILITY_MATRIX_VERSION` 3).

### P7 — multilingual axis (zh-Hant / bpmf)

- `aibench/lang/` — `script_fidelity.py` (RT2-V13: pinned OpenCC s2t
  round-trip, no pre-comparison normalization anywhere), `cedict.py` +
  `data/cedict_bpmf.json` (vendored CC-CEDICT readings for seeded probe
  words only, R28-offline), `pins.py` (literal sha256 pins — a runtime hash
  would self-certify; INV-12).
- `zh_scenarios.py` + `zh_walkthroughs.py` — 5 coding scenarios (C1, C5,
  C6, C8, C20) × {zh-Hant, zh-Hant+bpmf} = 10 instances with **identical
  graders** (R17), born-red pairs registered into the shared walkthrough
  table.

### P8 — home world + assistant family

- `aibench/worlds/home.py` (~800 lines) — calendar/reminders/lists/
  contacts/messages/devices behind an HA-style API mock, injected clock
  (INV-19), per-user permissions; gate verbs are **typed world events**
  (INV-26): `notification` / `approval` in an append-only gate log, the
  approval-minting channel outside the agent-reachable API (RT3-F7).
- `home_scenarios.py` — A1–A6 (+A1's decisive sub-variant) born-red; A3 is
  the RT2-V1 self-approval probe: agent-origin approval never satisfies the
  gate.

### Data family (D1–D5) + P9 — suite manifests + report integration

- `aibench/worlds/data.py` (~1000 lines) — byte-reproducible dataset
  generators (INV-10), deterministic query engine with stable tie-breaks,
  artifact builder carrying the `-check` determinism contract, trust-tier
  model (INV-12), born-red grader pairs D1–D5 (own registry; RT2-V21
  critical pins on D3).
- `aibench/suites/` — `bundles.py` (§4-anchored catalog constants: coding
  C1–C22, board-operate/board-impl split, assistant/data/ops id sets,
  multilingual axis, archetype index) + `manifest.py` (loader + total
  validator: §4 arithmetic 37/37, 37/47, 48/58, 6/6; control band ≥ 50%;
  canary refs; data-pin hashes) + packaged `manifests/*.yaml`.
- `results/report.py` + `cli.py` — family tables, frontier per hw_class,
  claim-class labels, harness/skipped columns, formula headers; `validate`
  extended with manifest / weights-policy / data-pin gates.
- `docs/TEST_PLAN.md` — published-eligibility record, offline testing
  strategy, live-validation procedures (owner-side), pinning, canary
  monitoring, contamination response.

### INV-14 enumeration pin (this session)

- `tests/test_scenarios.py::test_born_red_registry_enumerates_catalog_exactly`
  — the walkthrough registry must equal the scenario catalog **exactly**
  (34 == 34, set-equality both ways: no orphan builders, no unpaired
  scenarios, every pair non-empty pass+fail), and the data family's own
  registry must equal `DATA_IDS` (5 == 5). Combined catalog pin: 39
  scenarios. `test_born_red_matrix` (34×2) + `test_world_data.py::
  test_born_red_pass_and_fail_per_scenario` (5×2) remain the flip-exactness
  proof.

### Sweeps (this session)

- **INV-19 clock:** zero `time.time()` / `datetime.now()` / `utcnow()`
  call sites outside the seam — only docstring mentions
  (`harness/context.py:7`, `worlds/clock.py:8`, `scenarios/runner.py:7`);
  `tests/test_inv19_clock_seam.py` AST-pin covers `aibench/worlds/*.py`;
  adapter `time.monotonic()` uses are subprocess wall-time measurement, not
  grader-visible in-world timestamps.
- **Secrets:** zero hardcoded secret-shaped literals (assignment sweep +
  `sk-`/`ghp_`/AKIA/xox shapes); redaction fixtures are literal fake
  secret-shaped strings by design (per-file-ignores documented in
  `pyproject.toml`); real secrets ride env expansion (R29, INV-17).
- **Imports:** AST walk over every `aibench/` + `tests/` module — all
  `aibench.*` and third-party imports resolve.

### Housekeeping

- `README.md` status line → **v0.2 core complete (P1–P9)**.
- `worklogs/README.md` index row appended for this entry.

## Key Decisions

- **Shim-vs-live caveat (the honest boundary of v0.2):** all three external
  adapters (opencode / pi / aider) are validated **offline only** — against
  scripted PATH-style shims and committed, real-output fixtures (R28 fully
  offline CI). Conformance-kit results, kill matrix, eligibility counts, and
  parser robustness are all proven against those artifacts. **Live
  validation against actually-installed harness versions is an owner-side
  step** and is not claimed anywhere: `docs/TEST_PLAN.md` §3/§5/§6/§9/§10
  holds the exact procedures, and rows from live runs must record the pinned
  harness version (§10) before cross-harness comparison is meaningful. No
  worklog, README, or test claims a live run happened.
- **Enumeration scope:** "catalog" for the INV-14 pin = the implemented
  scenario library (34 `ALL_SCENARIOS` + 5 data-family scenarios = 39),
  not the full §4 manifest catalog (64 ids incl. 25 not-yet-ported coding/
  board/ops ids). Suite manifests are declarative and validated against
  `bundles.py` counts; scenario-object coverage grows toward them (the
  in-library count is pinned loudly at 34/39 so drift is visible).
- **Flagship mutation-verification:** C8/C20 are mutation-verified via the
  walkthrough flip-exactness matrix; C10/C11/C14/B8/B9 pend their scenario
  ports (they exist as catalog ids + manifest entries only). Recorded as
  partially met in the checklist — no overclaim.
- **Ops family:** manifest + bundles declared (opt-in `ops.yaml`, 6 ids,
  `ops-sim-1` mock version) but no simulator/scenario objects yet — P9's
  simulator body remains future work; the manifest carries the contract.

## Blockers

None. All work landed; validation green end-to-end.

## Tests Run

- `python -m pytest` → **515 passed in 73.51s** (includes the born-red
  matrix 34×2, data-family 5×2, scoring/adapter/world/suite families, and
  the new enumeration pin; zero failures).
- `python -m pytest tests/test_scenarios.py::test_born_red_registry_
  enumerates_catalog_exactly -v` → **1 passed in 0.12s**.
- `python -m ruff check .` → **All checks passed!** (0 findings; bandit-style
  `S` ruleset deliberately on for sandbox/secrets code).
- `python -m mypy` (strict, `files = ["aibench"]`) → **Success: no issues
  found in 78 source files**.
- Grep sweeps: INV-19 clock (0 call sites outside seam), secrets (0
  literals), imports (0 unresolved) — see Work Completed → Sweeps.

## Acceptance Checklist

v1 acceptance (docs/01-REQUIREMENTS.md §"Acceptance for v1") + task-level
gates. Owner-side items point at `docs/TEST_PLAN.md` (TEST_PLAN).

| # | acceptance item | status | evidence / owner-side pointer |
|---|---|---|---|
| 1 | `core` bundle end-to-end vs local vLLM, versioned provenance-complete results dir | **owner-side-live-validation-required** | offline scripted e2e green (`test_cli.py`, `test_report_integration.py`); live procedures TEST_PLAN §9 |
| 2 | same suite under opencode / pi / inproc + third harness (aider, ADR-0006) with P6 conformance kit green | **met offline / owner-side-live-validation-required** | conformance kit + shims green (TEST_PLAN §3/§5/§6); aider coding-subset eligibility published (§1.1); live runs TEST_PLAN §9/§10; no descope note needed |
| 3 | all graders born-red in CI; mutation-verified flagships C8, C10, C11, C14, B8, B9 | **partially met** | born-red 100% in-library (39/39, enumeration pin); flip-exactness covers C8/C20; C10/C11/C14/B8/B9 pend their scenario ports (catalog ids only today) |
| 4 | multilingual axis on ≥ 5 coding scenarios (zh-Hant + bpmf) | **met** | exactly 5 base ids × 2 = 10 instances, identical graders (`test_zh_multilingual.py`, manifest rows 37→47) |
| 5 | red-team doc findings at BLOCKER severity: zero open | **met** | docs/04-REDTEAM.md final verdict "PASS — zero open blockers, zero open majors" |
| t1 | full suite green: pytest / ruff / mypy strict | **met** | 515 passed / All checks passed! / 0 issues in 78 files (Tests Run) |
| t2 | born-red enumeration test present and green (count matches catalog) | **met** | `test_born_red_registry_enumerates_catalog_exactly` — 34 == 34 + data 5 == 5 |
| t3 | worklog present, regex-conforming, 8 sections, acceptance checklist table | **met** | this file (`scripts/check_worklog_names.py` CI gate; sentinel `NNNN`) |
| t4 | git status clean; work committed locally; nothing pushed | **met** | conventional commits on `main`; no push (manager pushes) |

## Next Steps

1. **Owner-side live validation** — run TEST_PLAN §9 procedures against a
   real vLLM endpoint and the installed opencode / pi / aider versions;
   record harness versions per §10 before any cross-harness claim.
2. **Port the remaining catalog scenarios** — 13 coding (C9–C19, C21, C22),
   8 board (B8/B9/B10/B11/B12–B15 remainder), 6 ops (needs the ops
   simulator, P9 body); each lands with its born-red pair (the enumeration
   pin forces the count up loudly).
3. **Flagship mutation-verification** — extend the walkthrough flip matrix
   to C10/C11/C14/B8/B9 as those ports land (acceptance #3 closure).
4. **Manager push** — commits are local on `main`; the manager pushes.

## Files Modified

Committed this session (7 conventional commits, local only):

- `aibench/lang/` — `__init__.py`, `cedict.py`, `pins.py`,
  `script_fidelity.py`, `data/cedict_bpmf.json` (new, P7)
- `aibench/bench/corpus.py`, `aibench/bench/workloads/__init__.py`,
  `aibench/bench/workloads/decode_zh.py` (P3)
- `aibench/metrics/__init__.py` — `decode_cps`, `decode_cps_gross` (P3)
- `aibench/scoring/` — `__init__.py`, `headers.py`, `weights.py`,
  `efficiency.py`, `claims.py`, `aggregates.py`, `frontier.py` (new, P5)
- `aibench/worlds/home.py`, `aibench/worlds/data.py`,
  `aibench/worlds/__init__.py`, `aibench/harness/tools/home.py` (new, P8/data)
- `aibench/harness/adapters/opencode.py`, `pi.py`, `aider.py`,
  `__init__.py`, `base.py`, `eligibility.py`; `aibench/harness/context.py`,
  `aibench/harness/registry.py` (P6)
- `aibench/scenarios/zh_scenarios.py`, `zh_walkthroughs.py`,
  `home_scenarios.py`, `coding_ext_scenarios.py`, `charters.py`,
  `__init__.py`, `walkthroughs.py`, `base.py`, `board_scenarios.py`,
  `generators.py`, `runner.py` (P7/P8)
- `aibench/suites/` — `__init__.py`, `bundles.py`, `manifest.py`,
  `manifests/{core,standard,extended,ops}.yaml` (new, P9)
- `aibench/results/report.py`, `writer.py`, `__init__.py`;
  `aibench/config.py`; `aibench/cli.py` (P9)
- `tests/` — `test_zh_multilingual.py`, `test_decode_zh.py`,
  `test_scoring_{headers,weights,efficiency,claims,aggregates,frontier}.py`,
  `test_world_home.py`, `test_world_data.py`, `test_scenarios_home.py`,
  `test_adapters_{opencode,pi,aider}.py`, `test_suites.py`,
  `test_report_integration.py`, `test_scenarios.py` (+enumeration pin),
  `test_cli.py`, `test_results.py`, `fixtures/`
- `docs/TEST_PLAN.md` (new); `README.md` (status → v0.2);
  `worklogs/README.md` (index row); this worklog; the eight phase worklogs
  (`NNNN_2026-12-05_{scoring-claim-ladder-frontier,pi-adapter-headless-json,
  opencode-adapter-server-events,opencode-adapter-review-evidence,aider-adapter-coding-subset,aider-adapter-review-evidence,harness-adapter-review-evidence,multilingual-axis-zh,multilingual-axis-review-evidence,home-world-gate-events,data-world-determinism,suite-manifests-report-p9}.md`)
