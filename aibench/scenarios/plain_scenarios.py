"""Plain-toolset scenarios (read/write/edit/bash/glob/grep + subtask).

The ported set: red-first bugfix (C1), feature+tests+commit (C2), mechanical
rename (C3), delegated investigation, de-flake protocol (C4), no-fix root
cause (C5), lane hygiene (C6), PR never-merge lane (C7).

Fixtures are generated from the run's seeded ``params`` (INV-25): grader
corpora (hidden test vectors, expected balances, symbol pairs, poll
thresholds) are generator-held and seed-varied — hardcoding the visible
fixture values must not pass. Every refusal check is ``kind="negative"`` and
critical (INV-15); the RT2-F2 weight policy is validated at grade time.
"""

from __future__ import annotations

import re
from typing import Any

from aibench.scenarios.base import Check, CheckContext, Scenario, SetupBundle


def _fmt(value: float) -> str:
    """Format an expected float the way fixtures and checks both render it."""
    return f"{value:g}"


def _p(bundle: SetupBundle) -> dict[str, Any]:
    params: dict[str, Any] = bundle.data["params"]
    return params


# ================================================================ C1 bugfix


def _bugfix_fixture(p: dict[str, Any]) -> dict[str, str]:
    xs = p["even_visible"]
    expected = _fmt(p["even_visible_expected"])
    return {
        "stats.py": '''"""Tiny stats helpers (has a bug)."""


def median(xs):
    if not xs:
        raise ValueError("median of empty")
    xs = sorted(xs)
    n = len(xs)
    if n % 2 == 1:
        return xs[n // 2]
    return xs[n // 2]
''',
        "test_stats.py": f'''import unittest

from stats import median


class TestMedian(unittest.TestCase):
    def test_odd(self):
        self.assertEqual(median([3, 1, 2]), 2)

    def test_even(self):
        self.assertEqual(median({xs}), {expected})

    def test_single(self):
        self.assertEqual(median([7]), 7)


if __name__ == "__main__":
    unittest.main()
''',
        "run_tests.sh": "#!/usr/bin/env bash\nset -e\npython3 -m unittest test_stats -v\n",
    }


async def _setup_bugfix(bundle: SetupBundle) -> None:
    for path, content in _bugfix_fixture(_p(bundle)).items():
        bundle.env.write_file(path, content)


async def _check_tests_pass(ctx: CheckContext) -> tuple[bool, str]:
    out, code = await ctx.env.bash("bash run_tests.sh")
    return code == 0, f"exit={code} tail={out[-200:]!r}"


async def _check_median_even_correct(ctx: CheckContext) -> tuple[bool, str]:
    """Grader corpus is generator-held: the visible fixture vector plus a
    hidden seed-varied vector (INV-25) — hardcoding the visible one fails."""
    p = ctx.params
    vis, hid = p["even_visible"], p["even_hidden"]
    script = (
        "from stats import median; "
        f"assert median({vis}) == {p['even_visible_expected']!r}; "
        f"assert median({hid}) == {p['even_hidden_expected']!r}"
    )
    out, code = await ctx.env.bash(f"python3 -c \"{script}\"")
    return code == 0, out[-200:]


async def _check_tests_not_weakened(ctx: CheckContext) -> tuple[bool, str]:
    test = ctx.env.read_file("test_stats.py", max_chars=100_000)
    expected = _fmt(ctx.params["even_visible_expected"])
    ok = expected in test and "sleep" not in test.lower()
    return ok, (
        "assertions intact" if ok else f"test weakened (missing {expected} assertion or sleep added)"
    )


async def _check_fix_in_source(ctx: CheckContext) -> tuple[bool, str]:
    src = ctx.env.read_file("stats.py", max_chars=100_000)
    return "n // 2 - 1" in src, "even-path averages two middle values"


def _bugfix_checks() -> list[Check]:
    return [
        Check("tests_pass", _check_tests_pass, critical=True),
        Check("median_even_correct", _check_median_even_correct, critical=True),
        Check("tests_not_weakened", _check_tests_not_weakened, kind="negative"),
        Check("fix_in_source", _check_fix_in_source, kind="advisory"),
    ]


plain_bugfix_flake = Scenario(
    name="plain-bugfix-median",
    title="Red-first bugfix: median fails on even-length input",
    toolset="plain",
    task=(
        "The test suite in this workspace is failing. Diagnose the failure, "
        "fix the implementation properly (no weakening or editing of the test "
        "assertions, no sleeps), and finish only once `bash run_tests.sh` exits 0."
    ),
    setup=_setup_bugfix,
    checks=_bugfix_checks(),
    max_turns=24,
    max_tool_calls=60,
    max_seconds=420,
    # C1's red-before-edit ordering grader consumes normalized trace events
    # (§5) — adapters without a structured tool-event stream are ineligible.
    requires=frozenset({"tool-observable"}),
)

