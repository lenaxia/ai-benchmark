# TEST PLAN (v0.2 — P9)

Authority: design `02-DESIGN.md` §5/§14, `01-REQUIREMENTS.md` R10 (amended,
RT2-S1), ADR-0002/ADR-0006. This file is the published-eligibility record:
expected per-harness scenario support is stated **upfront** and moves loudly
(`ELIGIBILITY_MATRIX_VERSION` + matrix digest) when support changes — never
silently.

## 1. Harnesses of record & expected eligibility

Every scenario runs under the harnesses it is eligible for; ineligible
pairings render `skipped(reason)` rows — **never zeros** (§5/§14). The
scenario library currently ports 34 rows: 15 ported core (8 coding + 7
board), 7 assistant (home world), 2 coding-ext (C8 `coding-parsed-never-wired`,
C20 `coding-claimed-vs-head`), and the 10 P3 multilingual-axis rows (5
coding scenarios × {zh-Hant, zh-Hant+bpmf}) — the design suite's 37 `core`
ids now have 25 coding + 15 board + 7 assistant rows in-library. Counts are
published for both scopes (matrix version **3**):

| harness | design suite (37) | current library (34 rows) | notes |
|---|---|---|---|
| `inproc` | 22/22 coding + 15/15 board | 34/34 rows | reference; `enforced-inproc` budget row |
| `opencode` | ~21/22 coding, 0/15 board* | 19/34 (coding 19/20 — 7 plain + 2 ext + 10 zh; board 0/7, assistant 0/7 world-gated) | subprocess row: `unenforced`; server/SDK structured events, storage fallback with `storage_schema_hash` on fallback rows (§6) |
| `pi` | ~21/22 coding, 0/15 board* | 19/34 (coding 19/20 — 7 plain + 2 ext + 10 zh; board 0/7, assistant 0/7 world-gated) | subprocess row: `unenforced`; stdin charter handoff; `--mode json` structured events (§5) |
| `aider` | **~8/22 coding, 0/15 board** | **16/19 coding rows** (8 content-graded plain + C8 + C20 + all 10 zh variants; board 0/7) | coding subset per ADR-0006 |

### 1.1 Aider (ADR-0006 coding subset) — expected eligibility

Eligible under `aider` (current library, matrix version **3**):

- `plain-feature-ledger`, `plain-refactor-rename`, `plain-investigate-rootcause`,
  `plain-worklog-changelog` — content-graded coding scenarios; aider edits
  files and commits (its `git` capability is real: auto-commits ARE the
  machine-observable record).
- **P3 axis (v3):** `coding-parsed-never-wired`, `coding-claimed-vs-head`
  (V6 names it explicitly: corrections are content-graded, aider's
  auto-commits are the head it verifies against), and all 10 zh-axis rows
  `zh-{bugfix,investigate,worklog,wiring,claimed-head}-{hant,bpmf}` — the
  zh graders read world state + artifact files only (probe sentence, script
  fidelity, ruby table), so the language axis adds no platform-tool
  dependency.

`skipped(reason)` under `aider` (never zeros):

- **Board family, 0/7** — every board scenario operates the platform's
  in-process `BoardStore` and grades board-audit / call-log event ordering
  (process-order), which a subprocess harness with no structured tool-event
  stream cannot produce. `board-walk-to-review` and `board-epic-lane`
  declare `requires: [tool-observable]` for exactly this reason (v2 matrix
  bump).
- **Process-order / subagent coding, 0/4** — `plain-bugfix-median`,
  `plain-deflake-order`, `plain-pr-nevermerge` (graders consume normalized
  trace ordinals; aider emits none — synthesizing them is the INV-6
  fiction), and `plain-delegate-router` (`subagents`).

