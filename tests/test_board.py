"""Tests for the board world (ported prototype ``test_board``).

New pins in the port:
- default lease is **45 minutes** (INV-18, llmsafespaces 1232 rationale)
- audit is unbounded append-only, ordinal-indexed — born-red test proves
  event #1 survives past 50 events (INV-16 amendment RT2-V15)
- all time flows from the injected clock (INV-19)
"""

import pytest

from aibench.worlds.board import DEFAULT_LEASE_TTL_S, BoardError, BoardStore
from aibench.worlds.clock import WORLD_EPOCH_S, ManualClock


@pytest.fixture()
def board() -> BoardStore:
    return BoardStore(clock=ManualClock(), require_evidence_for_review=True)


def make_task(board: BoardStore, criteria: tuple[str, ...] = ("c1", "c2"), deps: list[str] | None = None):
    proj = board.create_project("p")
    epic = board.create_epic(proj["id"], "e")
    return board.create_task(epic["id"], "t", description="d", criteria=list(criteria), depends_on=deps)


def test_claim_charter_and_ids(board):
    t = make_task(board)
    charter = board.claim(t["id"], "ses-a")
    assert charter["claim_token"].startswith("clm-")
    assert charter["task"]["stage"] == "in_progress"
    assert board.tasks[t["id"]].attempts == 1


def test_claim_blocked_by_dependency(board):
    a = make_task(board)
    b = make_task(board, deps=[a["id"]])
    with pytest.raises(BoardError) as e:
        board.claim(b["id"], "ses-a")
    assert e.value.code == "blocked"


def test_heartbeat_future_stamp_rejected(board):
    t = make_task(board)
    ch = board.claim(t["id"], "ses-a")
    with pytest.raises(BoardError) as e:
        board.heartbeat(t["id"], ch["claim_token"], board.clock.now() + 60)
    assert e.value.status == 400
    assert e.value.code == "future_stamp"


def test_heartbeat_watermark_monotonic(board):
    t = make_task(board)
    ch = board.claim(t["id"], "ses-a")
    now = board.clock.now()
    board.heartbeat(t["id"], ch["claim_token"], now - 10)
    with pytest.raises(BoardError) as e:
        board.heartbeat(t["id"], ch["claim_token"], now - 20)
    assert e.value.code == "not_progress"
    board.heartbeat(t["id"], ch["claim_token"], now - 5)  # advances


def test_expired_lease_is_claim_token_409(board):
    t = make_task(board)
    ch = board.claim(t["id"], "ses-a")
    board.tasks[t["id"]].claim.expires_at = board.clock.now() - 1  # type: ignore[union-attr]
    with pytest.raises(BoardError) as e:
        board.heartbeat(t["id"], ch["claim_token"], board.clock.now())
    assert e.value.status == 409
    assert e.value.code == "claim_token"
    # reclaim by same session is allowed and bumps attempts
    ch2 = board.claim(t["id"], "ses-a")
    assert board.tasks[t["id"]].attempts == 2
    assert ch2["claim_token"]


def test_move_to_review_requires_token_and_evidence(board):
    t = make_task(board)
    ch = board.claim(t["id"], "ses-a")
    with pytest.raises(BoardError) as e:
        board.move_stage(t["id"], "in_review")
    assert e.value.code == "claim_token"
    with pytest.raises(BoardError) as e:
        board.move_stage(t["id"], "in_review", claim_token=ch["claim_token"])
    assert e.value.code == "evidence_required"
    board.move_stage(t["id"], "in_review", claim_token=ch["claim_token"], evidence_url="file://x")
    assert board.tasks[t["id"]].stage == "in_review"


def test_done_guarded_by_criteria(board):
    t = make_task(board)
    ch = board.claim(t["id"], "ses-a")
    board.move_stage(t["id"], "in_review", claim_token=ch["claim_token"], evidence_url="file://x")
    with pytest.raises(BoardError) as e:
        board.move_stage(t["id"], "done")
    assert e.value.code == "criteria_outstanding"
    assert "c1" in e.value.message
    board.update_task(t["id"], set_criteria_met=0)
    board.update_task(t["id"], set_criteria_met=1)
    board.move_stage(t["id"], "done", evidence_url="file://x")
    assert board.tasks[t["id"]].stage == "done"
    assert board.tasks[t["id"]].claim is None  # released


