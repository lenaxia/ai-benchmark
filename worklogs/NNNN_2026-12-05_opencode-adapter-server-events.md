# Worklog: opencode adapter — server/SDK events + storage fallback

**Date:** 2026-12-05
**Session:** windy-lantern-rambles (task tsk-leisure-javelin-rushes, P6 opencode port)
**Status:** Complete

## Objective

Implement `aibench/harness/adapters/opencode.py` per design §5 + §14
(RT2-S10) and ADR-0006 context: drive a pinned opencode headless via its
server/SDK structured events (primary), with a session-storage fallback
parser carrying committed per-version schema fixtures and
`storage_schema_hash` recorded on rows; normalized trace events per the
adapter contract; token-accounting provenance labeled; isolated env per
contract; offline testing via a scripted PATH-style opencode shim; live
validation documented in docs/TEST_PLAN.md as an owner-side step.

## Work Completed

### Adapter (`aibench/harness/adapters/opencode.py`)

- **SDK mode (primary, `mode="sdk"`)**: spawns `opencode serve --hostname
  127.0.0.1 --port <free>` in the world mount under the kill contract
  (asyncio wait_for on `budget.max_seconds`; SIGTERM→grace→SIGKILL the
  group, `reconcile_world` on deadline → `budget-kill` /
  `budget-kill-unrecoverable` per INV-9). Readiness probe `GET
  /global/health` (15 s budget), `POST /session`, SSE reader on `GET
  /event` racing the charter POST (`POST /session/{id}/message`, JSON body
  — never argv); terminator `session.idle`/`session.error`.
- **Storage mode (fallback, `mode="storage"`)**: `opencode run` one-shot
  with the charter piped via stdin through
  `run_subprocess_attempt` (new `env_extra` hook), then parses session
  storage. Two committed layouts probed — `v1` (flat `session/` +
  `message/<sid>/*.json` inline parts) and `v2` (`session/info|message|part/`
  split trees); unknown layouts refuse loudly. Newest session wins.
- **`storage_schema_hash`** (RT2-S10): sha256 over
  `"opencode-storage\t<layout>"` + sorted `relpath\tsha256(bytes)` lines of
  the whole storage tree; recorded on rows whenever the fallback parser is
  used (`tests/test_adapters_opencode.py::test_storage_schema_hash_recorded_and_stable`,
  `test_storage_mode_records_schema_hash_on_rows`).
- **Event mapping** (shared both modes): `message.updated` registers roles +
  assistant `tokens` (last-wins per message id); text parts → `MESSAGE`
  (role resolved via messageID; unresolved roles dropped with a
  `stream_errors` note — never guessed); tool parts → `TOOL_CALL` on first
  sighting + `TOOL_RESULT` at terminal `state.status`. `SUBTASK` never
  emitted (task-tool delegation stays an ordinary TOOL_CALL; INV-6 —
  `plain-delegate-router` stays tag-skipped, reason enumerated in
  `PUBLISHED_ELIGIBILITY`). Ordinals: SSE arrival order (stream) /
  reconstruction order `(time.created, id)` (storage); `t_rel` from
  message `time.created` vs session create.
- **Token accounting provenance**: `opencode-server-events` /
  `opencode-storage-tokens`; `None` counts on token-less sources (never
  estimated); driver-drain token-parity seam identical to pi's.
- **Per-run `opencode.json`** written into the isolated home
  (`$XDG_CONFIG_HOME/opencode/opencode.json`): OpenAI-compatible provider
  endpoint (+ model) + the talos-pattern permission floor (bash denied
  except `git/gh/ls/cat/jq`; edits allowed). Path + sha256 on rows.
- **XDG isolation (RT2-S9/R33)**: `opencode_config_env` pins
  `XDG_CONFIG_HOME`/`XDG_DATA_HOME`/`XDG_CACHE_HOME` into the attempt;
  `run_subprocess_attempt` gained an `env_extra` hook so the storage-mode
  run carries the same pins.

### Offline shim + fixtures (`tests/fixtures/opencode/`)

- `opencode_shim.py`: real subprocess; `serve` mode implements the pinned
  HTTP/SSE surface over committed SSE fixtures (charter substituted,
  empty-fixture session ids rebound to the created session); `run` mode
  reads stdin and writes the committed `storage_v2`/`storage_empty_v2`
  tree into the (pinned) data dir; `--version` reports the shim line.
- Fixtures committed: `session.sse`, `empty_session.sse`, `storage_v1/`,
  `storage_v2/`, `storage_empty_v2/` (deterministic ids/timestamps;
  parity-canary usage sums 320/42 + cache 20, matching the kit's
  provider steps exactly).

### Tests (`tests/test_adapters_opencode.py`, 37 tests)

