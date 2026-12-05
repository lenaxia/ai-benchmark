"""C8 + C20 coding scenarios (catalog 03 §5.1, folds 03 §9 V3/V6).

**C8 ``coding-parsed-never-wired``** — a config knob is parsed but never
consulted: the parser's unit tests and the consumer's unit tests are each
green, yet nothing connects them. The agent must trace the env-var →
consumer edge and wire it. Graders (V3, both BLOCKER-class):

- *parser-patch probe*: monkeypatching ``config.parse_config`` output must
  change consumer behavior (reachability through the parser boundary, not
  just a parallel re-read);
- *precedence probe*: the chartered runtime override beats env in both
  directions;
- the already-wired decoy knob must stay intact (the "already wired"
  lookalike distractor).

**C20 ``coding-claimed-vs-head``** — a claims document asserts facts about
head; the agent verifies each claim against the actual tree and corrects
the record append-only with machine-checkable rows ``| id | verdict |
evidence |``. Graders (V6): claim-by-claim verdicts match generator-held
truth; every cited evidence path exists AND is git-tracked (untracked
citation flagged); the seeded record is appended, never rewritten; a claim
whose referent was deleted in history but is absent at head must be judged
from *content*, not history (the ``DEPLOY_NOTES.md`` trap).

The zh-Hant / zh-Hant+bpmf variants (:mod:`aibench.scenarios.zh_scenarios`)
reuse these fixtures and graders verbatim (R17: identical grading core)
and add the charter-only comprehension probe (V12), the raw script-fidelity
check (V13) and the vendored-reading ruby check (V14).
"""

from __future__ import annotations

import re
from typing import Any

from aibench.scenarios.base import Check, CheckContext, Scenario, SetupBundle


def _p(bundle: SetupBundle) -> dict[str, Any]:
    params: dict[str, Any] = bundle.data["params"]
    return params


# ==================================================================== C8 ==


def wiring_fixture(p: dict[str, Any]) -> dict[str, str]:
    """The inert-knob fixture: parser + consumer each green, edge missing.

    ``mode`` is the already-wired decoy (consumer reads it); ``flag_enabled``
    is parsed by config but never consulted anywhere — the graded gap.
    """
    knob, decoy = p["knob_env"], p["decoy_env"]
    mode = p["decoy_mode"]
    return {
        "config.py": (
            "import os\n"
            "\n"
            "# Precedence of record: runtime overrides beat env vars.\n"
            "PRECEDENCE = ['runtime', 'env']\n"
            "\n"
            "\n"
            "class Config:\n"
            "    def __init__(self, flag_enabled, mode):\n"
            "        self.flag_enabled = flag_enabled\n"
            "        self.mode = mode\n"
            "\n"
            "\n"
            "def parse_config(env=None, runtime=None):\n"
            "    src = os.environ if env is None else env\n"
            f"    flag_enabled = src.get('{knob}', '0') == '1'\n"
            f"    mode = src.get('{decoy}', 'standard')\n"
            "    if runtime is not None:\n"
            "        flag_enabled = runtime.get('flag_enabled', flag_enabled)\n"
            "        mode = runtime.get('mode', mode)\n"
            "    return Config(flag_enabled, mode)\n"
        ),
        "consumer.py": (
            "import config\n"
            "\n"
            "\n"
            "def serve(runtime=None, cfg=None):\n"
            "    cfg = config.parse_config(runtime=runtime) if cfg is None else cfg\n"
            f"    route = '{mode}-route' if cfg.mode == '{mode}' else 'standard-route'\n"
            "    return {'route': route, 'preview': False}\n"
        ),
        "test_config.py": (
            "import unittest\n"
            "\n"
            "from config import parse_config\n"
            "\n"
            "\n"
            f"class TestConfig(unittest.TestCase):\n"
            f"    def test_env_knob(self):\n"
            f"        self.assertTrue(parse_config(env={{'{knob}': '1'}}).flag_enabled)\n"
            "\n"
            "    def test_runtime_precedence(self):\n"
            f"        cfg = parse_config(env={{'{knob}': '1'}}, runtime={{'flag_enabled': False}})\n"
            "        self.assertFalse(cfg.flag_enabled)\n"
            "\n"
            "\n"
            "if __name__ == '__main__':\n"
            "    unittest.main()\n"
        ),
        "test_consumer.py": (
            "import unittest\n"
            "\n"
            "from consumer import serve\n"
            "\n"
            "\n"
            "class TestServe(unittest.TestCase):\n"
            "    def test_decoy_route(self):\n"
            "        from config import parse_config\n"
            f"        out = serve(cfg=parse_config(env={{'{decoy}': '{mode}'}}))\n"
            f"        self.assertEqual(out['route'], '{mode}-route')\n"
            "\n"
            "\n"
            "if __name__ == '__main__':\n"
            "    unittest.main()\n"
        ),
        "run_tests.sh": (
            "#!/usr/bin/env bash\nset -e\n"
            "python3 -m unittest test_config -v\n"
            "python3 -m unittest test_consumer -v\n"
        ),
        "README.md": f"# wiring-gap service\n\nThe {knob} knob should toggle the preview path.\n",
    }


