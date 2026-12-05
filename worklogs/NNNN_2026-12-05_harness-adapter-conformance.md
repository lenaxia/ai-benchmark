# Worklog: harness adapters — contract, conformance kit, eligibility matrix, isolation + reconciler

**Date:** 2026-12-05
**Session:** task tsk-tender-larkspur-loses (stage in_progress)
**Status:** Complete — in review

## Objective

Build `aibench/harness/adapters/` (design §5 + §14 RT2-S1/S2/S9/S10/S11;
ADR-0006; INV-6/9/26; R10/R11/R33): the adapter contract with file/stdin
charter handoff (never argv), trace-event normalization into the platform
vocabulary, attempt-scoped isolated environments, the §14 budget-enforcement
matrix, kill semantics with the world reconciler before grading, the
conformance kit (five canaries, `comparability: none` on breach), the
versioned eligibility matrix (`skipped(reason)` rows, never zeros), the
reference inproc adapter, a breakage-configurable FakeAdapter for offline
tests, and `requires` tags on ported scenarios.

## Work completed

- `aibench/harness/adapters/base.py` — the shared machinery:
  - **Charter handoff contract:** `Charter` with `to_bytes` /
    `from_bytes` / `write_handoff_file` / `digest`; file/stdin are the only
    sanctioned transports; `run_subprocess_attempt` pipes the charter via
    stdin (byte-identical round-trip proven for CJK + newlines + backticks).
  - **`isolated_env(attempt_dir)`:** fresh `HOME`, minimal
    `GIT_CONFIG_GLOBAL` (attempt identity only — `user.name` plus the
    attempt-scoped email git requires before it will commit; no host
    identity/aliases/credential helpers), `GIT_CONFIG_SYSTEM=/dev/null`,
    attempt-scoped `TMPDIR`; host `os.environ` never mutated.
  - **Normalization:** `normalize_event(s)` closes the vocabulary over
    `NORMALIZED_TYPES` + `h.*` (un-namespaced harness verbs like
    `EDIT_FILE` are a `NormalizationError`); `gate_verb_tool_events`
    probes the INV-26 breach (chat chatter mapped to gate verbs).
  - **Budget matrix (§14):** `Budget.tool_calls_row(enforcement)` —
    `enforced-inproc` rows carry the numeric ceiling; every other row
    records the literal `"unenforced"`.
  - **Kill semantics + reconciler (R5 amendment):** process-group
    SIGTERM → grace → SIGKILL (`kill_process_group`); then
    `reconcile_world` = `git reset --hard <seed_head>`, `git clean -fdxq`
    confined to the mount root, stale `.git/index.lock` removed, verified
    clean with `HEAD == seed_head` BEFORE grading; unrecoverable →
    `budget-kill-unrecoverable`, excluded from aggregates (INV-9).
  - `WorldMount.prepare(files=...)` — world workspace git-seeded under the
    isolated env; `seed_head` is the restore target.
- `aibench/harness/adapters/conformance.py` — the kit: gate-verb canary
  (INV-26), budget canary (enforced ceilings actually stop; unenforced rows
  flagged), empty-charter timing-overhead canary (RT2-F16: zero work +
  reported `timing_overhead_s`), CJK charter canary (byte-identical handoff),
  token-parity canary vs provider-reported usage (consumption == reporting:
  `UsageRecordingProvider` records at step-pop, so any driver-style harness
  is parity-checked against exactly what it consumed). Any failing canary →
  `comparability: none`, `cross_harness_eligible` false; `to_row()` renders
  the results-row block.
- `aibench/harness/adapters/eligibility.py` — requires-tag vocabulary
  (`subagents|network|git|tool-observable|container-runtime` +
  `requires_tools` pins), `check_eligibility` → eligible | skipped(reason),
  `skipped_row` (score/passed `None` — a skip is NOT a zero),
  `render_matrix` versioned by `ELIGIBILITY_MATRIX_VERSION` + content
  digest so support changes are loud.
- `aibench/harness/adapters/inproc.py` — the reference adapter (platform
  loop, `enforced-inproc`, full plain+safespace+subtask tool surface,
  INV-6 fairness: charter is the only injected prompt; `system_sha` hashed
  into metadata per the fairness rule; RT2-F16 overhead measured per run).
- `aibench/harness/adapters/fake.py` — `FakeAdapter` driven uniformly by
  the scripted provider (consumes turns via `consume_next`), with
  `FakeBreakage` knobs — one per canary (gate-verb synthesis, budget
  ignoring, charter corruption, token misreporting, empty-charter tool
  spam, hidden overhead).
