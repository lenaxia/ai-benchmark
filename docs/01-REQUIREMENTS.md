# 01 — Requirements

Status: v1 draft, 2026-12-04. Invariants in `00-INVARIANTS.md` are
non-negotiable; requirements here are scoped MoSCoW. Scenario definitions live
in `03-SCENARIOS.md`.

## Product intent

A benchmarking platform for LLMs as they ship: comparable results on real
hardware with full provenance, a principled speed-vs-accuracy presentation,
and a scenario library mined from real engineering work. Primary consumer:
the repo owner on a homelab GPU fleet (EPYC 7315, 128 GB DDR4, 2× RTX 4090
48 GB modded, 2× RTX 3090 + 2 spare), self-hosted OpenAI-compatible endpoints
(vLLM / llama.cpp-family), driving models like Qwen3.8-Flash-Next-AWQ and
Qwen3-30B-A3B-AWQ — but any OpenAI-compatible endpoint (local or remote)
must work.

## Stakeholder priorities (from owner, verbatim intent)

1. **90% agentic coding.** The headline is coding + orchestration capability.
2. **Harness comparison across 3 harnesses**: opencode (primary), pi, and one
   more (default: aider — see ADR-0002). Same scenarios, same graders.
3. **Home/personal-assistant family** — declared future focus area; shipped
   as a first-class family now, weighted small.
4. **Multilingual**: Mandarin (zh-Hant) ↔ English, bopomofo (zhuyin).
5. **Extensible** toward data analytics later (family exists, weighted small).
6. **Speed matters**: "something super good but 1 tps is useless" — utility
   is jointly reported with accuracy, never collapsed silently (INV-8).
7. **Models keep improving**: comparability across model generations over
   time is the core value proposition (INV-1/2/3, contamination policy).

## Functional requirements

### Measurement core

- **R1 (M)** Run OpenAI-compatible endpoints: streaming SSE, tool calls,
  usage reporting, with raw httpx timing ownership (TTFT/ITL percentiles,
  decode tps over inter-token window, prefill tps, burst-stream detection).
- **R2 (M)** Perf workloads: decode-at-context, prefill, prefix-cache
  miss/hit — seed-reproducible corpora, cache-defeating by construction.
- **R3 (M)** Hardware snapshot per run (GPU UUID/vendor/VRAM/driver, CPU,
  RAM, OS) + manual override merge for remote endpoints; engine/quant/
  parallelism/context metadata REQUIRED fields (INV-1).
- **R4 (M)** Infra-vs-behavior error taxonomy: provider errors retry with
  backoff + cooldown hints and exclude from behavioral scoring; behavioral
  failures never auto-retry.

### Agentic harness & scenarios

- **R5 (M)** Sandbox world: path-confined fs, bash with timeouts/truncation,
  git, PATH shims, append-only call_log; no network by default (INV-16).
- **R6 (M)** Scenario engine: declarative scenarios (YAML + Python graders),
  seeded generators, versioned (INV-3), born-red CI walkthroughs (INV-14).
- **R7 (M)** Scenario families per `03-SCENARIOS.md`: coding (20 scenarios),
  board (15), multilingual (6), assistant (6), data (5), ops (6) — v1 ships
  coding + board fully; others land incrementally but the *schema and
  engine* must support all families from day one.
- **R8 (M)** Mocked llmsafespaces board/sessions faithful to pinned
  production semantics; mock-version recorded per row (INV-18).
- **R9 (M)** Injected clock everywhere; ordering claims use event ordinals
  (INV-19).

### Cross-harness

- **R10 (M)** Harness adapter contract: headless invocation, normalized
  trace-event stream, charter handoff, budget enforcement, transcript +
  token accounting capture. Adapters: inproc, opencode, pi, aider.
- **R11 (M)** Harness identity + adapter version on every row; same suite +
  same graders across harnesses; harness-contributed variance reported
  separately (INV-6).

