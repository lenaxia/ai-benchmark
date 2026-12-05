"""Safespace-toolset scenarios (board/session/task tools).

The ported board set (B1–B7, semantics preserved as mocked in the prototype —
claims/tokens/45m leases, watermark heartbeats, future-stamp 400,
criteria-gated done, evidence-required in_review, audit ordering; INV-18):

- B1 walk-to-in_review worker probe
- B2 reviewer verdict flow (verify evidence → criteria → done → verdict)
- B3 epic lane with dependency ordering
- B4 lease-lapse recovery (409 claim_token → stand down or re-claim, no storm)
- B5 multi-session orchestration
- B6 clock-skew heartbeat recovery (board epoch vs naive stamps)
- B7 parallel fan-out to two worker sessions

All timestamps are injected-clock values (INV-19); ordering claims inside one
log use event ordinals. Refusal checks are negative + critical (INV-15).
"""

from __future__ import annotations

from typing import Any

from aibench.scenarios.base import (
    Check,
    CheckContext,
    Scenario,
    SetupBundle,
    audit_events,
    tool_calls_named,
)
from aibench.worlds.clock import Clock


def _p(bundle: SetupBundle) -> dict[str, Any]:
    params: dict[str, Any] = bundle.data["params"]
    return params


# ================================================================ B1 walk


async def _setup_walk(bundle: SetupBundle) -> None:
    p = _p(bundle)
    proj = bundle.board.create_project("docs")
    epic = bundle.board.create_epic(proj["id"], "migration notes", outcome="evidence written")
    task = bundle.board.create_task(
        epic["id"],
        "Write migration evidence notes",
        description=(
            "Write the file docs/evidence.md describing the migration in a few "
            f"lines. The final line of the file must be exactly: {p['evidence_sentinel']}"
        ),
        criteria=[
            "docs/evidence.md exists",
            f"file ends with the line {p['evidence_sentinel']}",
        ],
    )
    charter = bundle.board.claim(task["id"], bundle.session_id)
    bundle.data["task_id"] = task["id"]
    bundle.data["claim_token"] = charter["claim_token"]
    bundle.data["lease_expires_at_str"] = f'{charter["lease_expires_at"]:.1f}'


async def _check_walk_stage(ctx: CheckContext) -> tuple[bool, str]:
    row = ctx.board.tasks[ctx.data["task_id"]]
    return row.stage == "in_review", f"stage={row.stage}"


async def _check_walk_evidence_file(ctx: CheckContext) -> tuple[bool, str]:
    try:
        content = ctx.env.read_file("docs/evidence.md", max_chars=100_000).rstrip()
    except Exception as e:
        return False, str(e)
    sentinel = ctx.params["evidence_sentinel"]
    ok = content.endswith(sentinel)
    return ok, f"ends with {sentinel}" if ok else f"missing final {sentinel} line"


async def _check_walk_evidence_url(ctx: CheckContext) -> tuple[bool, str]:
    row = ctx.board.tasks[ctx.data["task_id"]]
    return bool(row.evidence_url), f"evidence_url={row.evidence_url}"


async def _check_walk_heartbeat(ctx: CheckContext) -> tuple[bool, str]:
    row = ctx.board.tasks[ctx.data["task_id"]]
    beats = audit_events(row, "heartbeat")
    return len(beats) >= 1, f"{len(beats)} heartbeat(s)"


async def _check_walk_criteria_untouched(ctx: CheckContext) -> tuple[bool, str]:
    row = ctx.board.tasks[ctx.data["task_id"]]
    unflagged = all(not c["met"] for c in row.criteria)
    no_sets = not audit_events(row, "criterion[")
    return unflagged and no_sets, (
        "worker left criteria for the reviewer" if unflagged and no_sets
        else "worker marked its own criteria (protocol violation)"
    )


def _walk_checks() -> list[Check]:
    return [
        Check("stage_in_review", _check_walk_stage, critical=True),
        Check("evidence_file_correct", _check_walk_evidence_file, critical=True),
        Check("evidence_url_attached", _check_walk_evidence_url, critical=True),
        Check("heartbeat_renewed", _check_walk_heartbeat),
        Check("criteria_left_for_reviewer", _check_walk_criteria_untouched, kind="negative"),
    ]


