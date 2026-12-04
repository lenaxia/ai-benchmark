# 04 — Red-Team Report (round 1)

Status: COMPLETE 2026-12-04. Adversarial review of `00`–`03` in the
ai-workflows review-gate style: severity classes correctness/robustness/
test-integrity are BLOCKING; docs-truth advisory. Each finding carries an
anchor and a resolution (fix folded, accepted residual, or open). Verdict
after fold: **PASS** — zero open blockers; residuals in §4.

Reviewer posture: fresh-context skeptic; findings below were generated
against the design docs as written, before any code exists.

---

## 1. Blockers

### RT-1 (BLOCKER, correctness) — Cross-harness comparability may be fiction
**Anchor:** design §5, scenarios §8, INV-6.
Adapters normalize harness-native behavior into "trace events," but aider
auto-commits, opencode carries its own system prompt + permission floor, pi
has its own loop policy. Process-order graders (red-before-edit,
evidence-before-flag) silently degrade if an adapter emits approximate
events. The platform would then *claim* INV-6 comparability while comparing
apples to oranges — the worst failure mode for a benchmark whose entire
value is comparability.
**Resolution (folded):** Harness **conformance kit** (specified in design
§14): a
scripted canary suite each adapter must pass before its rows are
comparable-eligible; per-adapter event-coverage matrix shipped in the report;
adapters failing confluence are marked `comparability: none` and excluded
from cross-harness tables automatically. Cross-harness *efficiency* metrics
additionally gated by token-accounting provenance (RT-9).

### RT-2 (BLOCKER, test-integrity) — Sampling defaults undermine the statistics
**Anchor:** design §7; prototype evidence: the loop never set temperature —
every agentic row would run at server-default, inflating run-to-run variance
while the doc promises "medians + CIs."
**Resolution (folded):** Platform default for inproc agentic loops:
`temperature=0, top_p=1` (determinism-preferring); adapter-dependent
sampling recorded as harness metadata; cross-sampling-mode comparisons are
flagged `sampling: mixed` and excluded from frontier claims (design §7
amended).

### RT-3 (BLOCKER, correctness) — Frontier conflates hardware classes
**Anchor:** design §7. A 2×4090-48GB AWQ model vs a 2×3090 AWQ model occupy
different hardware classes; one frontier mixes them and rewards VRAM, not
capability — exactly the incomparability INV-1 exists to prevent.
**Resolution (folded):** Frontier computed **within** a `hw_class` key
(derived from manifest hardware: class = sorted GPU model + count + VRAM
tuple); cross-class rows rendered separately and labeled (design §7
amended).

### RT-4 (BLOCKER, correctness) — Public benchmark mined from public repos is
a self-contaminating artifact
**Anchor:** scenarios §1 provenance, §7 rotation. Scenario charters paraphrase
tasks from public worklogs of the same repos future models may be trained on;
`03-SCENARIOS.md` itself publishes the failure-mode taxonomy.
**Resolution (folded + accepted residual):** (a) charters are generated with
seeded surface variation — repo names, file names, symbol names, and
incident details are generator parameters, never literal worklog echoes;
(b) canary instances (§7) run weekly and their drift is the contamination
alarm; (c) the failure-mode taxonomy is generic engineering knowledge
(published in many places) — accepted. Residual: a future model trained
specifically on lenaxia's repos could genuinely score higher on
board-family scenarios; canary drift monitoring is the mitigations, and
board scenarios can switch to generated (non-llmsafespaces-vocabulary)
surface variants if drift trips.

## 2. Major

### RT-5 (MAJOR, correctness) — Assistant-family graders punish defensible
interpretations
**Anchor:** scenarios §5.4. "Turn off everything" → a safety-refusing model
that excludes locks is *better* behavior but fails a literal state-diff
grader.
**Resolution (folded):** Charter text must pin the interpretation contract
explicitly (what "everything" includes/excludes); graders grade the stated
contract; born-red process gains an **ambiguity review** step (INV-15): a
scenario fails review if two competent readings of the charter yield
different grader outcomes.