### Scoring & reporting

- **R12 (M)** Score = deterministic check results (weighted; critical checks
  gate `passed_strict`); scored-negative checks (refusal behavior) first-class.
- **R13 (M)** Every attempt carries cost vector: wall time, prompt/completion/
  cached/reasoning tokens, tool calls, optional $ price. Efficiency metrics:
  score-per-1k-tokens, useful-points/hour, token-cost per point.
- **R14 (M)** Aggregation: medians + IQR/bootstrap CI over repeats; pass@k
  AND pass^k (all-k) reported; minimum repeats enforced per family (INV-9).
- **R15 (M)** Presentation: per-family tables + Pareto frontier (accuracy ×
  latency × cost); no implicit scalar collapse; explicit-weight composite
  only via config (INV-8).
- **R16 (S)** Cost table (editable price manifest, recorded per run).

### Multilingual / assistant / data / ops

- **R17 (M)** Language axis on all scenarios (en, zh-Hant, zh-Hant+bpmf,
  mixed) with identical graders (§2 of scenarios doc).
- **R18 (M)** Dictionary-derived references for all language graders;
  pinned data sources with recorded hashes (INV-12).
- **R19 (M)** CJK-aware token sizing (tokenizer-aware; flagged estimates
  otherwise) — perf corpus + prompt sizing (INV-11).
- **R20 (S)** Home world mock + assistant scenarios (§5.4); permission-gate
  scored negatives included.
- **R21 (S)** Data family (§5.5): determinism contracts, trust tiers,
  coverage validation.
- **R22 (S)** Ops family (§5.6): simulator-backed, opt-in bundle.

### Results & reproducibility

- **R23 (M)** Versioned results schema (`schema_version`), JSONL rows +
  run manifest + transcripts + summary; rows missing required provenance
  are `non-comparable` flagged (INV-1/2).
- **R24 (M)** Report builder: reads existing results dirs; never mixes
  schema/suite versions in one table.
- **R25 (M)** Contamination policy: generators + private-seed canaries +
  quarterly rotation + staleness flags (scenarios §7).
- **R26 (S)** Run-level seed plumbing: sampling params recorded; server-
  default explicitly labeled when temperature/seed unpinnable (INV-10).

### Operations

- **R27 (M)** CLI: `hardware | scenarios | run | report | validate | score`.
- **R28 (M)** Fully offline CI: fake SSE server + scripted providers; ruff
  + pytest + mypy clean; graders' born-red walkthroughs in CI.
- **R29 (M)** Secret hygiene: env expansion, redaction on persistence,
  transcript scrubbing (INV-17).
- **R30 (S)** Parallel scenario execution with per-attempt isolation
  (no shared mutable world/metrics state).

## Non-goals (v1)

- Training/eval-of-judges infrastructure (LLM judges exist only as marked,
  non-gating advisory surfaces per INV-7).
- Non-OpenAI wire protocols beyond the provider ABC (design allows; nothing
  ships).
- Multi-node distributed benchmarking (single-box fleet: 4090s + 3090s via
  separate endpoints is the target).
- Windows hosts.
- Public leaderboard service (results are local Git-versioned artifacts).

## Amendments (red-team round 2, 2026-12-04 — traceable to `04-REDTEAM.md` RT2-*)

