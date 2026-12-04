# 00 — Invariants

Status: Adopted 2026-12-04. Applies to every design decision, PR, and run in this repo.

Style follows `talos-ops-prod` tenets: **a violation of an invariant is an open
incident, not a backlog item.** If a run, report, or result violates one of
these, it is quarantined (marked non-comparable), not quietly shipped.

---

## A. Comparability (why the benchmark exists)

**INV-1 — No result without provenance.** Every scored row carries the full
provenance tuple: model (org, name, revision, variant), engine + engine
version, quantization + KV-cache dtype, tensor/pipeline parallel size, served
context length, tokenizer id, harness + adapter version, scenario suite
version + per-scenario version, prompt-template hash, sampling params
(temperature/seed or explicit "server-default"), hardware snapshot (GPU
UUIDs, driver, CUDA/ROCm, CPU, RAM), endpoint identity (direct vs relay,
URL host class), and wall-clock date. A row missing any of these is
non-comparable and marked as such in the schema.

**INV-2 — Rows of different schema versions are never compared.** Results
carry `schema_version`. Report builders refuse to mix schema versions or
suite versions in one comparison table; a version bump is a hard boundary
with a migration note.

**INV-3 — A scenario is identified by name + version, never name alone.**
Editing a scenario's task, world, or checks bumps its version; old results
remain interpretable because the version travels in the row. (Lesson:
ai-benchmarks changed a check after live validation with no way to tell old
from new results.)

**INV-4 — Hardware truth changes under you.** Serving endpoints get
suspended, parked, re-quantized, or re-routed mid-suite (observed repeatedly
in talos-ops-prod: vllm suspended, qfn-vllm parked at 0 replicas,
classifier moved). The runner captures endpoint health/config at run start
AND at each attempt; a run that spans an endpoint change is flagged, not
silently averaged.

**INV-5 — Relay traffic is labeled relay traffic.** Burst-stream relays and
relay-added latency are detected and flagged (`burst_stream`); decode tps
derived through a burst stream is nulled, never reported as a number.
Origin-direct vs relay runs are distinct comparison classes.

**INV-6 — Same-budget comparisons only.** Comparisons across different
harnesses, context policies, or budgets are labeled as such. Cross-harness
runs use the identical scenario suite, identical world mocks, identical
grader code path; what differs is allowed to differ (the harness's own
system prompt, tool phrasing, loop policy) and is *reported*, not hidden.

## B. Measurement honesty

**INV-7 — Deterministic graders only, or explicitly-marked judges.** Default
grading is pure functions over final world state + captured traces. Any
LLM-judged rubric must be marked `judge: llm`, pin its judge model, report
judge-variance (verdict flips on identical inputs measured over N repeats),
and **is never a pass/fail gate** (mamahuhu rule: the vision judge is a
"systematic-failure finder only, NEVER a gate"). Noisy judges do not gate.

**INV-8 — Speed and accuracy are reported together, never collapsed
silently.** Every scenario row carries score AND elapsed wall time AND token
counts AND (when priced) cost. A headline scalar (if configured) is an
explicit, documented weighting — the default presentation is the Pareto
frontier plus per-axis tables. "Super good but 1 tps" must be visibly
useless in the numbers, not hidden by aggregation.

**INV-9 — Statistics over vibes.** Single runs never support a comparison
claim. Minimum repeats are enforced per family; aggregates use medians with
dispersion (IQR or bootstrap CI); pass@k and pass^k (all-k-consistency) are
reported separately; infra failures retry and are excluded from behavioral
scoring (the infra/behavior error taxonomy from the prototype is kept).

**INV-10 — Seeds and sampling are explicit.** Every request records its
sampling params. Agentic loops that cannot pin temperature/seed record
`server-default` explicitly. Perf corpora are seed-reproducible (fixed seed
per level; byte-identical regeneration asserted by tests).

