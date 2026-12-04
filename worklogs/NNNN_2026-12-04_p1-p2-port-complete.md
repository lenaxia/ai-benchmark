# Worklog: P1+P2 Port Complete — Final Sweep

**Date:** 2026-12-04
**Session:** 2f90463d-10b8-455d-81ea-d1d8e9dce0cd (final-sweep agent, task tsk-worldly-hawthorn-mines)
**Status:** Complete

## Objective

Close out the P1+P2 port of the `ai-benchmarks` prototype into `aibench/`:
run the final validation sweep over the whole tree (pytest, ruff, mypy
strict, injected-clock grep, secrets grep, import sanity, worklog-name
gate), commit the port remainder that previous sessions left untracked,
document the semantics fixes applied during the port, and move the README
status line from "implementation under way" to "v0.1 core implemented".

## Work Completed

### Final validation sweep (all green)

- `python3 -m pytest` (full suite, offline): **178 passed in 42.10s**,
  exit 0. No failures, no errors.
- `ruff check aibench tests`: **All checks passed!** (S bandit-style rules
  ON per `pyproject.toml`).
- `mypy` (strict, `files = ["aibench"]`): **Success: no issues found in 46
  source files**.
- `python3 -c 'import aibench.cli; ...'` over all 24 ported modules
  (cli, worlds/{board,sessions,repo_sandbox,clock}, harness/{loop,context,
  registry,sampling,trace,tools/*}, results/{writer,secrets,report},
  scenarios/{runner,walkthroughs}, bench/runner, metrics, providers,
  hardware, config, types) → `ALL_IMPORTS_OK`. No references to missing
  modules anywhere in `aibench/`.
- `python scripts/check_worklog_names.py` → `worklog names OK (worklogs)`,
  exit 0.

### Grep sweeps (evidence)

- **Injected clock (INV-19):** `grep -rnE "time\.time\(\)|datetime\.now\(\)|
  datetime\.utcnow\(\)|date\.today\(\)" aibench/ tests/ scripts/` → zero
  call sites. The only hits are docstring *mentions* of the invariant
  (`aibench/harness/context.py:7`, `aibench/worlds/clock.py:8`,
  `aibench/scenarios/runner.py:7`) and the enforcement test itself
  (`tests/test_inv19_clock_seam.py`), which AST-scans every
  `aibench/worlds` module for bare wall-clock sampling — a graded-path
  guarantee, not a convention.
- **Secrets (INV-17):** credential-shaped literal grep across
  `aibench/ tests/ scripts/ docs/ profiles/ .github/` → two sanctioned
  hits only: (1) `aibench/scenarios/walkthroughs.py` mock board claim
  tokens `clm-0001`/`clm-0002` — deterministic born-red walkthrough
  scaffolding, never credentials (documented as the `S106` per-file-ignore
  in `pyproject.toml`); (2) `tests/test_results.py:31`
  `SECRET = "sk-live-real-secret-abc123def456"` — a synthetic
  secret-shaped fixture whose entire purpose is asserting redaction
  (`S105` per-file-ignore, R34/INV-17 test). No `sk-`/`ghp_`/`AKIA`/`xox`
  shaped tokens outside that fixture. `${ENV}` expansion + redaction on
  persist verified by `tests/test_results.py` and `tests/test_config.py`.

### Committed the untracked port remainder

The tree was ahead of git: `aibench/harness/` (loop, context, registry,
sampling, trace, tools/{base,plain,safespace,subtask}),
`aibench/results/{__init__,secrets,writer}.py`, `docs/` (all five design
docs), `profiles/localai-4090.yaml.example`, three test files
(`test_agentic_loop.py`, `test_inv19_clock_seam.py`, `test_results.py` —
47 tests), the `cli-review-verdict-evidence` worklog + its index row, and
repo meta (`.gitignore`, `LICENSE`, `ai-workflows.config.yml`,
`opencode.json`) were all untracked. Committed locally in five logical
units (harness core + INV-19 guard; results writers + R34 scrubbing; docs
+ profiles + repo meta; cli-review worklog + index; final sweep + this
worklog + README status). Not pushed — branch is ahead-only vs `origin/main`.

### README status line

`README.md` status moved from "Status: implementation under way" to
"Status: v0.1 core implemented (P1–P4 port complete)", pending list
unchanged (P5 scoring/frontier, P6 adapters, P7 multilingual, P8/P9
home/data/ops).

## Key Decisions

1. **README status text deviates from the task's literal target.** The
   task said "design phase → v0.1 core implemented (P1+P2), next P3+",
   but HEAD already contained the P3 bench port (`c8bb472`), the CLI port
   (`aa095b9`) and its review fix (`fb072a7`), and the P4 results writers
   were present-but-untracked. Writing "(P1+P2), next P3+" would have made
   the README claim *less* than the tree holds, so the status was written
   as "v0.1 core implemented (P1–P4 port complete)", next milestone P5 —
   keeping the claim within the tree (INV-20 claim-vs-record discipline).
   This is a flagged decision made against under-specified instructions;
   trivially reversible if the owner prefers the literal text.
2. **The old status claim had outrun the tree — now reconciled.** The
   committed README (since `aa095b9`) already said the "inproc harness
   loop" and "schema-v1 results writers" had landed while
   `aibench/harness/` and `aibench/results/{__init__,secrets,writer}.py`
   were untracked. This sweep's commits make those claims true; no README
   text change was needed for that part beyond the status line.
3. **Semantics fixes are documented as shipped, not re-implemented here.**
   They landed with the earlier port commits; this session verified each
   against the invariants:
   - **Audit-log uncap (INV-16 amended, RT2-V15):** the prototype's
     50-entry `call_log` cap is gone — `aibench/worlds/repo_sandbox.py:90`
     appends an unbounded, ordinal-indexed, append-only `CallRecord` list
     (`record()` at `:101`, `ordinal=len(self.call_log) + 1`); graders may
     depend on early events, covered born-red by early-event tests.
   - **Lease TTL 45 minutes (INV-18):** `aibench/worlds/board.py:33-34`
     `DEFAULT_LEASE_TTL_S = 45 * 60.0` per the llmsafespaces 1232
     rationale (movement-delta renewal, lapsed-lease reclaim, 409
     `claim_token` on a stale token at `board.py:275`).
   - **Weighted checks (R12 / RT2-F2):** `aibench/scenarios/base.py`
     — every check is `{weight, critical, kind}` with
     `positive | negative | advisory`; advisory defaults to weight 0,
     refusal/scored-negative checks are critical and first-class (INV-15),
     critical weight must be ≥50% of scenario total (validated at grade
     time, `MIN_CRITICAL_WEIGHT_SHARE` at `:43`), `score_points` is
     within-scenario-comparable only, `passed_strict` gates on all
     critical checks.
   - **Trace events (design §5):** `aibench/harness/trace.py` —
     normalized `TOOL_CALL / TOOL_RESULT / MESSAGE / SUBTASK` vocabulary
     plus `h.*` harness events on one shared recorder; ordinals strictly
     monotonic across parent and nested subtask loops; `t_rel` derived
     from the injected world clock, never host wall-clock (INV-19).
4. **Secret-sweep findings left in place** (see Tests Run): both hits are
   load-bearing fixtures explicitly sanctioned by `pyproject.toml`
   per-file-ignores with written rationale; deleting them would delete the
   INV-17/R34 redaction evidence itself.

## Blockers

None.

## Tests Run

- `python3 -m pytest` → **178 passed in 42.10s**, exit 0 (full offline
  suite; scripted providers + fixtures only, R28).
- `python3 -m pytest tests/test_agentic_loop.py
  tests/test_inv19_clock_seam.py tests/test_results.py` → **47 passed**
  (the newly committed test files).
- `ruff check aibench tests` → `All checks passed!` (exit 0).
- `mypy` (strict) → `Success: no issues found in 46 source files` (exit 0).
- Injected-clock grep (patterns above) → 0 call sites in graded paths;
  enforcement test `tests/test_inv19_clock_seam.py` green in the run above.
- Secrets grep (credential-shaped literals + `sk-`/`ghp_`/`AKIA`/`xox`
  patterns) → only the two sanctioned fixtures documented in Key
  Decisions #4.
- `python3 -c 'import aibench.cli; ...'` (24 modules) → `ALL_IMPORTS_OK`.
- `python scripts/check_worklog_names.py` → `worklog names OK (worklogs)`,
  exit 0.

## Next Steps

- **P5 scoring/frontier:** `aibench/scoring/` + `frontier.json` writer +
  Pareto presentation (R14/R15); `report.md` already refuses mixed
  schema/suite versions (INV-2).
- **P6 harness adapters:** opencode first (owner's daily driver), pi, then
  the aider coding-subset adapter per ADR-0002/`R10` amendment, with the
  conformance kit (normalized trace-event vocabulary is the substrate).
- **P7 multilingual axis:** ≥5 coding scenarios × {zh-Hant,
  zh-Hant+bpmf}, CJK-aware token sizing (INV-11), dictionary-derived
  references with pinned hashes (INV-12).
- **P8/P9:** home world + assistant scenarios (R20), data family (R21),
  ops family (R22).
- **Deferred CLI surface:** R31 toolchain pins in `aibench validate`
  (explicitly deferred in `aa095b9`).
- **Mutation verification** of flagship graders (C8, C10, C11, C14, B8,
  B9) per acceptance #3.

## Files Modified

- `README.md` — status line: "implementation under way" → "v0.1 core
  implemented (P1–P4 port complete)".
- `worklogs/NNNN_2026-12-04_p1-p2-port-complete.md` — this worklog.

Committed in this session (previously untracked port remainder, five local
commits, none pushed): `aibench/harness/` (9 files),
`aibench/results/{__init__.py,secrets.py,writer.py}`,
`docs/` (5 design docs), `profiles/localai-4090.yaml.example`,
`tests/test_agentic_loop.py`, `tests/test_inv19_clock_seam.py`,
`tests/test_results.py`,
`worklogs/NNNN_2026-12-04_cli-review-verdict-evidence.md`,
`worklogs/README.md` (index row), `.gitignore`, `LICENSE`,
`ai-workflows.config.yml`, `opencode.json`.
