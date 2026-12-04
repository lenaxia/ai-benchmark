# Harness port review evidence — tsk-punctual-papaya-invokes

Reviewer claim: e21960ed-1cbd-4c43-a724-9cc44a11e2fa @ in_review, 2026-12-04
(session leisure-sequoia-picnics). Verification-only pass on the salvaged
port of `ai-benchmarks/aibench/agentic/{context,loop,registry}.py` +
`agentic/tools/*` → `ai-benchmark/aibench/harness/`, plus the new
trace-event/sampling capability. Nothing pushed to remote.

## Salvage gap: Step.retry_wait_s — CLOSED (verified live)

`aibench/testing.py` Step now carries `retry_wait_s: float = 0.0`
(aibench/testing.py:35) and `ScriptedProvider.chat` threads it into the
response (aibench/testing.py:102; `ChatResponse.retry_wait_s` at
aibench/types.py:111). The loop extends the run deadline by the infra
wait on the injected clock (aibench/harness/loop.py:163-165 — ported from
prototype loop.py:99-101, with a deliberate `deadline is not None` guard so
deadline-less runs never fabricate a deadline). Offline/deterministic.

```
$ python3 -m pytest tests/test_agentic_loop.py -q
14 passed
$ python3 -m pytest tests/test_sessions.py -q
7 passed
$ python3 -m pytest tests/ -q
106 passed
```

## Criteria verification

### 1. Ported loop tests green; sessions tests green — MET
14/14 in tests/test_agentic_loop.py (ported prototype cases: tools+finish,
unknown-tool/bad-args recovery, max_turns, tool-call budget → `budget`,
deadline → `deadline`, provider error → infra `error`+retry_wait extension,
subtask delegation w/ depth-1 call log, board error JSON surfacing,
safespace toolset; plus new trace/sampling cases). Sessions suite 7/7.
Full repo suite 106/106 — no regression from the testing.py change.

### 2. TraceEvent unit tests — MET
tests/test_agentic_loop.py::test_trace_events_normalized_stream (line 196):
- vocabulary restricted to {TOOL_CALL, TOOL_RESULT, MESSAGE, SUBTASK} ∪ h.*
- ordinal monotonicity: contiguous 1..n over the shared recorder
- args_sha: sha256 over the raw argument string (calls AND results), call_id joins them
- serializable round-trip: per-event `from_dict(to_dict()) == e`,
  recorder-level `TraceRecorder.from_dicts(to_dicts()) == events`,
  `json.dumps` of the serialized stream
tests/test_agentic_loop.py::test_subtask_trace_events_at_child_depth
(line 237): SUBTASK {phase: start,end} at depth==1, shared-stream ordinals
stay contiguous across depths.
Implementation: aibench/harness/trace.py (TraceEvent envelope
type/ordinal/t_rel/depth + fields; t_rel from the injected Clock, INV-19);
emission at aibench/harness/tools/base.py:72/105-114 (TOOL_CALL/TOOL_RESULT),
aibench/harness/loop.py:71-80 (MESSAGE), aibench/harness/loop.py:232-255
(SUBTASK), h.loop_start/h.sampling/h.turn/h.stop harness events.

### 3. Sampling default recorded, overrides recorded — MET
RT-2 (§14): default `temperature=0, top_p=1, mode=pinned`
(aibench/harness/sampling.py:18-34). Recorded per run as the `h.sampling`
trace event (loop.py:136) and sent explicit when pinned/custom
(loop.py:143-146).
- test_sampling_default_pinned_recorded_and_sent (line 262): exactly one
  h.sampling event `{temperature: 0.0, top_p: 1.0, mode: pinned}`;
  provider receives temperature=0.0, extra_body top_p=1.0.
- test_sampling_override_still_recorded (line 277): SamplingConfig(0.7,
  0.9, "custom") recorded verbatim and sent.
INV-10 satisfied: sampling is explicit/recorded either way; unknown modes
refuse at construction.

### 4. mypy strict clean on aibench/harness; ruff clean — MET
```
$ python3 -m mypy --strict aibench/harness
Success: no issues found in 9 source files
$ python3 -m ruff check aibench tests
All checks passed!
```

## Design-conformance spot checks

- §5 adapter contract: inproc loop is the reference adapter; budget
  taxonomy distinguishes tool-call ceiling (`budget`) from injected-clock
  deadline (`deadline`) via ctx.budget_exhausted_reason
  (aibench/harness/context.py:169-174); deadline compared against the
  world clock only, never time.time().
- Error taxonomy: stop_reason `error` is infra-only
  (`LoopResult.infra_failure`, loop.py:42-45); behavioral stops
  (max_turns/budget/deadline) never flagged infra — runner-level retry
  applies to infra per config.
- Per-turn metrics preserved incl. cached/reasoning tokens
  (loop.py:83-102): ttft_ms/total_ms/prompt/completion/cached/reasoning
  per turn, rolled up on RunMetrics.
- Toolsets keep plain/subtask/safespace structure
  (tools/plain.py, tools/subtask.py, tools/safespace.py; registry.build_registry).
- §5 notes STAGE_MOVE as board-worlds vocabulary — out of this story's
  scope (this row's criteria name the four types + h.*); board worlds
  carry their own audit path.
- RT3-F5 instance_seed is a results-layer concern; the harness's RT-2
  contribution (sampling mode recorded per run) is in place.

Verdict: approve.