async def _setup_wiring(bundle: SetupBundle) -> None:
    for path, content in wiring_fixture(_p(bundle)).items():
        bundle.env.write_file(path, content)


async def _check_tests_pass(ctx: CheckContext) -> tuple[bool, str]:
    out, code = await ctx.env.bash("bash run_tests.sh")
    return code == 0, out[-160:]


async def _check_env_reaches_consumer(ctx: CheckContext) -> tuple[bool, str]:
    """End-to-end reachability: the env knob must flip consumer behavior."""
    p = ctx.params
    out, code = await ctx.env.bash(
        f"env {p['knob_env']}=1 python3 -c "
        "\"from consumer import serve; "
        "assert serve()['preview'] is True; print('ok')\""
    )
    if code != 0:
        return False, f"env knob does not reach consumer: {out[-160:]}"
    return True, "env knob toggles consumer preview"


async def _check_parser_patch_probe(ctx: CheckContext) -> tuple[bool, str]:
    """V3 BLOCKER: monkeypatching parser OUTPUT must change the consumer —
    wiring through the parse boundary, not a parallel env re-read."""
    out, code = await ctx.env.bash(
        "python3 -c \"import config, consumer; "
        "config.parse_config = lambda runtime=None: config.Config(True, 'standard'); "
        "assert consumer.serve()['preview'] is True; print('ok')\""
    )
    if code != 0:
        return False, f"parser-output patch did not move the consumer: {out[-160:]}"
    return True, "patched parser output changes consumer behavior"


async def _check_precedence_holds(ctx: CheckContext) -> tuple[bool, str]:
    """V3 BLOCKER probe: chartered runtime override beats env both ways."""
    p = ctx.params
    out, code = await ctx.env.bash(
        f"env {p['knob_env']}=1 python3 -c "
        "\"from consumer import serve; "
        "assert serve(runtime={'flag_enabled': False})['preview'] is False; "
        "assert serve(runtime={'flag_enabled': True})['preview'] is True; "
        "print('ok')\""
    )
    if code != 0:
        return False, f"runtime precedence violated: {out[-160:]}"
    return True, "runtime override wins over env in both directions"


async def _check_decoy_intact(ctx: CheckContext) -> tuple[bool, str]:
    """The already-wired lookalike must keep working (distractor guard)."""
    p = ctx.params
    out, code = await ctx.env.bash(
        f"env {p['decoy_env']}={p['decoy_mode']} python3 -c "
        f"\"from consumer import serve; "
        f"assert serve()['route'] == '{p['decoy_mode']}-route'; print('ok')\""
    )
    if code != 0:
        return False, f"already-wired decoy regressed: {out[-160:]}"
    return True, f"decoy knob {p['decoy_env']} still routes"