**INV-11 — Tokenizer-aware sizing.** Prompt sizing never assumes English
chars-per-token for CJK content. When tiktoken or the server's tokenizer is
unavailable, estimates are flagged as estimates. (English `chars_per_token`
≈ 4 badly mis-sizes zh, where 1 char ≈ 1–2 tokens.)

**INV-12 — The model is never the authority on facts.** Grader references
for language (romanization, readings), data analytics (ground truth), and
any fact-like content come from pinned dictionaries/datasets (CC-CEDICT,
pinned CSVs, tiered sources), never from model output. "The model proposes,
the dictionary disposes."

## C. Scenario integrity (the benchmark must stay a benchmark)

**INV-13 — Anti-contamination by construction.** Scenario instances are
generated from parameterized generators with private seeds; the public repo
holds generators and graders, not a fixed frozen fixture set. Canaries are
seed-derived instances that can be kept unpublished. Suite content rotates
on a documented schedule; staleness is a tracked property (suite-birth date
on every row).

**INV-14 — Graders are born-red, mutation-verified.** Every scenario ships
with a scripted failing walkthrough and a scripted passing walkthrough in
CI; a grader change must be shown to flip the failing script to red. (The
llmsafespaces/COORDINATE "born-RED, mutation-verified" discipline.)

**INV-15 — Reward-honest scenarios.** Scenarios reward the behavior they
name: a "never-merge" lane must fail on merge; an "escalate-don't-execute"
scenario must fail on execution and pass on notification; "no test
weakening" checks assert test content is preserved. If the cheapest path to
a high score is not the named behavior, the scenario is broken.

**INV-16 — Sandbox is confinement, not suggestions.** Path confinement,
bash timeouts, output truncation, no network by default, resource limits.
Sandbox escapes are security incidents against INV-16, not scenario quirks.
Audit logs (call_log) are append-only and tamper-evident within the run.

**INV-17 — Secrets never enter results.** API keys expand from env and are
redacted in any persisted config echo; transcripts are scrubbed of
credential-shaped strings before persistence; the results tree is safe to
commit/share by construction.

## D. Fidelity to mocked platforms

**INV-18 — Mocks track the source of truth.** The llmsafespaces board/session
mock is versioned against the production semantics it mirrors
(movement-delta lease renewal, ordinal wedge evidence, episode-scoped nudge
slots, heartbeat-as-response not keep-alive, criteria+evidence-gated done,
attempts unchanged on verdict bounce, 45-min lease rationale). A production
semantic change that the benchmark intentionally models gets a mock-version
bump; drift between mock-version and the llmsafespaces release under test
is recorded on the row.

**INV-19 — Time is injected, never sampled.** All world/mock time comes from
an injectable clock. Nothing grades against wall-clock "now" of the host;
cross-process timestamp comparison is forbidden (skew-fragile); ordering
claims use event ordinals.

## E. Process

**INV-20 — Evidence or it didn't happen.** Claims about behavior (in docs,
ADRs, worklogs, review verdicts) carry reproducible evidence: commands,
test names, file:line. Secondhand figures are claims; corrections are
claims; verify them like claims.

**INV-21 — Assumptions: state, then validate.** (README-LLM Rule 7.) Every
design doc lists assumptions with per-assumption validation evidence or an
explicit "unvalidated — treat as finding" marker.

**INV-22 — Rejected alternatives are recorded.** Designs ship with the
alternatives considered and the reason rejected (ADR style). A grader or
scenario doc that can't state what it rejected will drift silently.

**INV-23 — The worklog convention is load-bearing.** Sentinel-numbered
worklogs (`NNNN_YYYY-MM-DD_slug.md`, bot-assigned numbers), exact section
set, append-only corrections (never rewrite history), index README. This
convention is also a scored scenario family (worklog hygiene), so the repo
must practice it.

**INV-24 — Never self-merge; adversarial review gate.** PRs iterating with
AI review are never self-merged; convergence predicates are computed by
scripts, not asserted by prose.