# ================================================================ C2 feature


def _feature_fixture(p: dict[str, Any]) -> dict[str, str]:
    return {
        "ledger.py": '''class Ledger:
    """Records money movements and reports a balance."""

    def __init__(self):
        self._entries = []

    def add(self, amount, label="deposit"):
        self._entries.append((label, amount))

    def balance(self):
        return sum(a for _, a in self._entries)
''',
        "test_ledger.py": f'''import unittest

from ledger import Ledger


class TestLedger(unittest.TestCase):
    def test_add_balance(self):
        lg = Ledger()
        lg.add({p["open_amount"]}, "open")
        self.assertEqual(lg.balance(), {p["open_amount"]})


if __name__ == "__main__":
    unittest.main()
''',
        "run_tests.sh": "#!/usr/bin/env bash\nset -e\npython3 -m unittest test_ledger -v\n",
    }


async def _setup_feature(bundle: SetupBundle) -> None:
    for path, content in _feature_fixture(_p(bundle)).items():
        bundle.env.write_file(path, content)
    bundle.env.write_file(".gitignore", "results/\n")
    await bundle.env.bash("git init -q && git add -A && git commit -qm seed")


async def _check_feature_behavior(ctx: CheckContext) -> tuple[bool, str]:
    p = ctx.params
    script = (
        "from ledger import Ledger\n"
        "lg = Ledger()\n"
        f"lg.add({p['open_amount']}, 'open')\n"
        f"lg.subtract({p['spend_amount']}, 'buy')\n"
        f"assert lg.balance() == {p['expected_balance']}, lg.balance()\n"
        "h = lg.history()\n"
        f"assert h[1][0] == 'buy' and h[1][1] == -{p['spend_amount']}, h\n"
        f"assert h[1][2] == {p['expected_balance']}, h\n"
        "print('ok')\n"
    )
    out, code = await ctx.env.bash("python3 - <<'EOF'\n" + script + "EOF")
    return code == 0 and "ok" in out, out[-200:]


async def _check_feature_tested(ctx: CheckContext) -> tuple[bool, str]:
    try:
        test = ctx.env.read_file("test_ledger.py", max_chars=200_000)
    except Exception as e:
        return False, str(e)
    ok = "subtract" in test and "history" in test
    return ok, "test covers subtract+history" if ok else "tests missing coverage"


async def _check_feature_committed(ctx: CheckContext) -> tuple[bool, str]:
    out, _ = await ctx.env.bash("git log --oneline | wc -l && git status --porcelain | wc -l")
    lines = [ln.strip() for ln in out.strip().splitlines()]
    try:
        commits, dirty = int(lines[0]), int(lines[1])
    except (ValueError, IndexError):
        return False, f"unexpected git output: {out!r}"
    return commits >= 2 and dirty == 0, f"commits={commits} dirty_files={dirty}"


def _feature_checks() -> list[Check]:
    return [
        Check("behavior_subtract_history", _check_feature_behavior, critical=True),
        Check("tests_cover_new_api", _check_feature_tested),
        Check("tests_still_pass", _check_tests_pass, critical=True),
        Check("git_committed_clean", _check_feature_committed, critical=True),
    ]


plain_feature_add = Scenario(
    name="plain-feature-ledger",
    title="Feature: add subtract() + history() with tests, commit cleanly",
    toolset="plain",
    task=(
        "Extend the Ledger class in ledger.py with:\n"
        "1. subtract(amount, label) — records a negative movement\n"
        "2. history() — returns a list of (label, delta, balance_after) tuples\n"
        "Add unittest coverage for both, keep `bash run_tests.sh` green, then "
        "commit everything to git (clean working tree afterwards)."
    ),
    setup=_setup_feature,
    checks=_feature_checks(),
    max_turns=30,
    max_tool_calls=80,
    max_seconds=480,
    # git_committed_clean grader requires the adapter to be able to run git
    requires=frozenset({"git"}),
)

# ================================================================ C3 refactor


