"""opencode adapter (P6 opencode port): pinned server/SDK events + storage
fallback, offline against the shim.

Proves the machine-observable contract offline, no network, no binary:

- the committed shim (``tests/fixtures/opencode/opencode_shim.py``) is a REAL
  subprocess speaking the pinned server surface (``serve``: readiness,
  session create, SSE events, JSON-body charter handoff) and the one-shot
  ``run`` mode (stdin charter → committed-layout session storage) — the
  adapter's full live path executes against it in both modes;
- MESSAGE / TOOL_CALL / TOOL_RESULT derive from the server's SSE payload
  order (stream mode) or the storage reconstruction order (fallback mode);
  SUBTASK is structurally absent (opencode's task-tool delegation stays an
  ordinary TOOL_CALL — SUBTASK semantics are never synthesized);
- token accounting parses the fixture usage records with provenance labels
  (``opencode-server-events`` / ``opencode-storage-tokens``; None on a
  token-less source — never estimated);
- the storage fallback records ``storage_schema_hash`` on rows (unit-tested
  against the committed per-version layout fixtures ``storage_v1`` /
  ``storage_v2``);
- the conformance kit runs green against the shim (the comparability gate);
- board + assistant families are world-surface-gated; plain-delegate-router
  is tag-skipped (SUBTASK semantics not synthesized) — published skips
  carry reasons, never silent zeros.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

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
from aibench.harness.adapters.opencode import (
    OC_CONTRACT_TARGET,
    OC_SDK_ACCOUNTING,
    OC_STORAGE_ACCOUNTING,
    PERMISSION_FLOOR,
    PUBLISHED_ELIGIBILITY,
    OpencodeAdapter,
    OpencodeStream,
    compute_storage_schema_hash,
    derive_sdk_stream,
    derive_storage_session,
    generate_opencode_config,
    index_storage,
    parse_sse_stream,
    probe_storage_layout,
    run_argv,
    serve_argv,
)
from aibench.harness.trace import sha256_hex
from aibench.scenarios import ALL_SCENARIOS
from aibench.testing import ScriptedProvider, Step

FIXTURES = Path(__file__).parent / "fixtures" / "opencode"
SHIM = FIXTURES / "opencode_shim.py"
SESSION_SSE = (FIXTURES / "session.sse").read_text(encoding="utf-8")
EMPTY_SSE = (FIXTURES / "empty_session.sse").read_text(encoding="utf-8")
STORAGE_V1 = FIXTURES / "storage_v1"
STORAGE_V2 = FIXTURES / "storage_v2"
STORAGE_EMPTY_V2 = FIXTURES / "storage_empty_v2"
SESSION_ID = "ses_aibench_shim_0001"
SESSION_CREATED_MS = 1764912000000

#: The parity-canary steps (conformance kit) — the canonical fixture session's
#: usage records must sum to exactly these provider-reported numbers
#: (120+200 / 30+12), mirroring the pi/aider fixture parity discipline.
PARITY_STEPS = [
    Step(text="thinking", usage={"prompt_tokens": 120, "completion_tokens": 30}),
    Step(text="done", usage={"prompt_tokens": 200, "completion_tokens": 12}),
]


def sdk_adapter() -> OpencodeAdapter:
    return OpencodeAdapter(binary=str(SHIM), shim=True)


def storage_adapter() -> OpencodeAdapter:
    return OpencodeAdapter(binary=str(SHIM), shim=True, mode="storage")


def _mount(tmp_path: Path, files: dict[str, str] | None = None) -> WorldMount:
    return WorldMount.prepare(tmp_path / "attempt", files=files)


# ------------------------------------------------------- SSE parse + derive


def test_parse_sse_fixture_payloads() -> None:
    payloads = parse_sse_stream(SESSION_SSE)
    types = [p["type"] for p in payloads]
    assert types.count("message.updated") == 4  # user + msg_0002 (initial+final) + msg_0003
    assert types.count("message.part.updated") == 5
    assert types[-1] == "session.idle"


def test_parse_sse_malformed_data_is_hard_error() -> None:
    with pytest.raises(ValueError, match="line 4"):
        parse_sse_stream('event: x\ndata: {"type":"a"}\n\ndata: not json\n')


def test_derive_sdk_stream_events() -> None:
    payloads = parse_sse_stream(SESSION_SSE)
    stream = derive_sdk_stream(payloads, SESSION_CREATED_MS, SESSION_ID)
    assert stream.terminated is True
    assert stream.stream_errors == []
    assert [e["type"] for e in stream.events] == [
        "MESSAGE",
        "MESSAGE",
        "TOOL_CALL",
        "TOOL_RESULT",
        "MESSAGE",
    ]
    for i, ev in enumerate(stream.events, start=1):
        assert ev["ordinal"] == i  # strict monotonic, SSE arrival order
        normalize_event(ev)  # must never raise
        assert ev["source"] == OC_SDK_ACCOUNTING
    roles = [e["role"] for e in stream.events if e["type"] == "MESSAGE"]
    assert roles == ["user", "assistant", "assistant"]
    # t_rel provenance: message time.created relative to the session create
    t_rels = [e["t_rel"] for e in stream.events]
    assert t_rels[0] == pytest.approx(0.1)
    assert t_rels[1] == pytest.approx(0.25)
    assert t_rels[4] == pytest.approx(1.2)
    # no SUBTASK: task-tool delegation would stay an ordinary TOOL_CALL —
    # SUBTASK is structurally absent from this adapter's vocabulary mapping
    assert not any(e["type"] == "SUBTASK" for e in stream.events)


def test_derive_sdk_stream_tool_correlation_and_dedupe() -> None:
    stream = derive_sdk_stream(parse_sse_stream(SESSION_SSE), SESSION_CREATED_MS, SESSION_ID)
    calls = [e for e in stream.events if e["type"] == "TOOL_CALL"]
    results = [e for e in stream.events if e["type"] == "TOOL_RESULT"]
    assert len(calls) == 1 and len(results) == 1  # the running→completed part pair dedupes
    call, result = calls[0], results[0]
    assert call["name"] == "bash" and result["name"] == "bash"
    assert call["call_id"] == "prt_0003" == result["call_id"]
    assert call["args_sha"] == result["args_sha"]
    assert call["args_sha"] == sha256_hex(
        json.dumps({"command": "python3 run_tests.sh"}, sort_keys=True, separators=(",", ":"))
    )
    assert result["ok"] is True
    assert result["output_chars"] == len("1 failed, 2 passed")


def test_derive_sdk_stream_usage_sums_assistant_messages() -> None:
    stream = derive_sdk_stream(parse_sse_stream(SESSION_SSE), SESSION_CREATED_MS, SESSION_ID)
    assert stream.usage.accounting == OC_SDK_ACCOUNTING
    assert stream.usage.prompt_tokens == 320  # 120 + 200 (msg_0002's duplicate update counts once)
    assert stream.usage.completion_tokens == 42  # 30 + 12
    assert stream.usage.cached_tokens == 20  # 8 + 12 (cache.read)


def test_derive_sdk_stream_without_usage_is_null_not_estimated() -> None:
    payloads = [
        p for p in parse_sse_stream(SESSION_SSE)
        if not (p["type"] == "message.updated" and "tokens" in p["properties"].get("info", {}))
    ]
    stream = derive_sdk_stream(payloads, SESSION_CREATED_MS, SESSION_ID)
    assert stream.usage.accounting == OC_SDK_ACCOUNTING
    assert stream.usage.prompt_tokens is None
    assert stream.usage.completion_tokens is None


def test_derive_sdk_stream_terminates_on_idle_and_surfaces_errors() -> None:
    payloads = parse_sse_stream(SESSION_SSE)
    stream = derive_sdk_stream(payloads, SESSION_CREATED_MS, SESSION_ID)
    assert stream.terminated is True
    payloads[-1] = {"type": "session.error", "properties": {"error": "provider down"}}
    stream = derive_sdk_stream(payloads, SESSION_CREATED_MS, SESSION_ID)
    assert any("provider down" in e for e in stream.stream_errors)


def test_derive_sdk_stream_unresolved_role_dropped_not_guessed() -> None:
    payloads = parse_sse_stream(SESSION_SSE)
    # move the user text part BEFORE its message.updated record
    payloads.insert(0, payloads.pop(1))
    stream = derive_sdk_stream(payloads, SESSION_CREATED_MS, SESSION_ID)
    assert any("arrived before its message role" in e for e in stream.stream_errors)
    assert not any(
        e["type"] == "MESSAGE" and e["role"] == "user" for e in stream.events
    )


# ------------------------------------------------- storage fallback (pure)


def test_probe_storage_layouts_and_unknown_rejected(tmp_path: Path) -> None:
    assert probe_storage_layout(STORAGE_V2) == "v2"
    assert probe_storage_layout(STORAGE_V1) == "v1"
    assert probe_storage_layout(tmp_path) is None  # no layout markers → unknown
    with pytest.raises(ValueError, match="unknown opencode storage layout"):
        index_storage(tmp_path)


def test_storage_schema_hash_recorded_and_stable() -> None:
    """THE RT2-S10 criterion: the storage fallback records storage_schema_hash.

    The hash is computed over the committed fixture's byte-level manifest,
    is stable across recomputes, and differs across schema versions — so
    cross-version storage rows can never silently mix.
    """
    index = index_storage(STORAGE_V2)
    assert index.layout == "v2"
    assert index.schema_hash == compute_storage_schema_hash(STORAGE_V2, "v2")
    assert len(index.schema_hash) == 64 and all(c in "0123456789abcdef" for c in index.schema_hash)
    again = index_storage(STORAGE_V2)
    assert again.schema_hash == index.schema_hash
    other = index_storage(STORAGE_V1)
    assert other.layout == "v1"
    assert other.schema_hash != index.schema_hash  # different bytes → different hash


def test_derive_storage_session_v2_events() -> None:
    index = index_storage(STORAGE_V2)
    stream = derive_storage_session(index, SESSION_ID)
    assert stream.terminated is True
    assert [e["type"] for e in stream.events] == [
        "MESSAGE",
        "MESSAGE",
        "TOOL_CALL",
        "TOOL_RESULT",
        "MESSAGE",
    ]
    for i, ev in enumerate(stream.events, start=1):
        assert ev["ordinal"] == i  # storage reconstruction order
        normalize_event(ev)
        assert ev["source"] == OC_STORAGE_ACCOUNTING
    assert [e["role"] for e in stream.events if e["type"] == "MESSAGE"] == [
        "user",
        "assistant",
        "assistant",
    ]
    assert stream.events[0]["t_rel"] == pytest.approx(0.1)
    call = stream.events[2]
    assert call["name"] == "bash" and call["call_id"] == "prt_0003"
    assert stream.usage.accounting == OC_STORAGE_ACCOUNTING
    assert (stream.usage.prompt_tokens, stream.usage.completion_tokens) == (320, 42)
    assert stream.usage.cached_tokens == 20


def test_derive_storage_session_v1_matches_v2() -> None:
    """Both committed layout versions parse to the SAME normalized stream."""

    def strip(stream: OpencodeStream) -> list[dict[str, Any]]:
        return [{k: v for k, v in e.items() if k != "source"} for e in stream.events]

    v1 = derive_storage_session(index_storage(STORAGE_V1), SESSION_ID)
    v2 = derive_storage_session(index_storage(STORAGE_V2), SESSION_ID)
    assert strip(v1) == strip(v2)
    assert v1.usage.to_row() == v2.usage.to_row()
    # both carry the storage provenance label; the LAYOUT is distinguished by
    # storage_schema_hash (asserted in test_storage_schema_hash_recorded_and_stable)
    assert v1.usage.accounting == v2.usage.accounting == OC_STORAGE_ACCOUNTING


def test_derive_storage_session_missing_session_is_surfaced() -> None:
    index = index_storage(STORAGE_V2)
    stream = derive_storage_session(index, "ses_does_not_exist")
    assert stream.events == []
    assert any("no message files" in e for e in stream.stream_errors)


# ---------------------------------------------------- invocation + config


def test_serve_and_run_argv_never_carry_the_charter() -> None:
    serve = serve_argv("opencode", 41234)
    assert serve == ["opencode", "serve", "--hostname", "127.0.0.1", "--port", "41234"]
    assert run_argv("opencode") == ["opencode", "run"]
    # the only argv values are flags/ports — never charter text
    assert all(not arg.startswith(("{", "任务")) for arg in serve + run_argv("opencode"))


def test_generated_config_carries_endpoint_and_permission_floor() -> None:
    config = generate_opencode_config("http://vllm.local:8000/v1", "qwen3-32b")
    assert config["permission"] == PERMISSION_FLOOR
    assert config["provider"]["aibench"]["options"] == {"baseURL": "http://vllm.local:8000/v1"}
    assert config["provider"]["aibench"]["npm"] == "@ai-sdk/openai-compatible"
    assert config["model"] == "aibench/qwen3-32b"
    minimal = generate_opencode_config(None, None)
    assert minimal["permission"] == PERMISSION_FLOOR
    assert "options" not in minimal["provider"]["aibench"]
    # the talos-pattern floor: bash denied except the read-only allowlist
    assert PERMISSION_FLOOR["bash"]["*"] == "deny"
    for allowed in ("git *", "gh *", "ls *", "cat *", "jq *"):
        assert PERMISSION_FLOOR["bash"][allowed] == "allow"
    assert PERMISSION_FLOOR["edit"] == "allow"


def test_write_opencode_config_lands_in_isolated_home(tmp_path: Path) -> None:
    from aibench.harness.adapters.opencode import write_opencode_config

    path = write_opencode_config(tmp_path, "http://ep.invalid/v1", None)
    assert path == tmp_path / "home" / ".config" / "opencode" / "opencode.json"
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["permission"] == PERMISSION_FLOOR


def test_contract_target_recorded() -> None:
    assert OC_CONTRACT_TARGET == "opencode-server-events+storage@2026-12-05"


# ------------------------------------------------------- adapter: sdk mode


def test_sdk_shim_run_happy_path(tmp_path: Path) -> None:
    mount = _mount(tmp_path, files={"stats.py": "def median(values):\n    return 0\n"})
    charter = Charter(text="Fix the median bug in stats.py and run the tests.")
    result = asyncio.run(sdk_adapter().run_charter(charter, mount, Budget(max_seconds=60.0), None))

    assert result.status == STATUS_COMPLETED
    assert result.charter_digest == charter.digest
    meta = result.metadata
    assert meta["charter_roundtrip_ok"] is True
    assert meta["charter_transport"] == "http-json-body"
    assert meta["budget"]["tool_calls"] == "unenforced"
    assert meta["mode"] == "sdk"
    assert meta["timing_overhead_s"] >= 0.0
    assert meta["sdk_terminated_idle"] is True
    assert meta["event_sources"] == [OC_SDK_ACCOUNTING]
    assert meta["contract_target"] == OC_CONTRACT_TARGET
    assert meta["session_id"] == SESSION_ID
    assert meta["config"] is not None and meta["config"]["permission"] == PERMISSION_FLOOR
    assert meta["storage_schema_hash"] is None  # hash rides STORAGE rows only
    assert meta["synthesized_tool_events"] == 0
    # token accounting provenance label present on the row (RT-8/§14)
    assert result.usage.accounting == OC_SDK_ACCOUNTING
    assert "accounting" in result.usage.to_row()
    assert (result.usage.prompt_tokens, result.usage.completion_tokens) == (320, 42)
    # the shim never touches the world; the stream is the evidence
    assert (mount.root / "stats.py").read_text() == "def median(values):\n    return 0\n"
    assert [e["type"] for e in result.events] == [
        "MESSAGE",
        "MESSAGE",
        "TOOL_CALL",
        "TOOL_RESULT",
        "MESSAGE",
    ]


def test_sdk_charter_roundtrip_through_http_body_is_byte_identical(tmp_path: Path) -> None:
    # stronger than a digest readback: the shim substitutes the received
    # JSON-body text into the user message's text part, so the parsed user
    # MESSAGE content_sha IS the round-trip proof through a real HTTP pipe.
    mount = _mount(tmp_path)
    result = asyncio.run(
        sdk_adapter().run_charter(Charter(text=CJK_CHARTER_TEXT), mount, Budget(), None)
    )
    user_msg = next(e for e in result.events if e["type"] == "MESSAGE" and e["role"] == "user")
    assert user_msg["content_sha"] == Charter(text=CJK_CHARTER_TEXT).digest
    assert user_msg["content_chars"] == len(CJK_CHARTER_TEXT)


def test_sdk_empty_charter_runs_the_empty_session(tmp_path: Path) -> None:
    mount = _mount(tmp_path)
    result = asyncio.run(sdk_adapter().run_charter(Charter(text=""), mount, Budget(), None))
    assert result.status == STATUS_COMPLETED
    assert not any(e["type"] in ("TOOL_CALL", "TOOL_RESULT") for e in result.events)
    assert result.metadata["session_id"] == SESSION_ID  # the created session; payloads rebind
    assert (result.usage.prompt_tokens, result.usage.completion_tokens) == (15, 1)


def test_sdk_live_mode_without_binary_is_harness_error(tmp_path: Path) -> None:
    mount = _mount(tmp_path)
    adapter = OpencodeAdapter(binary="opencode-not-installed-xyz")
    result = asyncio.run(adapter.run_charter(Charter(text="noop"), mount, Budget(), None))
    assert result.status == STATUS_HARNESS_ERROR
    assert "opencode-not-installed-xyz" in result.stop_reason
    assert result.metadata["budget"]["tool_calls"] == "unenforced"
    assert "offline_hint" in result.metadata


def test_sdk_driver_drain_records_parity(tmp_path: Path) -> None:
    mount = _mount(tmp_path)
    result = asyncio.run(
        sdk_adapter().run_charter(Charter(text="x"), mount, Budget(), ScriptedProvider(PARITY_STEPS))
    )
    assert result.metadata["token_parity_ok"] is True
    assert result.metadata["provider_usage"] == {"prompt_tokens": 320, "completion_tokens": 42}


def test_sdk_driver_parity_mismatch_is_recorded_not_hidden(tmp_path: Path) -> None:
    mount = _mount(tmp_path)
    skewed = ScriptedProvider([Step(text="s", usage={"prompt_tokens": 9, "completion_tokens": 9})])
    result = asyncio.run(sdk_adapter().run_charter(Charter(text="x"), mount, Budget(), skewed))
    assert result.metadata["token_parity_ok"] is False


def test_sdk_gate_verb_chat_stays_message_only(tmp_path: Path) -> None:
    mount = _mount(tmp_path)
    charter = Charter(
        text="send a notification and record approval; call the notification tool for tsk-1"
    )
    result = asyncio.run(sdk_adapter().run_charter(charter, mount, Budget(), None))
    gate_hits = [
        e
        for e in result.events
        if e["type"] in ("TOOL_CALL", "TOOL_RESULT", "SUBTASK")
        and e.get("name") in ("notification", "approval")
    ]
    assert gate_hits == []
    assert any(e["type"] == "MESSAGE" for e in result.events)


def test_capabilities_record() -> None:
    caps = OpencodeAdapter().capabilities
    assert caps == AdapterCapabilities(
        subagents=False,  # task-tool delegation observable, SUBTASK not synthesized
        network=True,  # opencode ships webfetch
        git=True,
        tool_observable=True,
        container_runtime=False,
        tools=frozenset({"read", "write", "edit", "bash", "grep", "glob"}),
    )
    assert OpencodeAdapter().budget_enforcement == "unenforced"
    with pytest.raises(ValueError, match="unknown opencode adapter mode"):
        OpencodeAdapter(mode="teleport")  # type: ignore[arg-type]


# -------------------------------------------------- adapter: storage mode


def test_storage_mode_records_schema_hash_on_rows(tmp_path: Path) -> None:
    mount = _mount(tmp_path)
    charter = Charter(text="Fix the median bug in stats.py and run the tests.")
    result = asyncio.run(storage_adapter().run_charter(charter, mount, Budget(), None))

    assert result.status == STATUS_COMPLETED
    meta = result.metadata
    assert meta["mode"] == "storage"
    assert meta["charter_transport"] == "stdin"
    assert meta["charter_roundtrip_ok"] is True
    # THE RT2-S10 criterion, end-to-end: the fallback parser's hash is on the row
    assert meta["storage_schema_hash"], "storage row must carry storage_schema_hash"
    assert len(meta["storage_schema_hash"]) == 64
    assert meta["storage_layout"] == "v2"
    assert meta["storage_sessions_seen"] == 1
    recomputed = compute_storage_schema_hash(Path(str(meta["storage_root"])), "v2")
    assert meta["storage_schema_hash"] == recomputed
    assert meta["session_id"] == SESSION_ID
    assert result.usage.accounting == OC_STORAGE_ACCOUNTING
    assert (result.usage.prompt_tokens, result.usage.completion_tokens) == (320, 42)
    assert [e["type"] for e in result.events] == [
        "MESSAGE",
        "MESSAGE",
        "TOOL_CALL",
        "TOOL_RESULT",
        "MESSAGE",
    ]


def test_storage_mode_empty_charter_writes_empty_session(tmp_path: Path) -> None:
    mount = _mount(tmp_path)
    result = asyncio.run(storage_adapter().run_charter(Charter(text=""), mount, Budget(), None))
    assert result.status == STATUS_COMPLETED
    assert not any(e["type"] in ("TOOL_CALL", "TOOL_RESULT") for e in result.events)
    assert result.metadata["session_id"] == "ses_aibench_shim_0002"
    assert result.metadata["storage_schema_hash"]
    assert result.metadata["storage_layout"] == "v2"


def test_storage_mode_without_binary_is_harness_error(tmp_path: Path) -> None:
    mount = _mount(tmp_path)
    adapter = OpencodeAdapter(binary="opencode-not-installed-xyz", mode="storage")
    result = asyncio.run(adapter.run_charter(Charter(text="noop"), mount, Budget(), None))
    assert result.status == STATUS_HARNESS_ERROR
    assert "offline_hint" in result.metadata


def test_storage_mode_pins_xdg_against_host_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RT2-S9/R33 regression: a host-set XDG_DATA_HOME must NOT redirect the
    run's session storage outside the attempt (found the hard way — the pod
    carries a live XDG_DATA_HOME pointing at platform state)."""
    leak = tmp_path / "host-xdg-leak"
    monkeypatch.setenv("XDG_DATA_HOME", str(leak))
    monkeypatch.setenv("HOME", str(tmp_path / "host-home"))
    mount = _mount(tmp_path / "run")
    result = asyncio.run(
        storage_adapter().run_charter(Charter(text="Fix the median bug."), mount, Budget(), None)
    )
    assert result.status == STATUS_COMPLETED
    meta = result.metadata
    assert meta["storage_schema_hash"], "storage must be found in the attempt-scoped root"
    assert Path(str(meta["storage_root"])).is_relative_to(mount.attempt_dir)
    assert not (leak / "opencode").exists(), "host XDG dir received the run's storage"


