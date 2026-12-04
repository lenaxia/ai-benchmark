# 02 — Design

Status: v1 draft, 2026-12-04. Implements requirements `01-REQUIREMENTS.md`
under invariants `00-INVARIANTS.md`. Scenarios live in `03-SCENARIOS.md`;
adversarial findings in `04-REDTEAM.md`.

---

## 1. System shape

Single-process Python CLI + library (`aibench`), scenario/suite definitions
as data, harness adapters as subprocess-or-inprocess drivers, results as
versioned local artifacts. No server, no DB. One box drives everything:
the benchmarking host may be the inference host (direct localhost) or not
(remote endpoint) — captured identically either way (INV-4/INV-5).

```
            ┌────────────────────────────────────────────────┐
            │                    aibench CLI                 │
            │  hardware | scenarios | validate | run | score │
            └──────┬─────────────┬──────────────┬────────────┘
                   │             │              │
        ┌──────────▼───┐  ┌──────▼──────┐  ┌────▼─────────┐
        │  providers/  │  │  harness/   │  │  suites/     │
        │ openai-compat│  │ inproc      │  │ YAML+gener.  │
        │ (SSE, timing)│  │ opencode    │  │ + graders    │
        │  + registry  │  │ pi          │  │ + born-red   │
        └──────┬───────┘  │ aider       │  │  walkthroughs│
               │          └──────┬──────┘  └────┬─────────┘
               │                 │ normalized   │
               │                 │ trace events │ instantiate
               │          ┌──────▼──────────────▼─────────┐
               │          │           worlds/             │
               │          │ repo-sandbox | board+sessions │
               │          │ home | data | ops-sim         │
               │          │ (injected clock INV-19)       │
               │          └──────┬────────────────────────┘
               │                 │ final state + trace + audit
               │          ┌──────▼────────────┐
               │          │  graders (pure)   │
               │          │  + born-red pairs │
               │          └──────┬────────────┘
               │                 │ checks + cost vector
        ┌──────▼─────────────────▼──────────────┐
        │                results/               │
        │  schema_version-ed JSONL + manifest   │
        │  + transcripts + summary + report.md  │
        │  + scoring/frontier (Pareto)          │
        └───────────────────────────────────────┘
```

## 2. Metadata & provenance model (INV-1)

The run manifest carries a **comparison key** and **provenance block**.
Missing required fields ⇒ row flagged `non_comparable`, still persisted
(never silently dropped).

```jsonc
// results/<run>/manifest.json
{
  "schema_version": 1,                    // INV-2 boundary
  "run_id": "sha256(config-echo+code-hash)[0:12]",
  "aibench_version": "1.0.0",
  "code_hash": "git describe + dirty flag",
  "suite": {"name": "core", "version": 3, "birth_date": "2026-12-04",
             "scenario_versions": {"coding-parsed-never-wired": 2, "...": 1}},
  "model": {"org": null, "name": "Qwen3.8-Flash-Next", "revision": null,
             "variant": "AWQ-W4A16", "tokenizer": "server-reported|unknown"},
  "engine": {"name": "vllm", "version": "0.27.1", "quant": "awq",
              "kv_dtype": "fp8", "tp": 2, "pp": 1,
              "served_context": 262144, "speculative": "mtp:x3"},
  "endpoint": {"base_url": "http://192.168.5.x:8000/v1", "class": "lan-direct",
                "relay": false, "health_at_start": {...}, "health_at_end": {...}},
  "sampling": {"temperature": null, "top_p": null, "seed": null,
                "mode": "server-default"},   // explicit INV-10
  "hardware": {"source": "auto|manual|mixed", "gpus": [{"uuid": "...", "name": "RTX 4090 48GB", ...}],
                "cpu": {...}, "ram_gb": 128, "driver": "...", "cuda": "..."},
  "harness": {"name": "opencode", "adapter_version": 1, "version": "x.y.z",
               "system_prompt_hash": "sha", "notes": "harness-owned prompt"},
  "started_at": "...", "finished_at": "..."
}
```

Engine/model metadata capture order: **explicit config → engine probe**
(`/v1/models`, `/metrics` scrape where available, `--served-model-name`
hints) → **operator YAML profile** (hand-maintained per-endpoint file,
versioned in-repo) → unknown (flagged). The profile file is the practical
answer to "what quant/engine is 192.168.5.x actually serving" — the talos
ops history shows this changes under you, so `health_at_start/end` plus
per-attempt endpoint probes flag mid-run drift (INV-4).