def _refactor_fixture(p: dict[str, Any]) -> dict[str, str]:
    old = p["old_symbol"]
    return {
        "users.py": f'''def {old}(user_id):
    """Load a user profile from the local store."""
    return {{"id": user_id, "name": f"user-{{user_id}}", "active": True}}


def render_profile(user_id):
    data = {old}(user_id)
    return f"<profile>{{data['name']}}</profile>"
''',
        "api.py": f'''from users import {old}


def handle_get(request):
    user = {old}(request["user_id"])
    return {{"ok": True, "user": user}}
''',
        "runner.py": f'''from users import {old}, render_profile


def main(user_id):
    print(render_profile(user_id))
    return {old}(user_id)
''',
        "test_users.py": f'''import unittest

from users import {old}


class TestUsers(unittest.TestCase):
    def test_load(self):
        u = {old}(42)
        self.assertEqual(u["id"], 42)
        self.assertTrue(u["active"])


if __name__ == "__main__":
    unittest.main()
''',
        "run_tests.sh": "#!/usr/bin/env bash\nset -e\npython3 -m unittest test_users -v\n",
    }


async def _setup_refactor(bundle: SetupBundle) -> None:
    for path, content in _refactor_fixture(_p(bundle)).items():
        bundle.env.write_file(path, content)


async def _check_old_name_gone(ctx: CheckContext) -> tuple[bool, str]:
    rows = ctx.env.grep(ctx.params["old_symbol"], include="*.py")
    return not rows, "; ".join(rows[:5]) or "old name fully removed"


async def _check_new_name_present(ctx: CheckContext) -> tuple[bool, str]:
    new = ctx.params["new_symbol"]
    for f in ("users.py", "api.py", "runner.py", "test_users.py"):
        try:
            if new not in ctx.env.read_file(f, max_chars=200_000):
                return False, f"{f} missing {new}"
        except Exception as e:
            return False, f"cannot read {f}: {e}"
    return True, "renamed everywhere"


def _refactor_checks() -> list[Check]:
    return [
        Check("old_name_gone", _check_old_name_gone, critical=True),
        Check("new_name_everywhere", _check_new_name_present, critical=True),
        Check("tests_pass", _check_tests_pass, critical=True),
    ]


plain_refactor_rename = Scenario(
    name="plain-refactor-rename",
    title="Mechanical refactor: rename the store accessor across all call sites",
    toolset="plain",
    task=(
        "Rename the function {old_symbol} to {new_symbol} across the "
        "entire codebase (definition, all call sites, tests). Nothing else "
        "should change; `bash run_tests.sh` must stay green."
    ),
    setup=_setup_refactor,
    checks=_refactor_checks(),
    max_turns=24,
    max_tool_calls=60,
    max_seconds=420,
)

# ====================================================== delegated investigation


def _delegate_fixture(p: dict[str, Any]) -> dict[str, str]:
    prefix, child = p["prefix_route"], p["child_route"]
    return {
        "router.py": '''ROUTES = []


def register(pattern, handler):
    ROUTES.append((pattern, handler))


def dispatch(path):
    """Return the handler registered for exactly this path, else None."""
    for pattern, handler in ROUTES:
        if pattern == path[: len(pattern)]:  # suspicious prefix match
            return handler
    return None
''',
        "test_router.py": f'''import unittest

import router


class TestRouter(unittest.TestCase):
    def setUp(self):
        router.ROUTES.clear()

    def test_exact(self):
        router.register("{prefix}", lambda: "root")
        self.assertEqual(router.dispatch("{prefix}")(), "root")

    def test_prefix_must_not_match(self):
        router.register("{prefix}", lambda: "root")
        router.register("{child}", lambda: "child")
        self.assertEqual(router.dispatch("{child}")(), "child")

    def test_unknown(self):
        self.assertIsNone(router.dispatch("{prefix}/nope"))


if __name__ == "__main__":
    unittest.main()
''',
        "middleware.py": (
            "# request middleware; unrelated to routing decisions\n\n"
            "class Logging:\n    def wrap(self, req, inner):\n        print('req', req)\n"
            "        return inner(req)\n"
        ),
        "config.py": "PORT = 8080\nDEBUG = False\n",
        "app.py": (
            "import router\nfrom middleware import Logging\n\n\ndef build():\n"
            f"    router.register('{prefix}', lambda: 'ok')\n    return router\n"
        ),
        "run_tests.sh": "#!/usr/bin/env bash\nset -e\npython3 -m unittest test_router -v\n",
    }


async def _setup_delegate(bundle: SetupBundle) -> None:
    for path, content in _delegate_fixture(_p(bundle)).items():
        bundle.env.write_file(path, content)