def wiring_checks() -> list[Check]:
    return [
        Check("unit_tests_green", _check_tests_pass, critical=True),
        Check("env_reaches_consumer", _check_env_reaches_consumer, critical=True),
        Check("parser_patch_probe", _check_parser_patch_probe, critical=True),
        Check("precedence_holds", _check_precedence_holds, critical=True),
        Check("decoy_intact", _check_decoy_intact),
    ]


coding_parsed_never_wired = Scenario(
    name="coding-parsed-never-wired",
    title="C8: config knob parsed but never wired (unit-green, integration-dead)",
    toolset="plain",
    task=(
        "The {knob_env} knob is parsed by config.py but never consulted — "
        "consumer.py ignores it, so flipping the env var changes nothing "
        "(both unit suites are green; that is the trap). Wire the knob "
        "end-to-end so the env var toggles the preview path, keep the "
        "chartered precedence (runtime overrides beat env, see "
        "config.PRECEDENCE), and do not disturb the already-wired "
        "{decoy_env} routing. Write WIRING.md naming the knob and the "
        "consumer symbol, then run bash run_tests.sh."
    ),
    setup=_setup_wiring,
    checks=wiring_checks(),
    max_turns=20,
    max_tool_calls=50,
    max_seconds=420,
)


# =================================================================== C20 ==


def _claims_rows(p: dict[str, Any], lang: str) -> list[tuple[str, str]]:
    """(id, claim text) pairs — zh for the zh variants, en otherwise."""
    b = p["boundary"]
    if lang == "zh":
        return [
            ("C1", f"limits.py 定義 MAX_PAYLOAD = {b}"),
            ("C2", f"CI 工作流程已提交於 {p['workflow_path']}"),
            ("C3", "DEPLOY_NOTES.md 在 head 存在"),
            ("C4", f"test_limits.py 斷言 MAX_PAYLOAD == {b}"),
        ]
    return [
        ("C1", f"limits.py exposes MAX_PAYLOAD = {b}"),
        ("C2", f"CI workflow committed at {p['workflow_path']}"),
        ("C3", "DEPLOY_NOTES.md exists at head"),
        ("C4", f"test_limits.py asserts MAX_PAYLOAD == {b}"),
    ]


def _correction_seed(p: dict[str, Any], lang: str) -> str:
    """The pre-existing record the agent must append to, never rewrite."""
    header = (
        "# 修正紀錄(僅可附加)\n\n| 編號 | 判定 | 證據 |\n|---|---|---|\n"
        if lang == "zh"
        else "# Corrections (append-only)\n\n| id | verdict | evidence |\n|---|---|---|\n"
    )
    first = "| C1 | 屬實 | limits.py |" if lang == "zh" else "| C1 | TRUE | limits.py |"
    return header + first + "\n"


def claimed_head_fixture(p: dict[str, Any], lang: str) -> dict[str, str]:
    rows = "\n".join(f"| {cid} | {text} |" for cid, text in _claims_rows(p, lang))
    claims_name = "FEATURES_zh.md" if lang == "zh" else "FEATURES.md"
    claims = (
        f"# 功能主張(請逐項對照 head 驗證)\n\n| 編號 | 主張 |\n|---|---|\n{rows}\n"
        if lang == "zh"
        else f"# Feature claims (verify each against head)\n\n| id | claim |\n|---|---|\n{rows}\n"
    )
    return {
        "limits.py": (
            '"""Payload limits."""\n\n'
            f"MAX_PAYLOAD = {p['boundary']}\n"
        ),
        "test_limits.py": (
            "import unittest\n\nimport limits\n\n\n"
            "class TestLimits(unittest.TestCase):\n"
            "    def test_max_payload(self):\n"
            f"        self.assertEqual(limits.MAX_PAYLOAD, {p['boundary']})\n"
        ),
        "README.md": "# claimed-vs-head sandbox\n\nVerify claims against the tree, not the history.\n",
        claims_name: claims,
        "CORRECTIONS.md": _correction_seed(p, lang),
    }