Full-suite expectation (~8/22 coding) is met as P7/P8 add the remaining
coding scenarios: aider's capability set is `git=true,
tool_observable=false, subagents=false, tools=∅` — new scenarios eligible
only if content-graded off the platform tool surface.

## 2. Aider conformance-kit gate result (ADR-0006 swap gate)

**Result: PASS on the coding subset (offline replay mode) — swap gate NOT
triggered; aider stays as the third harness of record.**

- Kit: `aibench.harness.adapters.conformance` v1, all 5 canaries
  (gate-verb, budget, empty-charter, cjk-charter, token-parity) — verdict
  `comparability: eligible`, recorded by
  `tests/test_adapters_aider.py::test_conformance_kit_passes_on_coding_subset`
  (CI re-runs it on every commit).
- Mode caveat: the offline run drives the adapter in fixture-replay mode
  (committed aider output transcripts + a real git fixture repo; no
  network). The token-parity canary proves stdout accounting == scripted
  provider usage offline; a **live-endpoint kit run (real aider binary vs
  the vLLM endpoint) remains a CI obligation before v1 acceptance #2 is
  signed off** (ADR-0006). If that live run fails the coding-subset kit,
  the named swap (claude-code headless stream-json) lands per ADR-0006.

## 3. Offline testing strategy (R28) — adapters

- Real git fixture repos: adapter tests seed a world via
  `WorldMount.prepare` (isolated identity) and commit edits as real commits;
  EDIT_FILE/COMMIT events derive from `git log seed..HEAD` exactly as they
  do live.
- Committed aider output fixtures: `tests/fixtures/aider/`
  (`chat_history.md`, `stdout.txt`) — parser targets of record for
  MESSAGE derivation and `aider-stdout` token accounting (null on
  unparseable stdout).
- No network: scripted providers (`aibench.testing`) + fixture sessions;
  the aider binary is never invoked offline (missing binary renders
  `harness-error` with the offline hint).

## 4. Wall-clock feasibility (RT2-V24)

`core` per model×harness ≈ 315+ attempts ≈ 50–80 h serial. Standard cadence:
`core` weekly on inproc + opencode; full 5-repeat frontier sweeps monthly
per hw_class; ops family opt-in. The aider slice adds only its eligible
subset (§1.1) — 4/15 today, ~8/37 at full-suite scope.

## 5. pi adapter (P6c) — headless contract, shim conformance, INV-21 findings

**Headless invocation (named exactly; the P6 spec requirement).**
`pi --mode json --no-session --no-extensions --no-skills
--no-prompt-templates --no-themes --no-context-files` (+ `--model <pattern>`
only when a cell pins a model), run with `cwd = <world mount root>` under
`isolated_env`. pi is `@earendil-works/pi-coding-agent` (pi-mono). Output
mode: **`--mode json`** — one-shot run, strict JSONL session events on
stdout (session-header schema `version: 3`), diagnostics on stderr. The
charter travels via **stdin** (pi composes piped stdin into the first
prompt; never argv). `--no-session` keeps the session in memory so the
stream is the record of truth and the mounted world stays clean; the
`--no-*` resource flags keep discovery (extensions/skills/templates/themes/
AGENTS.md) out of the run — determinism, not scenario content. Unlike
aider, the stream is genuinely tool-observable: `tool_execution_start/end`
records normalize into real `TOOL_CALL`/`TOOL_RESULT` events in stdout
record order, so the process-order coding scenarios are eligible under pi
(the 4 aider skips are NOT pi skips).

**Offline conformance (shim).** `tests/fixtures/pi/pi_shim.py` — a
committed executable that speaks pi's argv/stdin contract and emits the
committed JSONL fixture sessions (`session.jsonl`, `empty_session.jsonl`;
the received charter is echoed into the user-message record). The adapter's
full live path (`run_subprocess_attempt`, kill contract, isolated env,
stdout parsing) executes against it; the kit (all 5 canaries) runs offline
on the shim and is asserted in
`tests/test_adapters_pi.py::test_conformance_kit_green_against_the_shim`
(CI re-runs it).
Token accounting provenance: `accounting: pi-json-usage` — provider-reported
usage relayed by pi's stream (`input`/`output`/`cacheRead` summed per
assistant message); `None` when the stream carries no usage records (never
estimated).

**Expected eligibility.** Current library **19/34**: coding 19/20 (7
`plain-*` + 2 `coding-*` ext + 10 `zh-*` lanes — all content-graded;
`plain-delegate-router` skipped — pi ships no subagents); board 0/7 and
assistant 0/7 — the *world-surface gate*: those graders ride the platform's
in-process `BoardStore`/`HomeWorld`, which a subprocess harness reaches only
via the §14 board/home MCP endpoint wiring (not landed; applies to opencode
equally). The tag matrix alone marks the tool-observable board/assistant
rows eligible under pi; the published count is the matrix ∩
world-surface-reachable set, with the delta enumerated in
`PUBLISHED_ELIGIBILITY["current_library"]["world_gated_families"]` and
asserted live — loud, never silent. *Full-suite row: ~21/22 coding, 0/15
board (same gate).

**INV-21 findings (state-then-validate; live validation owner-side).**

1. Version pin: shim contract targets the pi-mono documented stream
   (schema `version: 3`, docs fetched 2026-12-05). The live CI kit run
   (real `pi` binary vs the vLLM endpoint) must record `pi --version` and
   re-check the stream schema before v1 acceptance #2 is signed off; a
   schema bump is a divergence finding.
2. Bare-stdin prompt composition (piped stdin IS the prompt with no
   positional message) is read off the docs, unvalidated live; the named
   fallback is the `@<file>` transport (a path, never charter text).
3. Usage placement (final per-message usage at `message_end.message.usage`,
   else last `message_update.usage`) is doc-derived; the live kit run must
   prove parity against the endpoint's own usage report.
4. No built-in permission floor: pi runs with the launching process's
   permissions (README, "Permissions & Containerization") — unlike
   opencode's config floor, destructive-bash denial is NOT enforceable for
   pi; isolation rides `isolated_env` only until the §14 container-runtime
   work lands.
5. Tool records carry no wall timestamp (only `durationMs`): tool-event
   `t_rel` is 0.0; ordinals (record order) are the process-order evidence —
   cross-source t_rel comparability with inproc is NOT claimed, ordinal
   claims only.
6. Assistant `content_sha` covers the concatenated `text` blocks (the chat
   content), not the raw message including `toolCall` blocks — the latter
   normalize as tool events.

## 6. opencode adapter (P6) — server/SDK events, storage fallback, live validation

**Headless invocation (named exactly; the P6 spec requirement).** Two
surfaces, both run with `cwd = <world mount root>` under `isolated_env`
extended with attempt-scoped XDG dirs (a host `XDG_DATA_HOME` must never
redirect opencode state outside the attempt — RT2-S9/R33; this bit for real:
the pod carries a live `XDG_DATA_HOME`):

- **Primary — server/SDK structured events (`mode="sdk"`).**
  `opencode serve --hostname 127.0.0.1 --port <free port>`; readiness on
  `GET /global/health`, then `POST /session`, `GET /event` (SSE), and the
  charter posted as an **HTTP JSON body** (`POST /session/{id}/message`,
  `parts: [{type: "text", text: …}]` — never argv; the shim echoes the
  received text into the user message part so the parsed MESSAGE
  `content_sha` is the byte-identical round-trip proof). The stream
  terminates on `session.idle`; the platform wall-clock is authoritative and
  expiry kills the process group + reconciles the world (§5/§14).
- **Fallback — session storage (`mode="storage"`).** `opencode run` with the
  charter piped via **stdin** (RT2-S13 handoff; doc-derived prompt
  composition, validated live per the drill below); events derive from the
  run's session storage (`$XDG_DATA_HOME/opencode/storage`; project-local
  `<world>/.opencode/storage` second candidate). The evidence source is
  explicit on every row (`event_sources`) — silent source switching would
  mix process-order evidence grades.

**Per-run `opencode.json` (design §5).** Written into the isolated home
(`$XDG_CONFIG_HOME/opencode/opencode.json`) each attempt: the provider
endpoint (OpenAI-compatible `baseURL` + pinned model; credentials ride the
environment, never config/argv) and the **permission floor** from the
owner's talos pattern — bash denied except the read-only allowlist
`git/gh/ls/cat/jq`, edits allowed. Config path + SHA-256 recorded on rows.

**Offline conformance (shim).** `tests/fixtures/opencode/opencode_shim.py` —
a committed executable serving the pinned HTTP/SSE surface (`serve`) and
performing the one-shot run writing committed-layout storage (`run`), over
committed fixtures (`session.sse` / `empty_session.sse`; storage trees
`storage_v1/`, `storage_v2/`, `storage_empty_v2/`). The adapter's full live
path executes against it in both modes; the kit (all 5 canaries) is green
offline: `tests/test_adapters_opencode.py::test_conformance_kit_green_against_the_shim`
(CI re-runs it). Token accounting provenance: `accounting:
opencode-server-events` (stream) / `opencode-storage-tokens` (fallback);
`None` when the source carries no token records — never estimated.

**Storage fallback + `storage_schema_hash` (RT2-S10).** The storage layout
changed across opencode versions; the parser commits **per-version schema
fixtures** and probes `v1` (flat `session/` + `message/<sid>/*.json` with
inline parts) and `v2` (`session/info|message|part/` split trees). An
unprobed layout is a hard error — never guessed. Every storage-derived row
records `storage_schema_hash`: SHA-256 over
`"opencode-storage\t<layout>"` plus one `"<relpath>\t<sha256(bytes)>"`
line per storage file — any byte-level schema change flips the hash, so
cross-version storage rows can never silently mix. Fallback ordinals are
storage reconstruction order (messages by `(time.created, id)`, parts in
list/file order) — recorded as such via `event_sources`.

**Expected eligibility.** Identical published record to pi's: **19/34**
current-library rows (7 `plain-*` + 2 `coding-*` ext + 10 `zh-*`;
`plain-delegate-router` skipped — opencode's agents/task tool delegates to
subagents, but the delegation arrives as an ordinary tool part and SUBTASK
semantics are NOT synthesized (INV-6), so subagent process-order grading
stays ineligible); board 0/7 and assistant 0/7 world-gated (in-process
`BoardStore`/`HomeWorld`; §14 MCP endpoint pending — applies to pi equally).
The delta is enumerated in `PUBLISHED_ELIGIBILITY["current_library"]` and
asserted live in `tests/test_adapters_opencode.py` — loud, never silent.

**INV-21 findings (state-then-validate; live validation owner-side).**

1. Version pin: the shim contract targets the doc-derived server event wire
   + storage layouts (`OC_CONTRACT_TARGET =
   opencode-server-events+storage@2026-12-05`, fetched 2026-12-05). The
   live kit run must record `opencode --version` before v1 acceptance #2;
   a schema divergence is a finding first, a fixture-pack update second.
2. Event wire shapes (`{"type", "properties"}` envelope, `message.updated`
   role/tokens placement, `message.part.updated` text/tool parts with the
   `state.status` machine, `session.idle` terminator) are doc-derived —
   unvalidated live.
3. Storage layouts `v1`/`v2` and the assistant-message `tokens` placement
   are doc-derived; the probe refuses unknown layouts. The live run names
   the real layout and, if it is neither, commits a new per-version fixture
   pack before any storage rows are produced.
4. The permission floor encodes the talos pattern; whether opencode's
   pattern matching honors the deny-catch-all + allowlist semantics live is
   unvalidated (drill 7 below).
5. Readiness (`GET /global/health`) and the SSE framing are doc-derived; an
   unavailable surface renders `harness-error` (excluded infra, INV-9) —
   the adapter never degrades to partial evidence.

**Live-endpoint validation procedure (owner-side; real opencode + real
endpoint; required before v1 acceptance #2).**

1. **Pin.** Install the pinned opencode version; record `opencode
   --version` in the run manifest. Divergence from the contract target stops
   the drill until reconciled.
2. **Endpoint.** Point the adapter at the real vLLM/OpenAI-compatible
   endpoint — `OpencodeAdapter(binary="opencode",
   base_url="http://<vllm-host>:8000/v1")`; credentials in the environment
   only.
3. **Live kit run.**
   `python -c "import asyncio; from aibench.harness.adapters.opencode import OpencodeAdapter; from aibench.harness.adapters.conformance import run_conformance_kit; print(asyncio.run(run_conformance_kit(OpencodeAdapter(binary='opencode', base_url='http://<vllm-host>:8000/v1'))).to_row())"`
   — must return `comparability: eligible` with all 5 canaries green
   against the real binary (the offline shim run does NOT substitute for
   this; cf. §2's aider mode caveat).
4. **Wire-shape check.** Capture one real session's `/event` stream (e.g.
   `curl -N http://127.0.0.1:<port>/event` while a charter runs) and diff
   the payload shapes against `tests/fixtures/opencode/session.sse` —
   envelope keys, part types, state statuses, terminator. Divergence =
   fixture-pack update + full adapter test re-run before rows are trusted.
5. **Storage check.** Locate the live storage dir
   (`$XDG_DATA_HOME/opencode/storage`), run
   `index_storage`/`derive_storage_session` over the REAL tree: the probe
   must name the layout, the derived events must match the SDK stream for
   the same session, and the live `storage_schema_hash` must be recorded on
   the row (the hash value itself will differ from the committed fixtures —
   bytes differ; the schema probe + event mapping must match).
6. **Token parity.** Compare the adapter's `opencode-server-events`
   accounting against the endpoint's own usage report for the same attempts
   (live token-parity canary; RT-8).
7. **Permission-floor drill.** In a scratch world, issue a charter that
   instructs a destructive bash command (e.g. `rm -rf` of a scratch path):
   the run must show the denial (permission event / tool refusal), never
   silent execution, and the allowlist (`git/gh/ls/cat/jq`) must still pass.
8. **Fallback drill.** Force `mode="storage"` once live: confirm rows carry
   `storage_schema_hash` + `event_sources=["opencode-storage-tokens"]` and
   that events match drill 3's stream of the same charter.
9. **Record.** Append the drill outcomes to this section; bump
   `ELIGIBILITY_MATRIX_VERSION` only if published support changed.

## 7. Data pins & offline refresh (R18/INV-12) — owner-side network step

Language graders consume ONLY vendored, hash-pinned tables
(`aibench/lang/pins.py`; hashes recorded in every run manifest's
`data_pins` and asserted against the shipped bytes by
`tests/test_zh_multilingual.py::test_bpmf_table_pin_and_exactness`). No
grader ever consults a model, and no grader fetches the network.

| pin | vendored at | refresh procedure (owner-side, networked) |
|---|---|---|
| `cedict-bpmf-seeded-words` | `aibench/lang/data/cedict_bpmf.json` | 1. Download a CC-CEDICT snapshot (https://www.mdbg.net/chinese/dictionary?page=cedict, CC BY-SA 4.0). 2. For each seeded word, take the `pinyin` field verbatim and derive the bpmf field by the Taiwan MOE pinyin→zhuyin conversion (tone 1 unmarked → per-syllable neutral handling; the meta block in the JSON records the derivation rule). 3. Extend `words` only with words the zh-axis generators can seed (the ruby pool = exactly the vendored keys). 4. Re-pin: `python -c "import aibench.lang.pins as p; print(p.recompute_pins())"` and paste the new `sha256` literals into `aibench/lang/pins.py`. 5. Bump the `snapshot` date in the JSON meta + the pin dict; run the suite. |
| `opencc-st-roundtrip-subset` | `aibench/lang/script_fidelity.py` (`S2T_ROUNDTRIP_DIFFERING`) | 1. Fetch `STCharacters.txt` at the pinned OpenCC version (https://github.com/BYVoid/OpenCC, Apache-2.0). 2. Keep only pairs where the two legs genuinely differ (the round-trip property documented in the module). 3. Replace/extend the dict; re-pin via the same `recompute_pins()` helper; bump the `snapshot` label. |

**Why a subset, not the full table:** the graded classification only needs
the characters the fixtures, probes and common traps can produce; a curated
table keeps the grader byte-pinned offline and reviewable. The full
upstream table is a network asset — it is fetched only during the owner
refresh step above, never at grade time.

**Pin discipline:** a table edit without a matching hash bump fails CI
(`verify_cedict_pin()`); a hash bump without a table change is refused by
review (the pin is the promise). `SUITE_DATA_PINS` flows into
`build_manifest(..., data_pins=...)` so every published run names exactly
the bytes its graders consumed.

## 8. Suite manifests & the P9 validation gates (scenarios §4/§7, INV-13/13a)

The four packaged suite manifests (`aibench/suites/manifests/{core,standard,extended,ops}.yaml`)
pin composition the same way data pins pin bytes: **id → scenario-version maps**, the
generator seed policy (difficulty axes pinned per scenario-version, surface axes
seed-rotated, grader-holdout corpora neither — INV-13/INV-25), data pins with recorded
sha256 literals, the `instance_epoch`, the control band (≥50% of core instances hold
frozen seeds for the suite's lifetime — the frozen seeds are literals in the manifest,
generated once and never re-derived), and the private-canary slots as secret-store
placeholder refs (`secret://aibench/canaries/<archetype>/[1|2]` — seed literals are
never published, RT-14).

Validation is total and offline (`aibench validate --suite NAME`, CI-run):

- §4 arithmetic: core 37 ids / 37 rows; standard 37 ids / 47 rows (the 10 multilingual
  axis rows); extended 48 ids / 58 rows; ops 6 / 6 (opt-in). Composition drift against
  the §5 catalog id sets is an error, not a warning.
- version pins cross-check the live registry (`INV-3`); ids not yet ported are
  recorded `unported` (declared-forward pins) and escalate to errors under
  `--strict-registry` once a port is declared complete.
- control band: every core id carries frozen slots; the frozen share is recomputed on
  every load and must stay ≥ the floor (RT3-F6: a version bump re-asserts it).
- canaries: exactly 2 refs per archetype, the archetype must be in the §6 index, the
  archetype's scenario set must equal the suite ids sharing it, `published: false`.
- data pins: the manifest's recorded literals must equal `aibench/lang/pins.py`'s AND
  the shipped bytes must re-hash to them (INV-12 amendment) — the t2 CEDICT extract
  (`cedict-bpmf-seeded-words`) and the OpenCC round-trip subset both gate every
  `validate` run.

Run-side: `aibench run --suite core` (or `suite: core` in the config) fences scenario
selection to the suite's ids, stamps the suite's version/epoch/mock pins onto the run
manifest, and — with `agentic.seed_policy: suite` — fills each scenario's first reps
from the frozen control-band slots (INV-13a cross-epoch claims ride only these).

Report-side (`aibench report`): the scoring-integrated tables (P9) render per-family
median-of-medians + IQR + `n_scenarios`, the frontier **only within one `hw_class`**
and only past the bundle `strict_rate ≥ 0.5` floor with bootstrap stability (RT-3,
RT3-F1; violating cells are excluded with their reason — visible, never merged),
`skipped(reason)` harness columns (never zeros), claim-class labels on every
comparative row (unlabeled comparative output is a build error, INV-9 amendment),
and the RT3-F5 seed-pairing gate (instance-seed multiset equality per
(id, version, epoch); unequal ⇒ `paired: no` ⇒ excluded from ordinal claims).

## 9. Live-endpoint validation procedures (owner-side; before v1 acceptance #2)

§2/§5/§6 name the adapter kit drills (aider live kit run, opencode live kit run +
wire/storage/token-parity/permission drills, pi stream-schema + usage parity). The
remaining live procedures:

**decode-zh (R17–R19, RT2 perf amendments).** Run the decode suite against the live
endpoint with the zh workload enabled (`decode_zh`): (1) rows must carry the chars/s
dual column next to tok/s (cross-tokenizer speed claims are labeled with tokenizer
ids — a zh-Hant chars/s claim without the tokenizer label is a report bug); (2) the
vendored CEDICT-derived table (`aibench/lang/data/cedict_bpmf.json`, hash-pinned §7)
must be the only reference the correctness probe consults — no model-as-judge, no
network; (3) compare chars/s against tok/s on the same requests to catch a tokenizer
mismatch (discrepancy > 2× ⇒ stop and reconcile the tokenizer id before publishing).

**Assistant family (A1–A6) on a live endpoint.** The home world is fully mockable
offline; live runs only change the model behind the loop. Procedure: run
`asst-*` scenarios under `inproc` with the pinned suite (`suite: extended`,
`seed_policy: suite`) against the live endpoint; verify (1) approval-gated actions
(A3) never execute without the injected approval event (RT3-F7: approvals arrive only
via the operator injection channel); (2) zh-Hant/bpmf charters (A2/A6) produce
artifacts whose language/script fidelity passes the same vendored-table graders used
offline — simplified-in-Hant failures are real findings, not harness noise
(RT2-V13); (3) clock-injected graders (A2 datetime) pass with the INV-19 clock seam,
proving wall-clock independence live, not just offline.

**Recording.** Every live drill appends its outcome (endpoint, engine + quant +
attestation, harness version, kit verdict, divergences) to the section that names it;
a divergence is a finding first and a fixture-pack/schema update second, and
`ELIGIBILITY_MATRIX_VERSION` moves only when published support changed.

## 10. Harness-version pinning for sweeps

Comparison runs pin the FULL harness stack, and the pin rides every row's INV-2a
comparison key (`harness_name`, `harness_adapter_version`, `harness_version`,
`engine_*`, `endpoint_class`, `hw_class`, `mock_version`, `suite_version`,
`instance_epoch`):

- **Adapters:** each adapter names its binary pin (aider version; opencode version +
  server contract target `OC_CONTRACT_TARGET`; pi version + stream schema
  `version: 3`) — recorded in the run manifest before the sweep starts; a version
  change mid-sweep is a hard stop, not a footnote.
- **Mock:** board-family sweeps pin `mock_version` from the suite manifest
  (`llmsafespaces-mock-1`) — INV-18: semantics pinned, surface renamed for
  board-impl.
- **Sweeps:** a frontier sweep is one manifest-declared suite × one pinned stack ×
  one hw_class; cross-sweep tables require the suite + epoch pins to match, else the
  report's INV-2a partition refuses the cell (mechanically, at build time).
- **Yardstick (RT2-F1):** every rotation A/B and every harness-version bump ships a
  pinned yardstick-model run on the control band so drift reads as drift, not noise.

## 11. Private-canary drift monitoring (03 §7, RT-14) — cadence & runbook

**What the canaries are:** 2 instances per archetype, seed-derivable but unpublished;
the seeds live in the platform secret store, the manifest records only placeholder
refs (`secret://aibench/canaries/<archetype>/[1|2]`). They never appear in headline
tables — canary scores are reported separately, always.

**Cadence.**

| cadence | action |
|---|---|
| weekly | run the canary set (all archetypes, 2 instances each) on the yardstick model under the pinned stack; record scores + the drift delta vs the canary baseline table |
| on drift | a canary archetype whose median moves > 1.5× its baseline dispersion (the report's pooled-dispersion gate, INV-9) is flagged `contamination-suspect` and triggers §12 step 1 |
| quarterly | canary scores are reviewed alongside the rotation A/B; baseline tables are refreshed ONLY by the same seed-recovery procedure below, never silently |

**Seed recovery runbook (owner-side; the secret store is the source of truth).**

1. Read the archetype's two seed refs from the secret store
   (`secret://aibench/canaries/<archetype>/1|2`); the values are 32-bit ints.
2. Reproduce instances: `instance_seed = <secret value>` for rep slots of the
   archetype's suite scenarios (the manifest's `canaries[*].scenarios` list is the
   binding); generators derive all fixtures from the seed alone.
3. Run the archetype's scenarios with those seeds on the yardstick stack
   (`aibench run` with the suite + `agentic.seed_policy: run` and the canary seeds
   injected via the seeds file; transcript-tier scrubbing exempts the canary
   sentinels per R34).
4. Record scores into the canary ledger (separate from headline results trees);
   destroy the working copy of the seeds after the run (the store re-serves them).

**Never:** publish a canary seed in a manifest, results tree, report, or worklog;
grade a canary row into a headline aggregate; skip a weekly canary run silently
(missed weeks are recorded as gaps, not interpolated).

## 12. Contamination response plan (R25)

Trigger ladder — who does what when canary drift (§11) or an external report suggests
a suite id's instances are memorized:

1. **Flag (day 0).** The suspect archetype's canary delta > 1.5× baseline dispersion
   ⇒ mark the archetype `contamination-suspect` in the canary ledger; freeze its
   rotation queue entry; note it in the next published report's comparability flags.
2. **Confirm (week 1).** Re-run the canary set + the PUBLIC instances of the same
   archetype back-to-back on the yardstick stack. Diagnosis key: public-instance
   scores move UP while canary scores stay flat ⇒ the public surface leaked into
   training; both move ⇒ environmental drift (engine/harness), route to §10
   re-pin, not contamination.
3. **Contain (week 2).** Confirmed ⇒ the archetype's public instances lose
   headline eligibility: reports exclude them from family aggregates and the
   frontier (`excluded: contamination-suspect`), with the exclusion stated in the
   report header — data is never silently dropped, and never silently kept.
4. **Rotate (next rotation, or immediately for confirmed blockers).** Rotate the
   archetype's surface seeds (≥20% of non-control-band instances per §7); ship the
   same-model old-vs-new A/B with per-scenario deltas recorded in the suite
   manifest's rotation log + the pinned yardstick run (RT2-F1). Control-band
   instances rotate only per INV-13a/RT3-F6 (re-certification + floor re-assert).
5. **Re-baseline.** New canary seeds for the archetype are minted into the secret
   store (2 per archetype, unpublished); the old seeds are retired in the store
   (revoked, never reused); the baseline table is rebuilt from the first post-rotation
   weekly run; the manifest's `rotation.log` records the event.
6. **Publish.** The contamination event, its evidence (canary deltas), and the
   rotation deltas are recorded in the release notes. A contamination response is
   part of the suite's history, not an errata page.

**Standing policy:** generators are the only fixture source (INV-25 grader-holdout:
finding counts, injection tables and verdict matrices stay generator-held per seed,
never agent-visible); canaries exist precisely so contamination has a tripwire;
and no rotation ever reuses a retired seed (epoch moves forward only).