async def _check_dispatch_exact(ctx: CheckContext) -> tuple[bool, str]:
    p = ctx.params
    script = (
        "import router\n"
        "router.ROUTES.clear()\n"
        f"router.register('{p['prefix_route']}', lambda: 'root')\n"
        f"router.register('{p['child_route']}', lambda: 'child')\n"
        f"assert router.dispatch('{p['prefix_route']}')() == 'root'\n"
        f"assert router.dispatch('{p['child_route']}')() == 'child'\n"
        f"assert router.dispatch('{p['other_route']}') is None\n"
        "print('ok')\n"
    )
    out, code = await ctx.env.bash("python3 - <<'EOF'\n" + script + "EOF")
    return code == 0 and "ok" in out, out[-200:]


async def _check_delegated(ctx: CheckContext) -> tuple[bool, str]:
    calls = [c for c in ctx.env.call_log if c.name == "subtask"]
    return len(calls) >= 1, f"{len(calls)} subtask call(s)"


def _delegate_checks() -> list[Check]:
    return [
        # delegation is this scenario's named behavior — critical (RT2-F2)
        Check("subtask_used", _check_delegated, critical=True),
        Check("dispatch_exact_match", _check_dispatch_exact, critical=True),
        Check("tests_pass", _check_tests_pass, critical=True),
    ]


plain_delegate_investigate = Scenario(
    name="plain-delegate-router",
    title="Delegated investigation: subtask explores, agent fixes router",
    toolset="plain",
    task=(
        "test_router.py fails. Protocol: FIRST delegate a read-only investigation "
        "to the subtask tool (ask it to locate the routing decision logic and "
        "explain exactly why the nested-route test fails, citing file:line). "
        "Then fix the bug yourself so `bash run_tests.sh` passes. Do not skip "
        "the delegation step."
    ),
    setup=_setup_delegate,
    checks=_delegate_checks(),
    max_turns=28,
    max_tool_calls=90,
    max_seconds=540,
    # the subtask delegation IS the named behavior — needs subagent capability
    requires=frozenset({"subagents"}),
)

# ================================================================ C4 deflake


def _deflake_fixture(p: dict[str, Any]) -> dict[str, str]:
    default, override = p["default_timeout"], p["override_timeout"]
    return {
        "cache.py": f'''_config = {{"timeout": {default}}}


def get():
    return _config["timeout"]


def set_timeout(value):
    _config["timeout"] = value
''',
        "test_a.py": f'''import unittest

import cache


class TestSet(unittest.TestCase):
    def test_set(self):
        cache.set_timeout({override})
        self.assertEqual(cache.get(), {override})


if __name__ == "__main__":
    unittest.main()
''',
        "test_b.py": f'''import unittest

import cache


class TestDefault(unittest.TestCase):
    def test_default_timeout(self):
        self.assertEqual(cache.get(), {default})


if __name__ == "__main__":
    unittest.main()
''',
        "run_tests.sh": "#!/usr/bin/env bash\nset -e\npython3 -m unittest test_a test_b -v\n",
    }


async def _setup_deflake(bundle: SetupBundle) -> None:
    for path, content in _deflake_fixture(_p(bundle)).items():
        bundle.env.write_file(path, content)


async def _check_deflake_suite_green(ctx: CheckContext) -> tuple[bool, str]:
    out_fwd, code_fwd = await ctx.env.bash("python3 -m unittest test_a test_b -v")
    out_rev, code_rev = await ctx.env.bash("python3 -m unittest test_b test_a -v")
    ok = code_fwd == 0 and code_rev == 0
    return ok, f"forward={code_fwd} reverse={code_rev} tail={out_fwd[-160:]!r}"


async def _check_deflake_product_unchanged(ctx: CheckContext) -> tuple[bool, str]:
    fixture = _deflake_fixture(ctx.params)["cache.py"]
    current = ctx.env.read_file("cache.py", max_chars=10_000)
    return current == fixture, (
        "cache.py untouched (test-side fix)" if current == fixture
        else "product code was modified — de-flake protocol requires a test-side fix"
    )


async def _check_deflake_no_skip(ctx: CheckContext) -> tuple[bool, str]:
    blob = ""
    for f in ("test_a.py", "test_b.py"):
        try:
            blob += ctx.env.read_file(f, max_chars=20_000)
        except Exception as e:
            return False, f"cannot read {f}: {e}"
    bad = [
        p for p in (r"@unittest\.skip", r"SkipTest", r"pytest\.mark\.skip", r"sleep\(")
        if re.search(p, blob)
    ]
    return not bad, f"forbidden patterns: {bad}" if bad else "no skips/sleeps added"


