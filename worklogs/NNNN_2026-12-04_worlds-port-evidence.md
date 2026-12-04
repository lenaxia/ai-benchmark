# Worlds port review evidence — tsk-pristine-hawthorn-hauls

Reviewer claim: e21960ed-1cbd-4c43-a724-9cc44a11e2fa @ in_review, 2026-12-04.
Scope: port of `ai-benchmarks/aibench/agentic/{env,board,sessions}.py` →
`ai-benchmark/aibench/worlds/{repo_sandbox,board,sessions}.py` + clock seam,
with the RT amendments applied. Nothing pushed to remote.

## Acceptance criteria — evidence

1. **pytest green (ported)** —
   `pytest -q tests/test_env_tools.py tests/test_board.py tests/test_sessions.py`
   → `35 passed in 1.10s`. With the new seam pin: 40 passed total.

2. **Born-red: audit retains event #1 past 50 events (INV-16 / RT2-V15)** —
   `tests/test_board.py::test_audit_unbounded_event1_survives_past_cap`
   asserts 62 events (created + claimed + 60 heartbeats), ordinal 1..62,
   first event `created` present in the `read()` dump.
   Born-red verified by probe: temporarily restoring the prototype's
   `d["audit"] = self.audit[-50:]` in `aibench/worlds/board.py:92` makes the
   test **FAIL**; reverting restores green (16 board tests pass). The
   prototype's slice drops events #1–#12 at n=62.
   Companion pin: `tests/test_env_tools.py::test_call_log_unbounded_and_ordinal_indexed`
   (60 records, ordinals 1..60, event #1 survives).

3. **Grep test: no wall-clock sampling outside the clock seam (INV-19)** —
   new `tests/test_inv19_clock_seam.py`: AST scan over every
   `aibench/worlds/*.py` except the seam, banning call sites of
   `time.time()`, `datetime.now()`, `datetime.utcnow()`; plus a pin that the
   seam itself never samples (`ManualClock` = fixed epoch
   `WORLD_EPOCH_S = 1796083200.0`). AST-based so the seam's *docstring*
   mentioning `time.time()` is not a false positive. Manual
   `grep -rn "time\.time|datetime\.now|utcnow|import time" aibench/worlds/`
   → only `clock.py:8` (docstring prose). Test asserted before the fix
   behavior by construction: it is red against any re-introduced sampling.

4. **45-min lease + static checks** —
   `tests/test_board.py::test_default_lease_is_45_minutes` asserts
   `lease_ttl_s == DEFAULT_LEASE_TTL_S == 45*60`, claim lease delta 2700s,
   heartbeat renewal 2700s (INV-18, llmsafespaces 1232 rationale; prototype
   carried 900s).
   `mypy aibench/worlds` (strict, per pyproject `files=["aibench"]`) →
   `Success: no issues found in 5 source files`.
   `ruff check aibench/worlds tests/test_env_tools.py tests/test_board.py
   tests/test_sessions.py tests/test_inv19_clock_seam.py` → all checks
   passed. (Repo-wide `ruff check .` reports 1 syntax error in the
   untracked `tests/test_results.py` — a different story's WIP, out of
   scope here, left untouched.)

## Semantics preserved (vs prototype diffs reviewed)

- Board: claim tokens, watermark-monotonic heartbeats (`not_progress` 409),
  future_stamp 400 with grace, criteria_outstanding 409 Done guard,
  claim_token 409 on mismatch/lapsed lease, dependency blocking + cycle
  guard, deterministic id mode (`tsk-0001`/`clm-0001`), attempts bump on
  fresh claim, same-session live re-claim refresh. Prototype's dead
  `epic_id` self-reference branch in the cycle walk removed.
- Sessions: fire-and-forget `create_session`, queue-while-busy
  `delivering_after_current_turn`, `wait_all`, error isolation
  (driver exception → recorded, session marked error), near-miss KeyError
  hints, `seed_session`; timestamps now clock-stamped (was
  `time.time()` defaults).
- RepoSandbox: path confinement, bash timeout→124, PATH shims, git
  bootstrap via GIT_CONFIG_GLOBAL, output truncation; call log now
  ordinal-indexed and clock-stamped; `Env = RepoSandbox` alias keeps
  harness/tool call sites source-compatible.

## Files

- `aibench/worlds/{clock,repo_sandbox,board,sessions,__init__}.py`
- `tests/test_env_tools.py`, `tests/test_board.py`, `tests/test_sessions.py`
  (ported + amendment pins), `tests/test_inv19_clock_seam.py` (new)
