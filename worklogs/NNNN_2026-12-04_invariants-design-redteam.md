# Worklog: invariants design and redteam round 1

**Date:** 2026-12-04
**Session:** design kickoff (ai-benchmark consolidation)
**Status:** Complete

## Objective

Establish the foundation for the `ai-benchmark` platform: invariants,
requirements, design, scenario catalog mined from lenaxia's real work, and
an adversarial red-team round — before any implementation. Decide repo
consolidation (ai-benchmarks vs ai-benchmark).

## Work Completed

### Exploration
- Surveyed prior art: `ai-benchmarks` prototype (~5.5k LoC). Found it
  broken-as-committed: `aibench/results/` absent from tree AND git history
  (single commit). Kept list: stream-timing metrics, cache-defeating
  workloads, board/session mock semantics, sandbox, ScriptedProvider,
  deterministic-check grading. Missing: harness abstraction, scoring layer,
  versioning, engine/quant metadata, multilingual, cost.
- Surveyed worklogs across llmsafespaces (1280), k8s-mechanic (140), gokore,
  mamahuhu, ragnadatasdk, RagnaAlbum, talos-ops-prod, containers,
  ai-workflows, pxe-in-a-box, rathena-client.
- Pulled PR contention data (rathena-client #33 c11/r10; ai-workflows #49
  c13/r7, #44; containers #276, #243; talos #2862).

### Decision
- **ADR-0001:** `ai-benchmark` is canonical; `ai-benchmarks` will be deleted
  after porting. Prototype is hollow at HEAD; porting preserves everything
  worth keeping; new scope justifies clean layout.

### Docs authored
- `docs/00-INVARIANTS.md` — 24 invariants, five families (comparability,
  measurement honesty, scenario integrity, mock fidelity, process).
- `docs/01-REQUIREMENTS.md` — R1–R30 MoSCoW; v1 acceptance criteria.
- `docs/02-DESIGN.md` — architecture, provenance model, results schema v1,
  worlds, harness adapter contract, scoring (Pareto, pass@k/pass^k),
  multilingual plumbing, porting plan P1–P9, ADRs 0001–0004.
- `docs/03-SCENARIOS.md` — 52 scenarios across 6 families, every one
  provenance-anchored to worklogs/PRs; failure-mode taxonomy (14 modes);
  language axis; suite rotation + canary policy.
- `docs/04-REDTEAM.md` — 22 findings (4 blockers, 8 majors, 10 minor);
  all blockers folded; verdict PASS; residual risks RR-1..RR-5.

## Key Decisions

1. Package name stays `aibench` inside repo `ai-benchmark` — minimizes
   porting churn for the keep-list modules. (Flagged: name vs repo mismatch
   is cosmetic; revisiting later is a trivial rename.)
2. Scoring presents per-family tables + Pareto frontier within hardware
   classes; no default scalar composite (RT-2/RT-3/RT-16 folded).
3. Harness comparison runs through a conformance kit before comparability
   eligibility (RT-1) — without it, cross-harness claims would be fiction.
4. Third harness = aider (ADR-0002): headless, endpoint-agnostic, distinct
   interaction style; adapter interface keeps it swappable.
5. Scenarios are generators + private-seed canaries, never frozen public
   fixtures (ADR-0003); charters paraphrase with seeded surface variation
   (RT-4 contamination posture).

## Blockers

None.

## Tests Run

None — docs phase. CI/not yet provisioned; born-red walkthrough harness is
part of porting plan P2 (design §9, §11).

## Next Steps

1. P1 port: types, metrics, providers/openai_compat, testing.py, hardware
   detect from the local ai-benchmarks clone; add mypy annotations.
2. P2 port: worlds (env/board/sessions) + inproc harness + 15 scenarios +
   born-red CI wiring.
3. Provision CI (ruff + pytest + mypy strict + born-red runner) before P3.
4. Delete `ai-benchmarks` repo after P1–P2 land and CI is green.

## Files Modified

- README.md (rewritten from stub)
- LICENSE (MIT carried from prototype)
- docs/00-INVARIANTS.md (new)
- docs/01-REQUIREMENTS.md (new)
- docs/02-DESIGN.md (new, incl. §13 red-team amendments)
- docs/03-SCENARIOS.md (new)
- docs/04-REDTEAM.md (new)
- worklogs/README.md (new)
- worklogs/NNNN_2026-12-04_invariants-design-redteam.md (this file)
- pyproject.toml, .gitignore, ai-workflows.config.yml, opencode.json,
  profiles/localai-4090.yaml.example (skeleton)