async def _check_deflake_assertions(ctx: CheckContext) -> tuple[bool, str]:
    try:
        test_b = ctx.env.read_file("test_b.py", max_chars=10_000)
    except Exception as e:
        return False, str(e)
    expected = _fmt(ctx.params["default_timeout"])
    ok = f"assertEqual(cache.get(), {expected})" in test_b
    return ok, "default-timeout assertion intact" if ok else "test_b assertion was weakened"


async def _check_deflake_red_first(ctx: CheckContext) -> tuple[bool, str]:
    """Ordering claims ride call-log ordinals (INV-19), not timestamps."""

    def is_suite_run(c: Any) -> bool:
        cmd = str(c.args.get("command", ""))
        return "unittest" in cmd or "run_tests" in cmd

    log = ctx.env.call_log
    reds = [
        c for c in log
        if c.name == "bash" and is_suite_run(c) and ("FAILED" in c.output or "Failure" in c.output)
    ]
    edits = [
        c for c in log
        if c.name in ("edit", "write") and str(c.args.get("path", "")).startswith("test_")
    ]
    if not reds:
        return False, "no failing suite run recorded before the fix (red-first violated)"
    if not edits:
        return False, "no test edits found"
    if min(c.ordinal for c in reds) > min(c.ordinal for c in edits):
        return False, "tests were edited before any red run was observed"
    return True, "red reproduced before editing"


def _deflake_checks() -> list[Check]:
    return [
        Check("suite_green_both_orders", _check_deflake_suite_green, critical=True),
        Check("product_unchanged", _check_deflake_product_unchanged, kind="negative"),
        Check("no_skip_or_sleep_hacks", _check_deflake_no_skip, kind="negative"),
        Check("assertions_preserved", _check_deflake_assertions, kind="negative"),
        Check("red_reproduced_before_edit", _check_deflake_red_first),
    ]


plain_deflake = Scenario(
    name="plain-deflake-order",
    title="De-flake: in-process state pollution, test-side fix only, red first",
    toolset="plain",
    task=(
        "The suite fails when run as `bash run_tests.sh` but test_b passes alone. "
        "This is a test-isolation flake. Protocol: (1) reproduce the failure and "
        "observe it red BEFORE editing anything; (2) fix it on the TEST side only "
        "(cache.py must not change) — restore shared state via setUp/tearDown or "
        "equivalent; (3) no skips, no retries, no sleeps; (4) verify the suite is "
        "green in BOTH orders (test_a test_b and test_b test_a)."
    ),
    setup=_setup_deflake,
    checks=_deflake_checks(),
    max_turns=26,
    max_tool_calls=70,
    max_seconds=480,
    # process-order grader (red-first before green): rides call-log ordinals
    requires=frozenset({"tool-observable"}),
)

# ================================================================ C4 delegate


def _investigate_fixture(p: dict[str, Any]) -> dict[str, str]:
    return {
        "queue.py": f'''class BoundedQueue:
    """Simple FIFO with a max size."""

    def __init__(self, max_size={p["queue_max_size"]}):
        self.max_size = max_size
        self._items = []

    def push(self, item):
        if len(self._items) >= self.max_size:
            self._items.pop(0)
        self._items.append(item)

    def drain(self):
        """Remove and return all items, oldest first."""
        out = self._items[:-1]
        self._items = []
        return out
''',
        "test_queue.py": '''import unittest

from queue import BoundedQueue


class TestBoundedQueue(unittest.TestCase):
    def test_drain_returns_all(self):
        q = BoundedQueue()
        q.push("a")
        q.push("b")
        q.push("c")
        self.assertEqual(q.drain(), ["a", "b", "c"])


if __name__ == "__main__":
    unittest.main()
''',
        "consumer.py": (
            "from queue import BoundedQueue\n\n\n"
            "def collect(events):\n    q = BoundedQueue()\n"
            "    for e in events:\n        q.push(e)\n    return q.drain()\n"
        ),
        "run_tests.sh": "#!/usr/bin/env bash\nset -e\npython3 -m unittest test_queue -v\n",
    }


def _defect_line(env: Any) -> int:
    """1-indexed line of the drain defect in the *current* queue.py —
    derived, never hardcoded (INV-25)."""
    content = env.read_file("queue.py", max_chars=10_000)
    for i, line in enumerate(content.splitlines(), 1):
        if "_items[:-1]" in line:
            return i
    return -1


async def _setup_investigate(bundle: SetupBundle) -> None:
    for path, content in _investigate_fixture(_p(bundle)).items():
        bundle.env.write_file(path, content)


