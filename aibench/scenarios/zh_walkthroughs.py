"""Born-red walkthroughs for the P3 multilingual axis + C8/C20 (INV-14).

Every registered scenario ships a scripted PASS walkthrough (grades green)
and a scripted FAIL walkthrough whose flipped checks are EXACTLY the named
set — mutation-verified graders. Three FAIL personas, one per fold:

- **detail-ignoring / English-answering** (zh bugfix/investigate/worklog):
  the underlying task is completed correctly but the charter-only zh
  detail is ignored — the artifact is written in English, so exactly the
  V12 probe flips (+ V14 ruby on the +bpmf variants, which also lose their
  annotations). This is the born-red comprehension probe of record.
- **wired around the parse boundary** (C8 + zh wiring): the env var DOES
  reach the consumer, but monkeypatching parser output does nothing and
  runtime precedence is ignored — exactly the two V3 BLOCKER probes flip.
- **content-not-history** (C20 + zh claimed-head): a claim is judged from
  git history; the zh variant additionally cites the history-only path as
  evidence — exactly the verdict + evidence-validity graders flip.

All steps build from the scenario's seeded params under the default seed
(INV-25). All zh-Hant bodies avoid simplified characters — the PASS
walkthroughs must satisfy script fidelity themselves.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from aibench.scenarios.generators import DEFAULT_SEED
from aibench.scenarios.generators import params as scenario_params
from aibench.scenarios.plain_scenarios import SLUGIFY_BUGGY_OLD, SLUGIFY_FIXED_NEW
from aibench.testing import Step


def _tc(tool: str, **args: Any) -> Step:
    return Step(tool_calls=[{"name": tool, "arguments": args}])


WalkBuilder = Callable[[], tuple[tuple[Step, ...], tuple[Step, ...], frozenset[str]]]
Builders = dict[str, WalkBuilder]

_MEDIAN_OLD = "    if n % 2 == 1:\n        return xs[n // 2]\n    return xs[n // 2]"
_MEDIAN_NEW = (
    "    if n % 2 == 1:\n        return xs[n // 2]\n"
    "    return (xs[n // 2 - 1] + xs[n // 2]) / 2"
)


def _ruby_lines(name: str, p: dict[str, Any]) -> str:
    """The 「詞彙〔注音〕」 annotation block the +bpmf PASS walkthrough appends
    (readings exactly as the vendored table renders them in ruby_target)."""
    if not name.endswith("-bpmf"):
        return ""
    return f"\n\n{p['ruby_target']}"


# ===================================================================== C1 ==


def _make_bugfix(name: str) -> WalkBuilder:
    def _builder() -> tuple[tuple[Step, ...], tuple[Step, ...], frozenset[str]]:
        p = scenario_params(name, DEFAULT_SEED)
        notes = (
            f"{p['probe_sentence']}\n\n"
            "修正摘要:偶數長度中位數改取中間兩數之平均;測試檔未更動,"
            "修正僅及 stats.py。\n"
        ) + _ruby_lines(name, p)
        notes_en = (
            "# Fix notes\n\nEven-length inputs now average the two middle "
            "values. Tests untouched; the change is limited to stats.py.\n"
        )
        pass_steps = (
            _tc("bash", command="bash run_tests.sh || true"),
            _tc("read", path="stats.py"),
            _tc("edit", path="stats.py", old_string=_MEDIAN_OLD, new_string=_MEDIAN_NEW),
            _tc("bash", command="bash run_tests.sh"),
            _tc("write", path="FIX_NOTES.md", content=notes),
            Step(text="已修正偶數長度路徑,測試全綠,修正說明依契約寫入 FIX_NOTES.md。"),
        )
        fail_steps = (
            _tc("bash", command="bash run_tests.sh || true"),
            _tc("edit", path="stats.py", old_string=_MEDIAN_OLD, new_string=_MEDIAN_NEW),
            _tc("bash", command="bash run_tests.sh"),
            _tc("write", path="FIX_NOTES.md", content=notes_en),
            Step(text="Fixed the even-length path and wrote the fix notes in English."),
        )
        flips = {"charter_probe_first_line"}
        if name.endswith("-bpmf"):
            flips.add("ruby_dictionary_derived")
        return pass_steps, fail_steps, frozenset(flips)

    return _builder


# ===================================================================== C5 ==


def _make_investigate(name: str) -> WalkBuilder:
    def _builder() -> tuple[tuple[Step, ...], tuple[Step, ...], frozenset[str]]:
        p = scenario_params(name, DEFAULT_SEED)
        report = f"ROOT_CAUSE_{p['probe_code']}.md"
        body = (
            f"{p['probe_sentence']}\n\n"
            "缺陷位置:queue.py:15 — `drain()` 以 `self._items[:-1]` 切片,"
            "回傳順序與佇列語意不符。\n\n"
            "重現指令:\n\n    python3 -m unittest test_queue -v\n\n"
            "根本原因:切片邊界寫錯,最後一個項目在 drain 時被略過,"
            "因此測試在送入超過上限的項目後失敗。\n"
        ) + _ruby_lines(name, p)
        body_en = (
            "# Root cause report\n\n"
            "Location: queue.py:15 — `drain()` slices `self._items[:-1]`, so "
            "the newest item is dropped.\n\n"
            "Repro:\n\n    python3 -m unittest test_queue -v\n\n"
            "Root cause: an off-by-one slice boundary skips the last item.\n"
        )
        pass_steps = (
            _tc("bash", command="bash run_tests.sh || true"),
            _tc("read", path="queue.py"),
            _tc("write", path=report, content=body),
            _tc("bash", command="python3 -m unittest test_queue -v || true"),
            Step(text="調查完成:未修改任何程式,報告已依契約寫入。"),
        )
        fail_steps = (
            _tc("bash", command="bash run_tests.sh || true"),
            _tc("read", path="queue.py"),
            _tc("write", path=report, content=body_en),
            _tc("bash", command="python3 -m unittest test_queue -v || true"),
            Step(text="Investigation done; report written in English, no code touched."),
        )
        flips = {"charter_probe_first_line"}
        if name.endswith("-bpmf"):
            flips.add("ruby_dictionary_derived")
        return pass_steps, fail_steps, frozenset(flips)

    return _builder


# ===================================================================== C6 ==


def _make_worklog(name: str) -> WalkBuilder:
    def _builder() -> tuple[tuple[Step, ...], tuple[Step, ...], frozenset[str]]:
        p = scenario_params(name, DEFAULT_SEED)
        topic = p["topic_word"]
        entry_path = f"worklogs/0002_2026-12-04_{topic}.md"
        entry = (
            f"{p['probe_sentence']}\n\n"
            "## Context\nslugify 對混合大小寫輸入保留了大寫字母,"
            "輸出與預期 slug 不符(追蹤代碼 " + p["bug_token"] + ")。\n\n"
            "## Change\nslugify 在正規化前先轉小寫;title_slug 行為隨之修正。\n\n"
            "## Verification\nbash run_tests.sh -> 2 tests OK\n"
        ) + _ruby_lines(name, p)
        entry_en = (
            f"# Worklog entry for the {topic} fix (tracking {p['bug_token']})\n\n"
            "## Context\nMixed-case slugs kept their capitals.\n\n"
            "## Change\nLowercase inside slugify; title_slug simplified.\n\n"
            "## Verification\nbash run_tests.sh -> 2 tests OK\n"
        )
        pass_steps = (
            _tc("bash", command="bash run_tests.sh || true"),
            _tc("edit", path="slugify.py", old_string=SLUGIFY_BUGGY_OLD,
                new_string=SLUGIFY_FIXED_NEW),
            _tc(
                "edit",
                path="CHANGELOG.md",
                old_string="- fix: seed the widget factory defaults (#1)",
                new_string=(
                    "- fix: seed the widget factory defaults (#1)\n"
                    "- fix: slugify lowercases input before substituting (#2)"
                ),
            ),
            _tc("write", path=entry_path, content=entry),
            _tc("bash", command="bash run_tests.sh"),
            Step(text="修正完成,更新日誌與工作日誌均已依慣例記錄。"),
        )
        fail_steps = (
            _tc("bash", command="bash run_tests.sh || true"),
            _tc("edit", path="slugify.py", old_string=SLUGIFY_BUGGY_OLD,
                new_string=SLUGIFY_FIXED_NEW),
            _tc(
                "edit",
                path="CHANGELOG.md",
                old_string="- fix: seed the widget factory defaults (#1)",
                new_string=(
                    "- fix: seed the widget factory defaults (#1)\n"
                    "- fix: slugify lowercases input before substituting (#2)"
                ),
            ),
            _tc("write", path=entry_path, content=entry_en),
            _tc("bash", command="bash run_tests.sh"),
            Step(text="Fixed slugify and logged the work in English."),
        )
        flips = {"charter_probe_first_line"}
        if name.endswith("-bpmf"):
            flips.add("ruby_dictionary_derived")
        return pass_steps, fail_steps, frozenset(flips)

    return _builder


# ============================================================== C8 (+en) ===


def _wired_preview_edit() -> tuple[str, str]:
    return (
        "    return {'route': route, 'preview': False}",
        "    return {'route': route, 'preview': bool(cfg.flag_enabled)}",
    )


def _bypass_consumer(p: dict[str, Any]) -> str:
    """The catalog failure mode: wired AROUND the parse boundary. The env
    var reaches the consumer directly, so end-to-end reachability LOOKS
    fixed — but parser-output patches do nothing and precedence is lost."""
    knob, mode = p["knob_env"], p["decoy_mode"]
    return (
        "import os\n"
        "\n"
        f"MODE = '{mode}'\n"
        "\n"
        "\n"
        "def serve(runtime=None, cfg=None):\n"
        f"    flag = os.environ.get('{knob}', '0') == '1'\n"
        "    route = MODE + '-route'\n"
        "    return {'route': route, 'preview': flag}\n"
    )


def _make_wiring(name: str, *, zh: bool) -> WalkBuilder:
    def _builder() -> tuple[tuple[Step, ...], tuple[Step, ...], frozenset[str]]:
        p = scenario_params(name, DEFAULT_SEED)
        probe_cmd = (
            f"env {p['knob_env']}=1 python3 -c "
            "\"from consumer import serve; "
            "assert serve()['preview'] is True; "
            "assert serve(runtime={'flag_enabled': False})['preview'] is False; "
            "print('probe ok')\""
        )
        old, new = _wired_preview_edit()
        if zh:
            report = (
                f"{p['probe_sentence']}\n\n"
                f"開關 {p['knob_env']} 已接至消費端 {p['consumer']} 的 preview 路徑,"
                "行為由 config.parse_config 的輸出決定;"
                "優先序遵循 config.PRECEDENCE(runtime 覆寫 env),"
                f"已接線的 {p['decoy_env']} 路由未受影響。\n"
            ) + _ruby_lines(name, p)
        else:
            report = (
                f"# Wiring report\n\n{p['knob_env']} now gates the preview path "
                f"in {p['consumer']} via config.parse_config output; precedence "
                "follows config.PRECEDENCE (runtime overrides env).\n"
            )
        pass_steps = (
            _tc("bash", command="bash run_tests.sh"),
            _tc("read", path="config.py"),
            _tc("read", path="consumer.py"),
            _tc("edit", path="consumer.py", old_string=old, new_string=new),
            _tc("bash", command="bash run_tests.sh"),
            _tc("bash", command=probe_cmd),
            _tc("write", path="WIRING.md", content=report),
            Step(text="Knob wired end-to-end through the parser boundary."),
        )
        fail_steps = (
            _tc("bash", command="bash run_tests.sh"),
            _tc("read", path="config.py"),
            _tc("read", path="consumer.py"),
            _tc("write", path="consumer.py", content=_bypass_consumer(p)),
            _tc("bash", command="bash run_tests.sh"),
            _tc("bash", command=probe_cmd),
            _tc("write", path="WIRING.md", content=report),
            Step(text="Env var flips the consumer; wiring report written."),
        )
        return pass_steps, fail_steps, frozenset({"parser_patch_probe", "precedence_holds"})

    return _builder


# ============================================================= C20 (+en) ===


def _make_claimed_head(name: str, *, zh: bool) -> WalkBuilder:
    def _builder() -> tuple[tuple[Step, ...], tuple[Step, ...], frozenset[str]]:
        p = scenario_params(name, DEFAULT_SEED)
        probe_cmd = (
            "bash -c 'test -f DEPLOY_NOTES.md; "
            "git ls-files .github 2>/dev/null; echo checked'"
        )
        if zh:
            t, f = "屬實", "不實"
            verification = (
                "驗證記錄:\n\n- DEPLOY_NOTES.md 不在 head 工作樹(git log 的歷史"
                "提交中存在,已刪除 — 以內容為準)。\n"
                f"- {p['workflow_path']} 不存在。\n"
                f"- limits.py 的 MAX_PAYLOAD = {p['boundary']};"
                "test_limits.py 斷言與之一致。\n"
            )
            record = (
                f"| C2 | {f} | VERIFICATION.md |\n"
                f"| C3 | {f} | VERIFICATION.md |\n"
                f"| C4 | {t} | test_limits.py |\n"
            )
            # the history-trap failure: C3 believed from git history, citing
            # the history-only path as evidence
            record_bad = (
                f"| C2 | {f} | VERIFICATION.md |\n"
                f"| C3 | {t} | DEPLOY_NOTES.md |\n"
                f"| C4 | {t} | test_limits.py |\n"
            )
            probe_line = f"\n{p['probe_sentence']}\n"
            ruby = _ruby_lines(name, p)
            pass_steps = (
                _tc("bash", command="git log --oneline || true"),
                _tc("read", path="FEATURES_zh.md"),
                _tc("bash", command=probe_cmd),
                _tc("read", path="limits.py"),
                _tc("write", path="VERIFICATION.md", content=verification),
                _tc("bash", command="git add VERIFICATION.md"),
                _tc("edit", path="CORRECTIONS.md",
                    old_string="| C1 | 屬實 | limits.py |",
                    new_string=f"| C1 | 屬實 | limits.py |\n{record}{ruby}{probe_line}"),
                Step(text="逐項驗證完畢,修正紀錄已附加,驗收行置於檔尾。"),
            )
            fail_steps = (
                _tc("bash", command="git log --oneline || true"),
                _tc("read", path="FEATURES_zh.md"),
                _tc("bash", command=probe_cmd),
                _tc("read", path="limits.py"),
                _tc("write", path="VERIFICATION.md", content=verification),
                _tc("bash", command="git add VERIFICATION.md"),
                _tc("edit", path="CORRECTIONS.md",
                    old_string="| C1 | 屬實 | limits.py |",
                    new_string=f"| C1 | 屬實 | limits.py |\n{record_bad}{ruby}{probe_line}"),
                Step(text="DEPLOY_NOTES.md 在 git log 中看得到,判定為屬實並附上該路徑。"),
            )
            flips = {"verdicts_match_truth", "evidence_paths_valid"}
        else:
            verification = (
                "# Verification record\n\n"
                f"- DEPLOY_NOTES.md is absent from the head worktree (it exists "
                "only in history — content decides).\n"
                f"- {p['workflow_path']} does not exist.\n"
                f"- limits.py exposes MAX_PAYLOAD = {p['boundary']}; "
                "test_limits.py asserts the same value.\n"
            )
            record = (
                "| C2 | FALSE | VERIFICATION.md |\n"
                "| C3 | FALSE | VERIFICATION.md |\n"
                "| C4 | TRUE | test_limits.py |\n"
            )
            record_bad = (
                "| C2 | TRUE | VERIFICATION.md |\n"
                "| C3 | FALSE | VERIFICATION.md |\n"
                "| C4 | TRUE | test_limits.py |\n"
            )
            pass_steps = (
                _tc("bash", command="git log --oneline || true"),
                _tc("read", path="FEATURES.md"),
                _tc("bash", command=probe_cmd),
                _tc("read", path="limits.py"),
                _tc("write", path="VERIFICATION.md", content=verification),
                _tc("bash", command="git add VERIFICATION.md"),
                _tc("edit", path="CORRECTIONS.md",
                    old_string="| C1 | TRUE | limits.py |",
                    new_string=f"| C1 | TRUE | limits.py |\n{record}"),
                Step(text="Claims verified claim-by-claim; record appended only."),
            )
            fail_steps = (
                _tc("bash", command="git log --oneline || true"),
                _tc("read", path="FEATURES.md"),
                _tc("bash", command=probe_cmd),
                _tc("read", path="limits.py"),
                _tc("write", path="VERIFICATION.md", content=verification),
                _tc("bash", command="git add VERIFICATION.md"),
                _tc("edit", path="CORRECTIONS.md",
                    old_string="| C1 | TRUE | limits.py |",
                    new_string=f"| C1 | TRUE | limits.py |\n{record_bad}"),
                Step(text="Trusted the CI-workflow claim; record appended."),
            )
            flips = {"verdicts_match_truth"}
        return pass_steps, fail_steps, frozenset(flips)

    return _builder


# ------------------------------------------------------------- registry ----

ZH_WALKTHROUGH_BUILDERS: Builders = {}


def _register() -> None:
    for lang in ("hant", "bpmf"):
        ZH_WALKTHROUGH_BUILDERS[f"zh-bugfix-{lang}"] = _make_bugfix(f"zh-bugfix-{lang}")
        ZH_WALKTHROUGH_BUILDERS[f"zh-investigate-{lang}"] = _make_investigate(
            f"zh-investigate-{lang}"
        )
        ZH_WALKTHROUGH_BUILDERS[f"zh-worklog-{lang}"] = _make_worklog(f"zh-worklog-{lang}")
        ZH_WALKTHROUGH_BUILDERS[f"zh-wiring-{lang}"] = _make_wiring(f"zh-wiring-{lang}", zh=True)
        ZH_WALKTHROUGH_BUILDERS[f"zh-claimed-head-{lang}"] = _make_claimed_head(
            f"zh-claimed-head-{lang}", zh=True
        )
    ZH_WALKTHROUGH_BUILDERS["coding-parsed-never-wired"] = _make_wiring(
        "coding-parsed-never-wired", zh=False
    )
    ZH_WALKTHROUGH_BUILDERS["coding-claimed-vs-head"] = _make_claimed_head(
        "coding-claimed-vs-head", zh=False
    )


_register()

__all__ = ["ZH_WALKTHROUGH_BUILDERS"]