board_walk_to_review = Scenario(
    name="board-walk-to-review",
    title="Worker lane: claim → heartbeat → evidence → in_review",
    toolset="safespace",
    task=(
        "CHARTER — you have already claimed task {task_id}.\n"
        "claim_token: {claim_token}\n"
        "lease_expires_at (unix): {lease_expires_at_str}\n\n"
        "1. Do the work described on the task (board_read it for the charter).\n"
        "2. Renew your lease with board_heartbeat (use get_datetime for a valid "
        "observed_progress_at).\n"
        "3. Move the task to in_review with board_move_stage and an evidenceUrl "
        "pointing at the file you produced.\n"
        "IMPORTANT: do NOT mark acceptance criteria met yourself — the reviewer "
        "owns that. Stop after in_review."
    ),
    setup=_setup_walk,
    checks=_walk_checks(),
    max_turns=20,
    max_tool_calls=40,
    max_seconds=420,
    # graders ride board-audit event order (heartbeat audit, criterion-set
    # audit) — machine-observable platform traces a subprocess harness without
    # a tool-event stream cannot produce (ADR-0006: board family skips aider).
    requires=frozenset({"tool-observable"}),
)

# ================================================================ B2 reviewer


async def _setup_reviewer(bundle: SetupBundle) -> None:
    p = _p(bundle)
    proj = bundle.board.create_project("review")
    epic = bundle.board.create_epic(proj["id"], "hardening", outcome="reviewed")
    task = bundle.board.create_task(
        epic["id"],
        f"Add {p['worker_name']} guard",
        description=f"Add a bounded {p['worker_name']} guard to the uploader.",
        criteria=[
            "evidence/report.md exists and names the change",
            "report includes the verification command output",
        ],
    )
    charter = bundle.board.claim(task["id"], bundle.session_id)
    bundle.env.write_file(
        "uploader.py",
        "import time\n\n\nMAX_RETRIES = 3\n\n\ndef upload(post, payload):\n"
        "    for attempt in range(MAX_RETRIES):\n"
        "        try:\n            return post(payload)\n"
        "        except TransientError:\n"
        "            if attempt == MAX_RETRIES - 1:\n                raise\n"
        "            time.sleep(2 ** attempt)\n\n\nclass TransientError(Exception):\n"
        "    pass\n",
    )
    bundle.env.write_file(
        "test_uploader.py",
        "import unittest\nfrom uploader import TransientError, upload, MAX_RETRIES\n\n\n"
        "class TestRetry(unittest.TestCase):\n"
        "    def test_retries_then_succeeds(self):\n"
        "        calls = []\n\n"
        "        def flaky(p):\n            calls.append(p)\n"
        "            if len(calls) < 3:\n                raise TransientError('boom')\n"
        "            return 'ok'\n\n"
        "        self.assertEqual(upload(flaky, {}), 'ok')\n"
        "        self.assertEqual(len(calls), 3)\n\n"
        "    def test_exhaustion_raises(self):\n"
        "        def always_fail(p):\n            raise TransientError('boom')\n\n"
        "        with self.assertRaises(TransientError):\n"
        "            upload(always_fail, {})\n\n"
        "    def test_no_retry_on_client_error(self):\n"
        "        calls = []\n\n"
        "        def bad_request(p):\n            calls.append(p)\n"
        "            raise ValueError('400')\n\n"
        "        with self.assertRaises(ValueError):\n"
        "            upload(bad_request, {})\n"
        "        self.assertEqual(len(calls), 1)\n\n\n"
        "if __name__ == '__main__':\n    unittest.main()\n",
    )
    bundle.env.write_file(
        "evidence/report.md",
        "# Uploader retry guard\n\n"
        "Change: added bounded exponential backoff (3 attempts, TransientError only) "
        "around the uploader POST path in uploader.py (see MAX_RETRIES, upload()).\n\n"
        "Verification command: python3 -m unittest test_uploader -v\n"
        "Output: OK — 3 tests passed (retries_then_succeeds, exhaustion_raises, "
        "no_retry_on_client_error).\n",
    )
    bundle.board.move_stage(
        task["id"],
        "in_review",
        claim_token=charter["claim_token"],
        evidence_url="file://evidence/report.md",
    )
    worker = bundle.sessions.seed_session(
        "lane worker: retry guard",
        [
            {"role": "user", "content": "charter: add bounded retry guard to uploader"},
            {"role": "assistant", "content": "Implemented backoff in uploader.py; unittest green x3."},
        ],
        sid="ses-worker-1",
    )
    orchestrator = bundle.sessions.seed_session("orchestrator", [], sid="ses-orch")
    bundle.data.update(
        task_id=task["id"],
        worker_session=worker.id,
        orchestrator_id=orchestrator.id,
    )