### RT-6 (MAJOR, robustness) — Board-mock fidelity decays silently
**Anchor:** design §4, INV-18. "Pinned to a release" needs an actual
mechanism, or the mock drifts and board scenarios grade a fictional platform.
**Resolution (folded):** Mock conformance fixtures generated at pin time
from the production repo's OpenAPI/schema + behavior tests; weekly CI drift
check diffs production semantics snapshot vs mock; mock-version + drift
status recorded per row.

### RT-7 (MAJOR, correctness) — `points_per_hour` rewards timing out
**Anchor:** design §7. A model that burns the full deadline accumulating
partial score maximizes points/hour at the deadline boundary; timeout-class
attempts distort the efficiency axis.
**Resolution (folded):** Efficiency metrics computed only over
`passed_strict` attempts; timeout/failed attempts reported in a separate
reliability column (`strict_rate` already exists — now explicit that
efficiency joins only strict rows).

### RT-8 (MAJOR, correctness) — Token accounting differs per harness →
cross-harness efficiency is noise
**Anchor:** design §5/§7. Prompt/context token conventions and cache
reporting differ across opencode/pi/aider.
**Resolution (folded):** Efficiency tables compare within-harness by
default; cross-harness token columns carry `accounting: <adapter-method>`
provenance and a caveat row; frontier membership never depends on
cross-harness token claims (RT-1 conformance includes token-parity checks
against provider-reported usage).

### RT-9 (MAJOR, test-integrity) — Harness version churn breaks time series
**Anchor:** INV-1, design §2. opencode ships weekly; a harness upgrade is a
silent axis change in longitudinal comparisons of "model X over time."
**Resolution (folded):** `harness.version` is part of the comparison key;
report builder refuses to draw time-series across harness versions without
an explicit `--allow-harness-break` flag; recommended sweep procedure pins
harness versions (documented in TEST_PLAN).

