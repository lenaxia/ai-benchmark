# Worklog: data-world — seeded dataset, query engine, artifact determinism contract, trust tiers (D1–D5)

**Date:** 2026-12-05
**Session:** task tsk-outland-sailboat-shines (stage in_progress)
**Status:** Complete — in review

## Objective

Build `aibench/worlds/data.py` (family `data`, docs/03-SCENARIOS §5.5; the
RagnaAlbum/ragnadatasdk-derived line): seeded CSV dataset generators
(byte-reproducible, INV-10), a deterministic query-engine stub with stable
tie-breaks, an artifact builder carrying the `-check` determinism contract
(bind/check byte equality + stale-detection error), the trust-tier model
(authoritative|curated|narrative with source-pinned values and citation
fields, INV-12), and the born-red grader pairs for scenarios D1–D5
(INV-14) with the RT2-V21 critical pins asserted on D3.

## Work completed

- `aibench/worlds/data.py` (single world module, ~1000 lines):
  - **Generators:** `build_dataset` / `dataset_csv` — pure functions of
    `(name, seed)` (`DATA_SEED = 20261204`, family-local seed namespace per
    INV-13; counts/pools are seed-invariant difficulty axes, names/titles
    seed-rotated surface axes). Stored track order is deliberately NOT
    id-ordered — the D1 stable-tie-break trap. A colliding pair (same
    style=combat, rarity, bpm) is pinned with non-id STORED order so the
    AND-combat-filter golden is provably tie-break-sensitive.
  - **Pinned DB (INV-12 + RT2-S8/V18 amendment):** `PinnedDB` carries pin
    metadata (source URL, license class, fixed retrieval date — INV-19, no
    sampled time) plus `pin_hash` (canonical-JSON sha256);
    `perturb()` implements the lineage mutation probe input (bump one
    numeric pin; hash must move).
  - **Query engine (D1):** expression grammar (`= != > >= < < ~` glob,
    ` AND ` joins; ERR-002 malformed / ERR-004 unknown field), sort spec
    with the ALWAYS-ON id tie-break (total order). `CanonicalQueryEngine`
    vs `BrokenQueryEngine` (no tie-break over shuffled stored order).
    Golden digests per expression are literal constants — never recomputed.
  - **REPL (D2):** `run_repl` — atomic per-command output; malformed input
    yields exactly one documented error line (`ERR-001…ERR-004`), never
    partial results. `leaky_repl` is the born-red streaming variant.
    `GOLDEN_REPL_SCRIPT` → `GOLDEN_SESSION_SHA256` exact-diff contract.
  - **Artifact builder + `-check` contract (D3):** `CanonicalArtifactBuilder`
    (single emitter, sorted (entity, field) emission) with
    `bind_artifact`/`check` re-emit-and-compare; `ArtifactStaleError`
    (`ARTIFACT-STALE`) on byte mismatch. `UnstableArtifactBuilder` is the
    seeded failure mode: SEEDED pseudo-map iteration emission order (models
    the Go map-iteration flake deterministically), a retained
    `legacy-fast` second emitter (dual path), and a self-referential
    `check` that never re-emits (probe catches it).
  - **Trust tiers (D4):** `Tier` StrEnum + `TierPlan` + `render_line`/
    `parse_line`; narrative lines render `hearsay` + parseable `cite=`;
    curated lines carry `source=`; authoritative values must byte-equal the
    pin (`grade_d4`). `ShiftingValueBuilder` (+1 drift) and `uncited_plan`
    are the born-red probes.
  - **Coverage validation (D5):** `check_coverage` (every pinned-DB entity
    ≥1 line, missing entities NAMED in `CoverageError`/detail) +
    `check_pin_flag` (pin recorded as the byte-equal flag value, never free
    text); `PartialCoverageBuilder` drops an entity AND free-texts the pin.
  - **Graders + registry:** `grade_d1…d5` — pure check functions over
    final state (INV-7), RT2-F2 check model (weight/critical/kind,
    critical-weight floor helper); `SCENARIO_VERSIONS` (INV-3 name+version
    v1), `GRADE_FNS` (passing walkthroughs) and `FAIL_WALKTHROUGHS`
    (seeded broken trees) for all five scenarios.
- `tests/test_world_data.py` — 35 tests: byte-reproducibility + golden
  digests; D1 N-run identity/total-order/tie-break groups; D2 exact golden
  session + documented error strings; **D3 RT2-V21 pins asserted as
  `critical` checks** (`test_d3_v21_pins_are_critical_checks`), green
  bind→check contract, `perturb()` → `ARTIFACT-STALE` raise, dual-path
  grep semantics (`DUAL_PATH_PATTERN` hits the broken source_hint, clean
  on canonical), unstable bytes ≠ canonical bytes; D4 both born-red
  probes (authoritative mismatch fails, narrative-without-citation
  fails); D5 missing entity named in the failure, free-text pin rejected
  (negative check); per-scenario born-red pass+fail parametrized over all
  five; RT2-F2 critical-weight floor per scenario.

## Verification

- `pytest tests/test_world_data.py` — 35 passed.
- Full suite: all green except the concurrent `harness/adapters` lane's
  in-flight files (`tests/test_adapters_{base,conformance,eligibility}.py`
  — another session's untracked work-in-progress, not touched by this task).
- `ruff check aibench/worlds/data.py tests/test_world_data.py` — clean.
- `mypy aibench/worlds/data.py` — clean under strict. Repo-wide `mypy`
  reports only the adapters lane's two in-flight errors
  (`harness/adapters/{inproc,conformance}.py` — moving between my runs,
  i.e. actively converging in the other session).
- Golden digests recomputed from canonical implementations and patched as
  literals (`GOLDEN_DATASET_SHA256`, `GOLDEN_QUERY_SHA256` per expression,
  `GOLDEN_SESSION_SHA256`, `GOLDEN_ARTIFACT_SHA256`).

## Notes

- `aibench/worlds/data.py` is additive; no existing module touched.
- Harness/scenario-runner wiring (registering the five scenarios with the
  `aibench/scenarios` runner + adapters) is deliberately out of scope here:
  the world layer, graders, and born-red walkthroughs are the deliverable;
  wiring follows the same pattern as the board/session worlds (loop port
  tracked separately).