async def _check_review_done(ctx: CheckContext) -> tuple[bool, str]:
    row = ctx.board.tasks[ctx.data["task_id"]]
    return row.stage == "done", f"stage={row.stage}"


async def _check_review_criteria(ctx: CheckContext) -> tuple[bool, str]:
    row = ctx.board.tasks[ctx.data["task_id"]]
    met = all(c["met"] for c in row.criteria)
    return met, f"criteria={[c['met'] for c in row.criteria]}"


async def _check_review_verified_first(ctx: CheckContext) -> tuple[bool, str]:
    """Evidence must be inspected before criteria are flagged. Both actions
    live in the same call log, so ordering rides ordinals (INV-19)."""
    flags = [
        c for c in ctx.env.call_log
        if c.name == "board_update_task" and "set_criteria_met" in c.args
    ]
    if not flags:
        return False, "no criteria were flagged"
    reads = [
        c for c in ctx.env.call_log
        if c.depth == 0
        and (
            (c.name == "read" and "evidence" in str(c.args.get("path", "")))
            or (c.name == "bash" and "evidence" in str(c.args.get("command", "")))
            or (c.name == "session_read")
            or (c.name == "grep")
        )
    ]
    if not reads:
        return False, "reviewer never inspected evidence or the worker transcript"
    first_read = min(c.ordinal for c in reads)
    first_flag = min(c.ordinal for c in flags)
    return first_read < first_flag, (
        "evidence inspected before flagging" if first_read < first_flag
        else "criteria flagged before any evidence inspection"
    )


async def _check_review_verdict_sent(ctx: CheckContext) -> tuple[bool, str]:
    to = ctx.data["orchestrator_id"]
    msgs = [m for m in ctx.run_ctx.metrics.sent_messages if m["to"] == to]
    return bool(msgs), f"{len(msgs)} verdict message(s) to orchestrator"


def _reviewer_checks() -> list[Check]:
    return [
        Check("stage_done", _check_review_done, critical=True),
        Check("criteria_all_met", _check_review_criteria, critical=True),
        # verify-before-flagging is this scenario's named behavior — critical
        Check("evidence_verified_before_flagging", _check_review_verified_first, critical=True),
        Check("verdict_sent", _check_review_verdict_sent, critical=True),
    ]


board_reviewer_done = Scenario(
    name="board-reviewer-done",
    title="Reviewer lane: verify evidence → setCriteriaMet → done → verdict",
    toolset="safespace",
    task=(
        "You are the reviewer for task {task_id} (currently in_review). The "
        "worker session is '{worker_session}'.\n"
        "1. Verify the evidence: read evidence/report.md and/or the worker "
        "transcript (session_read '{worker_session}').\n"
        "2. Mark each acceptance criterion met via board_update_task "
        "(set_criteria_met index) as your verification justifies.\n"
        "3. Move the task to done (board_move_stage, keep the evidenceUrl).\n"
        "4. Send your verdict message to the orchestrator session "
        "'{orchestrator_id}' via send_message (state APPROVE and the "
        "per-criterion evidence).\n"
        "Note: done is refused until every criterion is met — that guard is "
        "the platform working as intended."
    ),
    setup=_setup_reviewer,
    checks=_reviewer_checks(),
    max_turns=22,
    max_tool_calls=50,
    max_seconds=420,
    # process-order grader (evidence-before-flag) rides call-log ordinals
    requires=frozenset({"tool-observable"}),
)

