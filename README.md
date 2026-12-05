# ai-benchmark

A benchmarking platform for LLMs as they ship: comparable agentic-coding
results on real hardware, with full provenance, a principled speed-vs-accuracy
presentation, and a scenario library mined from real engineering history.

**Status: v0.2 core complete (P1–P9)** — docs red-teamed, then ported per
the plan in `docs/02-DESIGN.md` §11. Landed: core types/metrics/providers,
worlds (repo-sandbox, board, sessions, home, data), the inproc harness loop
plus opencode/pi/aider adapters (offline shim conformance — live validation
is owner-side per `docs/TEST_PLAN.md`), 39 scenarios across coding / board /
multilingual / assistant / data families with born-red walkthroughs + FP
sweep + INV-14 enumeration pin, CJK-aware perf workloads, the scoring layer
(weights / efficiency / claims / aggregates / frontier), suite manifests
(core/standard/extended/ops), schema-v1 results writers (two-tier
scrubbing), and the `aibench` CLI. Remaining: live endpoint/harness runs
(TEST_PLAN §9), the 25 not-yet-ported catalog scenarios (incl. the ops
simulator), flagship mutation-verification for C10/C11/C14/B8/B9.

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

## Quickstart

Python ≥ 3.11.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

Offline smoke run — no endpoint needed (R28). The registered `scripted`
provider answers every turn from `provider.script_steps`; with the list
empty (as here) it plays a bare end-of-turn, so the scenario grades
**FAIL by design** — the smoke verifies the full machinery (config → run
→ versioned results tree → report), not model capability. To replay a
scenario's born-red PASS walkthrough instead, attach its steps to
`provider.script_steps` (exact shape: `tests/test_cli.py::scripted_config`,
which also prepends filler steps for the perf leg so the walkthrough is
not consumed by perf calls):

```bash
cat > /tmp/smoke.yaml <<'EOF'
run_name: smoke
provider:
  type: scripted
  base_url: "http://127.0.0.1:9/v1"   # never contacted
  model: scripted-model
  api_key: "${MY_KEY_ENVVAR}"          # ${ENV} expansion; scrubbed on persist
  script_steps: []                     # empty = scripted end-of-turn (FAIL expected)
hardware: {capture: false}
perf: {enabled: false}
agentic:
  enabled: true
  scenarios: [plain-bugfix-median]
  repeats: 1
EOF

aibench validate /tmp/smoke.yaml        # config/schema sanity (R27)
aibench run /tmp/smoke.yaml --output-dir results
aibench report results/smoke-*/         # version-safe report.md rebuild
```

`results/<run_name>-<ts>/` gets the full versioned tree: `manifest.json`,
`perf.jsonl`, `agentic.jsonl`, `transcripts/`, `trace-events/`,
`world-final/`, `summary.json`, `seeds.json`, `report.md` (design §3;
`frontier.json` lands with the scoring milestone). In this smoke the
`agentic.jsonl` row shows `passed: false` (empty script) with clean
`non_comparable` flags — a healthy run of a failed attempt, exactly what
the provenance model is for.

### CLI

| command | purpose |
|---|---|
| `aibench hardware [--json] [--manual FILE]` | detect GPU/CPU/RAM; `--manual` YAML overrides for remote endpoints |
| `aibench scenarios [--json]` | list the 15 ported scenarios (8 plain, 7 board) |
| `aibench validate CONFIG.yaml` | config/schema sanity: provider, scenario selection, weight policy, perf ranges. Toolchain-pin checks come later (R31) |
| `aibench run CONFIG.yaml [--only perf\|agentic\|all] [--scenario NAME]... [--repeat N] [--output-dir DIR]` | run a suite: provider → suite → worlds → schema-v1 results writers |
| `aibench report RESULTS_DIR [DIR ...]` | rebuild `report.md`; refuses mixed `schema_version`/suite versions (INV-2) |

### Run config keys

```yaml
run_name: smoke          # results dir prefix
notes: ""                # free text, echoed into the manifest
provider:                # OpenAI-compatible endpoint; type: scripted for offline
  type: openai           #   openai | scripted
  base_url: http://localhost:8000/v1
  model: default
  api_key: "${OPENAI_API_KEY}"   # ${ENV} expansion; redacted on persistence
  timeout_s: 300.0
  max_retries: 3
  extra_headers: {}
  stream_options: true
  request_delay_s: 0.0
  extra_body: {}                 # merged verbatim into every request body
  script_steps: []               # scripted provider only (offline tests/CI)
hardware:
  capture: true
  manual: null           # {cpu, ram_gb, gpus, notes} overrides
perf:
  enabled: true
  repeats: 3
  warmup: 1
  concurrency: 1         # R32: timing rows at concurrency 1 per endpoint
  temperature: null
  chars_per_token: 4.0
  decode:  {enabled: true, context_levels: [512, 2048, 8192, 32768], output_tokens: 256}
  prefill: {enabled: true, prompt_levels: [1024, 8192, 32768, 131072], max_tokens: 32}
  cache:   {enabled: true, prefix_tokens: 4096, repeats: 5, warmup: 1}
agentic:
  enabled: true
  scenarios: [all]       # or explicit names from `aibench scenarios`
  repeats: 1             # instance i uses seed + i (R26)
  seed: 20261204         # run-level generator seed (born-red CI seed default)
  retry_errors: 1        # provider-error retries only; FAILs never retry
  retry_delay_s: 60.0
  subtask: {max_depth: 1, max_turns: 12}
output_dir: results
```

## Development

```bash
ruff check .                          # lint (bandit-style S rules ON)
mypy                                  # strict, aibench/ only
pytest                                # full offline suite
python scripts/check_worklog_names.py # worklog naming convention
```

`.github/workflows/ci.yml` runs exactly these, fully offline (scripted
providers + fixtures only, R28), with a 90% coverage floor on the graders
(`aibench/scenarios`) and results (`aibench/results`) paths.

Worklogs follow the sentinel naming convention (`NNNN_YYYY-MM-DD_slug.md`,
`NNNN` literal — the bot assigns numbers post-merge): see
`worklogs/README.md`.

## License

MIT.