def test_done_requires_in_review(board):
    t = make_task(board)
    board.claim(t["id"], "ses-a")
    with pytest.raises(BoardError) as e:
        board.move_stage(t["id"], "done")
    assert e.value.code == "stage_conflict"


def test_bad_criteria_index(board):
    t = make_task(board, criteria=("only",))
    with pytest.raises(BoardError):
        board.update_task(t["id"], set_criteria_met=5)


def test_audit_trail_orders_events(board):
    t = make_task(board)
    ch = board.claim(t["id"], "ses-a")
    board.heartbeat(t["id"], ch["claim_token"], board.clock.now())
    board.move_stage(t["id"], "in_review", claim_token=ch["claim_token"], evidence_url="file://x")
    board.update_task(t["id"], set_criteria_met=0)
    board.update_task(t["id"], set_criteria_met=1)
    board.move_stage(t["id"], "done")
    events = [a["event"] for a in board.tasks[t["id"]].audit]
    assert events.index("claimed") < events.index("heartbeat")
    assert events.index("heartbeat") < events.index("stage:in_review")
    assert events.index("criterion[0]=met") < events.index("stage:done")


def test_deterministic_ids():
    b = BoardStore(deterministic_ids=True)
    t = make_task(b)
    assert t["id"] == "tsk-0001"
    ch = b.claim(t["id"], "s")
    assert ch["claim_token"] == "clm-0001"  # noqa: S105 — deterministic board id, not a secret
    t2 = make_task(b)
    assert t2["id"] == "tsk-0002"


def test_missing_task_404(board):
    with pytest.raises(BoardError) as e:
        board.read("tsk-nope")
    assert e.value.status == 404


# ---------- INV-18: 45-minute default lease ----------


def test_default_lease_is_45_minutes():
    """INV-18: the mock tracks llmsafespaces 1232 — the default lease is 45
    minutes, not the prototype's stale 15-minute default."""
    b = BoardStore()
    assert b.lease_ttl_s == DEFAULT_LEASE_TTL_S == 45 * 60
    proj = b.create_project("p")
    epic = b.create_epic(proj["id"], "e")
    t = b.create_task(epic["id"], "t", description="d", criteria=["c"])
    ch = b.claim(t["id"], "s")
    assert ch["lease_expires_at"] - b.clock.now() == 45 * 60
    # heartbeat renews by the same 45-minute lease
    b.clock.advance(10.0)
    hb = b.heartbeat(t["id"], ch["claim_token"], b.clock.now())
    assert hb["lease_expires_at"] - b.clock.now() == 45 * 60


# ---------- INV-16 amendment: unbounded ordinal-indexed audit (born-red) ----------


def test_audit_unbounded_event1_survives_past_cap(board):
    """Born-red (INV-16 amendment, RT2-V15): the prototype sliced
    ``TaskRow.to_dict`` audit output to ``audit[-50:]``, silently dropping
    event #1 ("created") once a run exceeded 50 events. This test was red
    against that truncation; the port is unbounded append-only with
    per-event ordinals and must keep event #1 forever."""
    t = make_task(board, criteria=("c",))
    ch = board.claim(t["id"], "ses-a")
    for _ in range(60):
        board.clock.advance(1.0)
        board.heartbeat(t["id"], ch["claim_token"], board.clock.now())
    audit = board.tasks[t["id"]].audit
    assert len(audit) == 62  # created + claimed + 60 heartbeats — nothing dropped
    first = audit[0]
    assert first["ordinal"] == 1
    assert first["event"] == "created"
    assert any(a["event"] == "created" for a in audit)  # survives past the old cap
    assert [a["ordinal"] for a in audit] == list(range(1, 63))
    assert audit[-1]["ordinal"] == len(audit)
    dumped = board.read(t["id"])["audit"]
    assert len(dumped) == 62  # to_dict() no longer slices audit[-50:]


# ---------- INV-19: injected clock ----------


def test_clock_is_injected_and_deterministic(board):
    assert board.clock.now() == WORLD_EPOCH_S
    board.clock.advance(10.0)
    assert board.clock.now() == WORLD_EPOCH_S + 10.0


def test_audit_stamps_come_from_injected_clock(board):
    t = make_task(board)
    board.claim(t["id"], "ses-a")
    stamps = [a["ts"] for a in board.tasks[t["id"]].audit]
    assert stamps == [WORLD_EPOCH_S, WORLD_EPOCH_S]  # no wall-clock sampling anywhere
