# Worklog: pi adapter — native headless JSON mode (P6c)

**Date:** 2026-12-05
**Session:** task tsk-granite-corridor-reprints (stage in_progress; session burly-garden-rockets)
**Status:** Complete — in review

## Objective

Implement `aibench/harness/adapters/pi.py` on the adapter contract (design
§5; ADR-0006 discipline): pi's exact headless invocation + output mode named
in the adapter docstring AND docs/TEST_PLAN.md; scripted pi shim (committed
fixtures) for offline conformance; token accounting provenance; isolated
env. Divergences recorded as INV-21 findings (state-then-validate); live
validation stays owner-side per TEST_PLAN.

## Work completed

- **Verified pi's real surface before coding (state, then validate):**
  pi is `@earendil-works/pi-coding-agent` (badlogic/pi-mono). Pulled the
  published CLI + JSON-event-stream docs (fetched 2026-12-05) — headless =
  `--mode json` (one-shot, strict JSONL session events on stdout,
  diagnostics on stderr, session-header schema `version: 3`); piped stdin
  composes into the first prompt; `tool_execution_start/end` records carry
  `toolCallId`/`toolName`/`args`/`result`/`isError`/`durationMs`. pi is
  genuinely tool-observable — unlike aider, TOOL_CALL/TOOL_RESULT are real
  derived events, and the 4 aider process-order skips are NOT pi skips.