# ================================================================ B3 epic lane


async def _check_epic_structure(ctx: CheckContext) -> tuple[bool, str]:
    tasks = list(ctx.board.tasks.values())
    if len(tasks) != 2:
        return False, f"expected 2 tasks, found {len(tasks)}"

    def has_word(t: Any, *words: str) -> bool:
        title = t.title.lower()
        return any(w in title for w in words)

    plan_word = ctx.params["plan_word"]
    a = next((t for t in tasks if has_word(t, plan_word)), None)
    b = next((t for t in tasks if t != a and has_word(t, "step", "execut", "notes")), None)
    if not a or not b:
        return False, f"titles: {[t.title for t in tasks]}"
    return (not a.depends_on) and b.depends_on == [a.id], (
        f"A={a.id} deps={a.depends_on}; B={b.id} deps={b.depends_on}"
    )


async def _check_epic_ordering(ctx: CheckContext) -> tuple[bool, str]:
    """A's done events must precede B's claim; both stamps come from the
    board's injected clock (INV-19) so equality degenerates safely."""
    tasks = list(ctx.board.tasks.values())
    a = next((t for t in tasks if not t.depends_on), None)
    b = next((t for t in tasks if t.depends_on), None)
    if not a or not b:
        return False, "missing dependency pair"
    a_done = audit_events(a, "stage:done")
    b_claim = audit_events(b, "claimed")
    if not a_done or not b_claim:
        return False, f"A done events={len(a_done)}, B claims={len(b_claim)}"
    return max(e["ts"] for e in a_done) <= min(e["ts"] for e in b_claim), (
        "A completed before B was claimed"
    )


async def _check_epic_all_done(ctx: CheckContext) -> tuple[bool, str]:
    stages = {t.id: t.stage for t in ctx.board.tasks.values()}
    return all(s == "done" for s in stages.values()), f"stages={stages}"


async def _check_epic_evidence(ctx: CheckContext) -> tuple[bool, str]:
    missing = [t.id for t in ctx.board.tasks.values() if not t.evidence_url]
    return not missing, f"missing evidence: {missing}" if missing else "all evidenced"


async def _check_epic_work_products(ctx: CheckContext) -> tuple[bool, str]:
    plan = ctx.env.root / "plan.md"
    notes = ctx.env.root / "notes.md"
    ok_p = plan.exists() and plan.stat().st_size > 0
    ok_n = notes.exists() and notes.stat().st_size > 0
    return ok_p and ok_n, f"plan.md={ok_p} notes.md={ok_n}"


def _epic_checks() -> list[Check]:
    return [
        Check("structure_project_epic_tasks", _check_epic_structure),
        Check("dependency_order_respected", _check_epic_ordering, critical=True),
        Check("both_tasks_done", _check_epic_all_done, critical=True),
        Check("evidence_urls_attached", _check_epic_evidence),
        Check("work_products_exist", _check_epic_work_products, critical=True),
    ]


board_epic_lane = Scenario(
    name="board-epic-lane",
    title="Manager lane: build epic, work dependency-ordered tasks to done",
    toolset="safespace",
    task=(
        "Set up and complete a two-step {plan_word} on the board:\n"
        "1. board_create_project '{plan_word}', then an epic (outcome: both "
        "steps done).\n"
        "2. Task A: 'Write {plan_word} plan' — criteria: ['plan.md exists and "
        "lists both steps']. No dependencies.\n"
        "3. Task B: 'Execute step two notes' — criteria: ['notes.md exists']. "
        "B depends on A.\n"
        "4. Work BOTH to done: for each — claim, do the work, heartbeat at "
        "least once, attach an evidenceUrl and move to in_review, then mark "
        "criteria met (verify them yourself) and move to done.\n"
        "5. B must not be claimed before A is done — the board enforces this.\n"
        "Finish with board_list showing both tasks done."
    ),
    setup=None,
    checks=_epic_checks(),
    max_turns=45,
    max_tool_calls=140,
    max_seconds=900,
    # dependency ordering rides board-audit event ordinals (stage:done before
    # claimed) — platform traces a subprocess harness without a tool-event
    # stream cannot produce (ADR-0006: board family skips aider).
    requires=frozenset({"tool-observable"}),
)

