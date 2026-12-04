# Worklog: CLI port + offline CI wiring

**Date:** 2026-12-04
**Session:** 2f90463d-10b8-455d-81ea-d1d8e9dce0cd (task tsk-tinted-sitar-types)
**Status:** Complete

## Objective

Port `ai-benchmarks/aibench/cli.py` → `ai-benchmark/aibench/cli.py`, adapted
to the new layout: subcommands `hardware | scenarios | run | report |
validate` (validate = config/schema sanity per R27; toolchain pins per R31
come later). `run` wires provider → suite → worlds → results through the
s2 (`aibench.results.writer`) writers; `report` rebuilds version-safely
from a results dir. Offline scripted e2e test, offline CI
(`.github/workflows/ci.yml`), `scripts/check_worklog_names.py`, README
quickstart. No push to remote.

## Work Completed

### CLI port (`aibench/cli.py`, new)

- `hardware [--json] [--manual FILE]` — ported verbatim from the prototype.
- `scenarios [--json]` — prototype table plus a `--json` variant
  (`list_scenarios()` rows); asserts all 15 scenarios in tests.
- `validate CONFIG.yaml` (new, R27/R31-scoped): YAML parse + `RunConfig`
  validation, provider sanity, scenario selection against the registry,
  per-scenario weight policy (`Scenario.validate_weight_policy`, R12),
  perf range checks, both-suites-off rejection. Prints the honest scope
  note "toolchain-pin checks (R31) are not enforced yet".