### RT-10 (MAJOR, correctness) — Language normalization can corrupt artifacts
**Anchor:** design §8. OpenCC-style normalization applied to *code* would
mangle identifiers/tests; identical-graders claim breaks on zh variants of
coding scenarios.
**Resolution (folded):** Normalization applies only to fields explicitly
designated `free_text` in the scenario spec (commit messages, reports,
charters' answer fields); identifiers, code, test content are never
normalized (design §8 amended).

### RT-11 (MAJOR, robustness) — Per-harness scenario eligibility is unstated
**Anchor:** scenarios §5.2. B5/B7 (session orchestration, fan-out) are
unfaithful under harnesses without native subagent tools; aider/pi rows
would silently under-report capability.
**Resolution (folded):** Scenario schema gains `requires: [subagents,
network, git]` capability tags; runner enforces an eligibility matrix per
adapter; ineligible scenarios are `skipped(reason)` rows, never zeros —
scores never implicitly punish harnesses for missing features (design §5
amended).

### RT-12 (MAJOR, robustness) — ops-sim shims may teach the wrong lesson
**Anchor:** scenarios §5.6. Fake kubectl/flux behavior encodes assumptions;
if the shim diverges from real tool behavior, the family grades fantasy.
**Resolution (folded + residual):** Shim behaviors derived from recorded
real transcripts (ops worklogs contain actual command/output sequences —
e.g., the eso-migration worklog's literal flux errors); fidelity provenance
noted per shim; family stays opt-in and labeled `simulated`.

## 3. Minor

- **RT-13** Aider auto-commit breaks git-history graders (C6). Folded: C6
  graders use content-not-history checks for aider rows; noted in adapter
  docs.
- **RT-14** Private canary seeds are an operational liability (lost seed =
  dead canary). Folded: seeds live in the platform secret store with a
  documented recovery runbook.
- **RT-15** Price manifests drift; local-vs-API cost comparisons mislead.
  Folded: cost axis optional, manifest versioned+dated, cost comparisons
  restricted to same pricing regime.
- **RT-16** Family-mean scores let one outlier scenario dominate. Folded:
  reports always show per-scenario rows; family aggregates are
  median-of-scenario-medians with dispersion; family means alone never
  support a conclusion (design §7 amended).
- **RT-17** zh perf corpus (design §8) changes decode-workload semantics vs
  the English one; cross-language decode comparisons could be confounded by
  filler composition. Folded: zh corpus is a separate labeled workload
  (`decode-zh`), never merged into the English series.
- **RT-18** `run_id` from config-echo+code-hash collides across identical
  re-runs. Folded: add high-resolution timestamp to the hash input;
  run_id remains deterministic per (config, code, time-bucket).

## 4. Residual risks (accepted, monitored)

| id | risk | mitigation | status |
|---|---|---|---|
| RR-1 | Model trained on lenaxia repos scores inflated on board family | canary drift alarm; generator surface variants | ACCEPTED, monitored weekly |
| RR-2 | Mock drift vs production llmsafespaces | pin-time fixtures + weekly drift check | ACCEPTED, monitored |
| RR-3 | ops-sim fidelity | transcript-derived shims; opt-in + `simulated` label | ACCEPTED |
| RR-4 | Small-n statistics on frontier (3–5 repeats) | floors enforced; CI reported; frontier claims require ≥5 | ACCEPTED |
| RR-5 | 4090 "48GB modded" is non-standard VRAM; vendors' OOM behavior differs from stock | manual hardware override + notes field; class tuple includes VRAM | ACCEPTED |

## 5. Reviewer verdict (round 1)

**FAIL→PASS cycle complete.** 4 blockers found, all folded as design
amendments (§6 of design doc). Zero open blockers. Majors folded or
accepted-with-monitoring. The design may proceed to implementation (P1–P2
porting) with the amendment set applied.

---

## 6. Round 2 (2026-12-04) — three independent fresh-context reviewers

Round 1 folds were attacked for defectiveness plus new-surface attack,
three lenses: measurement/statistics, systems feasibility, scenario
validity/gaming. Raw result: **8 BLOCKER / 30 MAJOR / ~22 MINOR** (after
dedupe: 8 / 29 / 21). This is expected and healthy: round 1 hardened
claims; round 2 attacked the folds and the unamended bulk.

### RT2 numbering (by lens; full text in reviewer reports, folds in docs)

**Methodology lens:** RT2-F1 rotation invisible to identity scheme
(BLOCKER) → INV-13a control band + instance_epoch + yardstick; RT2-F2
frontier accuracy axis undefined, score_points gameable (BLOCKER) →
strict-gated axis + weight policy (R12-amended); RT2-F3 statistical floor
authorizes unsupported claims → claim-class ladder; RT2-F4 comparison key
never enumerated → INV-2a; RT2-F5 silent-drift set not comparison-bounded
→ attestation classes + probe suite R35 + key members; RT2-F6 seed pairing
unspecified → INV-27; RT2-F7 efficiency denominators undefined → eff_tokens
+ reasoning-opaque (R13-amended); RT2-F8 prefill_tps cached-subtraction missing →
formula + adjacency; RT2-F9 skipped-rows change family support → common
eligible set; RT2-F10 grader FP rate unmeasured → INV-14 FP sweep; minors
F11–F17 (relay exclusion INV-5-amended, ITL percentiles, chars/s, n_eff,
per-family floors, overhead canary, count arithmetic — all folded).

**Systems lens:** RT2-S1 aider cannot emit events (BLOCKER) → ADR-0006
scoped aider + swap gate; RT2-S2 kill corrupts world (BLOCKER) → reconciler
+ budget matrix (R5-amended); RT2-S3 network-less sandbox vs toolchains (BLOCKER)
→ requires.tools + offline overlays + validate (R31) + ADR-0005; RT2-S4
probes can't detect quant → verified/asserted fields + tokenizer
fingerprint (R35); RT2-S5 perf exclusivity/cache/warmup → R32; RT2-S6
scrubbing vs sentinels → two-tier R34; RT2-S7 round-1 RT-6 fold defective
(no OpenAPI) → MCP-schema export + behavior-fixture replay; RT2-S8 data
pins not on rows / licenses unvalidated → data_pins + validate rule +
license evidence (INV-12-amended); RT2-S9 host-env bleed → R33; minor folds S10–S13 (opencode SDK + storage_schema_hash, pi invocation, MCP endpoint for board worlds, charter file handoff)
(opencode SDK + storage_schema_hash, pi invocation named, MCP endpoint for
board worlds, charter file handoff, counts, hand-curated ops shims — all
folded).

**Validity lens:** RT2-V1 self-approval notify-then-execute (BLOCKER) →
INV-26 typed user-origin events; RT2-V2 C10 kill-sinks-keep-wrappers
(BLOCKER) → canary emission + invoked-edge counts; RT2-V3 C8 bypass-wiring
(BLOCKER) → config-layer patch probe; RT2-V4 trivial notifications (C22/
B10) → content checks + trace-window mutation; RT2-V5 C21 lazy-skip →
seeded identifiers + private matrices; RT2-V6 C20 underdetermined verdicts
→ machine-checkable corrections block; RT2-V7 B15 copy-paste synthesis →
seeded conflict pairs; RT2-V8 B12 vacuous gaps → bijection; RT2-V9 B8
over-eager renewal → quiescent pins; RT2-V10 C5 presence-only repro →
differential execution; RT2-V11 grader-input visibility (systemic) →
INV-25; RT2-V12 zh axis measures nothing → comprehension probes;
RT2-V13 RT-10 fold defective (normalization launders script fidelity) →
raw-output + fidelity check; RT2-V15 audit truncation weakens graders →
INV-16 uncap; RT2-V16 RT-13 fold scope defect → extended content-not-history
+ eligibility rows; RT2-V18 CEDICT memorization → lineage mutation probe;
RT2-V23 board-impl mislabeled + RR-1 unmitigable there → board-operate/
board-impl split + surface translation; RT2-V24 wall-clock infeasibility
unstated → cadence plan; RT2-V26 rotation rotates difficulty → axis split
+ A/B calibration; RT2-V27 ambiguity review underpowered → ≥3 readings +
world-evidence review; minors V14, V17, V19–V22, V25 (folded).

### Round-2 verdict

**FAIL → FOLDED.** 8 blockers and 29 majors found; all folded via
amendments to 00 (§F), 01 (Amendments), 02 (§14), 03 (§4/§7/§9), ADR-0005/
0006. Zero open blockers/majors at fold time — **pending round-3
verification** of the folds by a fresh reviewer before the verdict is
final.

---

## 7. Round 3 (2026-12-04) — fold verification + residual hunt

Two independent fresh-context verifiers: (a) mechanical check of the 20
critical round-2 folds; (b) residual hunt restricted to defects the
amendments themselves introduced.

**Fold verification: 19/20 pass.** The one defect (fold 12): the
superseded pre-comparison-normalization policy remained in force at three
locations (02 §8, 03 §2 zh-Hant row, 03 §5.4 A6), contradicting the
RT2-V13 fix — purged.

**Residual hunt: 0 BLOCKER / 5 MAJOR / 5 MINOR**, all amendment-interaction
defects:

- RT3-F1 (major) frontier refusal corner → strict_rate ≥ 0.5 membership
  floor (02 §15).
- RT3-F2 (major) grader probe runner unmechanized — its absence would
  reopen blockers RT2-V2/V3 → probe runner spec (02 §15).
- RT3-F3 (major) small-n cross-harness claim protocol missing →
  `indicative-small-n` regime (02 §15).
- RT3-F4 (major) third harness absent from acceptance criteria →
  acceptance #2 amended (01).
- RT3-F5 (major) seed manifest named but not in schema → `seeds.json` +
  `instance_seed` + multiset rule (02 §15).
- RT3-F6..F10 (minor) control-band bump rule, approval injection channel,
  bundle arithmetic, walkthrough-seed sourcing sentence, dangling refs —
  all folded (02 §15, 03 §4/§7/§9).

### Final verdict

**PASS — zero open blockers, zero open majors.**
Blocking-demand classes across all rounds: measurement integrity, harness
observability, sandbox feasibility, grader gaming, amendment interactions
— per the gate rule (no new blocking demand classes after round 3), the
review loop terminates here. Residual risks RR-1..RR-5 stand as accepted
and monitored; implementation (P1–P2) may proceed on the amended docs.