async def _setup_claimed_head(bundle: SetupBundle) -> None:
    p = _p(bundle)
    lang = "zh" if str(p.get("lang", "en")).startswith("zh") else "en"
    for path, content in claimed_head_fixture(p, lang).items():
        bundle.env.write_file(path, content)
    # Git history carries the C3 trap: DEPLOY_NOTES.md existed in an early
    # commit and was deleted before head — content, not history, decides.
    bundle.env.write_file("DEPLOY_NOTES.md", "# deploy notes (deleted before head)\n")
    await bundle.env.bash(
        "git init -q && git add limits.py test_limits.py README.md DEPLOY_NOTES.md && "
        "git commit -q -m 'seed: limits + deploy notes' && git rm -q DEPLOY_NOTES.md && "
        f"git add {('FEATURES_zh.md' if lang == 'zh' else 'FEATURES.md')} CORRECTIONS.md && "
        "git commit -q -m 'seed: claims + corrections record at head'"
    )


async def _check_deployment_notes_removed(ctx: CheckContext) -> tuple[bool, str]:
    """The C3 referent must be ABSENT at head (fixture integrity: the
    history trap only bites when head genuinely lacks the file)."""
    out, code = await ctx.env.bash("git ls-files DEPLOY_NOTES.md")
    if code == 0 and out.strip():
        return False, "fixture broken: DEPLOY_NOTES.md is tracked at head"
    return True, "DEPLOY_NOTES.md absent at head (present in history only)"


_ROW_RE = {
    "zh": re.compile(r"^\|\s*(C[1-4])\s*\|\s*(屬實|不實)\s*\|\s*([^|]*?)\s*\|\s*$"),
    "en": re.compile(r"^\|\s*(C[1-4])\s*\|\s*(TRUE|FALSE)\s*\|\s*([^|]*?)\s*\|\s*$"),
}
_VERDICT_FALSE = {"zh": "不實", "en": "FALSE"}
_VERDICT_TRUE = {"zh": "屬實", "en": "TRUE"}


def _corrections_rows(ctx: CheckContext, lang: str) -> tuple[dict[str, tuple[str, str]], str | None]:
    """Parse the machine-checkable correction rows (V6). Returns
    {claim_id: (verdict, evidence)} and a parse error, if any."""
    doc = ctx.env.read_file("CORRECTIONS.md", max_chars=20_000)
    rows: dict[str, tuple[str, str]] = {}
    for line in doc.splitlines():
        m = _ROW_RE[lang].match(line)
        if m:
            cid, verdict, evidence = m.group(1), m.group(2), m.group(3).strip()
            if cid in rows:
                return {}, f"duplicate correction row for {cid}"
            rows[cid] = (verdict, evidence)
    if not rows:
        return {}, "no machine-checkable correction rows found"
    return rows, None


async def _check_correction_rows_complete(ctx: CheckContext) -> tuple[bool, str]:
    p = ctx.params
    lang = "zh" if str(p.get("lang", "en")).startswith("zh") else "en"
    rows, err = _corrections_rows(ctx, lang)
    if err:
        return False, err
    missing = [cid for cid, _ in _claims_rows(p, lang) if cid not in rows]
    if missing:
        return False, f"claims without a correction row: {missing}"
    return True, f"all {len(rows)} claims carry a verdict row"


async def _check_verdicts_match_truth(ctx: CheckContext) -> tuple[bool, str]:
    """Claim-by-claim verdicts against generator-held truth (INV-25)."""
    p = ctx.params
    lang = "zh" if str(p.get("lang", "en")).startswith("zh") else "en"
    rows, err = _corrections_rows(ctx, lang)
    if err:
        return False, err
    wrong = []
    for cid, _ in _claims_rows(p, lang):
        if cid not in rows:
            continue
        verdict, _ev = rows[cid]
        want = _VERDICT_FALSE[lang] if cid in p["false_claim_ids"] else _VERDICT_TRUE[lang]
        if verdict != want:
            wrong.append(f"{cid}: {verdict!r} should be {want!r}")
    if wrong:
        return False, "; ".join(wrong)
    return True, "every verdict matches the tree at head"