- `run CONFIG.yaml [--only …] [--scenario …] [--repeat N] [--output-dir]`:
  builds a §2 manifest via `build_manifest` (honest nulls for
  engine/attestation → recorded `provenance_gaps`, INV-1; suite =
  scenario_versions from the registry; harness = inproc/loop-1.0),
  registers the provider api_key + `OPENAI_API_KEY`-class env vars in the
  `SecretRegistry` (R29), then per scenario × repeat: `execute_scenario`
  → trace-events / world-final / transcript artifacts → `agentic.jsonl`
  row with the §3 additions (scenario_version, language, harness, attempt,
  instance_seed, cost block, trace_hash). Infra errors (`stop_reason ==
  "error"`) retry within `agentic.retry_errors` (R4); behavioral FAILs
  never retry. Finishes with `seeds.json`, `summary.json`,
  `writer.finish()`, `build_report` → `report.md` (R34 scrubbing applies
  inside the writers; scenario `evidence_sentinel` params are appended to
  the writer's sentinel-exempt list before transcript writes).
- `report RESULTS_DIR [DIR …]`: refuses non-results dirs (no
  manifest.json), calls `aibench.results.report.build_report`, writes
  `report.md` into the first dir; `MixedSchemaVersionsError` → exit 1.

### Adaptations to existing modules

- `aibench/testing.py`: `ScriptedProvider` registered as provider type
  `"scripted"`; `__init__(steps=None, script_steps=None, **_)` tolerates
  the standard `create_provider` kwargs and coerces YAML dict steps →
  `Step`. This gives configs a first-class offline provider surface
  (`provider: {type: scripted, script_steps: [...]}`, R28).
- `aibench/config.py`: `ProviderCfg.script_steps` (offline-only, ignored
  by real providers) and `AgenticCfg.seed` (default `DEFAULT_SEED`, R26:
  instance i uses seed + i) imported from `aibench.scenarios.generators`
  (no import cycle: generators imports only stdlib).
- `aibench/results/report.py`: version safety extended to ROW level —
  `_refuse_mixed_versions(manifests, row_versions)` unions manifest stamps
  with every row's `schema_version` before rendering (INV-2/R24).

### Tests (`tests/test_cli.py`, 16 tests)

- `test_scenarios_lists_all_15_ported_scenarios` / `_json_…` (asserted 15).
- Offline scripted e2e: `run` driven through the real config path with
  `plain-bugfix-median` PASS walkthrough steps → full §3 tree asserted
  (manifest, perf.jsonl, agentic.jsonl, transcripts/ + scrub-report,
  trace-events/, world-final/, summary.json, seeds.json, report.md), row
  provenance fields, api_key redaction, `non_comparable == []`, PASS +
  `passed_strict` on the walkthrough seed. `frontier.json` lands with P5
  scoring (commented in the test).
- Report rebuild after deleting report.md; mixed `schema_version` refusal
  (exit 1); non-results-dir refusal.
- `validate` OK/unknown-scenario/unparseable/missing.
- `--only` semantics: `agentic` skips perf; config `enabled: false` wins
  without `--only` (regression for the prototype bug fixed below);
  `--only all` forces both.
- Worklog gate: repo passes; a bad name (`2026-12-04-old-style-name.md`)
  fails with exit 1.

### CI + scripts + docs

- `.github/workflows/ci.yml` (new): lint job (ruff, mypy strict, worklog
  names) + tests job (full offline pytest; coverage floor job exactly per
  CI: `--cov=aibench.scenarios --cov=aibench.results --cov-fail-under=90`
  over scenarios/results/cli tests). `fetch-depth: 0` so `git describe`
  code_hash provenance works. No network anywhere.
- `scripts/check_worklog_names.py` (new): enforces
  `NNNN_YYYY-MM-DD_slug.md` (NNNN literal sentinel, slug 3–6 lowercase
  hyphenated words), exempts `README.md`, `--dir/--quiet` flags.
- `README.md`: replaced "design phase" status with the porting-plan
  status; added Quickstart (install, offline smoke config, run/report),
  CLI command table, full run-config key reference, development gates
  (identical to CI), worklog convention pointer. No stale module
  references (grep-verified).

### Worklog convention sweep (this dir)

Renamed the six pre-convention evidence files to the sentinel format
(content untouched — naming only; "never rewrite" applies to content):
`2026-12-04-{bench-port,bench-port-verification,harness-trace-review,
results-review,scenarios-port,worlds-port}-evidence.md` →
`NNNN_2026-12-04_…`. Index in `worklogs/README.md` updated.

## Key Decisions

- **`--only` became a true override (deviation from prototype).** The
  prototype's `else` branch force-enabled both suites when `--only` was
  omitted, silently clobbering config `perf.enabled: false` (found while
  verifying the README smoke run: perf rows appeared despite
  `enabled: false`). Now: omitted = respect config; explicit = override.
  Regression test added.
- **Scripted provider got a config surface instead of test-only
  monkeypatching** — the e2e drives the real `create_provider` path from
  YAML (stronger than patching `cli.create_provider`), and offline smoke
  runs are a documented R28 capability, not a test hack. `script_steps`
  is ignored by real providers (only forwarded when non-empty).
- **Manifest honest nulls, not invented metadata.** RunConfig carries no
  engine/model/suite metadata yet (profiles/ + endpoint probe are later
  milestones), so those manifest fields are null → recorded
  `provenance_gaps` (INV-1 records unknown truth; it never invents it).
  Suite scenario_versions are real (from the registry).
- **`frontier.json` deliberately absent** from the e2e tree: scoring/Pareto
  is P5 (not ported); fabricating it now would write empty lies into
  results. Commented in the test.
- **Renamed, did not exempt, legacy worklog files.** Exempting
  `2026-12-04-*` would weaken the gate to match old mistakes; content is
  untouched and NNNN stays the literal sentinel for the post-merge bot.

## Blockers

None.

## Tests Run

- `pytest` (full suite): **178 passed** in ~43 s.
- Coverage floor job exactly as CI runs it: `pytest
  tests/test_scenarios.py tests/test_scenarios_more.py
  tests/test_results.py tests/test_cli.py --cov=aibench.scenarios
  --cov=aibench.results --cov-fail-under=90` → **98 passed**, total
  **95.66%** ≥ 90% floor.
- `ruff check .` → clean. `mypy` (strict, 46 files) → clean.
- `python scripts/check_worklog_names.py` → OK.
- `python3 -c "import yaml; yaml.safe_load(open('.github/workflows/ci.yml'))"`
  → parses.
- README quickstart executed verbatim (scripted smoke: validate → run →
  report) via `python3 -m aibench.cli` and via the installed console
  script (`pip install -e .`; `aibench --version`, `aibench scenarios`).
- Nothing pushed to remote.

## Next Steps

- Endpoint probe suite (R35) + `profiles/` wiring so `run` can fill
  engine/quant attestation from a profile instead of nulls.
- Toolchain pins (R31): `requires.tools` validation inside `validate`
  once worlds install offline caches.
- Scoring/frontier (P5): adds `frontier.json` to the tree + the CLI
  `score` subcommand (R27's sixth verb, out of scope for this stage).
- External harness adapters (P6) — CLI `run` gains a harness selector
  beyond inproc.

## Files Modified

- `aibench/cli.py` (new)
- `aibench/testing.py` (register scripted provider; kwargs tolerance)
- `aibench/config.py` (`ProviderCfg.script_steps`, `AgenticCfg.seed`)
- `aibench/results/report.py` (row-level schema_version refusal)
- `tests/test_cli.py` (new, 16 tests)
- `scripts/check_worklog_names.py` (new)
- `.github/workflows/ci.yml` (new)
- `README.md` (quickstart/status)
- `worklogs/README.md` (index)
- `worklogs/NNNN_2026-12-04_bench-port-evidence.md` (renamed)
- `worklogs/NNNN_2026-12-04_bench-port-verification-evidence.md` (renamed)
- `worklogs/NNNN_2026-12-04_harness-trace-review-evidence.md` (renamed)
- `worklogs/NNNN_2026-12-04_results-review-evidence.md` (renamed)
- `worklogs/NNNN_2026-12-04_scenarios-port-evidence.md` (renamed)
- `worklogs/NNNN_2026-12-04_worlds-port-evidence.md` (renamed)
- `worklogs/NNNN_2026-12-04_cli-port-ci.md` (this file)