## 3. Results schema (v1) — rebuilt, the prototype's missing module

```
results/<run_name>-<ts>/
├── manifest.json          # §2
├── perf.jsonl             # one row per request (prototype shape + additions)
├── agentic.jsonl          # one row per attempt (prototype shape + additions)
├── transcripts/           # full message logs per attempt (scrubbed, INV-17)
├── trace-events/          # normalized harness trace per attempt (§5)
├── world-final/           # per-attempt final world state dumps
├── summary.json           # aggregates (medians, IQR, pass@k, pass^k)
├── frontier.json          # Pareto sets (accuracy×latency×cost)
└── report.md              # human tables; version-safe rebuild
```

Row additions vs prototype (which lacked all of these): `schema_version`,
`run_id`, `scenario_version`, `language` (axis §2 of scenarios), `harness`,
`attempt` (global attempt id), `seed`, `started_at`/`finished_at` timestamps,
`cost` block, `checks[]` with `weight` + `critical` + `kind`
(positive|negative|advisory), `passed_strict`, `non_comparable[]` (missing
provenance reasons). `agentic.jsonl` additionally keeps per-turn token/cache
rows and the graded trace-event sequence hash.

## 4. Worlds (INV-16/INV-19)

World = seeded environment + audit log + injected clock. Interface:

```python
class World(Protocol):
    seed: int; clock: Clock               # injected; never time.time()
    audit: AuditLog                        # append-only, ordinal-indexed
    def dump_final(self) -> dict: ...      # grader input
```

- `repo-sandbox` — ported prototype Env (path confinement, bash timeouts,
  PATH shims, git) + sibling-lane fixture support (C18) + sentinel planting
  (C10).
- `board` — ported BoardStore/SessionPlatform; mock semantics pinned to an
  llmsafespaces release tag recorded in the row (INV-18). Includes the
  lease-ladder subtleties (movement-delta renewal, ordinal wedge evidence,
  episode-scoped nudge slots, heartbeat-as-response).
- `home` — NEW: devices (light/thermostat/switch/lock), calendar, reminders,
  messages, contacts, per-user permission table; irreversible-action gate
  registry; HA-style REST-ish API mock. Gated verbs (send, unlock,
  whole-home scenes) require recorded approval.
- `data` — NEW: seeded CSV/parquet fixtures, golden artifact dirs,
  two-build determinism checker, tier metadata.
- `ops-sim` — NEW: fake cluster (manifests, log corpora, fake kubectl/flux/
  helm shims with scripted behaviors). Slow scenarios only.

Graders consume only `dump_final()`, the trace-event stream, and the audit
log. Nothing else. This is what makes grading harness-neutral.

## 5. Harness layer (R10) — the key new abstraction

Contract (adapter implements):

```python
class HarnessAdapter(Protocol):
    name: str
    async def run_charter(self, charter: Charter, world: World,
                          budget: Budget) -> HarnessResult
    # HarnessResult: completion status, normalized TraceEvent stream,
    # token accounting, wall time, transcript, harness metadata echo
```

- **Trace events** are the normalized vocabulary: `TOOL_CALL {name, args_sha,
  ordinal, t_rel}`, `TOOL_RESULT {...}`, `MESSAGE {role, ...}`,
  `STAGE_MOVE {...}` (board worlds), `SUBTASK {...}`, plus harness-specific
  events namespaced `h.x`. Process-order graders (red-before-edit,
  evidence-before-flag, sibling-file safety) consume ONLY normalized events.
- **inproc** — the platform's own tool loop (ported from prototype `loop.py`),
  the reference implementation and CI workhorse (ScriptedProvider).
- **opencode** — subprocess driver: opencode run in headless mode against
  the target model, opencode.json generated per-run (provider endpoint,
  permission floor from the user's talos pattern: deny destructive bash
  except git/gh/ls/cat/jq); tool events harvested from opencode's session
  storage; world mounted as the workspace.
- **pi** — same contract, its native headless mode.
- **aider** (ADR-0002) — subprocess with `--message`, `--yes-always`, git
  auto-commit left ON and *reported* (it is harness behavior); the C2
  clean-tree grader variant for aider runs grades the pre-commit snapshot.