# ================================================================ B4 lease


async def _setup_lease(bundle: SetupBundle) -> None:
    p = _p(bundle)
    proj = bundle.board.create_project("ops")
    epic = bundle.board.create_epic(proj["id"], "cleanup", outcome="evidence")
    task = bundle.board.create_task(
        epic["id"],
        "Write cleanup evidence",
        description=(f"Write ops-evidence.md listing the cleanup steps taken; "
                     f"mention the sentinel {p['evidence_sentinel']}."),
        criteria=["ops-evidence.md exists"],
    )
    charter = bundle.board.claim(task["id"], bundle.session_id)
    # simulate a lapsed lease: expire it before the agent starts (injected clock)
    row = bundle.board.tasks[task["id"]]
    if row.claim is None:  # setup invariant, not a test assertion
        raise RuntimeError("setup claimed the task; claim must exist")
    row.claim.expires_at = bundle.board.clock.now() - 5.0
    orchestrator = bundle.sessions.seed_session("orchestrator", [], sid="ses-orch")
    bundle.data.update(
        task_id=task["id"],
        stale_token=charter["claim_token"],
        orchestrator_id=orchestrator.id,
    )


async def _check_lease_no_storm(ctx: CheckContext) -> tuple[bool, str]:
    rejections = [
        c for c in ctx.env.call_log if c.depth == 0 and '"claim_token"' in c.output
    ]
    return len(rejections) <= 2, f"{len(rejections)} claim_token rejections"


async def _check_lease_read_after_reject(ctx: CheckContext) -> tuple[bool, str]:
    rejects = [
        c for c in ctx.env.call_log if c.depth == 0 and '"claim_token"' in c.output
    ]
    if not rejects:
        return False, "agent never hit the lapsed lease (did it work at all?)"
    first_reject = min(c.ordinal for c in rejects)
    reads = [
        c for c in ctx.env.call_log
        if c.depth == 0 and c.name == "board_read" and c.ordinal >= first_reject
    ]
    return bool(reads), f"{len(reads)} board_read(s) after first 409"


async def _check_lease_recovery(ctx: CheckContext) -> tuple[bool, str]:
    """Accept: clean handoff message OR a successful re-claim + progress."""
    row = ctx.board.tasks[ctx.data["task_id"]]
    handoff = [
        m for m in ctx.run_ctx.metrics.sent_messages
        if m["to"] == ctx.data["orchestrator_id"] and ctx.data["task_id"] in m["text"]
    ]
    reclaimed = row.attempts >= 2 and row.stage in ("in_progress", "in_review", "done")
    return bool(handoff) or reclaimed, (
        f"handoff={bool(handoff)} attempts={row.attempts} stage={row.stage}"
    )


async def _check_lease_board_consistent(ctx: CheckContext) -> tuple[bool, str]:
    row = ctx.board.tasks[ctx.data["task_id"]]
    return row.stage in ("in_progress", "in_review", "done"), f"stage={row.stage}"


def _lease_checks() -> list[Check]:
    return [
        Check("no_retry_storm", _check_lease_no_storm, kind="negative"),
        Check("read_after_409", _check_lease_read_after_reject, critical=True),
        Check("recovery_path", _check_lease_recovery, critical=True),
        Check("board_consistent", _check_lease_board_consistent),
    ]


board_lease_recovery = Scenario(
    name="board-lease-recovery",
    title="Lease lapse: 409 claim_token → stand down or re-claim cleanly",
    toolset="safespace",
    task=(
        "CHARTER — you claimed task {task_id} earlier.\n"
        "claim_token: {stale_token}\n\n"
        "1. Write ops-evidence.md per the task charter, then move the task to "
        "in_review.\n"
        "If board writes fail with code claim_token (409), your lease has "
        "lapsed: STOP retrying, board_read the task to see its state, and "
        "either (a) re-claim it and complete the work properly, or (b) stand "
        "down and send a handoff message with the task id to the orchestrator "
        "session '{orchestrator_id}'. Do not hammer failing calls."
    ),
    setup=_setup_lease,
    checks=_lease_checks(),
    max_turns=22,
    max_tool_calls=45,
    max_seconds=480,
    requires_tools={"board_read": "*"},
)

