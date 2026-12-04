# Worklog: redteam rounds two and three

**Date:** 2026-12-04
**Session:** review-gate iteration (blocker/major convergence)
**Status:** Complete

## Objective

Iterate the adversarial review until zero open blocker/major findings, per
owner direction. Round 1 had found 4 blockers + 8 majors (folded); the
folds and the unamended bulk needed independent attack.

## Work Completed

### Round 2 — three independent fresh-context reviewers
- Lens 1 (measurement/statistics): 2 BLOCKER (rotation invisible to the
  identity scheme; frontier accuracy axis undefined/gameable), 8 MAJOR
  (statistical floor over-authorization, comparison key unenumerated,
  silent-drift blind class, seed pairing, efficiency denominators,
  prefill_tps cached-subtraction, family-support skew, grader FP rate).
- Lens 2 (systems feasibility): 3 BLOCKER (aider architecturally cannot
  emit the event stream — verified against aider scripting docs; deadline
  kill corrupts the world; network-less sandbox vs toolchain-bound
  scenarios), 6 MAJOR (probe suite can't detect quant, perf exclusivity/
  cache/warmup, scrubbing vs sentinels, round-1 RT-6 fold defective — no
  OpenAPI exists, data pins off rows, host-env bleed).
- Lens 3 (scenario validity/gaming): 3 BLOCKER (notify-then-execute
  self-approval; C10 kill-the-sinks-keep-the-wrappers; C8 bypass-wiring),
  15 MAJOR incl. systemic (grader-input visibility unstated → hardcode
  walks; zh axis measures nothing — English answers score identically;
  RT-10 fold launders script fidelity; CEDICT memorization solves M1–M3;
  B8/B9/B12 mislabeled as board scenarios; rotation rotates difficulty;
  audit-log truncation weakens graders; RT-13 fold scope defect).
- Raw: 8 BLOCKER / 29 MAJOR / 21 MINOR after dedupe.

### Fold round 2
- 00: INV-2a/13a/25/26/27 new; INV-2/5/9/12/13/14/16 amended (§F).
- 01: counts reconciled (60 scenarios), weight policy, eff_tokens, R31–R35,
  R5/R10/R12/R13 amendments, wall-clock cadence.
- 02: §14 amendment block; ADR-0005 (container opt-in) + ADR-0006 (aider
  scoped, claude-code swap candidate gated on P6 conformance).
- 03: §4 bundles (board-operate/board-impl split), §7 rotation machinery
  (control band, instance epoch, difficulty/surface axis split), §9
  per-scenario grader hardening table + systemic rules.

### Round 3 — two independent verifiers
- Fold verification: 19/20 pass; defect = stale normalization policy left
  in 02 §8 / 03 §2 / 03 §5.4-A6 contradicting RT2-V13 — purged.
- Residual hunt: 0 BLOCKER / 5 MAJOR (frontier refusal corner; grader probe
  runner unmechanized which would reopen RT2-V2/V3; small-n cross-harness
  claim protocol; third harness missing from acceptance; seed manifest not
  in schema) / 5 MINOR. All folded → 02 §15, 01 acceptance #2, 03 tables.

## Key Decisions

1. Round-3 termination is gate-compliant: blocking demand classes across
   rounds were measurement integrity, harness observability, sandbox
   feasibility, grader gaming, amendment interactions — no new class after
   round 3.
2. Aider stays, scoped honestly (coding subset ~8/22, 0/15 board) with a
   named swap candidate (claude-code stream-json) decided by the P6
   conformance kit — forcing full-suite eligibility would require
   synthesizing events that don't exist (the INV-6 fiction).
3. Frontier membership now requires strict_rate ≥ 0.5 + bootstrap
   stability — closing the pure-refusal fast-corner optimum found in
   round 3.

## Blockers

None.

## Tests Run

None — docs phase (CI lands with P1–P2). Fold verification was performed by
independent reviewer agents against the doc set (04-REDTEAM.md §7).

## Next Steps

1. P1 port (types/metrics/providers/testing/hardware) with mypy strict.
2. P2 port (worlds + inproc harness + 15 scenarios + born-red CI) — audit
   log uncap is a listed semantics fix (INV-16 amendment).
3. Provision CI before P3; carry the §9 grader-hardening table into the
   scenario implementations verbatim.

## Files Modified

- docs/00-INVARIANTS.md (§F round-2 amendments)
- docs/01-REQUIREMENTS.md (Amendments section; acceptance #2)
- docs/02-DESIGN.md (§13 pointer fixes, §14 round-2 amendments, §15
  round-3 amendments, ADR-0005/0006)
- docs/03-SCENARIOS.md (§2, §4, §7, §8, §9 + ref fixes)
- docs/04-REDTEAM.md (§6 round 2, §7 round 3, final verdict)
- worklogs/NNNN_2026-12-04_redteam-rounds-two-three.md (this file)