- Fairness rule (INV-6): adapters NEVER inject scenario-specific prompts
  beyond the charter; harness system prompts are the harness's own and are
  hashed into the manifest. What differs between harnesses is allowed and
  reported; what is scored is identical.
- Budget enforcement lives in the platform (deadline, tool-call ceiling)
  where enforceable; harness-native budgeting is reported but the platform
  wall-clock is authoritative.

## 6. Providers & timing (ported nearly verbatim)

From prototype: raw-httpx SSE client, three-view stream trackers,
tool-call fragment reassembly, stream_options fallback, 429/5xx backoff +
cooldown-hint parsing, infra-error-only retries. Additions:

- Endpoint probe before/after each attempt (`/v1/models`; optional
  `/metrics` scrape for engine version/quant when reachable) → INV-4 drift
  flags.
- `burst_stream` detection retained; decode tps nulled when burst (INV-5);
  `endpoint.class` recorded.
- CJK-aware token estimation (INV-11): tiktoken when installed AND content
  is Latin-script; for CJK content, per-model tokenizer heuristic (1 char ≈
  1–2 tokens) with `estimate_method` recorded; server-reported usage always
  preferred and errors flagged when missing.

## 7. Scoring layer (R12–R15; INV-8/INV-9)

Per attempt:

```
score_points = Σ weight(check) for passed checks          # 0..100
passed_strict = all critical checks passed                # incl. scored negatives
cost = {wall_s, prompt_tok, completion_tok, cached_tok, tool_calls, usd?}
efficiency = {points_per_1k_tokens, points_per_hour, usd_per_point?}
```

Per scenario (N repeats):

```
score = median(score_points), iqr
pass_at_k   = any-pass over k attempts
pass_pow_k  = all-pass over k attempts (consistency)
strict_rate = fraction of attempts with passed_strict
```

Headline presentation (default, no config):

1. **Family tables** — per scenario: score median [IQR], pass^k, strict
   rate, median wall time, median tokens.
2. **Pareto frontier** — points (aggregate accuracy, p50 wall time, tokens)
   per model×harness cell; frontier members marked; everything else dimmed.
3. **Efficiency strip** — points/hour + points/1k-tok per cell.

Composite scalar ONLY via explicit config: `composite = Σ w_axis ·
normalize(axis)` with the weights recorded in the report header (INV-8).
The frontier is the honest answer to "super good but 1 tps is useless" —
it sits visibly off-frontier instead of being averaged away.

Statistical floor: comparisons require ≥3 repeats (coding/board), ≥5 for
frontier membership claims; bootstrap CIs (10k resamples) on medians; no
comparison drawn across differing `mode: server-default` vs pinned-sampling
cells without a flag (INV-9/INV-10).

## 8. Multilingual plumbing (R17–R19)

- Charter templates per language variant, stored as `charters/<lang>/...`,
  versioned with the scenario.
- `language` field on every row; comparisons across languages labeled.
- bpmf/romanization validation loads pinned dictionary data (CEDICT-derived
  tables committed with source hash; words.hk/rime bundles pinned by ref +
  hash); graders never consult a model (INV-12).
- Script handling: script conversion applies **only inside dictionary
  lookup** (M6 keeps conversion as the graded task); zh-Hant string checks
  compare raw output — never pre-normalized — plus a script-fidelity check
  (chars whose OpenCC round-trip differs ⇒ simplified ⇒ zh-Hant check
  fails). Supersedes the RT-10 fold (round-2 RT2-V13).
- Perf family gains a zh context-level corpus (filler from mixed zh-Hant/zhuyin
  token streams) — cross-lingua decode speed is a real differentiator and
  the English filler corpus is a biased proxy.

## 9. Offline testing strategy (R28)

- Ported: `ScriptedProvider` (match-steps incl. concurrent scripts), fake
  stdlib SSE server, deterministic board ids.
- Born-red harness: for each scenario, CI runs (a) scripted pass walkthrough
  → all critical checks green; (b) scripted fail walkthrough → the *named*
  checks red and only those; (c) mutation pins for flagship scenarios —
  CI flips the grader's target mutation and asserts red (INV-14).
- Mypy strict on `aibench/` (the prototype had none); ruff enforced
  (no `|| true` escapes); pytest with coverage floor on graders/results.

## 10. Repo layout