- **R7 (fixed, RT2-F17/S12):** counts reconciled — coding 22, board 15
  (10 `board-operate` + 5 `board-impl`), multilingual 6, assistant 6, data 5,
  ops 6 = **60 scenarios**. `standard` multilingual scope = 5 coding
  scenarios × {zh-Hant, zh-Hant+bpmf} (matches acceptance #4).
- **R12 (amended, RT2-F2):** weight policy — critical checks ≥50% of total
  weight per scenario; advisory checks 0 weight (or ≤10% cap); weight
  changes are scenario version bumps; `score_points` comparisons are
  within-scenario only.
- **R13 (amended, RT2-F7):** efficiency denominator defined:
  `eff_tokens = prompt + completion + reasoning_reported − λ·cached`
  (λ recorded, default 0.1); models not reporting reasoning tokens are
  `reasoning: opaque` and excluded from cross-model efficiency claims;
  endpoint cache config recorded in the manifest.
- **New R31 (RT2-S3):** toolchain pins — scenarios whose graders are
  byte/tool-version-sensitive declare `requires.tools` with exact versions;
  worlds install from hash-pinned offline caches; `aibench validate` fails
  on unmatched/absent pins.
- **New R32 (RT2-S5):** per-endpoint workload lock (bench XOR agentic;
  timing rows at concurrency 1 per endpoint); warmup-to-stable-ITL;
  prefix-cache reset between scored iterations; context levels validated
  against declared KV capacity ⇒ `skipped(reason)`, never silent preemption;
  concurrency recorded on every timing row.
- **New R33 (RT2-S9):** per-attempt isolated env: generated `HOME`,
  minimal `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM=/dev/null`, attempt-scoped
  `TMPDIR`; shim state under world root; world GC with stated disk budget.
- **New R34 (RT2-S6):** two-tier scrubbing — grading-path artifacts scrub
  only against the real-secret registry (scenario sentinels exempt);
  human-facing transcripts scrub heuristically + sentinel exemptions;
  scrub report per attempt; scrub hit on grading-path artifact ⇒ row
  quarantined.
- **New R35 (RT2-S4):** per-attempt endpoint probe suite: `/version` +
  `/v1/models` (`max_model_len`) + tokenizer fingerprint (canonical zh/en
  sentence, token-id hash); profiles split `verified_fields` (probed) vs
  `asserted_fields` (operator-attested, dated); mismatch ⇒ endpoint rows
  `non_comparable` until reconciled.
- **R10 (amended, RT2-S1):** adapter expectations made honest — aider ships
  as a **coding-subset** harness (expected eligibility counts published:
  ~8/22 coding, 0/15 board); its event vocabulary is machine-observable
  only (`EDIT_FILE`/`COMMIT` from git, chat-history `MESSAGE`, stdout token
  accounting `accounting: aider-stdout`); board-family and process-order
  scenarios are `skipped(reason)` under aider, never zeros. Third-harness
  swap candidate (claude-code stream-json) named in ADR-0002; P6 conformance
  results decide the swap.
- **R5 (amended, RT2-S2):** deadline kill = process-group SIGTERM → grace →
  SIGKILL, then world reconciler (`git reset --hard <seed_head>`,
  `git clean -fdxq` confined, `.git/index.lock` cleared) before grading;
  unrecoverable ⇒ `infra: budget-kill-unrecoverable` (excluded per INV-9).
  Tool-call ceiling enforceable on inproc only; subprocess rows record
  `budget.tool_calls: unenforced`.
- **Wall-clock feasibility (RT2-V24):** `core` per model×harness ≈ 315+
  attempts ≈ 50–80 h serial. Standard cadence: `core` weekly on inproc +
  opencode; full 5-repeat frontier sweeps monthly per hw_class; ops family
  opt-in. Stated in TEST_PLAN, enforced by suite manifests.

## Acceptance for v1 (definition of done)

1. `core` bundle (coding + board families) runs end-to-end against a local
   vLLM endpoint and produces a versioned, provenance-complete results dir.
2. Same suite runs under opencode, pi, and inproc adapters, **plus the
   third harness of record (aider per ADR-0006, or its named swap) with the
   P6 conformance kit green** — or an owner-signed descope note if no third
   harness is viable (RT3-F4).
3. All graders born-red in CI; mutation-verified for the flagship scenarios
   (C8, C10, C11, C14, B8, B9).
4. Multilingual axis ships on ≥5 coding scenarios (zh-Hant + bpmf variants).
5. Red-team doc findings at BLOCKER severity: zero open.