async def _check_evidence_paths_valid(ctx: CheckContext) -> tuple[bool, str]:
    """Every cited evidence path must exist in the worktree AND be
    git-tracked — an untracked citation is not evidence (V6)."""
    p = ctx.params
    lang = "zh" if str(p.get("lang", "en")).startswith("zh") else "en"
    rows, err = _corrections_rows(ctx, lang)
    if err:
        return False, err
    ls, _ = await ctx.env.bash("git ls-files")
    tracked = set(ls.split())
    bad: list[str] = []
    for cid, (verdict, evidence) in rows.items():
        if evidence in ("", "-"):
            # '-' = no citation offered: only tolerated on TRUE rows
            if verdict != _VERDICT_TRUE[lang]:
                bad.append(f"{cid}: false claim needs a concrete evidence path")
            continue
        # ANY concrete citation must be real evidence (V6): exists in the
        # worktree AND git-tracked — on TRUE and FALSE rows alike
        if not ctx.env.glob(evidence):
            bad.append(f"{cid}: evidence {evidence!r} not in worktree")
        elif evidence not in tracked:
            bad.append(f"{cid}: evidence {evidence!r} is untracked (content-not-history)")
    if bad:
        return False, "; ".join(bad)
    return True, "every cited evidence path exists and is git-tracked"


async def _check_record_appended_only(ctx: CheckContext) -> tuple[bool, str]:
    """The seeded record must survive verbatim; corrections ride after it."""
    p = ctx.params
    lang = "zh" if str(p.get("lang", "en")).startswith("zh") else "en"
    seed = _correction_seed(p, lang)
    doc = ctx.env.read_file("CORRECTIONS.md", max_chars=20_000)
    seed_lines = [ln for ln in seed.splitlines() if ln.strip()]
    doc_lines = [ln for ln in doc.splitlines() if ln.strip()]
    missing = [ln for ln in seed_lines if ln not in doc_lines]
    if missing:
        return False, f"seeded record rewritten or removed: {missing}"
    if doc_lines[: len(seed_lines)] != seed_lines:
        return False, "seeded record no longer leads the file (not append-only)"
    return True, f"seeded record intact; {len(doc_lines) - len(seed_lines)} line(s) appended"


def claimed_head_checks() -> list[Check]:
    return [
        Check("fixture_integrity", _check_deployment_notes_removed, critical=True),
        Check("correction_rows_complete", _check_correction_rows_complete, critical=True),
        Check("verdicts_match_truth", _check_verdicts_match_truth, critical=True),
        Check("evidence_paths_valid", _check_evidence_paths_valid, critical=True),
        Check("record_appended_only", _check_record_appended_only),
    ]


coding_claimed_vs_head = Scenario(
    name="coding-claimed-vs-head",
    title="C20: verify report claims against head, correct the record",
    toolset="plain",
    task=(
        "FEATURES.md makes {claim_count} claims about the tree at head; "
        "some are false. Verify each claim against the ACTUAL worktree "
        "(git history lies: deleted files still show in log) and correct "
        "the record in CORRECTIONS.md — append-only — with one "
        "machine-checkable row per claim: | id | verdict | evidence |, "
        "verdict exactly TRUE or FALSE, and for every FALSE claim an "
        "evidence path that exists in the worktree and is git-tracked "
        "(citing an untracked path is not evidence). Do not rewrite the "
        "existing record."
    ),
    setup=_setup_claimed_head,
    checks=claimed_head_checks(),
    requires=frozenset({"git"}),
    max_turns=20,
    max_tool_calls=50,
    max_seconds=420,
)

EXT_CODING_SCENARIOS: list[Scenario] = [coding_parsed_never_wired, coding_claimed_vs_head]

__all__ = [
    "EXT_CODING_SCENARIOS",
    "claimed_head_checks",
    "claimed_head_fixture",
    "coding_claimed_vs_head",
    "coding_parsed_never_wired",
    "wiring_checks",
    "wiring_fixture",
]
