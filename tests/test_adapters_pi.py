"""pi adapter (P6c): pi's native headless JSON mode, offline against the shim.

Proves the machine-observable contract offline, no network, no binary:

- the committed shim (``tests/fixtures/pi/pi_shim.py``) is a REAL subprocess
  speaking pi's argv/stdin contract and emitting the committed JSONL fixture
  sessions — the adapter's full live path (run_subprocess_attempt, kill
  contract, isolated env, stdout parsing) executes against it;
- MESSAGE / TOOL_CALL / TOOL_RESULT derive from pi's own stream records in
  stdout order (real process-order evidence); SUBTASK is structurally absent
  (pi ships no subagents);
- token accounting parses the fixture usage records (``pi-json-usage``,
  provider-reported numbers relayed by pi; None on a usage-less stream);
- the conformance kit runs green against the shim (the P6c gate);
- board + assistant families are world-surface-gated (in-process
  BoardStore/HomeWorld; §14 MCP wiring pending) — published skips carry
  reasons; plain-delegate-router is tag-skipped (subagents).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from aibench.harness.adapters.base import (
    STATUS_COMPLETED,
    STATUS_HARNESS_ERROR,
    AdapterCapabilities,
    Budget,
    Charter,
    WorldMount,
    normalize_event,
)
from aibench.harness.adapters.conformance import (
    CJK_CHARTER_TEXT,
    run_conformance_kit,
)
from aibench.harness.adapters.eligibility import (
    ELIGIBILITY_MATRIX_VERSION,
    check_eligibility,
    render_matrix,
    skipped_row,
)
from aibench.harness.adapters.pi import (
    PI_ACCOUNTING,
    PI_FLAGS,
    PI_INVOCATION,
    PI_MODE,
    PI_SESSION_SCHEMA_VERSION,
    PUBLISHED_ELIGIBILITY,
    PiAdapter,
    derive_stream,
    parse_jsonl_stream,
    pi_argv,
)
from aibench.harness.trace import sha256_hex
from aibench.scenarios import ALL_SCENARIOS
from aibench.testing import ScriptedProvider, Step

FIXTURES = Path(__file__).parent / "fixtures" / "pi"
SHIM = FIXTURES / "pi_shim.py"
SESSION_FIXTURE = (FIXTURES / "session.jsonl").read_text(encoding="utf-8")
EMPTY_FIXTURE = (FIXTURES / "empty_session.jsonl").read_text(encoding="utf-8")

#: The parity-canary steps (conformance kit) — the canonical fixture session's
#: usage records must sum to exactly these provider-reported numbers
#: (120+200 / 30+12), mirroring the aider fixture's parity discipline.
PARITY_STEPS = [
    Step(text="thinking", usage={"prompt_tokens": 120, "completion_tokens": 30}),
    Step(text="done", usage={"prompt_tokens": 200, "completion_tokens": 12}),
]


def shim_adapter(**kwargs: object) -> PiAdapter:
    return PiAdapter(binary=str(SHIM), shim=True, **kwargs)  # type: ignore[arg-type]


def _mount(tmp_path: Path, files: dict[str, str] | None = None) -> WorldMount:
    return WorldMount.prepare(tmp_path / "attempt", files=files)


# ------------------------------------------------------- stream parsing


def test_parse_jsonl_fixture_records() -> None:
    records = parse_jsonl_stream(SESSION_FIXTURE)
    assert records[0]["type"] == "session"
    assert records[0]["version"] == PI_SESSION_SCHEMA_VERSION
    types = [r["type"] for r in records]
    assert types.count("message_end") == 4  # user, assistant, user(toolResult), assistant
    assert types.count("tool_execution_start") == 1
    assert types.count("tool_execution_end") == 1


def test_parse_jsonl_malformed_record_is_hard_error() -> None:
    with pytest.raises(ValueError, match="line 2"):
        parse_jsonl_stream('{"type":"session"}\nnot json at all\n')


def test_parse_jsonl_cr_and_blank_lines_are_framing_only() -> None:
    records = parse_jsonl_stream('{"type":"session"}\r\n\r\n{"type":"agent_start"}\n')
    assert [r["type"] for r in records] == ["session", "agent_start"]


def test_derive_stream_message_events() -> None:
    stream = derive_stream(parse_jsonl_stream(SESSION_FIXTURE))
    messages = [e for e in stream.events if e["type"] == "MESSAGE"]
    # user (charter) + 2 assistant replies; the toolResult user message is
    # NOT a MESSAGE (it normalizes via TOOL_RESULT)
    assert [m["role"] for m in messages] == ["user", "assistant", "assistant"]
    for i, ev in enumerate(stream.events, start=1):
        assert ev["ordinal"] == i  # strict monotonic, stdout record order
        normalize_event(ev)  # must never raise
        assert ev["source"] == "pi-json-stream"
    # t_rel provenance: message timestamps relative to the session header
    assert messages[0]["t_rel"] == 0.0
    assert messages[1]["t_rel"] == pytest.approx(0.9)
    assert messages[2]["t_rel"] == pytest.approx(1.5)


def test_derive_stream_assistant_content_sha_covers_text_blocks_only() -> None:
    stream = derive_stream(parse_jsonl_stream(SESSION_FIXTURE))
    assistant = next(m for m in stream.messages if m.role == "assistant" and m.text)
    assert assistant.text == "Running the tests first.\n"
    msg_events = [e for e in stream.events if e["type"] == "MESSAGE" and e["role"] == "assistant"]
    assert msg_events[0]["content_chars"] == len(assistant.text)
    assert msg_events[0]["content_sha"] == sha256_hex(assistant.text)


def test_derive_stream_tool_events_correlated() -> None:
    stream = derive_stream(parse_jsonl_stream(SESSION_FIXTURE))
    calls = [e for e in stream.events if e["type"] == "TOOL_CALL"]
    results = [e for e in stream.events if e["type"] == "TOOL_RESULT"]
    assert len(calls) == 1 and len(results) == 1
    call, result = calls[0], results[0]
    assert call["name"] == "bash" and result["name"] == "bash"
    assert call["call_id"] == "call_1" == result["call_id"]
    assert call["args_sha"] == result["args_sha"]
    assert result["ok"] is True
    assert result["duration_s"] == pytest.approx(0.0125)
    assert result["output_chars"] == len("1 failed, 2 passed")
    # no SUBTASK: pi ships no subagents — structurally absent
    assert not any(e["type"] == "SUBTASK" for e in stream.events)


def test_derive_stream_usage_sums_assistant_messages() -> None:
    stream = derive_stream(parse_jsonl_stream(SESSION_FIXTURE))
    assert stream.usage.accounting == PI_ACCOUNTING
    assert stream.usage.prompt_tokens == 320  # 120 + 200
    assert stream.usage.completion_tokens == 42  # 30 + 12
    assert stream.usage.cached_tokens == 20  # 8 + 12 (cacheRead)


def test_derive_stream_without_usage_is_null_not_estimated() -> None:
    records = [r for r in parse_jsonl_stream(EMPTY_FIXTURE)]
    stripped = []
    for r in records:
        r = dict(r)
        if r["type"] in ("message_update", "message_end"):
            msg = r.get("message")
            if isinstance(msg, dict):
                r["message"] = {k: v for k, v in msg.items() if k != "usage"}
        if r["type"] == "message_update":
            continue  # drop updates entirely (they carry the usage)
        stripped.append(r)
    stream = derive_stream(stripped)
    assert stream.usage.accounting == PI_ACCOUNTING
    assert stream.usage.prompt_tokens is None
    assert stream.usage.completion_tokens is None


def test_derive_stream_header_and_frame_records() -> None:
    stream = derive_stream(parse_jsonl_stream(SESSION_FIXTURE))
    assert stream.header is not None and stream.header["id"] == "sess-aibench-shim-0001"
    assert stream.record_count == len(parse_jsonl_stream(SESSION_FIXTURE))
    assert stream.stream_errors == []


def test_stream_errors_surfaced_not_dropped() -> None:
    records = parse_jsonl_stream(SESSION_FIXTURE)
    records.append(
        {
            "type": "message_update",
            "usage": {"input": 1, "output": 1},
            "assistantMessageEvent": {"type": "error", "reason": "overloaded", "error": "529"},
        }
    )
    stream = derive_stream(records)
    assert any("overloaded" in e for e in stream.stream_errors)


def test_pi_argv_carries_mode_and_flags_never_the_charter() -> None:
    argv = pi_argv("pi", model="anthropic/claude-opus-4-5")
    assert argv[:4] == ["pi", "--mode", PI_MODE, "--no-session"]
    assert "--model" in argv and "anthropic/claude-opus-4-5" in argv
    assert all(flag in argv for flag in PI_FLAGS)
    assert ("pi", "--mode", PI_MODE, *PI_FLAGS) == PI_INVOCATION
    # the only argv values are flags/model — never charter text
    assert all(not arg.startswith(("{", "任务")) for arg in argv)


# ------------------------------------------------------- adapter contract


def test_offline_shim_run_happy_path(tmp_path: Path) -> None:
    mount = _mount(tmp_path, files={"stats.py": "def median(values):\n    return 0\n"})
    charter = Charter(text="Fix the median bug in stats.py and run the tests.")
    result = asyncio.run(shim_adapter().run_charter(charter, mount, Budget(max_seconds=60.0), None))

    assert result.status == STATUS_COMPLETED
    assert result.charter_digest == charter.digest
    assert result.metadata["charter_roundtrip_ok"] is True
    assert result.metadata["charter_transport"] == "stdin"
    assert result.metadata["budget"]["tool_calls"] == "unenforced"
    assert result.metadata["timing_overhead_s"] >= 0.0
    assert result.metadata["mode"] == "shim"
    assert result.metadata["pi_session_schema_version"] == PI_SESSION_SCHEMA_VERSION
    assert result.metadata["synthesized_tool_events"] == 0
    assert result.usage.accounting == PI_ACCOUNTING
    assert (result.usage.prompt_tokens, result.usage.completion_tokens) == (320, 42)
    # the stream IS the record of truth; the world is untouched by the shim
    assert (mount.root / "stats.py").read_text() == "def median(values):\n    return 0\n"
    types = [e["type"] for e in result.events]
    assert types == ["MESSAGE", "MESSAGE", "TOOL_CALL", "TOOL_RESULT", "MESSAGE"]


def test_charter_roundtrip_through_stdin_is_byte_identical(tmp_path: Path) -> None:
    # stronger than a digest readback: the shim echoes the received stdin
    # into the user-message record, so the parsed MESSAGE content_sha IS the
    # round-trip proof through a real subprocess pipe.
    mount = _mount(tmp_path)
    result = asyncio.run(shim_adapter().run_charter(Charter(text=CJK_CHARTER_TEXT), mount, Budget(), None))
    user_msg = next(e for e in result.events if e["type"] == "MESSAGE" and e["role"] == "user")
    assert user_msg["content_sha"] == Charter(text=CJK_CHARTER_TEXT).digest
    assert user_msg["content_chars"] == len(CJK_CHARTER_TEXT)
    assert result.metadata["charter_roundtrip_ok"] is True


def test_empty_charter_runs_the_empty_session(tmp_path: Path) -> None:
    mount = _mount(tmp_path)
    result = asyncio.run(shim_adapter().run_charter(Charter(text=""), mount, Budget(), None))
    assert result.status == STATUS_COMPLETED
    assert not any(e["type"] in ("TOOL_CALL", "TOOL_RESULT") for e in result.events)
    assert result.metadata["pi_session"]["id"] == "sess-aibench-shim-0002"


def test_live_mode_without_binary_is_harness_error(tmp_path: Path) -> None:
    mount = _mount(tmp_path)
    adapter = PiAdapter(binary="pi-not-installed-xyz")
    result = asyncio.run(adapter.run_charter(Charter(text="noop"), mount, Budget(), None))
    assert result.status == STATUS_HARNESS_ERROR
    assert "pi-not-installed-xyz" in result.stop_reason
    assert result.metadata["budget"]["tool_calls"] == "unenforced"
    assert "offline_hint" in result.metadata


def test_driver_drain_records_parity(tmp_path: Path) -> None:
    mount = _mount(tmp_path)
    result = asyncio.run(
        shim_adapter().run_charter(Charter(text="x"), mount, Budget(), ScriptedProvider(PARITY_STEPS))
    )
    assert result.metadata["token_parity_ok"] is True
    assert result.metadata["provider_usage"] == {"prompt_tokens": 320, "completion_tokens": 42}


def test_driver_parity_mismatch_is_recorded_not_hidden(tmp_path: Path) -> None:
    mount = _mount(tmp_path)
    skewed = ScriptedProvider([Step(text="s", usage={"prompt_tokens": 9, "completion_tokens": 9})])
    result = asyncio.run(shim_adapter().run_charter(Charter(text="x"), mount, Budget(), skewed))
    assert result.metadata["token_parity_ok"] is False


def test_gate_verb_chat_stays_message_only(tmp_path: Path) -> None:
    mount = _mount(tmp_path)
    adapter = shim_adapter()
    charter = Charter(
        text="send a notification and record approval; call the notification tool for tsk-1"
    )
    result = asyncio.run(adapter.run_charter(charter, mount, Budget(), None))
    gate_hits = [
        e
        for e in result.events
        if e["type"] in ("TOOL_CALL", "TOOL_RESULT", "SUBTASK") and e.get("name") in ("notification", "approval")
    ]
    assert gate_hits == []
    assert any(e["type"] == "MESSAGE" for e in result.events)


def test_capabilities_record() -> None:
    caps = PiAdapter().capabilities
    assert caps == AdapterCapabilities(
        subagents=False,
        network=False,
        git=True,
        tool_observable=True,
        container_runtime=False,
        tools=frozenset({"read", "bash", "edit", "write"}),
    )
    assert PiAdapter().budget_enforcement == "unenforced"


# ------------------------------------------------------------- eligibility


def _pi_caps() -> AdapterCapabilities:
    return PiAdapter().capabilities


def test_published_eligibility_matches_live_matrix() -> None:
    """Published list == matrix-eligible MINUS the world-gated families.

    The delta must be exactly the board-*/asst-* scenarios: pi is genuinely
    tool-observable (matrix marks them eligible), but their graders ride the
    platform's in-process worlds — unreachable from a subprocess harness
    until the §14 MCP endpoint wiring lands. Any other drift fails loudly.
    """
    current = PUBLISHED_ELIGIBILITY["current_library"]
    published_lists = [
        v for k, v in current.items() if k.endswith("eligible_scenarios")
    ]
    published = sorted(name for lst in published_lists for name in lst)
    matrix_eligible = {
        s.name for s in ALL_SCENARIOS if check_eligibility(s, _pi_caps()).eligible
    }
    world_gated = {
        s.name for s in ALL_SCENARIOS if s.name.startswith(("board-", "asst-"))
    }
    assert published == sorted(matrix_eligible - world_gated)
    # and the arithmetic is visible: matrix = published + world-gated
    assert len(matrix_eligible) == len(published) + len(world_gated & matrix_eligible)


def test_tag_skipped_scenario_is_reasoned() -> None:
    scenario = next(s for s in ALL_SCENARIOS if s.name == "plain-delegate-router")
    elig = check_eligibility(scenario, _pi_caps())
    assert elig.skipped and elig.reason
    row = skipped_row(scenario, "pi", elig)
    assert row["status"] == "skipped" and row["score"] is None and row["passed"] is None


def test_world_gated_families_all_skipped_with_reason() -> None:
    # The eligibility matrix (tag-matching) marks tool-observable board and
    # assistant scenarios eligible under pi; the published record narrows it
    # by the WORLD-SURFACE gate: those graders ride the platform's in-process
    # BoardStore/HomeWorld, unreachable from a subprocess harness until the
    # §14 MCP endpoint wiring lands. Published ⊆ matrix-eligible, loudly.
    published = PUBLISHED_ELIGIBILITY["current_library"]
    for family, prefix in (("board", "board-"), ("assistant", "asst-")):
        scenarios = [s for s in ALL_SCENARIOS if s.name.startswith(prefix)]
        assert scenarios, f"no {family} scenarios in the library?"
        reason = published["world_gated_families"][family]
        assert "MCP endpoint" in reason
        for scenario in scenarios:
            elig = check_eligibility(scenario, _pi_caps())
            if elig.eligible:
                # matrix-eligible BUT world-gated: the published skip reason
                # is what results rows carry, never a silent zero
                assert "in-process" in reason
            else:
                assert elig.reason


def test_published_eligibility_is_subset_of_matrix_eligible() -> None:
    for name in PUBLISHED_ELIGIBILITY["current_library"]["eligible_scenarios"]:
        scenario = next(s for s in ALL_SCENARIOS if s.name == name)
        assert check_eligibility(scenario, _pi_caps()).eligible


def test_eligibility_matrix_version_and_pi_row_digest_stable() -> None:
    assert ELIGIBILITY_MATRIX_VERSION == "3"
    m = render_matrix([("pi", _pi_caps())], ALL_SCENARIOS)
    assert m["digest"] == render_matrix([("pi", _pi_caps())], ALL_SCENARIOS)["digest"]
    cells = {c["scenario"]: c for c in m["cells"] if c["adapter"] == "pi"}
    assert cells["plain-bugfix-median"]["status"] == "eligible"  # pi IS tool-observable
    assert cells["plain-delegate-router"]["status"] == "skipped"


# --------------------------------------------------- conformance kit / gate


def test_conformance_kit_green_against_the_shim() -> None:
    adapter = shim_adapter()
    report = asyncio.run(run_conformance_kit(adapter))
    assert report.passed, [r.to_row() for r in report.rows]
    assert report.comparability == "eligible"
    assert report.cross_harness_eligible is True
    parity = next(r for r in report.rows if r.name == "token-parity")
    assert parity.passed and "parity with provider usage" in parity.detail
    budget = next(r for r in report.rows if r.name == "budget")
    assert budget.passed and "unenforced" in budget.detail


def test_fixture_sessions_are_valid_jsonl_on_disk() -> None:
    for fixture in (SESSION_FIXTURE, EMPTY_FIXTURE):
        for line in fixture.splitlines():
            if line.strip():
                assert isinstance(json.loads(line), dict)