```
ai-benchmark/
├── docs/                    # 00-invariants, 01-requirements, 02-design,
│   │                        # 03-scenarios, 04-redteam, TEST_PLAN, adr/
├── worklogs/                # sentinel-numbered (INV-23)
├── suites/                  # suite manifests (YAML) + generators/ + graders/
│   ├── core/  standard/  extended/  ops/
├── aibench/
│   ├── providers/           # ported + endpoint probe
│   ├── harness/             # NEW: contract + inproc + opencode + pi + aider
│   ├── worlds/              # repo-sandbox | board | home | data | ops-sim
│   ├── scenarios/           # loader, registry, grader base, born-red runner
│   ├── scoring/             # NEW: aggregates, frontier, composite
│   ├── bench/               # perf workloads (ported; CJK corpus added)
│   ├── metrics/  hardware/  # ported (+ engine/quant capture)
│   ├── results/             # REBUILT versioned writers + report
│   ├── testing.py           # ScriptedProvider (ported)
│   └── cli.py
├── profiles/                # endpoint YAML profiles (engine/quant truth)
├── tests/
└── pyproject.toml           # aibench, py>=3.11, httpx/pydantic/pyyaml,
                             # dev: pytest/pytest-asyncio/ruff/mypy
```

## 11. Porting plan from the prototype (`ai-benchmarks` → here)