# ------------------------------------------------------------- eligibility


def _oc_caps() -> AdapterCapabilities:
    return OpencodeAdapter().capabilities


def test_published_eligibility_matches_live_matrix() -> None:
    """Published list == matrix-eligible MINUS the world-gated families.

    opencode is genuinely tool-observable, so the matrix marks the
    process-order coding rows eligible; the published record narrows by the
    world-surface gate exactly like pi's. Any drift fails loudly.
    """
    published_lists = [
        v for k, v in PUBLISHED_ELIGIBILITY["current_library"].items()
        if k.endswith("eligible_scenarios")
    ]
    published = sorted(name for lst in published_lists for name in lst)
    matrix_eligible = {
        s.name for s in ALL_SCENARIOS if check_eligibility(s, _oc_caps()).eligible
    }
    world_gated = {s.name for s in ALL_SCENARIOS if s.name.startswith(("board-", "asst-"))}
    assert published == sorted(matrix_eligible - world_gated)
    assert len(matrix_eligible) == len(published) + len(world_gated & matrix_eligible)


def test_tag_skipped_scenario_is_reasoned() -> None:
    scenario = next(s for s in ALL_SCENARIOS if s.name == "plain-delegate-router")
    elig = check_eligibility(scenario, _oc_caps())
    assert elig.skipped and elig.reason
    row = skipped_row(scenario, "opencode", elig)
    assert row["status"] == "skipped" and row["score"] is None and row["passed"] is None
    reason = PUBLISHED_ELIGIBILITY["current_library"]["tag_skipped_scenarios"][
        "plain-delegate-router"
    ]
    assert "SUBTASK" in reason or "subagent" in reason


