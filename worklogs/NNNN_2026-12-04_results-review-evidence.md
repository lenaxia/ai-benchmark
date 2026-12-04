# Results port review evidence — tsk-crimson-recital-slogs

Reviewer verdict cycle 2 (prior fail by tangible-vehicle-exhales — all three findings addressed).

## Prior findings — resolution

1. **report.py:163 B905** (`zip` without `strict=`) — FIXED: `zip(results_dirs, manifests, strict=True)`.
   `manifests` is derived 1:1 from `results_dirs` (list-comp over the same sequence), so
   `strict=True` is correct and safe.
2. **writer.py:158 S607** (partial executable path) — FIXED: `shutil.which("git")` resolves the
   absolute path before `subprocess.run([git, ...])`; `None` → `"unknown"` via the existing
   `OSError/SubprocessError` fallback. `noqa: S603` retained (fixed argv, no shell).
3. **writer.py:425 SIM102** (collapsible nested if) — FIXED: the `checks_ok` branch body now
   carries two statements (score_points derivation + passed_strict cross-check); SIM102 no
   longer applies. The inner `isinstance(checks, list)` guard is required for mypy narrowing.

Verified with targeted rule selection: `ruff check --select B905,S607,SIM102 aibench/results` → clean.

## Acceptance criteria — evidence

- **Full §3 tree + §2 manifest fields** — `test_writer_produces_full_tree` asserts all nine
  artifact groups (manifest.json, perf.jsonl, agentic.jsonl, transcripts/ + scrub-report.json,
  trace-events/, world-final/, summary.json, seeds.json, report.md);
  `test_manifest_carries_all_required_fields` + `REQUIRED_MANIFEST_FIELDS` (writer.py:89)
  cover every §2 dotted path incl. RT2 `data_pins`, `engine.attestation.class/date`.
- **Redaction (R34, both tiers)** — `test_redaction_tier_a_registry_hits_and_sentinel_survival`
  (real key redacted in manifest config_echo; sentinel survives in trace-events + agentic.jsonl),
  `test_row_quarantined_on_grading_path_scrub_hit` + `test_quarantine_when_trace_events_hit_first`
  (scrub-hit quarantines the row), `test_redaction_tier_b_transcript_heuristics_and_report`
  (heuristics + sentinel exemption + per-attempt scrub report),
  `test_scrub_grading_artifact_is_registry_only`.
- **Mixed schema_version refusal** — `test_report_refuses_mixed_schema_versions`
  (+ suite-version refusal, missing-manifest, empty-list guards).
- **Gates** — `pytest -q tests/test_results.py`: 28 passed. `mypy --strict aibench/results`:
  no issues (4 files). `ruff check aibench/results`: clean. Full suite: 89 passed.

## Spec conformance spot-checks (docs/02-DESIGN.md)

- §3 row additions all present + typed-flagged: schema_version, run_id, scenario_version,
  language, harness, attempt, seed, instance_seed (RT3-F5, distinct from sampling seed),
  started_at/finished_at, cost block, checks[] weight/critical/kind, passed_strict,
  non_comparable[]; per-turn rows + trace_hash retained.
- RT3-F5 seeds.json: generator_version, sampling_mode, per-scenario instance_seeds — tested.
- INV-1 (rows never dropped, flagged instead), INV-2 (version stamping + report boundary),
  INV-19 (writer never samples wall clock — monkeypatched-time test) all covered.

Not pushed to remote (per story instructions).
