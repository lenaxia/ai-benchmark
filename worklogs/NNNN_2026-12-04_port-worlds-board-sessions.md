# Worklog: port repo-sandbox, board, sessions worlds (P2 worlds)

**Date:** 2026-12-04
**Session:** task tsk-pristine-hawthorn-hauls (stage in_progress)
**Status:** Complete — in review

## Objective

Port the prototype `ai-benchmarks/aibench/agentic/{env.py, board.py,
sessions.py}` into `aibench/worlds/` (per docs/02-DESIGN.md §4, §11 P2),
keeping module semantics, with the three amendment-mandated semantics fixes:
unbounded ordinal-indexed audit (INV-16 amendment RT2-V15), injected clock
only (INV-19), 45-minute default board lease (INV-18, llmsafespaces 1232).

## Work completed

- `aibench/worlds/clock.py` — the clock seam: `Clock` protocol +
  `ManualClock` (fixed epoch base `WORLD_EPOCH_S = 2026-12-01T00:00:00Z`,
  advances only explicitly). No module under `aibench/worlds` samples
  wall-clock: zero `time.time()`/`datetime.now()` matches (grep-verified).
- `aibench/worlds/repo_sandbox.py` — ported prototype `Env` as
  `RepoSandbox` (alias `Env` kept): path confinement, bash timeouts,
  PATH shims, git-out-of-the-box, glob/grep/read/edit/write. Call log is
  unbounded append-only and ordinal-indexed (`record_call` helper stamps
  ordinal + clock ts; `CallRecord.to_dict` carries `ordinal`).
- `aibench/worlds/board.py` — ported `BoardStore`: claim tokens,
  watermark-monotonic heartbeats, `future_stamp` 400,
  `criteria_outstanding` 409, `claim_token` 409, dependency blocking,
  deterministic-id mode. Fixes:
  - `DEFAULT_LEASE_TTL_S = 45*60` (prototype default was 900s).
  - Audit unbounded: `to_dict` no longer slices `audit[-50:]`; every event
    carries a 1-based `ordinal`.
- `aibench/worlds/sessions.py` — ported `SessionPlatform`: fire-and-forget
  nested loops, queue-while-busy delivery, `wait_all`, error isolation,
  phrase ids. All record/inbox/message timestamps come from the injected
  clock (`SessionRecord.created_at` no longer uses `time.time()` factory).
- Tests ported + extended: `tests/test_env_tools.py`,
  `tests/test_board.py`, `tests/test_sessions.py` (sessions tests use
  self-contained fake drivers — the loop/context port is a later story).

## Born-red evidence

`tests/test_board.py::test_audit_unbounded_event1_survives_past_cap`
generates 62 audit events and asserts event #1 (`created`, ordinal 1)
survives in both `TaskRow.audit` and `read()/to_dict()` output. Red against
the prototype: its `audit[-50:]` slice dropped it. Independent reproduction
(`62`-event history, prototype slice vs port dump):

```
history size: 62 events
prototype slice: 50 events; event #1 present: False
ported dump:     62 events; event #1 present: True
```

## Verification

- `pytest -q tests/test_env_tools.py tests/test_board.py tests/test_sessions.py`
  → 35 passed (3 targeted new pins: born-red cap test, 45-minute lease
  test asserting `lease_ttl_s == 45*60` and lease arithmetic, clock-seam
  determinism tests).
- Full `pytest -q` → 56 passed (no regressions).
- `grep -rnE 'time\.time\(\)|datetime\.now\(\)' aibench/worlds/` → no
  matches (INV-19 clean; even the clock seam uses a fixed constant).
- `ruff check aibench/worlds tests/...` → all checks passed (one `# noqa:
  S105` on the deterministic `clm-0001` literal — a board id, not a secret).
- `mypy aibench/worlds` (strict) → no issues in 5 source files.

## Not done / next

- No push to remote (per charter). Loop/context/tools port (`aibench/
  harness/inproc`) is a separate story; sessions tests deliberately avoid
  it via fake drivers.