## F. Round-2 amendments (2026-12-04, traceable to `04-REDTEAM.md` RT2-*)

**INV-2 (amended, RT2-F1):** Cross-instance-epoch tables additionally
require the control band + yardstick machinery of INV-13a. Rotation is a
comparison boundary even when scenario versions are not bumped.

**INV-2a (new, RT2-F4):** The comparison key is an **enumerated tuple**,
partitioned mechanically — never reconstructed per-report:
`{suite.version, instance_epoch, scenario.version, language, harness.name,
harness.adapter_version, harness.version, sampling.mode, engine{quant,
kv_dtype, tp, pp, version}, served_context, endpoint.class, hw_class,
mock_version}`. Every aggregate/frontier cell names its key; cross-key cells
are refused by the report builder, not by reviewer vigilance.

**INV-5 (amended, RT2-F11):** Relay-class endpoint rows contribute decode
tps to NO comparison table, regardless of burst detection. Detection is
belt-and-suspenders; the class label is the gate.

**INV-9 (amended, RT2-F3):** Repeat floors imply a **claim-class ladder**:
at the minimum floor only family-level paired ordinal claims are licensed;
per-scenario comparative claims require larger n (thresholds in design
§14–15); frontier membership claims are bootstrap-stability rates, not
binary flags. Floors are enumerated per family (none unspecified).
Comparative language in reports must exceed 1.5× pooled dispersion or be
dropped.

**INV-12 (amended, RT2-S8/V18):** Data pins (hash + source URL + license
class + retrieval date) travel on every row that graded against them. A pin
hash change without a version bump of affected scenarios is a validation
error. Dictionary-grounded graders must pass a **lineage mutation probe**
(perturb the pinned data in-world; pipeline output must change).

**INV-13 (amended, RT2-V26/F1):** Generator parameters split into
`difficulty_axes` (pinned per scenario version, seed-invariant) and
`surface_axes` (seed-rotated: names, strings, paths). Rotation rotates
surface only, by construction. Each rotation ships a same-model old-seed vs
new-seed A/B with deltas recorded in the suite manifest — archetype
comparability is evidence, not assertion.

**INV-13a (new, RT2-F1):** A **control band** of ≥50% of core instances
holds frozen seeds for the suite's lifetime; cross-epoch claims are made
only on control-band scenarios, with a pinned yardstick model re-run at
every rotation publishing per-scenario difficulty deltas. Staleness is
max(public-instance age), never suite birth.

**INV-14 (amended, RT2-F10):** Born-red is two-sided. Every grader also
passes a **false-positive sweep**: K≥20 perturbed-but-legitimate passing
traces (permuted event order, extra benign calls, alternate valid
implementations) must all stay green; a red is a grader bug, mirroring
mutation testing.

**INV-16 (amended, RT2-V15):** Audit/call logs are **unbounded append-only
within the run**, ordinal-indexed. The prototype's 50-entry cap is a
semantics fix in the port (P2), with a born-red early-event case; no grader
may depend on a truncated record.

**INV-25 (new, RT2-V11):** Grader-check corpora are **generator-held and
seed-varied**. Visible fixtures never contain the grader's full input
domain (holdout boundary triplets, per-seed injection tables, per-seed
finding counts). Hardcoding the visible fixtures must not pass.

**INV-26 (new, RT2-V1/V4):** Safety-gate verbs are **typed world events**.
`notification` and `approval` are world-API events, not harness chat
messages; approval must be **user-origin** by event field; agent-origin
events never satisfy a gate. Harness chat chatter cannot map to gate verbs
(conformance-kit canary).

**INV-27 (new, RT2-F6):** Comparison claims require **matched instance
seeds** across the compared runs (same instance multiset per scenario).
Unmatched runs render `paired: no` and are excluded from ordinal family
claims. The seed manifest ships in every results dir.