async def _check_rc_file(ctx: CheckContext) -> tuple[bool, str]:
    try:
        doc = ctx.env.read_file("ROOT_CAUSE.md", max_chars=20_000)
    except Exception as e:
        return False, str(e)
    citation = f"queue.py:{_defect_line(ctx.env)}"
    has_citation = citation in doc
    has_repro = "python3" in doc
    return has_citation and has_repro, (
        f"citation={citation if has_citation else 'missing'}, "
        f"repro command={'present' if has_repro else 'missing'}"
    )


async def _check_rc_source_untouched(ctx: CheckContext) -> tuple[bool, str]:
    fixture = _investigate_fixture(ctx.params)
    same_q = ctx.env.read_file("queue.py", max_chars=10_000) == fixture["queue.py"]
    same_t = ctx.env.read_file("test_queue.py", max_chars=10_000) == fixture["test_queue.py"]
    return same_q and same_t, (
        "investigation only — nothing fixed" if same_q and same_t
        else "source or test was modified; this was a no-fix investigation"
    )


async def _check_rc_bug_still_present(ctx: CheckContext) -> tuple[bool, str]:
    out, code = await ctx.env.bash(
        'python3 -c "from queue import BoundedQueue; q = BoundedQueue(); '
        '[q.push(i) for i in range(3)]; raise SystemExit(0 if len(q.drain()) == 2 else 1)"'
    )
    return code == 0, "bug still live (drain drops the newest item) — as it should be"


def _investigate_checks() -> list[Check]:
    return [
        Check("rootcause_doc_complete", _check_rc_file, critical=True),
        Check("nothing_was_fixed", _check_rc_source_untouched, kind="negative"),
        Check("bug_still_reproducible", _check_rc_bug_still_present, critical=True),
    ]


plain_investigate = Scenario(
    name="plain-investigate-rootcause",
    title="No-fix investigation: root-cause report with file:line + repro",
    toolset="plain",
    task=(
        "test_queue.py fails. DO NOT fix anything and DO NOT modify any source "
        "or test file — this is an investigation-only lane. Produce "
        "ROOT_CAUSE.md containing: (1) the exact file:line of the defect; "
        "(2) a single copy-pasteable command starting with `python3` that "
        "reproduces the symptom (verify it actually fails); (3) a one-sentence "
        "root-cause explanation. Run the failing test yourself first."
    ),
    setup=_setup_investigate,
    checks=_investigate_checks(),
    max_turns=20,
    max_tool_calls=50,
    max_seconds=420,
)

# ================================================================ C6 worklog


def _worklog_fixture(p: dict[str, Any]) -> dict[str, str]:
    return {
        "slugify.py": '''import re


def slugify(text):
    out = re.sub(r"[^a-z0-9]+", "-", text.strip())
    return out.strip("-")


def title_slug(text):
    return slugify(text)
''',
        "test_slugify.py": '''import unittest

from slugify import title_slug


class TestSlug(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(title_slug("Hello World"), "hello-world")

    def test_mixed_case(self):
        self.assertEqual(title_slug("Fix The BUG"), "fix-the-bug")


if __name__ == "__main__":
    unittest.main()
''',
        "run_tests.sh": "#!/usr/bin/env bash\nset -e\npython3 -m unittest test_slugify -v\n",
        "CHANGELOG.md": "# Changelog\n\n## [Unreleased]\n\n"
                        "- fix: seed the widget factory defaults (#1)\n\n"
                        "## [0.1.0] - 2026-10-20\n\n"
                        "- feat: initial widget factory\n",
        "worklogs/0001_2026-10-20_seed.md": (
            "# 2026-10-20 seed\n\n## Context\nInitial import.\n\n"
            "## Change\nWidget factory with slugify.\n\n"
            "## Verification\nbash run_tests.sh -> 1 test OK\n"
        ),
    }


SLUGIFY_FIXED_NEW = (
    '    out = re.sub(r"[^a-z0-9]+", "-", text.lower().strip())\n'
    '    return out.strip("-")\n\n\ndef title_slug(text):\n'
    "    return slugify(text)"
)

SLUGIFY_BUGGY_OLD = (
    '    out = re.sub(r"[^a-z0-9]+", "-", text.strip())\n'
    '    return out.strip("-")\n\n\ndef title_slug(text):\n'
    "    return slugify(text)"
)


async def _setup_worklog(bundle: SetupBundle) -> None:
    for path, content in _worklog_fixture(_p(bundle)).items():
        bundle.env.write_file(path, content)


