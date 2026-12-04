# ai-benchmark

A benchmarking platform for LLMs as they ship: comparable agentic-coding
results on real hardware, with full provenance, a principled speed-vs-accuracy
presentation, and a scenario library mined from real engineering history.

**Status: design phase.** Docs before code. The design has been through an
adversarial red-team round; implementation follows the porting plan in
`docs/02-DESIGN.md` §11.

| doc | contents |
|---|---|
| [docs/00-INVARIANTS.md](docs/00-INVARIANTS.md) | Invariants — violations are open incidents |
| [docs/01-REQUIREMENTS.md](docs/01-REQUIREMENTS.md) | Scoped requirements (MoSCoW) + v1 definition of done |
| [docs/02-DESIGN.md](docs/02-DESIGN.md) | Architecture, results schema, harness layer, scoring, ADRs |
| [docs/03-SCENARIOS.md](docs/03-SCENARIOS.md) | Scenario catalog (60 scenarios, 6 families, provenance-anchored) |
| [docs/04-REDTEAM.md](docs/04-REDTEAM.md) | Red-team findings, resolutions, residual risks |

## What it measures

- **Agentic coding (the 90%)** — bugfix/red-first, wiring gaps, reference
  parity, determinism contracts, CI forensics, claimed-vs-head verification,
  scored negative lanes (never-merge, escalate-don't-execute, skip≠pass).
- **Board orchestration** — the llmsafespaces platform faithfully mocked:
  claims, leases, heartbeats, verdicts, salvage, wrap-ups, injection recovery.
- **Multilingual axis** — zh-Hant / English / bopomofo variants of coding
  scenarios with identical graders; dictionary-derived references only.
- **Home/personal assistant** — mock home world, permission-gate restraint
  scenarios, multilingual-first.
- **Data analytics** (extensible) — determinism contracts, trust tiers.
- **Ops** (opt-in, simulator-backed) — runbooks, incident timelines, pinning.

## How it stays honest

- Every scored row carries full provenance: model variant, engine + quant +
  KV dtype + TP, hardware (GPU UUIDs), harness + adapter version, scenario
  version, sampling mode, endpoint class. Missing provenance ⇒ flagged
  `non_comparable` (INV-1).
- Speed and accuracy are reported **jointly** — per-family tables plus a
  Pareto frontier within hardware classes. No silent scalar collapse.
- Deterministic graders only; LLM judges are advisory, never gates.
- Scenarios are generators + private-seed canaries, not frozen fixtures.
- Cross-harness comparison (opencode / pi / inproc / aider) only through a
  conformance kit; what the harness contributes is reported, never hidden.

## Hardware baseline

Current target fleet: EPYC 7315 / 128 GB DDR4 host; serving nodes 2× RTX
4090 48 GB (modded) and 2× RTX 3090 (+2 spare), self-hosted vLLM /
llama.cpp-family endpoints. Any OpenAI-compatible endpoint (local or remote)
works; remote endpoints use manual hardware/engine profiles
(`profiles/`).

## License

MIT.