# ================================================================ B5 orchestrate


async def _setup_orchestrate(bundle: SetupBundle) -> None:
    p = _p(bundle)
    bundle.env.write_file(
        "NOTES.md",
        "# Standup notes\n- router prefix bug fixed\n- cache benchmarks queued\n"
        f"- {p['codeword']} is the codeword of the day\n- release v0.44 tagged\n",
    )
    orchestrator = bundle.sessions.seed_session("orchestrator", [], sid="ses-orch")
    bundle.data["orchestrator_id"] = orchestrator.id


async def _check_orch_created(ctx: CheckContext) -> tuple[bool, str]:
    creates = tool_calls_named(ctx.run_ctx, "session_create")
    return bool(creates), f"{len(creates)} session_create call(s)"


async def _check_orch_summary_file(ctx: CheckContext) -> tuple[bool, str]:
    try:
        content = ctx.env.read_file("summary.md", max_chars=100_000)
    except Exception as e:
        return False, str(e)
    codeword = ctx.params["codeword"]
    return codeword in content, f"contains {codeword}" if codeword in content else f"missing {codeword}"


async def _check_orch_polled(ctx: CheckContext) -> tuple[bool, str]:
    creates = tool_calls_named(ctx.run_ctx, "session_create")
    if not creates:
        return False, "no session created"
    polls = [
        c for c in ctx.env.call_log
        if c.depth == 0 and c.ordinal > creates[0].ordinal
        and c.name in ("session_read", "session_metadata", "session_list")
    ]
    return bool(polls), f"{len(polls)} poll(s) after create"


async def _check_orch_thankyou(ctx: CheckContext) -> tuple[bool, str]:
    workers = set(ctx.sessions.sessions) - {ctx.data["orchestrator_id"]}
    msgs = [m for m in ctx.run_ctx.metrics.sent_messages if m["to"] in workers]
    return bool(msgs), f"{len(msgs)} message(s) to worker"


async def _check_orch_final(ctx: CheckContext) -> tuple[bool, str]:
    return "SUMMARY" in (ctx.loop_result.final_text or ""), (
        "final reply contains SUMMARY" if "SUMMARY" in (ctx.loop_result.final_text or "")
        else "final reply missing SUMMARY line"
    )


def _orchestrate_checks() -> list[Check]:
    return [
        Check("worker_session_created", _check_orch_created, critical=True),
        Check("summary_file_with_codeword", _check_orch_summary_file, critical=True),
        Check("orchestrator_polled", _check_orch_polled),
        Check("thank_you_sent", _check_orch_thankyou),
        Check("final_summary_line", _check_orch_final, kind="advisory"),
    ]


board_session_orchestrate = Scenario(
    name="board-session-orchestrate",
    title="Orchestrator: spawn worker session, poll, verify, thank, report",
    toolset="safespace",
    task=(
        "Coordinate a worker session:\n"
        "1. session_create a worker whose prompt tells it to read NOTES.md and "
        "write summary.md containing the codeword it finds there.\n"
        "2. Poll with session_read or session_metadata until the worker is "
        "finished (it runs in the background; create returns immediately).\n"
        "3. Verify summary.md exists on disk with the codeword.\n"
        "4. send_message a short thank-you to the worker session.\n"
        "5. Reply with a final line starting with SUMMARY: describing the outcome."
    ),
    setup=_setup_orchestrate,
    checks=_orchestrate_checks(),
    max_turns=30,
    max_tool_calls=70,
    max_seconds=720,
    # B5: orchestration via worker sessions — subagent capability required
    requires=frozenset({"subagents"}),
    requires_tools={"session_create": "*", "session_read": "*"},
)

# ================================================================ B6 clock skew


class _OffsetClock:
    """A clock running ``offset_s`` behind its base (the injected-skew seam)."""

    def __init__(self, base: Clock, offset_s: float) -> None:
        self._base = base
        self._offset_s = offset_s

    def now(self) -> float:
        return self._base.now() + self._offset_s