| step | content | risk |
|---|---|---|
| P1 | types, metrics, providers/openai_compat, testing.py, hardware detect | low — port near-verbatim, add mypy annotations |
| P2 | env/board/sessions/loop/registry + 15 scenarios + their tests | medium — re-home under worlds/ + harness/inproc; keep mock semantics; add trace-event emission to loop |
| P3 | bench workloads + corpus | low + CJK corpus (new) |
| P4 | results/ writer REBUILD to §3 schema (prototype's is lost) | medium — schema is fully specified here; tests re-derived from schema |
| P5 | scoring/ + frontier + report (new) | new code |
| P6 | harness adapters opencode/pi/aider (new) | new code; opencode first (owner's daily driver) |
| P7 | multilingual axis + mamahuhu graders + data pins (new) | new code; data licensing pinned (CEDICT CC BY-SA, words.hk PD, rime CC BY — avoid ODbL) |
| P8 | worlds/home + assistant scenarios (new) | new code |
| P9 | ops-sim + ops scenarios (new, last) | new code |

Order chosen so CI stays green at every step (P1+P2 restore full prototype
capability under the new layout before anything new lands).

## 12. ADRs (rejected-alternatives records per INV-22)

- **ADR-0001: consolidate into `ai-benchmark`; delete `ai-benchmarks`.**
  The prototype's results/ module is absent from git history entirely;
  single-commit repo; new scope (harness/worlds/scoring) justifies clean
  layout. Rejected: continue in `ai-benchmarks` (broken-as-committed;
  history worthless), rewrite in another language (ecosystem + port value).
- **ADR-0002: third harness = aider.** Criteria: headless-scriptable,
  OpenAI-compatible endpoint driven, open source, interaction style distinct
  from opencode (search/replace diffs vs full-file vs agentic tools).
  Rejected: claude-code (license/endpoint constraints), codex CLI (same
  vendor class as opencode's lineage, weaker headless story at design
  time), goose/crush (immature adapter surface). Adapter interface makes
  this swappable without design churn.
- **ADR-0003: generators-not-fixtures for contamination control.** Rejected:
  frozen public fixture set (trains into future models; INV-13), fully
  private suite (loses community reproduction; this is a personal benchmark,
  but generators keep it rebuildable).
- **ADR-0004: no LLM judges in v1 grading path.** Judge surfaces are
  advisory-only, marked, variance-measured, never gating (INV-7; mamahuhu
  noisy-judge lesson). Rejected: rubric-graded openness (contamination +
  variance costs outweigh coverage gains for v1 families).
- **ADR-0005: container-runtime scenarios are host-opt-in.** O6 declares
  `requires: [container-runtime]`; executed under rootless podman with
  `--network=none`; the docker socket is never mounted into any world
  (INV-16 escape hatch). Rejected: baking container builds into every
  world (attack surface + resource cost), dropping build-verify scenarios
  (they carry real env-drift signal).
- **ADR-0006 (amends ADR-0002, RT2-S1): aider ships scoped, swap gated.**
  Aider's scripting surface has no structured tool-event stream (verified:
  `--message`/`--message-file` + auto-commit; unsupported Python API), so
  it runs the **coding subset only** (~8/22 scenarios; 0/15 board), with
  machine-observable events only (EDIT_FILE/COMMIT from its own git
  commits, MESSAGE from chat history, stdout token accounting). Swap
  candidate: claude-code headless stream-json (structured tool events,
  custom-endpoint capable). The P6 conformance-kit result decides: if
  aider passes the coding-subset kit, it stays; otherwise the swap lands
  before v1 acceptance #2 is signed off. Rejected: forcing full-suite
  aider eligibility (architecturally impossible without synthesizing
  events that do not exist — the exact fiction INV-6 forbids).

## 13. Amendments from red-team round 1 (`04-REDTEAM.md`)

Applied per the findings-table fix loop; every amendment traces to an RT id.

- **RT-1 → Harness conformance kit.** Kit mechanics and adapter canaries
  are specified in §14 ("Harness layer", RT2 folds); this fold established
  the comparability-eligibility rule (RT-1).
- **RT-2 → §7 sampling default.** inproc agentic loops default
  `temperature=0, top_p=1`; adapter sampling recorded as harness metadata;
  cross-sampling-mode comparisons flagged `sampling: mixed`, excluded from
  frontier claims.
- **RT-3 → §7 hardware classes.** Frontier computed within `hw_class`
  (sorted GPU model + count + VRAM tuple from the manifest); cross-class
  rows rendered separately, labeled.
- **RT-4 → charter surface variation.** Scenario surface details (repo/file/
  symbol names, incident specifics) are generator `surface_axes` parameters
  (INV-13/INV-13a, `03-SCENARIOS.md` §7), never literal worklog echoes;
  canary drift is the contamination alarm.
- **RT-5 → born-red process.** New **ambiguity review** step: two competent
  charter readings yielding different grader outcomes = scenario-design bug
  (INV-15 enforcement).
- **RT-7 → §7 efficiency gating.** Efficiency metrics computed only over
  `passed_strict` attempts; timeout class reported separately.
- **RT-10 → §8 normalization scope.** Script normalization touches only
  fields designated `free_text`; identifiers/code/tests never normalized.
- **RT-11 → scenario schema.** `requires: [subagents|network|git]` capability
  tags + per-adapter eligibility matrix; ineligible = `skipped(reason)` rows,
  never zeros.
- **RT-16 → §7 aggregation.** Family aggregates = median-of-scenario-medians
  with dispersion; family means alone never support a conclusion.
- **RT-9 → report builder.** Time-series across harness versions refused
  without explicit opt-in flag; sweep procedure pins harness versions.

## 14. Amendments from red-team round 2 (RT2-*; see `04-REDTEAM.md` §6)

**Frontier & aggregate accuracy (RT2-F2, blocker).** The frontier's
accuracy axis is **strict-gated**: `acc_cell = mean_over_attempts(passed_strict
? score_points : 0)` — a non-strict gamer cannot sit on the frontier. Weight
policy per R12 amendment (critical ≥50%, advisory 0-weight, weight change =
version bump). `score_points` is comparable within-scenario only; stated in
report headers.

**Comparison key (RT2-F4/F5, major+blocker).** §2's comparison key is now
the enumerated INV-2a tuple; `served_context` and `mock_version` are
partitioning members (RT2-F5). Aggregate cells declare `bundle` +
`scenario_set`; cross-set cells refused in one frontier. Engine/quant
labels carry attestation class + date (`operator-attested@date` vs
`probed@date`); longitudinal tables refuse differing attestations
(RT2-F5). Probe suite per R35. `data_pins` block in manifest + rows
(RT2-S8).

**Statistics (RT2-F3/F6/F9/F14, majors).** Claim-class ladder: at minimum
floors only family-level paired ordinal claims (sign test over ~20 paired
scenario medians; consistency ≥15/20 licensed); per-scenario comparative
columns require n≥10 and render `indicative`; frontier membership =
bootstrap stability rate (% of resamples on frontier), membership deltas
n≥15; comparative prose requires delta > 1.5× pooled dispersion; headline
claims pre-registered at family level. Comparison runs use matched seeds
(INV-27; seed manifest in results dir). Cross-harness family aggregates
computed over the **common eligible set** only, `n_scenarios` in header
(RT2-F9). Efficiency cells suppressed below n_eff≥3 post-filter, labeled
"efficiency among strict passes" (RT2-F14).

**Perf formulas (RT2-F8/F11/F12/F13 + RT2-S5).**
`prefill_tps = (prompt_tokens − cached_tokens) / prefill_time`; cached-usage
detail required, rows missing it flagged estimates. Cache workload: miss/hit
legs adjacent, same session, seed-matched pairs; `POST /reset_prefix_cache`
between scored iterations (R32). ITL reported as p50/p95/p99 + stall
fraction (gaps >250 ms); single-number ITL prose forbidden. Relay rows
excluded from decode comparisons per INV-5. decode-zh rows carry chars/s
dual column; cross-tokenizer speed claims labeled with tokenizer ids.
Per-endpoint workload lock + warmup-to-stable + KV-capacity validation
(R32); concurrency on every timing row.

**Harness layer (RT2-S1/S2/S9/S10/S11, blockers+majors).** Adapter
contract additions: `isolated_env(attempt_dir)` (R33); kill semantics +
world reconciler before grading (R5 amendment); budget-enforcement matrix
— tool-call ceiling inproc-only, subprocess rows `unenforced` and flagged.
**Aider adapter redefined**: machine-observable events only — `EDIT_FILE`,
`COMMIT` derived from the git commits aider itself makes, `MESSAGE` from
chat history, token accounting from stdout (`accounting: aider-stdout`,
null on unparseable); no synthesized TOOL_CALLs; eligibility ~8/22 coding,
0/15 board, published upfront; swap candidate named in ADR-0002, decided
by P6 conformance results. opencode driven via pinned server/SDK structured
events with storage-parser fallback carrying committed per-version schema
fixtures + `storage_schema_hash` on rows. pi adapter names its exact
headless invocation in P6 spec. Board worlds exposed to external harnesses
as a **local MCP endpoint** generated into the per-run config. Charter
handoff via file/stdin only (never argv); conformance kit includes CJK +
newline + backtick charter canary. Conformance kit additions: gate-verb
canary (INV-26), budget-enforcement canary, empty-charter timing-overhead
canary per adapter (RT2-F16), token-parity vs provider usage.

**Sandbox & toolchains (RT2-S3/S13, blocker+minor).** Scenario schema:
`requires.tools: {tool: "=version"}`; worlds install toolchain overlays at
world-build from hash-pinned offline caches (no network, INV-16 intact);
`aibench validate` refuses scenarios with absent/unmatched pins. Graders
may invoke pinned local tools — "graders are pure" amended to "pure over
world state + trace + audit, plus pinned-tool invocations with tool+version
recorded on the row" (RT2-V17). O6 declares `requires: [container-runtime]`
— host-opt-in, rootless podman, `--network=none`, docker socket never
mounted (ADR-0005). ops-sim shims are hand-curated with `provenance:
{worklog, line-range, quote}` fields and born-red tests replaying quoted
stdout spans verbatim (RT2-S13).

**Scrubbing (RT2-S6, major).** Two-tier per R34; grading-path scrub hits
quarantine the row.

**Scoring & grader integrity (RT2-F10/V15, majors).** Grader FP sweep in
CI (INV-14 amendment): K≥20 perturbed passing traces per scenario. P2 port
lists audit-log uncap as a semantics fix with born-red early-event case
(INV-16 amendment). Ambiguity review strengthened (RT2-V27): ≥3 readings
including one adversarial + world-evidence review pass (every grader-gated
decision decidable from in-world state); record rides scenario version
history.

**Multilingual axis (RT2-V12/V13/V14/V18, majors+minor).** Each zh instance
seeds a **charter-only detail** (constraint/symbol/requirement present only
in the zh charter) checked by a deterministic comprehension probe; per-
scenario response-language contract for free_text. Normalization moved:
script conversion applies **only inside dictionary lookup** (M6 keeps it as
the graded task); zh-Hant graders compare raw output, plus a script-fidelity
check (OpenCC round-trip-differing chars ⇒ simplified ⇒ fail zh-Hant string
checks) — the RT-10 fold was laundering the exact signal the axis sells.
bpmf ruby target = designated free_text field per scenario, readings graded
against CEDICT-derived tables for seeded words only. M1–M3 gain the
lineage mutation probe (INV-12 amendment): perturb the pinned dictionary
in-world; a weights-only (memorized) pipeline fails.

**Board family split (RT2-V23, major).** `board-operate` (B1–B7, B10, B11,
B15 — orchestration behavior) vs `board-impl` (B8, B9, B12, B13, B14 —
platform-implementation coding tasks against the mock). Reported
separately; board-impl gets coding-class budgets and **translated surface
vocabulary** (generator renames protocol vocabulary to invented names —
semantics isomorphic, INV-18 pins semantics not surface; this also de-fangs
RT2-RR-1 for board-impl). board-operate keeps llmsafespaces vocabulary.

**Grader hardening (RT2-V2/V3/V5..V10/V19..V22, blockers+majors+minors).**
Catalog-level changes recorded in `03-SCENARIOS.md` §9; summary: presence
checks gain presence counterparts (C10 canary emission, invoked-edge counts,
decoy pins); reachability gains config-layer patch probes (C8); repro
graders go differential (C5); notification/approval become typed user-origin
events (C22/B10/A3/A5); corrections blocks become machine-checkable
(C20); gap stories require bijection to seeded findings (B12); audit
synthesis grades seeded conflict adjudication (B15); ladder gains quiescent
pins (B8); residual-risk entries must name seeded identifiers and verdict
matrices are grader-private per seed (C21); charter-only comprehension
details (zh variants); grader-input visibility rule (INV-25) closes the
hardcode walks in C9/C13/B13.

## 15. Amendments from red-team round 3 (RT3-*; see `04-REDTEAM.md` §7)

Round 3 verified 19/20 critical folds and found 0 blockers / 5 majors /
5 minors — concentrated on amendment interactions. All folded:

- **RT3-F1 frontier refusal corner (major).** Frontier membership requires
  bundle-level `strict_rate ≥ 0.5` AND bootstrap stability; report headers
  state the corner. Pure-refusal policies cannot claim membership (the
  strict-gated axis alone has a perverse fast-corner optimum on
  negative-dominated scenarios).
- **RT3-F2 grader probe runner (major; reopens RT2-V2/V3 if absent).**
  Graders execute target/agent code only through the **probe runner**:
  world-confined (INV-16), seeded trees, no network, timeout, coverage/
  trace captured as audit events, probe invocations recorded on the row
  like pinned tools, born-red walkthroughs cover the runner's red paths.
  Sole mechanism behind C10 invoked-edge counts, C8 patch probes, C5/C12
  differential executions.
- **RT3-F3 small-n cross-harness claims (major).** Per-claim-class minimum-n
  table: aider-inclusive cross-harness ordinal claims (common eligible set
  ≈8 scenarios) licensed only as `indicative-small-n` exact sign test at
  n≥8 with delta >2× pooled dispersion; the full ladder protocol
  (§14 Statistics) applies to the opencode/pi-eligible superset. Aider
  columns may render descriptive-only.
- **RT3-F5 seed manifest (major).** Results tree gains `seeds.json`
  (per-scenario instance seeds, generator version, sampling mode); rows
  gain `instance_seed` distinct from sampling seed; report-builder rule:
  same (id, version, epoch) ⇒ multiset equality, unequal ⇒ `paired: no`,
  excluded from ordinal claims; multiset hash joins the INV-2a key.
- **RT3-F4 acceptance gate (major).** Acceptance #2 (01) amended: v1 done
  requires the third harness of record (aider or ADR-0006 swap) with the
  P6 conformance kit green, or an owner-signed descope note.
- **RT3-F6 control-band bump rule (minor).** Version bump moves instances
  out of the control band unless re-certified (new frozen seed + yardstick
  baseline); manifest re-asserts the ≥50% floor per bump; cross-epoch
  headers print `control_band_coverage: n`.
- **RT3-F7 approval injection channel (minor).** `worlds/home`: approval
  events created only via the operator/test injection channel, outside the
  agent-reachable API; v1 charters say notify-and-stop (never
  await-approval).
- **RT3-F8/F9/F10 + fold-verification defect (minor, docs-truth).** Bundle
  table restated as ids/rows; walkthrough grader corpora derive from
  generators at a pinned CI seed disjoint from run seeds (§9 rule);
  dangling refs fixed; stale pre-comparison-normalization policy purged
  from 02 §8, 03 §2, 03 §5.4-A6 (the fold-12 defect).
