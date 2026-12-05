# Worklog: Suite manifests + report/frontier integration (P9)

**Date:** 2026-12-05
**Session:** vivid-marigold-notices (tsk-elder-viperfish-squeals, P9)
**Status:** Complete

## Objective

Land the P9 deliverables: (a) suite manifests (YAML) pinning id→version,
seed policy, data pins with hashes, instance_epoch, control band, private
canary refs; (b) report-builder integration with `aibench/scoring`
(family tables, frontier per hw_class with strict floor + bootstrap
stability, claim-class labels, harness/skipped columns, formula headers);
(c) CLI `report` + `validate` extension (manifest validation, weights
policy, data-pin checks); (d) TEST_PLAN live-validation / harness-pinning
/ canary / contamination sections.

## Work Completed

### aibench/suites package (new)

- `bundles.py`: the §4-anchored constants — CODING_IDS (C1–C22),
  BOARD_OPERATE/IMPL splits (RT2-V23), ASSISTANT/DATA/OPS id sets, the
  multilingual axis (5 coding ids × zh-Hant/bpmf = 10 rows), the §6
  archetype index (51) + `ARCHETYPE_OF_ID` (zh rows inherit their base
  id's archetype), `BUNDLE_COUNTS` (37/37, 37/47, 48/58, 6/6),
  `family_of()` for row labeling.
- `manifest.py`: `SuiteManifest` loader (single `include:` chain:
  standard→core, extended→standard; package resources or paths; cycle
  refusal) + total validator: §4 arithmetic, catalog composition,
  version pins vs the live registry (unported recorded,
  `--strict-registry` escalates), generator seed policy (INV-13 axes +
  INV-25 holdout + quarterly ≥20% rotation), control band (≥50% core
  instances frozen, per-id frozen-slot literals), canaries (2 refs per
  archetype, secret-store placeholder grammar, unpublished, weekly),
  data pins (recorded literals + `verify_pins()` re-hash, INV-12), and
  the 12-month staleness policy.
- `manifests/{core,standard,extended,ops}.yaml`: generated once by a
  throwaway script — frozen control-band seeds are derivation-time
  literals (sha256 of suite|id|slot, INV-13a suite-lifetime freeze), 2
  frozen slots per core id = exactly 50%; canary slots cover every suite
  id via exactly one archetype each.

### Writer: INV-2a join fields

- `comparison_key_skeleton()` reads the run-level members from the
  manifest (never fabricated from partial provenance); `ResultsWriter`
  stamps `comparison_key` (skeleton + row's scenario_version/language),
  `bundle` (the model — the frontier competitor), `scenario_set`
  (suite name), `instance_epoch`, and `family` onto every agentic row;
  incomplete provenance flags `missing:comparison_key` — the row
  persists and renders per-scenario but never joins a cell (INV-2a).
- `build_manifest` suite block gains `instance_epoch` + `mock_version`;
  hardware gains `hw_class`; `mock_version` defaults to the owned
  `"none"` label when no suite is pinned.

### Report builder x scoring layer

- headers state the acc/efficiency/frontier formulas BEFORE any table
  (`scoring.headers` verbatim).
- per-family tables: median-of-scenario-medians + IQR + `n_scenarios`;
  cross-harness via `restrict_to_common_set` with dropped scenarios
  named (RT2-F9).
- frontier per `hw_class` × `scenario_set`: `build_cell` per bundle
  (cross-key bundles excluded with reason), membership = strict_rate
  floor AND bootstrap stability (RT-3/RT3-F1); violating cells render
  their refusal reason — visible, never merged.
- claim-class labels on EVERY comparative row (per-scenario ladder by
  n; `descriptive` for single-run family rows); the builder refuses to
  emit an unlabeled comparative table (`UnlabeledComparativeRowError`,
  INV-9 amendment) — table headers/separators exempt from the guard.
- harness-comparison columns render `skipped(reason)` — never zeros.
- RT3-F5 pairing: per-scenario instance-seed multiset equality from
  `seeds.json`; unequal ⇒ `paired: no` ⇒ excluded from ordinal claims;
  family ordinal claims per harness pair (aider pairs ride the small-n
  regime, RT3-F3).

### CLI

- `aibench validate --suite NAME [--strict-registry]`: full manifest
  validation + data-pin hash gates; config-referenced suites fence
  scenario selection (`outside suite ...` errors); weights-policy checks
  (t1) retained.
- `aibench run --suite ... --hw-class ...`: suite-fenced selection,
  suite pins onto the run manifest, engine/endpoint_class provenance via
  config (`EngineCfg`), `agentic.seed_policy: suite` fills frozen slots
  first (INV-13a), row `language` now from the scenario (zh rows no
  longer stamped `en`), row `family` stamped.

### Docs

- TEST_PLAN.md: §8 suite manifests + P9 validation gates; §9 live-endpoint
  validation (adapters cross-ref, decode-zh chars/s dual column,
  assistant family live procedure); §10 harness-version pinning for
  sweeps (INV-2a stack pins + yardstick); §11 canary drift cadence +
  seed-recovery runbook; §12 contamination response ladder (R25).

## Key Decisions

- **Manifests ship as package data** (`aibench/suites/manifests/`), not
  repo-root YAML — importlib.resources keeps `load_suite("core")`
  offline-safe and CWD-independent (precedent: `aibench/lang/data`).
- **Canaries keyed per archetype, not per id** — §7's "2 instances per
  archetype" is honored literally; the id→archetype table groups suite
  ids (multi-id archetypes expected: 54 ids, 51 archetypes), and the
  validator requires the entry's scenario set to equal the ids sharing
  that archetype. Ambiguous board-archetype assignments are
  name-derived best-effort, validated to cover every id exactly once.
- **Frozen seeds are generation-time literals** — deriving them at
  load time would let a code change silently move the control band;
  the YAML is the pin (same philosophy as the data-pin sha256
  literals).
- **`missing:comparison_key` flags rather than refusals** — an ad-hoc
  run without declared engine/hw provenance is honest about
  non-comparability (INV-2a: never reconstruct) while per-scenario
  tables still render. The e2e config now declares full provenance +
  `suite: core` so the primary path exercises complete keys.
- **Frontier competitor label = model name** (`bundle`); engine config
  differences partition via the key, so bundles stay comparable labels.

## Blockers

None.

## Tests Run

- `python -m pytest tests/ -q` — all green (incl. 21 new
  `tests/test_suites.py`, 13 new `tests/test_report_integration.py`,
  6 new suite-validation CLI tests, extended e2e asserting INV-2a join
  fields + P9 report sections).
- `ruff check aibench/ tests/` — clean.
- `mypy` (strict, 78 files) — clean.

## Next Steps

- Remaining scenario ports (P2–P8 scope): `core` still has 21 unported
  ids (13 coding C9–C19/C21/C22, 3 board-operate B10/B11/B15, 5
  board-impl B8/B9/B12–B14); `extended` adds 5 data + `ops` 6.
  After those land: flip `aibench validate --suite core
  --strict-registry` on in CI.
- Canary secret-store provisioning: mint the 102 seed values
  (`2 × archetype`) into the platform store; §11 runbook assumes refs
  resolve.
- Rotation log stays empty at epoch 1; first quarterly rotation fills
  `generator.rotation.log` + the A/B deltas per §7/§12.

## Files Modified

- `aibench/suites/__init__.py` (new), `aibench/suites/bundles.py` (new),
  `aibench/suites/manifest.py` (new),
  `aibench/suites/manifests/{core,standard,extended,ops}.yaml` (new)
- `aibench/results/writer.py` (INV-2a stamping + manifest fields)
- `aibench/results/report.py` (scoring-integrated sections, label guard)
- `aibench/results/__init__.py` (export the new error)
- `aibench/cli.py` (validate/run suite wiring), `aibench/config.py`
  (suite/hw_class/endpoint_class/EngineCfg/seed_policy)
- `docs/TEST_PLAN.md` (§8–§12, header bump)
- `tests/test_suites.py` (new), `tests/test_report_integration.py` (new),
  `tests/test_results.py` (fixture provenance), `tests/test_cli.py`
  (suite e2e + validate tests)
