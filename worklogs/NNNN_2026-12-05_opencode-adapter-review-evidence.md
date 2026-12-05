# Worklog: opencode adapter review evidence

**Date:** 2026-12-05
**Session:** reviewer for tsk-leisure-javelin-rushes (stage in_review)
**Status:** Complete — verdict: approve

## Objective

Independent re-verification of the P6 opencode adapter
(`aibench/harness/adapters/opencode.py`, `tests/fixtures/opencode/`,
`tests/test_adapters_opencode.py`) against ADR-0006 discipline, design §5
+ §14 (RT2-S10), the t3 adapter contract, INV-6 (no synthesized
activity), INV-26 (gate verbs), and RT2-S9/R33 (isolated env).

## Acceptance criteria — evidence

1. **Conformance kit green against the opencode shim (offline);
   comparability eligible.** Re-ran the kit standalone (not just via the
   test): all 5 canaries pass — `comparability: eligible`,
   `cross_harness_eligible: True`, gate-verb chat stayed MESSAGE, budget
   row flagged `unenforced`, empty-charter overhead reported, CJK/
   newline/backtick charter survived byte-identical through a real HTTP
   JSON-body pipe, token parity p=320/c=42 with
   `accounting=opencode-server-events`. Also asserted in
   `test_conformance_kit_green_against_the_shim`. The shim is a REAL
   subprocess speaking the pinned server surface (`serve`: readiness
   probe, session create, SSE, JSON-body charter) and the one-shot `run`
   (stdin charter → committed storage tree), so the adapter's full live
   path executes offline with zero world fabrication.
2. **storage_schema_hash recorded when the fallback parser is used.**
   Unit-tested with the committed per-version layout fixtures
   (`storage_v1`, `storage_v2`,
   `test_storage_schema_hash_recorded_and_stable` +
   `test_storage_mode_records_schema_hash_on_rows`). Independently
   recomputed the hash three ways — manual manifest sha256 ==
   `index_storage().schema_hash` == `compute_storage_schema_hash()` —
   (`740ad9ab8c7c6f29…` for storage_v2), stable across recomputes and
   differing across layouts; the hash rides the row's
   `metadata.storage_schema_hash` end-to-end through a real shim run.
3. **Token accounting provenance label present on rows.**
   `usage.accounting` carries `opencode-server-events` (SDK mode) /
   `opencode-storage-tokens` (fallback) on `usage.to_row()`; asserted in
   `test_sdk_shim_run_happy_path`, the derive/parse unit tests, and the
   end-to-end storage run; None counts on token-less sources (never
   estimated, `test_derive_sdk_stream_without_usage_is_null_not_estimated`).
4. **Live-validation procedure documented.** `docs/TEST_PLAN.md` §6
   carries the owner-side live-endpoint drill (9 numbered steps: pin
   check, endpoint, live kit run, wire-shape diff vs fixtures, storage
   probe, token parity, permission-floor drill, fallback drill, record)
   plus §1 harness-table row updated (19/34 expected eligibility).
5. **mypy strict + ruff clean.** Scoped run over the task's files
   (`opencode.py`, `base.py`, `test_adapters_opencode.py`): mypy strict
   Success, ruff All checks passed. Full suite: 37/37 opencode tests
   green (run twice). Repo-wide caveat (below) — the current tree-wide
   mypy/pytest red is confined to the scoring/results lane's uncommitted
   files and predates/outside this task.

## Contract compliance notes (reviewer checks)

- **Charter transport never argv**: SDK mode posts the charter as an
  HTTP JSON body; storage mode pipes stdin via `run_subprocess_attempt`'s
  new `env_extra` hook. Round-trip proven byte-identically through the
  shim echoing the received text into the user-message record (CJK
  included) — stronger than a local readback.
- **Isolated env**: `opencode_config_env` extends `isolated_env` with
  attempt-scoped `XDG_CONFIG_HOME`/`XDG_DATA_HOME`/`XDG_CACHE_HOME`;
  regression-tested against a monkeypatched hostile host
  `XDG_DATA_HOME` (`test_storage_mode_pins_xdg_against_host_env`).
- **Normalization discipline**: every emitted event passes
  `normalize_event`; roles unresolved in stream order are dropped with a
  `stream_errors` note, never guessed; SUBTASK structurally absent
  (INV-6 — delegation stays an ordinary TOOL_CALL; `plain-delegate-router`
  tag-skip reason published in `PUBLISHED_ELIGIBILITY`).
- **No silent fallback**: SDK failure renders `harness-error` (excluded
  infra) rather than auto-switching evidence source — stream vs storage
  ordinals are different evidence grades (sound call).
- **Eligibility honesty**: published == matrix-eligible − world-gated,
  asserted live against the library (`test_published_eligibility_matches_live_matrix`).

## Repo-wide caveat (not this task's defect; flagged to orchestrator)

During review the shared tree carried concurrent uncommitted changes from
other lanes. Between review runs, repo-wide failures GREW (2 → 14 failing
tests; mypy 7 → 10 errors), all confined to `aibench/results/report.py`,
`aibench/results/writer.py`, `aibench/suites/manifest.py` (scoring/results
lane), with the failing set shifting between runs — another worker is
actively editing. Verified pre-existing vs this task: stashing the
opencode files leaves both original failures intact. The opencode scope
itself is green in every run.

## Incident surfaced from the implementer worklog (owner action)

The implementer's worklog reports deleting `/workspace/.local/opencode`
while debugging the XDG leak — which also held the LIVE workspace
harness db (PID 36468 holds the unlinked files). Recovery is owner-side,
commands in
`worklogs/NNNN_2026-12-05_opencode-adapter-server-events.md` §Blockers.
The adapter's fix + regression test encode the exact RT2-S9/R33 class
that caused it.

## Verdict

**Approve.** All five acceptance criteria verified with evidence; scope
clean; comparability eligible; live validation correctly parked as an
owner-side step in TEST_PLAN §6.