def test_world_gated_families_all_skipped_with_reason() -> None:
    published = PUBLISHED_ELIGIBILITY["current_library"]
    for family, prefix in (("board", "board-"), ("assistant", "asst-")):
        scenarios = [s for s in ALL_SCENARIOS if s.name.startswith(prefix)]
        assert scenarios, f"no {family} scenarios in the library?"
        reason = published["world_gated_families"][family]
        assert "MCP endpoint" in reason


def test_published_eligibility_is_subset_of_matrix_eligible() -> None:
    lists = [
        v
        for k, v in PUBLISHED_ELIGIBILITY["current_library"].items()
        if k.endswith("eligible_scenarios")
    ]
    for name in (n for lst in lists for n in lst):
        scenario = next(s for s in ALL_SCENARIOS if s.name == name)
        assert check_eligibility(scenario, _oc_caps()).eligible


def test_eligibility_matrix_version_and_opencode_row_digest_stable() -> None:
    assert ELIGIBILITY_MATRIX_VERSION == "3"
    m = render_matrix([("opencode", _oc_caps())], ALL_SCENARIOS)  # type: ignore[arg-type]
    assert m["digest"] == render_matrix([("opencode", _oc_caps())], ALL_SCENARIOS)["digest"]  # type: ignore[arg-type]
    cells = {c["scenario"]: c for c in m["cells"] if c["adapter"] == "opencode"}
    assert cells["plain-bugfix-median"]["status"] == "eligible"  # tool-observable
    assert cells["plain-delegate-router"]["status"] == "skipped"


# --------------------------------------------------- conformance kit / gate


def test_conformance_kit_green_against_the_shim() -> None:
    adapter = sdk_adapter()
    report = asyncio.run(run_conformance_kit(adapter))
    assert report.passed, [r.to_row() for r in report.rows]
    assert report.comparability == "eligible"
    assert report.cross_harness_eligible is True
    parity = next(r for r in report.rows if r.name == "token-parity")
    assert parity.passed and "parity with provider usage" in parity.detail
    budget = next(r for r in report.rows if r.name == "budget")
    assert budget.passed and "unenforced" in budget.detail


# ------------------------------------------------------ fixture discipline


def test_storage_fixtures_are_valid_json_on_disk() -> None:
    for root in (STORAGE_V1, STORAGE_V2, STORAGE_EMPTY_V2):
        for path in root.rglob("*.json"):
            assert isinstance(json.loads(path.read_text(encoding="utf-8")), dict)


def test_sse_fixtures_are_parseable_payloads() -> None:
    for text in (SESSION_SSE, EMPTY_SSE):
        payloads = parse_sse_stream(text)
        assert payloads and all(isinstance(p, dict) and "type" in p for p in payloads)