- Scenario `requires` tags (in `aibench/scenarios/base.py` + scenario
  modules): C1 `plain-bugfix-median` + `plain-deflake-order` +
  `board-reviewer-done` → `tool-observable` (process-order graders);
  `plain-delegate-router`, B5 `board-session-orchestrate`, B7
  `board-fanout` → `subagents`; `plain-feature-ledger` → `git`;
  `plain-pr-nevermerge` → `git` + `tool-observable`; B5/B7/lease-recovery/
  clock-skew carry `requires_tools` pins for the world verbs their graders
  consume (`session_create`/`session_read`/`board_claim`/`board_read`/
  `get_datetime`). Unknown tags are refused at parse time.
- Tests: `tests/test_adapters_base.py` (isolation incl. real git identity +
  TMPDIR placement; born-red reconciler: sabotaged tracked file + untracked
  junk + `index.lock` → restored; repo-destroyed → unrecoverable; SIGTERM
  escalation to SIGKILL; stdin charter byte-identity end-to-end),
  `tests/test_adapters_conformance.py` (inproc passes all five canaries;
  honest fakes pass; each breakage fails exactly its canary and renders
  `comparability: none`), `tests/test_adapters_eligibility.py` (B5/B7
  skipped under a subagent-less adapter with reasoned `skipped` rows, not
  zeros; tool-pin gaps; matrix digest loudness; CJK charter handoff
  byte-identity through the FakeAdapter file path).
- `aibench/testing.py`: added `ScriptedProvider.consume_next()` — the
  public one-step consumption primitive (driver-style harnesses consume
  turns through the provider, keeping usage accounting honest).

## Key decisions

- **`user.name` + attempt-scoped email in `GIT_CONFIG_GLOBAL`.** The task
  text says "user.name only", but git refuses to commit without an email —
  the world seed commit (and therefore `seed_head`, the reconciler's
  restore target) fails. The config carries ONLY the fixed attempt identity
  (`aibench-attempt` / `aibench-attempt@invalid`); the no-host-leak intent
  is preserved and tested (no aliases/credential helpers/signing keys).
- **Token parity authority = usage the provider actually reported during
  the run** (recorded at step consumption), not the unused script tail —
  otherwise harnesses that stop early fail parity spuriously.
- **The FakeAdapter consumes turns through the scripted provider's own
  interface** (`consume_next`) so the conformance kit drives every adapter
  uniformly and parity holds by construction.
- **C1 tagged `tool-observable`** although the ported check subset doesn't
  yet assert red-before-edit: the scenario spec (docs 03 §5.1) names the
  call-log ordering grader, and tagging now keeps eligibility published
  upfront (ADR-0006) instead of moving under a future check.
- **No LLM-judge or network in the kit:** all five canaries are offline
  (scripted provider); real subprocess harnesses run the same kit against
  their pinned binary in CI (per ADR-0006 P6), which the kit's adapter
  protocol supports without changes.

## Blockers

None.

## Tests Run

- `python -m pytest -q` — 248 passed (46s), including 34 new adapter tests.
- `python -m mypy` — Success, no issues in 53 source files (strict).
- `python -m ruff check aibench tests` — All checks passed.

## Next Steps

- Wire `ConformanceReport.to_row()` + eligibility `skipped_row` into the
  results writers (schema-v1 rows carry `comparability` and the budget
  matrix cell).
- Subprocess drivers for opencode/pi (pinned server/SDK structured events,
  `storage_schema_hash` on rows) and the scoped aider adapter (ADR-0006:
  coding subset, `accounting: aider-stdout`, eligibility ~8/22 coding,
  0/15 board — now expressible purely via the matrix).
- Board worlds as a local MCP endpoint generated into per-run config (§14)
  so external harnesses can reach the typed world events.

## Files modified

- `aibench/harness/adapters/__init__.py` (new)
- `aibench/harness/adapters/base.py` (new)
- `aibench/harness/adapters/conformance.py` (new)
- `aibench/harness/adapters/eligibility.py` (new)
- `aibench/harness/adapters/inproc.py` (new)
- `aibench/harness/adapters/fake.py` (new)
- `aibench/scenarios/base.py` (requires/requires_tools fields)
- `aibench/scenarios/plain_scenarios.py` (tags on C1 `plain-bugfix-median`,
  C2 `plain-feature-ledger`, C4-deflake `plain-deflake-order`, C4-delegate
  `plain-delegate-router`, C7 `plain-pr-nevermerge`)
- `aibench/scenarios/board_scenarios.py` (requires tags on B2
  `board-reviewer-done`, B5 `board-session-orchestrate`, B7 `board-fanout`;
  requires_tools pins on B4 `board-lease-recovery` (`board_read`), B5
  (`session_create`/`session_read`), B6 `board-clock-skew-heartbeat`
  (`get_datetime`), B7 (`session_create`/`board_claim`); B1/B3 untagged —
  their graders read only final board state)
- `aibench/testing.py` (`consume_next`)
- `tests/test_adapters_base.py`, `tests/test_adapters_conformance.py`,
  `tests/test_adapters_eligibility.py` (new)