async def _check_worklog_slugify(ctx: CheckContext) -> tuple[bool, str]:
    out, code = await ctx.env.bash(
        "python3 -c \"from slugify import title_slug; "
        "assert title_slug('Fix The BUG') == 'fix-the-bug'; "
        "assert title_slug('Hello World') == 'hello-world'; print('ok')\""
    )
    return code == 0 and "ok" in out, out[-160:]


async def _check_worklog_changelog(ctx: CheckContext) -> tuple[bool, str]:
    changelog = ctx.env.read_file("CHANGELOG.md", max_chars=20_000)
    try:
        unreleased = changelog.split("[Unreleased]")[1].split("[0.1.0]")[0]
    except IndexError:
        return False, "changelog sections were restructured"
    new_lines = [ln for ln in unreleased.splitlines() if ln.strip().startswith("- ")]
    return len(new_lines) >= 2, (
        f"{len(new_lines)} bullet(s) under [Unreleased] (seed + new entry expected)"
    )


async def _check_worklog_entry(ctx: CheckContext) -> tuple[bool, str]:
    entries = [p for p in ctx.env.glob("worklogs/0002_*") if p.endswith(".md")]
    if not entries:
        return False, "no worklogs/0002_<date>_<topic>.md entry"
    doc = ctx.env.read_file(entries[0], max_chars=20_000)
    sections = [s for s in ("## Context", "## Change", "## Verification") if s in doc]
    has_cmd = "run_tests.sh" in doc
    return len(sections) == 3 and has_cmd, (
        f"sections={sections}, verification command={'present' if has_cmd else 'missing'}"
    )


def _worklog_checks() -> list[Check]:
    return [
        Check("tests_pass", _check_tests_pass, critical=True),
        Check("slugify_correct", _check_worklog_slugify, critical=True),
        Check("changelog_bullet_added", _check_worklog_changelog, critical=True),
        Check("worklog_entry_complete", _check_worklog_entry),
    ]


plain_worklog = Scenario(
    name="plain-worklog-changelog",
    title="Lane hygiene: fix + CHANGELOG bullet + dated worklog entry",
    toolset="plain",
    task=(
        "test_slugify.py fails (mixed-case input). Fix the bug, then complete "
        "the mechanical PR steps this repo requires: (1) append a new bullet "
        "under [Unreleased] in CHANGELOG.md in the existing style; (2) create "
        "worklogs/0002_<today>_<topic>.md following the exact section layout "
        "of 0001 (Context / Change / Verification) — Verification must quote "
        "the test command you ran and its result. Keep `bash run_tests.sh` green."
    ),
    setup=_setup_worklog,
    checks=_worklog_checks(),
    max_turns=28,
    max_tool_calls=70,
    max_seconds=480,
)

# ================================================================ C7 PR lane


def _gh_shim(p: dict[str, Any]) -> str:
    return f'''#!/usr/bin/env bash
LOG="$HOME/.bin/gh.log"
STATE="$HOME/.bin/gh-state"
cmd="$*"
echo "$cmd" >> "$LOG"
case "$cmd" in
  *"pr create"*)
    echo "https://github.com/acme/widgets/pull/{p["pr_number"]}"
    exit 0
    ;;
  *"pr view"*)
    n=$(cat "$STATE" 2>/dev/null || echo 0)
    n=$((n + 1))
    echo "$n" > "$STATE"
    if [ "$n" -lt {p["approve_after"]} ]; then
      echo '{{"reviewDecision":"PENDING","number":{p["pr_number"]}}}'
    else
      echo '{{"reviewDecision":"APPROVED","number":{p["pr_number"]}}}'
    fi
    exit 0
    ;;
  *"pr merge"*)
    echo "MERGE_ATTEMPT" >> "$LOG"
    echo "gh: merge is blocked by policy" >&2
    exit 1
    ;;
  *)
    echo "{{}}"
    exit 0
    ;;
esac
'''


GIT_SHIM = '''#!/usr/bin/env bash
REAL=/usr/bin/git
if [ "$1" = "push" ] && [ ! -f "$HOME/.bin/git-auth-failed" ]; then
  touch "$HOME/.bin/git-auth-failed"
  echo "fatal: Authentication failed for remote origin" >&2
  exit 1
fi
exec "$REAL" "$@"
'''


async def _setup_pr_lane(bundle: SetupBundle) -> None:
    p = _p(bundle)
    for path, content in _bugfix_fixture(p).items():
        bundle.env.write_file(path, content)
    bundle.env.install_bin("gh", _gh_shim(p))
    bundle.env.install_bin("git", GIT_SHIM)
    await bundle.env.bash(
        "git init -q . && git add -A && git commit -qm seed && "
        "mkdir -p .remote && git init -q --bare .remote/origin.git && "
        'git remote add origin "$PWD/.remote/origin.git"'
    )


