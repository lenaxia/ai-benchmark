# Worklogs

House convention (mirrors llmsafespaces / gokore; see README-LLM.md rules and
INV-23).

## Naming

`NNNN_YYYY-MM-DD_short-description.md` — lowercase, hyphenated, 3–6 words.
**`NNNN` is a literal sentinel placeholder. Never pick a number.** The
post-merge bot assigns sequential numbers and comments them on the PR.
Manual numbering races under concurrent PRs (measured in k8s-mechanic's
early era: duplicate numbers). A pre-commit hook rejects non-conforming
names.

## Required sections

```markdown
# Worklog: <Short Title>

**Date:** YYYY-MM-DD
**Session:** <session id / agent name>
**Status:** Complete | In Progress | Blocked

## Objective
## Work Completed        (### per logical unit)
## Key Decisions         (with rationale; flag decisions made without enough info)
## Blockers              ("None." if none)
## Tests Run             (commands + outcomes; explain if none)
## Next Steps            (actionable — a fresh context can pick up immediately)
## Files Modified        (every file)
```

## Discipline

- Write the worklog before session end.
- Be specific: functions, file:line, commands.
- **Never retroactively rewrite.** Corrections go in the next entry
  (append-only). Claim-vs-record discipline: a claim that outran the tree is
  corrected in a new section, not silently patched.
- Assumptions: state, then validate (Rule 7). Failed validations are
  findings.

## Index

| # | date | title |
|---|---|---|
| (pending bot assignment) | 2026-12-04 | invariants-design-redteam |
| (pending bot assignment) | 2026-12-04 | port-worlds-board-sessions |
| (pending bot assignment) | 2026-12-04 | redteam-rounds-two-three |
| (pending bot assignment) | 2026-12-04 | worlds-port-evidence |
| (pending bot assignment) | 2026-12-04 | bench-port-evidence |
| (pending bot assignment) | 2026-12-04 | scenarios-port-evidence |
| (pending bot assignment) | 2026-12-04 | bench-port-verification-evidence |
| (pending bot assignment) | 2026-12-04 | harness-trace-review-evidence |
| (pending bot assignment) | 2026-12-04 | results-review-evidence |
| (pending bot assignment) | 2026-12-04 | cli-port-ci |
| (pending bot assignment) | 2026-12-04 | cli-review-verdict-evidence |
| (pending bot assignment) | 2026-12-05 | harness-adapter-conformance |
| (pending bot assignment) | 2026-12-05 | harness-adapter-review-evidence |
| (pending bot assignment) | 2026-12-05 | data-world-determinism |
| (pending bot assignment) | 2026-12-05 | scoring-claim-ladder-frontier |
| (pending bot assignment) | 2026-12-05 | pi-adapter-headless-json |
| (pending bot assignment) | 2026-12-05 | multilingual-axis-zh |
| (pending bot assignment) | 2026-12-04 | v02-scoring-multilingual-adapters-families |
| (pending bot assignment) | 2026-12-05 | v02-sweep-review-evidence |

`scripts/check_worklog_names.py` (wired into CI) enforces the naming rule
above against this directory. `README.md` is the directory index, not a
worklog, and is exempt.