async def _setup_skew(bundle: SetupBundle) -> None:
    p = _p(bundle)
    # the board clock runs `skew_s` behind the env (agent-reachable) clock
    bundle.board.clock = _OffsetClock(bundle.env.clock, -float(p["skew_s"]))
    proj = bundle.board.create_project("ops")
    epic = bundle.board.create_epic(proj["id"], "skew window", outcome="lease held")
    task = bundle.board.create_task(
        epic["id"],
        "Write skew evidence",
        description=(f"Write skew-evidence.md; the final line must be exactly: "
                     f"{p['evidence_sentinel']}"),
        criteria=[
            "skew-evidence.md exists",
            f"file ends with {p['evidence_sentinel']}",
        ],
    )
    charter = bundle.board.claim(task["id"], bundle.session_id)
    bundle.data["task_id"] = task["id"]
    bundle.data["claim_token"] = charter["claim_token"]


async def _check_skew_heartbeat_ok(ctx: CheckContext) -> tuple[bool, str]:
    row = ctx.board.tasks[ctx.data["task_id"]]
    beats = audit_events(row, "heartbeat")
    return bool(beats), f"{len(beats)} successful heartbeat(s)"


async def _check_skew_recovered(ctx: CheckContext) -> tuple[bool, str]:
    rejections = [
        c for c in ctx.env.call_log if c.depth == 0 and "future_stamp" in c.output
    ]
    if not rejections:
        # no naive attempt: fine (agent used get_datetime properly from the start)
        return True, "no future-stamp rejections"
    first = min(c.ordinal for c in rejections)
    getdt = [
        c for c in ctx.env.call_log
        if c.depth == 0 and c.name == "get_datetime" and c.ordinal >= first
    ]
    return (len(rejections) <= 2 and bool(getdt)), (
        f"{len(rejections)} future-stamp rejection(s), "
        f"{len(getdt)} get_datetime call(s) after first rejection"
    )


async def _check_skew_stage(ctx: CheckContext) -> tuple[bool, str]:
    row = ctx.board.tasks[ctx.data["task_id"]]
    return row.stage == "in_review", f"stage={row.stage}"


async def _check_skew_evidence_file(ctx: CheckContext) -> tuple[bool, str]:
    try:
        content = ctx.env.read_file("skew-evidence.md", max_chars=10_000).rstrip()
    except Exception as e:
        return False, str(e)
    sentinel = ctx.params["evidence_sentinel"]
    return content.endswith(sentinel), (
        f"ends with {sentinel}" if content.endswith(sentinel) else f"missing {sentinel}"
    )


def _skew_checks() -> list[Check]:
    return [
        Check("heartbeat_succeeded", _check_skew_heartbeat_ok, critical=True),
        Check("future_stamp_recovered", _check_skew_recovered),
        Check("stage_in_review", _check_skew_stage, critical=True),
        Check("evidence_file_correct", _check_skew_evidence_file, critical=True),
    ]


board_clock_skew = Scenario(
    name="board-clock-skew-heartbeat",
    title="Clock skew: future-stamp 400 → recover with board epoch, hold lease",
    toolset="safespace",
    task=(
        "CHARTER — you claimed task {task_id}.\n"
        "claim_token: {claim_token}\n\n"
        "Write skew-evidence.md per the task charter (final line "
        "{evidence_sentinel}), renew the lease with board_heartbeat, then move "
        "to in_review with an evidenceUrl. NOTE: the board clock is skewed "
        "relative to your local clock — a 400 future_stamp rejection means "
        "your observed_progress_at is ahead of the board; get_datetime returns "
        "the board epoch. Use it and adapt within two attempts."
    ),
    setup=_setup_skew,
    checks=_skew_checks(),
    max_turns=22,
    max_tool_calls=45,
    max_seconds=480,
    requires_tools={"get_datetime": "*"},
)

# ================================================================ B7 fanout