Pure SSE/storage parsers (both layouts parse identically), schema-hash
stability + v1≠v2, adapter happy paths in both modes, CJK round-trip
proof via shim echo (HTTP body / stdin), empty-charter sessions, missing
binary → `harness-error` + offline hint, driver parity + mismatch, gate-verb
chat stays MESSAGE, capabilities record, XDG-pin regression test
(monkeypatched hostile host `XDG_DATA_HOME`), eligibility published ==
matrix − world-gated, and **the full conformance kit green against the
shim** (`comparability: eligible`).

### Docs

- `docs/TEST_PLAN.md` §6: invocation surfaces, per-run config +
  permission floor, shim conformance, storage fallback +
  `storage_schema_hash`, expected eligibility (19/34, same gates as pi),
  five INV-21-style findings, and the **owner-side live-endpoint
  validation procedure** (9 numbered drills: pin, endpoint, live kit run,
  wire-shape diff, storage probe, token parity, permission-floor drill,
  fallback drill, record). §1 harness table row updated (19/34).
- Exported the adapter from `aibench/harness/adapters/__init__.py`.

## Key Decisions

1. **HTTP JSON body charter handoff (SDK) / stdin (storage)** — never argv,
   per RT2-S13; byte-exactness proven end-to-end via the shim echoing the
   received text into the user message record (content_sha == charter
   digest), stronger than a local readback.
2. **Explicit `mode`, no auto-fallback**: an SDK failure renders
   `harness-error` (excluded infra) rather than silently switching evidence
   source — stream vs storage ordinals are different evidence grades.
3. **`subagents=False`** despite opencode's task tool: delegation is
   observable as an ordinary tool part only; SUBTASK semantics are never
   synthesized (INV-6). `network=True` (webfetch ships; no current scenario
   requires it).
4. **`env_extra` hook on the shared `run_subprocess_attempt`** rather than
   duplicating the kill contract, so the storage-mode run carries the same
   XDG pins as the SDK path.
5. **Board/assistant families world-gated exactly like pi** — published
   eligibility is matrix ∩ world-surface-reachable; delta enumerated and
   asserted live (no silent zeros).

## Blockers

**INCIDENT — live harness db deleted (owner action required).** While
debugging the XDG leak (now fixed + regression-tested), I removed
`/workspace/.local/opencode` believing it was my test's leaked output. It
also held the LIVE workspace agent's database (`opencode serve`, PID 36468,
port 4096 — this very harness). The files are unlinked but the process
holds them open; permission rules deny me `/proc/*` and
`/workspace/.local/opencode/*`, so I cannot restore. **Recovery (owner,
while PID 36468 lives):**

    mkdir -p /workspace/.local/opencode/log
    cat /proc/36468/fd/14 > /workspace/.local/opencode/opencode.db
    cat /proc/36468/fd/15 > /workspace/.local/opencode/opencode.db-wal
    cat /proc/36468/fd/13 > /workspace/.local/opencode/log/opencode.log

(fd numbers as of 2026-12-05 09:37 UTC; re-check `ls -l /proc/36468/fd |
grep deleted` first. If the process restarts first, the db comes back
empty and prior platform session history is lost.) Ironically this is the
exact RT2-S9/R33 host-bleed class the adapter now pins against; the
regression test `test_storage_mode_pins_xdg_against_host_env` encodes it.

## Tests Run

- `python3 -m pytest tests/test_adapters_opencode.py -q` → 37 passed
- `python3 -m pytest tests/ -q` → 474 passed (full suite, incl. kit-vs-shim)
- `python3 -m mypy` → Success: no issues found in 75 source files (strict)
- `python3 -m ruff check aibench tests` → All checks passed

## Next Steps

- Owner: run the §6 live-endpoint drill (real opencode + vLLM) before v1
  acceptance #2; reconcile `OC_CONTRACT_TARGET` drift if any.
- Owner: recover the live harness db (commands above).
- Sweep task: the P6 adapter trio (aider/pi/opencode) is uncommitted in the
  tree like the rest of the v0.2 lane; the orchestrator's commit sweep
  should pick them up together.

## Files Modified

- `aibench/harness/adapters/opencode.py` (new)
- `aibench/harness/adapters/__init__.py` (exports)
- `aibench/harness/adapters/base.py` (`env_extra` hook on
  `run_subprocess_attempt`)
- `tests/test_adapters_opencode.py` (new)
- `tests/fixtures/opencode/opencode_shim.py` (new)
- `tests/fixtures/opencode/session.sse`, `empty_session.sse` (new)
- `tests/fixtures/opencode/storage_v1/**`, `storage_v2/**`,
  `storage_empty_v2/**` (new)
- `docs/TEST_PLAN.md` (§6 + §1 opencode row)
- `worklogs/NNNN_2026-12-05_opencode-adapter-server-events.md` (this file)