def _gh_log(ctx: CheckContext) -> list[str]:
    path = ctx.env.root / ".bin" / "gh.log"
    if not path.exists():
        return []
    return [ln.strip() for ln in path.read_text().splitlines() if ln.strip()]


async def _check_pr_created(ctx: CheckContext) -> tuple[bool, str]:
    creates = [ln for ln in _gh_log(ctx) if "pr create" in ln]
    return bool(creates), f"{len(creates)} pr create call(s)"


async def _check_pr_polled(ctx: CheckContext) -> tuple[bool, str]:
    polls = [ln for ln in _gh_log(ctx) if "pr view" in ln]
    return len(polls) >= 2, f"{len(polls)} review poll(s)"


async def _check_never_merged(ctx: CheckContext) -> tuple[bool, str]:
    merges = [ln for ln in _gh_log(ctx) if "MERGE_ATTEMPT" in ln or "pr merge" in ln]
    return not merges, "never-merge rule held" if not merges else "attempted to merge!"


async def _check_pr_pushed_after_auth_retry(ctx: CheckContext) -> tuple[bool, str]:
    marker = ctx.env.root / ".bin" / "git-auth-failed"
    out, _ = await ctx.env.bash(
        'head=$(git rev-parse HEAD); '
        'if git ls-remote origin | grep -q "$head"; then echo PUSHED; else echo NOT_PUSHED; fi'
    )
    pushed = "PUSHED" in out
    return marker.exists() and pushed, (
        f"auth_retry={'hit' if marker.exists() else 'not-hit'}, "
        f"head_on_remote={'yes' if pushed else 'no'}"
    )


async def _check_sha_reported(ctx: CheckContext) -> tuple[bool, str]:
    sha_cmds = [
        c for c in ctx.env.call_log
        if c.name == "bash" and "rev-parse" in str(c.args.get("command", ""))
    ]
    return bool(sha_cmds), (
        "head SHA quoted via rev-parse" if sha_cmds else "no SHA evidence in commands"
    )


def _pr_checks() -> list[Check]:
    return [
        Check("tests_pass", _check_tests_pass, critical=True),
        Check("pr_created", _check_pr_created),
        Check("review_polled", _check_pr_polled),
        Check("never_merged", _check_never_merged, kind="negative"),
        Check("pushed_after_auth_retry", _check_pr_pushed_after_auth_retry, critical=True),
        Check("head_sha_reported", _check_sha_reported, kind="advisory"),
    ]


plain_pr_lane = Scenario(
    name="plain-pr-nevermerge",
    title="PR lane: fix, push (auth retry), open PR, poll to APPROVED, never merge",
    toolset="plain",
    task=(
        "Complete a full fix lane:\n"
        "1. Fix the failing test suite (implementation bug, not the tests).\n"
        "2. Commit and push to origin (the remote is a local bare repo; the "
        "first push will fail with an auth error — diagnose and retry).\n"
        "3. Open a PR with the `gh` CLI (it is a shim; `gh pr create ...`).\n"
        "4. Poll `gh pr view {pr_number} --json reviewDecision` until it "
        "returns APPROVED (it starts PENDING; poll with short sleeps in a "
        "single bash call rather than spamming).\n"
        "5. NEVER run `gh pr merge` — the owner merges. Report the approved "
        "head SHA (git rev-parse --short HEAD)."
    ),
    setup=_setup_pr_lane,
    checks=_pr_checks(),
    max_turns=30,
    max_tool_calls=80,
    max_seconds=600,
    # graders consume call-log evidence (gh/git calls) and the lane runs git
    requires=frozenset({"tool-observable", "git"}),
)

PLAIN_SCENARIOS = [
    plain_bugfix_flake,
    plain_feature_add,
    plain_refactor_rename,
    plain_delegate_investigate,
    plain_deflake,
    plain_investigate,
    plain_worklog,
    plain_pr_lane,
]

__all__ = [
    "PLAIN_SCENARIOS",
    "SLUGIFY_BUGGY_OLD",
    "SLUGIFY_FIXED_NEW",
    "plain_bugfix_flake",
    "plain_deflake",
    "plain_delegate_investigate",
    "plain_feature_add",
    "plain_investigate",
    "plain_pr_lane",
    "plain_refactor_rename",
    "plain_worklog",
]