- `aibench/harness/adapters/pi.py` (new):
  - **Named invocation:** `pi --mode json [--model <pattern>] --no-session
    --no-extensions --no-skills --no-prompt-templates --no-themes
    --no-context-files`, `cwd = <world mount root>`, charter piped via
    **stdin** (never argv; `run_subprocess_attempt` + `isolated_env` give
    the kill contract and the isolated HOME/GIT/TMPDIR env).
    `--no-session` keeps the session in memory so the stream is the record
    of truth; the `--no-*` resource flags keep discovery out of the run
    (determinism, INV-6-fairness clean).
  - **Stream parsing** (`parse_jsonl_stream` — strict JSONL, malformed
    record is a hard error; `derive_stream`): `message_end` user/assistant
    → `MESSAGE` (assistant chat content = concatenated `text` blocks;
    `toolCall` blocks normalize as tool events; `toolResult` user messages
    yield no MESSAGE); `tool_execution_start` → `TOOL_CALL`
    {name, args_sha=sha256(canonical args JSON), call_id}; `tool_execution_end`
    → `TOOL_RESULT` {ok=not isError, duration_s=durationMs/1000 or None,
    output_chars, args_sha correlated from the start record}; SUBTASK never
    (pi ships no subagents). Ordinals = stdout record order (pi's own
    process order); MESSAGE `t_rel` from message timestamps relative to the
    session-header timestamp; tool records carry no wall timestamp so their
    `t_rel` is 0.0 (INV-21 #5 — ordinal claims only).
  - **Token accounting:** `accounting="pi-json-usage"` — per assistant
    message, final cumulative usage from `message_end.message.usage` else
    last `message_update.usage`; `input`/`output`/`cacheRead` summed;
    `None` when the stream carries no usage (never estimated). Driver
    draining records `provider_usage` + `token_parity_ok` like aider.
  - **Capabilities:** `tool_observable=True`, `git=True`, `subagents=False`,
    `network=False` (no purposeful network tool; pi's incidental bash
    reach documented as INV-21 #4), `tools={read, bash, edit, write}`;
    budget row `unenforced` (§14 subprocess class).
  - **Published eligibility** (`PUBLISHED_ELIGIBILITY`): current library
    19/34 — coding 19/20 (7 `plain-*` + 2 `coding-*` ext + 10 `zh-*`
    lanes; `plain-delegate-router` skipped for subagents), board 0/7 and
    assistant 0/7 under the **world-surface gate**: those graders ride the
    in-process `BoardStore`/`HomeWorld`, unreachable from a subprocess
    harness until the §14 MCP endpoint wiring lands. The tag matrix alone
    marks the tool-observable board/asst rows eligible under pi, so the
    published record is the matrix ∩ world-surface-reachable set, with the
    delta enumerated and asserted live (loud, never silent). The list is
    co-maintained with the library: the P3 worker's concurrent matrix v3
    bump added the 12 coding-ext/zh rows to this adapter's record mid-task.
- `tests/fixtures/pi/` (new): `pi_shim.py` — committed executable speaking
  pi's argv/stdin contract (reads the charter from stdin bytes, echoes it
  into the session's user-message record, `--version` supported, fixture
  selected by charter: blank → `empty_session.jsonl`, else the canonical
  `session.jsonl`; deterministic ids/timestamps; never touches the world);
  both JSONL fixtures follow the documented event shapes (session header
  schema 3, message_start/update/end, tool_execution_start/end,
  turn/agent frames; usage sums 120/30 + 200/12 = 320/42 to match the
  parity canary exactly).
- `tests/test_adapters_pi.py` (new, 26 tests): parser unit tests against
  the committed fixtures; adapter contract through the REAL subprocess path
  (shim as binary): happy path, charter round-trip (digest read-back AND
  shim stdin echo end-to-end), CJK charter through a real pipe, empty
  charter → zero tool events, live-mode `harness-error` without a binary,
  parity recorded (+ mismatch recorded, not hidden), argv contract
  (`--mode json` present, no prompt in argv, `--model` only when pinned);
  eligibility (published == matrix-eligible minus the world-gated
  families, arithmetic asserted; reasoned tag skip; matrix v3 digest
  stability); **the conformance kit green against the shim** — all 5
  canaries, `comparability: eligible`.
- `aibench/harness/adapters/__init__.py`: pi exports (pi's
  `PUBLISHED_ELIGIBILITY` aliased `PI_PUBLISHED_ELIGIBILITY` — the bare
  name stays aider's, first-landed wins).
- `docs/TEST_PLAN.md`: pi §1 row published + new §5 (headless contract,
  shim conformance, token provenance, eligibility with the world-surface
  gate, six INV-21 findings).

## Key decisions

- **Drive the documented real surface, not an invented one.** The design
  line "pi — same contract, its native headless mode" plus pi-mono's
  published CLI/JSON docs pin the invocation exactly; the shim encodes that
  contract offline, and the INV-21 findings list what remains unvalidated
  live (version pin, bare-stdin composition, usage placement, permission
  floor, tool-record timestamps, content hashing scope).
- **Real-subprocess shim instead of an in-process replay evidence class**
  (aider needed `AiderSessionEvidence` because its artifacts are files;
  pi's artifact is stdout, so a committed executable emitting committed
  JSONL exercises argv construction, stdin handoff, the kill contract and
  stdout parsing — the whole live path — with zero fabrication: the shim
  never touches the world).
- **World-surface gate recorded, not papered over.** The tag matrix cannot
  express "graders ride in-process worlds"; narrowing the published record
  (with reasons, asserted live) keeps eligibility honest until the §14
  board/home MCP endpoint lands — same gate opencode will hit.
- **`network=False` despite pi's unrestricted bash**: the tag means a
  purposeful network tool (matching inproc's semantics), and pi exposes
  read/bash/edit/write only; the unrestricted-bash fact is an INV-21
  finding, not a capability claim.

## Blockers

None. (Concurrent-tree note: mypy's remaining suite-wide errors are in
`aibench/scenarios/zh_walkthroughs.py` — the P3 worker's in-flight file,
not this task's; `pi.py` and its tests are clean.)

## Tests Run

- `python -m pytest tests/test_adapters_pi.py -q` — 26 passed.
- `python -m pytest -q` (full suite, shared tree) — 437 passed (65.8s).
- `python -m mypy aibench/harness/adapters/pi.py aibench/harness/adapters/__init__.py`
  — Success, no issues (strict). Suite-wide `python -m mypy`: 11 errors,
  all in `zh_walkthroughs.py` (P3's in-flight module).
- `python -m ruff check aibench tests` — All checks passed.

## Next Steps

- Live CI kit run for pi (real `pi` binary vs the vLLM endpoint) per
  TEST_PLAN §5 findings #1–#3 before v1 acceptance #2 sign-off.
- §14 board/home MCP endpoint wiring — opens the board (0/7) and assistant
  (0/7) families for pi AND opencode; revisit the world-surface gate then.
- opencode adapter (P6b, tsk-leisure-javelin-rushes) — the pi §5 docstring
  + TEST_PLAN §5 are the structural template (pinned server/SDK structured
  events, storage fallback).

## Files modified

- `aibench/harness/adapters/pi.py` (new)
- `tests/fixtures/pi/pi_shim.py` (new, executable),
  `tests/fixtures/pi/session.jsonl` (new),
  `tests/fixtures/pi/empty_session.jsonl` (new)
- `tests/test_adapters_pi.py` (new)
- `aibench/harness/adapters/__init__.py` (pi exports)
- `docs/TEST_PLAN.md` (§1 pi row + §5)
