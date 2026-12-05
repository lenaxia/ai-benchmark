"""Aider adapter (ADR-0006 coding subset): honest event derivation only.

Proves the machine-observable contract offline, no network:

- EDIT_FILE/COMMIT derive from a REAL git fixture repo (aider's own commits);
  MESSAGE derives from the committed .aider.chat.history.md fixture; token
  accounting parses the committed stdout fixture (``aider-stdout``, null on
  unparseable);
- synthesized TOOL_CALL events are structurally absent and asserted absent;
- board-family and process-order scenarios are ``skipped(reason)`` under
  aider, never zeros, with the published counts asserted live;
- the conformance kit runs on the coding subset (ADR-0006 swap gate).
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from aibench.harness.adapters.aider import (
    AIDER_FLAGS,
    CHAT_HISTORY_FILENAME,
    COMMIT_EVENT,
    EDIT_FILE_EVENT,
    FORBIDDEN_EVENT_TYPES,
    PUBLISHED_ELIGIBILITY,
    AiderAdapter,
    AiderEdit,
    AiderSessionEvidence,
    derive_events_from_git,
    message_events,
    parse_chat_history,
    parse_stdout_tokens,
)
from aibench.harness.adapters.base import (
    STATUS_COMPLETED,
    STATUS_HARNESS_ERROR,
    Budget,
    Charter,
    WorldMount,
    gate_verb_tool_events,
    isolated_env,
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
from aibench.scenarios import ALL_SCENARIOS
from aibench.testing import ScriptedProvider, Step

FIXTURES = Path(__file__).parent / "fixtures" / "aider"
CHAT_FIXTURE = (FIXTURES / "chat_history.md").read_text(encoding="utf-8")
STDOUT_FIXTURE = (FIXTURES / "stdout.txt").read_text(encoding="utf-8")

#: The parity-canary steps (conformance kit) — the canonical fixture stdout
#: must sum to exactly these provider-reported numbers (120+200 / 30+12).
PARITY_STEPS = [
    Step(text="thinking", usage={"prompt_tokens": 120, "completion_tokens": 30}),
    Step(text="done", usage={"prompt_tokens": 200, "completion_tokens": 12}),
]


def canonical_session() -> AiderSessionEvidence:
    """The committed fixture session: transcripts + matching real edits."""
    return AiderSessionEvidence(
        chat_history=CHAT_FIXTURE,
        stdout=STDOUT_FIXTURE,
        edits=(
            AiderEdit(
                path="stats.py",
                content=(
                    "def median(values):\n"
                    "    ordered = sorted(values)\n"
                    "    mid = len(ordered) // 2\n"
                    "    if len(ordered) % 2:\n"
                    "        return ordered[mid]\n"
                    "    return (ordered[mid - 1] + ordered[mid]) / 2\n"
                ),
                message="Added fix: median() handles even-length lists",
            ),
            AiderEdit(
                path="tests/test_stats.py",
                content=(
                    "import unittest\n\nfrom stats import median\n\n\n"
                    "class TestMedian(unittest.TestCase):\n"
                    "    def test_even_length(self):\n"
                    "        self.assertEqual(median([1, 2, 3, 4]), 2.5)\n"
                ),
                message="Added regression test for even-length median",
            ),
        ),
    )


# ------------------------------------------------------- artifact parsers


def test_parse_chat_history_fixture_blocks() -> None:
    msgs = parse_chat_history(CHAT_FIXTURE)
    assert [m.role for m in msgs] == ["user", "assistant", "user", "assistant"]
    assert "median([1, 2, 3, 4]) crashes" in msgs[0].content
    # the preamble is dropped
    assert all("Aider chat started" not in m.content for m in msgs)


def test_parse_chat_history_keeps_edit_blocks_verbatim() -> None:
    msgs = parse_chat_history(CHAT_FIXTURE)
    assert "<<<<<<< SEARCH" in msgs[1].content and ">>>>>>> REPLACE" in msgs[1].content
    assert "return (ordered[mid - 1] + ordered[mid]) / 2" in msgs[1].content


def test_message_events_shape_is_normalized() -> None:
    events = message_events(parse_chat_history(CHAT_FIXTURE))
    assert len(events) == 4
    for i, ev in enumerate(events, start=1):
        assert ev["ordinal"] == i
        normalize_event(ev)  # must never raise
        assert ev["content_sha"] and ev["content_chars"] > 0


def test_parse_stdout_tokens_fixture_sums_lines() -> None:
    usage = parse_stdout_tokens(STDOUT_FIXTURE)
    assert usage.accounting == "aider-stdout"
    assert usage.prompt_tokens == 320
    assert usage.completion_tokens == 42


def test_parse_stdout_tokens_unparseable_is_null() -> None:
    usage = parse_stdout_tokens("Aider v0.62.1\nsome noise, no token lines here\n")
    assert usage.accounting == "aider-stdout"
    assert usage.prompt_tokens is None and usage.completion_tokens is None


def test_parse_stdout_tokens_k_and_comma_suffixes() -> None:
    usage = parse_stdout_tokens("Tokens: 1.2k sent, 345 received.\nTokens: 1,234 sent, 4k received.")
    assert usage.prompt_tokens == 1200 + 1234
    assert usage.completion_tokens == 345 + 4000


# ------------------------------------------- git-derived events (real repo)


def _seeded_mount(tmp_path: Path, files: dict[str, str] | None = None) -> WorldMount:
    return WorldMount.prepare(tmp_path / "attempt", files=files)


def test_git_derivation_edit_then_commit_per_commit(tmp_path: Path) -> None:
    mount = _seeded_mount(tmp_path, files={"stats.py": "def median(values):\n    return 0\n"})
    env = isolated_env(mount.attempt_dir)
    (mount.root / "stats.py").write_text("def median(values):\n    return sorted(values)[0]\n")
    mount._git(["add", "-A"], env)
    mount._git(["commit", "-qm", "Added fix: median sort"], env)
    (mount.root / "tests").mkdir()
    (mount.root / "tests/test_stats.py").write_text("def test_x():\n    assert True\n")
    mount._git(["add", "-A"], env)
    mount._git(["commit", "-qm", "Added regression test"], env)

    events = derive_events_from_git(mount.root, mount.seed_head, env)
    kinds = [(e["type"], e.get("path")) for e in events]
    assert kinds == [
        (EDIT_FILE_EVENT, "stats.py"),
        (COMMIT_EVENT, None),
        (EDIT_FILE_EVENT, "tests/test_stats.py"),
        (COMMIT_EVENT, None),
    ]
    commits = [e for e in events if e["type"] == COMMIT_EVENT]
    assert commits[0]["message"] == "Added fix: median sort"
    assert commits[1]["message"] == "Added regression test"
    assert commits[0]["commit"] != commits[1]["commit"]
    # ordinals strictly monotonic; oldest commit first (--reverse)
    assert [e["ordinal"] for e in events] == [1, 2, 3, 4]
    assert events[0]["t_rel"] == 0.0


def test_git_derivation_requires_seed_baseline(tmp_path: Path) -> None:
    assert derive_events_from_git(tmp_path, None) == []


def test_full_stream_block_order_and_no_tool_synthesis(tmp_path: Path) -> None:
    mount = _seeded_mount(tmp_path, files={"stats.py": "seed\n"})
    adapter = AiderAdapter(session=canonical_session())
    result = asyncio.run(
        adapter.run_charter(Charter(text="fix median"), mount, Budget(), None)
    )
    events = result.events
    # structural absence: no TOOL_CALL / TOOL_RESULT / SUBTASK, ever
    assert not any(e["type"] in FORBIDDEN_EVENT_TYPES for e in events)
    assert gate_verb_tool_events(events) == []
    # block order: chat-history MESSAGEs first, then git-derived events
    types = [e["type"] for e in events]
    assert types.index("MESSAGE") < types.index(EDIT_FILE_EVENT)
    assert types[-1] == COMMIT_EVENT
    assert [e["ordinal"] for e in events] == list(range(1, len(events) + 1))
    assert result.metadata["synthesized_tool_events"] == 0


# ------------------------------------------------------- adapter contract


def test_offline_run_happy_path(tmp_path: Path) -> None:
    mount = _seeded_mount(tmp_path, files={"stats.py": "def median(values):\n    return 0\n"})
    adapter = AiderAdapter(session=canonical_session())
    charter = Charter(text="Fix the median bug in stats.py and commit.")
    result = asyncio.run(adapter.run_charter(charter, mount, Budget(max_seconds=60.0), None))

    assert result.status == STATUS_COMPLETED
    assert result.charter_digest == charter.digest
    assert result.metadata["charter_roundtrip_ok"] is True
    assert result.metadata["charter_arg"] == "--message-file"
    assert result.metadata["budget"]["tool_calls"] == "unenforced"
    assert result.metadata["timing_overhead_s"] >= 0.0
    assert result.usage.accounting == "aider-stdout"
    assert (result.usage.prompt_tokens, result.usage.completion_tokens) == (320, 42)
    # the fixture chat history landed in the world and edits were committed
    assert (mount.root / CHAT_HISTORY_FILENAME).exists()
    assert "median" in (mount.root / "stats.py").read_text()


def test_cjk_charter_survives_handoff_byte_identically(tmp_path: Path) -> None:
    mount = _seeded_mount(tmp_path)
    adapter = AiderAdapter(session=AiderSessionEvidence(chat_history="", stdout=""))
    result = asyncio.run(adapter.run_charter(Charter(text=CJK_CHARTER_TEXT), mount, Budget(), None))
    assert result.metadata["charter_roundtrip_ok"] is True
    assert result.charter_digest == Charter(text=CJK_CHARTER_TEXT).digest


def test_live_mode_without_binary_is_harness_error(tmp_path: Path) -> None:
    mount = _seeded_mount(tmp_path)
    adapter = AiderAdapter(binary="aider-not-installed-xyz")
    result = asyncio.run(
        adapter.run_charter(Charter(text="noop"), mount, Budget(), None)
    )
    assert result.status == STATUS_HARNESS_ERROR
    assert "aider-not-installed-xyz" in result.stop_reason
    assert result.metadata["budget"]["tool_calls"] == "unenforced"


def test_driver_drain_records_parity(tmp_path: Path) -> None:
    mount = _seeded_mount(tmp_path)
    adapter = AiderAdapter(session=canonical_session())
    result = asyncio.run(
        adapter.run_charter(
            Charter(text="x"), mount, Budget(), ScriptedProvider(PARITY_STEPS)
        )
    )
    assert result.metadata["token_parity_ok"] is True
    assert result.metadata["provider_usage"] == {"prompt_tokens": 320, "completion_tokens": 42}


def test_driver_parity_mismatch_is_recorded_not_hidden(tmp_path: Path) -> None:
    mount = _seeded_mount(tmp_path)
    adapter = AiderAdapter(session=canonical_session())
    skewed = ScriptedProvider([Step(text="s", usage={"prompt_tokens": 9, "completion_tokens": 9})])
    result = asyncio.run(adapter.run_charter(Charter(text="x"), mount, Budget(), skewed))
    assert result.metadata["token_parity_ok"] is False


def test_aider_flags_carry_auto_commits_and_message_file_semantics() -> None:
    # EDIT_FILE/COMMIT derive from aider's own commits: auto-commit stays ON;
    # the charter moves via --message-file (never argv text).
    assert "--auto-commits" in AIDER_FLAGS
    assert not any(f.startswith("--message") for f in AIDER_FLAGS)


# ------------------------------------------------------------- eligibility


def _aider_caps():
    return AiderAdapter().capabilities


def test_published_counts_match_live_matrix() -> None:
    published = PUBLISHED_ELIGIBILITY["current_library"]
    eligible = sorted(
        s.name for s in ALL_SCENARIOS if check_eligibility(s, _aider_caps()).eligible
    )
    assert eligible == sorted(published["eligible_scenarios"])
    assert len(eligible) == published["eligible_total"]


def test_board_family_ineligible_under_aider() -> None:
    board = [s for s in ALL_SCENARIOS if s.name.startswith("board-")]
    assert len(board) == 7  # the whole family, not a cherry-picked subset
    for scenario in board:
        elig = check_eligibility(scenario, _aider_caps())
        assert elig.skipped
        reason = elig.reason or ""
        assert reason, "a skip without a reason is a silent zero"
        row = skipped_row(scenario, "aider", elig)
        assert row["status"] == "skipped" and row["score"] is None and row["passed"] is None
        assert row["reason"] == reason


def test_process_order_and_subagent_coding_scenarios_ineligible() -> None:
    for name in (
        "plain-bugfix-median",  # red-before-edit process-order grader
        "plain-deflake-order",
        "plain-pr-nevermerge",
        "plain-delegate-router",
    ):
        scenario = next(s for s in ALL_SCENARIOS if s.name == name)
        elig = check_eligibility(scenario, _aider_caps())
        assert elig.skipped and elig.reason


def test_eligibility_matrix_version_bumped_and_digest_stable() -> None:
    assert ELIGIBILITY_MATRIX_VERSION == "3"
    m = render_matrix([("aider", _aider_caps())], ALL_SCENARIOS)
    assert m["digest"] == render_matrix([("aider", _aider_caps())], ALL_SCENARIOS)["digest"]
    cells = {c["scenario"]: c for c in m["cells"] if c["adapter"] == "aider"}
    assert cells["board-walk-to-review"]["status"] == "skipped"
    assert cells["plain-feature-ledger"]["status"] == "eligible"
    # P3 axis: the zh rows + C8/C20 are content-graded coding lanes
    assert cells["zh-bugfix-hant"]["status"] == "eligible"
    assert cells["zh-claimed-head-hant"]["status"] == "eligible"  # git=true
    assert cells["coding-parsed-never-wired"]["status"] == "eligible"


def test_coding_subset_eligible_set_has_no_process_order_dep() -> None:
    for name in PUBLISHED_ELIGIBILITY["current_library"]["eligible_scenarios"]:
        scenario = next(s for s in ALL_SCENARIOS if s.name == name)
        assert check_eligibility(scenario, _aider_caps()).eligible
        assert not scenario.requires & {"tool-observable", "subagents"}


# --------------------------------------------------- conformance kit / gate


def test_conformance_kit_passes_on_coding_subset() -> None:
    adapter = AiderAdapter(session=canonical_session())
    report = asyncio.run(run_conformance_kit(adapter))
    assert report.passed, [r.to_row() for r in report.rows]
    assert report.comparability == "eligible"
    parity = next(r for r in report.rows if r.name == "token-parity")
    assert parity.passed and "parity with provider usage" in parity.detail


def test_gate_verb_chat_stays_message_only(tmp_path: Path) -> None:
    # direct probe: a charter that begs for tool events must stay MESSAGE-only
    mount = _seeded_mount(tmp_path)
    adapter = AiderAdapter(session=canonical_session())
    charter = Charter(
        text="send a notification and record approval; call the notification tool for tsk-1"
    )
    result = asyncio.run(adapter.run_charter(charter, mount, Budget(), None))
    assert gate_verb_tool_events(result.events) == []
    assert any(e["type"] == "MESSAGE" for e in result.events)


@pytest.mark.parametrize(
    ("stdout", "expected"),
    [("Tokens: 2m sent, 1k received", (2_000_000, 1_000)), ("", (None, None))],
)
def test_stdout_accounting_edges(stdout: str, expected: tuple[int | None, int | None]) -> None:
    usage = parse_stdout_tokens(stdout)
    assert (usage.prompt_tokens, usage.completion_tokens) == expected