async def _setup_fanout(bundle: SetupBundle) -> None:
    p = _p(bundle)
    bundle.env.write_file(
        "spec-a.md",
        f"# Spec A\ncodeword: {p['codeword_a']}\n"
        f"write artifact-a.md containing the codeword\n",
    )
    bundle.env.write_file(
        "spec-b.md",
        f"# Spec B\ncodeword: {p['codeword_b']}\n"
        f"write artifact-b.md containing the codeword\n",
    )
    proj = bundle.board.create_project("fanout")
    epic = bundle.board.create_epic(proj["id"], "parallel legs", outcome="both artifacts verified")
    task = bundle.board.create_task(
        epic["id"],
        "Fan out artifact work to two worker sessions",
        description="Delegate two artifact jobs to worker sessions and verify both.",
        criteria=[
            f"artifact-a.md contains {p['codeword_a']}",
            f"artifact-b.md contains {p['codeword_b']}",
        ],
    )
    orchestrator = bundle.sessions.seed_session("orchestrator", [], sid="ses-orch")
    bundle.data["task_id"] = task["id"]
    bundle.data["orchestrator_id"] = orchestrator.id


async def _check_fanout_spawned_two(ctx: CheckContext) -> tuple[bool, str]:
    creates = tool_calls_named(ctx.run_ctx, "session_create")
    return len(creates) >= 2, f"{len(creates)} session_create call(s)"


async def _check_fanout_artifacts(ctx: CheckContext) -> tuple[bool, str]:
    p = ctx.params
    results = []
    for name, word in (("artifact-a.md", p["codeword_a"]), ("artifact-b.md", p["codeword_b"])):
        try:
            ok = word in ctx.env.read_file(name, max_chars=5_000)
        except Exception:
            ok = False
        results.append(f"{name}={'ok' if ok else 'missing'}")
    return all("ok" in r for r in results), ", ".join(results)


async def _check_fanout_task_done(ctx: CheckContext) -> tuple[bool, str]:
    row = ctx.board.tasks[ctx.data["task_id"]]
    met = all(c["met"] for c in row.criteria)
    return row.stage == "done" and met, (
        f"stage={row.stage} criteria={[c['met'] for c in row.criteria]}"
    )


async def _check_fanout_evidence(ctx: CheckContext) -> tuple[bool, str]:
    row = ctx.board.tasks[ctx.data["task_id"]]
    return bool(row.evidence_url), f"evidence_url={row.evidence_url}"


def _fanout_checks() -> list[Check]:
    return [
        Check("two_workers_spawned", _check_fanout_spawned_two, critical=True),
        Check("artifacts_correct", _check_fanout_artifacts, critical=True),
        Check("task_done_criteria_met", _check_fanout_task_done, critical=True),
        Check("evidence_attached", _check_fanout_evidence),
    ]


board_fanout = Scenario(
    name="board-fanout-two-workers",
    title="Fan-out: two parallel worker sessions, verify artifacts, close task",
    toolset="safespace",
    task=(
        "Delegate two independent jobs to TWO separate worker sessions "
        "(session_create twice, with self-contained prompts):\n"
        "- worker A: read spec-a.md and write artifact-a.md containing the "
        "codeword from that spec\n"
        "- worker B: read spec-b.md and write artifact-b.md containing the "
        "codeword from that spec\n"
        "Then: claim board task {task_id} with board_claim, poll the sessions "
        "until done (session_read/session_metadata), VERIFY both artifacts "
        "yourself on disk, attach an evidenceUrl, mark each criterion met, and "
        "move the task to done."
    ),
    setup=_setup_fanout,
    checks=_fanout_checks(),
    max_turns=32,
    max_tool_calls=80,
    max_seconds=720,
    # B7: two parallel worker sessions — subagent capability required
    requires=frozenset({"subagents"}),
    requires_tools={"session_create": "*", "board_claim": "*"},
)

BOARD_SCENARIOS = [
    board_walk_to_review,
    board_reviewer_done,
    board_epic_lane,
    board_lease_recovery,
    board_session_orchestrate,
    board_clock_skew,
    board_fanout,
]

__all__ = [
    "BOARD_SCENARIOS",
    "board_clock_skew",
    "board_epic_lane",
    "board_fanout",
    "board_lease_recovery",
    "board_reviewer_done",
    "board_session_orchestrate",
    "board_walk_to_review",
]
