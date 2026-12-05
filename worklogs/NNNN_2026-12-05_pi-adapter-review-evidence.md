# Worklog: pi adapter review evidence

**Date:** 2026-12-05
**Session:** reviewer for tsk-granite-corridor-reprints (stage in_review)
**Status:** Complete — verdict: approve

## Objective

Independent re-verification of the P6c pi adapter (`aibench/harness/
adapters/pi.py`, `tests/fixtures/pi/`, `tests/test_adapters_pi.py`) against
ADR-0006 discipline, design §5, the t3 adapter contract, INV-6 (no
synthesized activity), INV-21 (state-then-validate), and R10 (eligibility
published upfront).

## Acceptance criteria — evidence

1. **Conformance kit green against the pi shim (offline).** Re-ran the kit
   standalone (not just via the test): all 5 canaries pass —
   `comparability: eligible`, `cross_harness: True` — gate-verb chat stayed
   MESSAGE, budget row flagged unenforced, empty-charter overhead reported,
   CJK/newline/backtick charter survived byte-identical through a real
   pipe, token parity p=320/c=42 with `accounting=pi-json-usage`. The kit
   run is also asserted in `test_conformance_kit_green_against_the_shim`
   (CI re-runs it). The shim is a REAL subprocess speaking pi's argv/stdin
   contract, so the adapter's full live path (argv construction, stdin
   handoff, kill contract, isolated env, strict-JSONL stdout parsing)
   executes offline with zero fabrication (the shim never touches the
   world). Standalone-kit note: the subprocess runs with
   `cwd=<mount root>`, so the shim path must be absolute — tests already
   resolve it via `Path(__file__)`; the adapter's `offline_hint` metadata
   points operators at the shim.
2. **Headless invocation + output mode documented; divergence notes
   present.** `pi --mode json [--model <pattern>] --no-session
   --no-extensions --no-skills --no-prompt-templates --no-themes
   --no-context-files`, `cwd = <world mount root>` under `isolated_env`,
   charter via **stdin** (never argv; round-trip proven two ways — digest
   read-back AND the shim echoing received stdin into the user-message
   record, CJK included, end-to-end through a real subprocess). Output
   mode: `--mode json` (one-shot, strict JSONL session events on stdout,
   diagnostics on stderr, session-header schema version 3). Named
   identically in the adapter docstring and TEST_PLAN §5; TEST_PLAN §1
   carries the pi harness row (19/34 current library). **Six INV-21
   findings** present in both places (version pin; bare-stdin composition;
   usage placement; no built-in permission floor; tool-record timestamps →
   t_rel 0.0/ordinal claims only; assistant content_sha = text blocks) —
   the state-then-validate protocol with live validation owner-side.
3. **mypy strict + ruff clean.** `python -m mypy` — Success, no issues in
   74 source files (suite-wide, strict; the zh_walkthroughs errors the
   implementer saw were the concurrent P3 file, since landed and clean).
   `python -m ruff check .` — All checks passed. (`ruff format --check` is
   NOT the house gate: 62 pre-existing files incl. the approved aider
   adapter/test files fail it identically; the configured gate is lint at
   line-length 120.)

## Substantive contract checks

- **No synthesis by construction:** TOOL_CALL/TOOL_RESULT derive only from
  pi's own `tool_execution_*` records (args_sha correlated start→end);
  SUBTASK structurally absent (pi ships no subagents); honesty counter
  `synthesized_tool_events == 0` measured on every run; every event cites
  `source: pi-json-stream`.
- **Token accounting provenance:** per-assistant-message cumulative usage
  from `message_end.message.usage` else last `message_update.usage`,
  summed (fixture: 120+200/30+12 = 320/42, cacheRead 8+12 = 20 — asserted);
  usage-less stream renders None, never estimated (dedicated test strips
  the usage records and asserts None). Parity canary wired through the
  driver seam exactly like aider; mismatch recorded, not hidden.
- **Ordinals:** strictly monotonic in stdout record order (asserted over
  the full fixture); MESSAGE t_rel from message timestamps relative to the
  session header; tool records carry no wall timestamp → t_rel 0.0,
  documented (INV-21 #5).
- **Malformed stream = hard error** (`ValueError` naming the line) — the
  RT2 closed-vocabulary discipline.
- **Binary-missing:** harness-error with the offline hint (tested); argv
  carries only flags/model, never charter text (tested).
- **Eligibility published and asserted live:** published == matrix-eligible
  minus the world-gated families (arithmetic asserted in
  `test_published_eligibility_matches_live_matrix`); `plain-delegate-router`
  tag-skipped with reason; board 0/7 + assistant 0/7 under the
  world-surface gate (in-process BoardStore/HomeWorld until §14 MCP
  wiring) — delta enumerated in `world_gated_families`, loud never silent.
  Numbers cross-check against TEST_PLAN §1 (19/34 = 7 plain + 2 ext + 10
  zh; design suite ~21/22 coding, 0/15 board).
- **Capability record:** tool_observable=True, git=True, subagents=False,
  network=False (purposeful-tool semantics; unrestricted bash reach is
  INV-21 #4, not a capability claim) — consistent with the docstring and
  TEST_PLAN.

## Gates

- `python -m pytest tests/test_adapters_pi.py -q` — 26 passed.
- `python -m pytest` (full suite) — 437 passed (68s).
- `python -m mypy` — Success, no issues in 74 source files.
- `python -m ruff check .` — All checks passed.

## Non-blocking observations

- TEST_PLAN section numbering skips §6 (§5 → §7). Cosmetic; no content
  gap (§5 is the pi section; §7 is data pins).
- Live CI kit run (real `pi` binary vs the vLLM endpoint) remains the
  owner-side obligation per TEST_PLAN §5 findings #1–#3 before v1
  acceptance #2 — correctly NOT claimed here.

## Verdict

**Approve.** All three acceptance criteria met with evidence; the adapter
codes to the shim contract with divergences honestly recorded as INV-21
findings, matching the task's state-then-validate mandate.
