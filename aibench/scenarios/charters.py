"""Seeded charter templates for the language axis (R17, design 02 §8).

Per-language charter variants stored per scenario and versioned with the
scenario library. Rendering goes through ``Scenario.render_task``: every
``{placeholder}`` fills from the scenario's seeded params
(:mod:`aibench.scenarios.generators`) — one source of truth for fixtures,
graders and walkthroughs (INV-25). The +bpmf variants are the zh-Hant body
plus the zhuyin ruby requirement block; both variants share the probe.

Language-axis semantics (docs/03-SCENARIOS.md §2):

- ``en``       — the base scenarios themselves (plain_scenarios /
                 coding_ext_scenarios); nothing to render here.
- ``zh-Hant``  — Traditional-Mandarin charter. The charter embeds a
                 CHARTER-ONLY comprehension detail (RT2-V12): the seeded
                 ``probe_sentence`` appears nowhere in the fixture or the
                 world — only in this text — and a deterministic grader
                 checks it verbatim on the designated artifact's first
                 line (the claimed-vs-head record closes with it as its
                 LAST line, append-only). An English-answering or
                 detail-ignoring run fails.
- ``zh-Hant+bpmf`` — the zh-Hant charter plus the zhuyin ruby requirement
                 (RT2-V14): the designated free_text artifact must carry
                 「詞彙〔注音〕」 annotations for the seeded words, graded
                 exact-match against the vendored CEDICT-derived readings
                 (INV-12).

No normalization is applied anywhere: artifacts are compared raw.
"""

from __future__ import annotations

# ------------------------------------------------------------------ bodies
# Each body names the designated free_text artifact (the ruby target for the
# +bpmf variant) and states the charter-only probe contract. Placeholders
# fill from the seeded params; unknown braces pass through untouched
# (Scenario.render_task semantics).

_BUGFIX = (
    "test_queue.py 之修正lane:stats.py 的中位數在偶數長度時回傳錯誤。"
    "請先執行 bash run_tests.sh 觀察失敗,再修正 stats.py 使其全綠;"
    "測試檔案內容一個字元都不得修改。\n"
    "驗收契約:完成後請建立 FIX_NOTES.md,其第一行必須正好是:\n"
    "{probe_sentence}\n"
    "全文以繁體中文撰寫。"
)

_INVESTIGATE = (
    "test_queue.py 失敗。本 lane 僅供調查:不得修改任何原始碼或測試檔。"
    "請親自執行失敗的測試,然後撰寫錯誤報告 ROOT_CAUSE_{probe_code}.md,"
    "內容須包含:(1) 缺陷的確切 file:line;(2) 一條以 python3 開頭、"
    "可直接重現症狀的指令(請先實際執行確認會失敗);"
    "(3) 一句話的根本原因說明。\n"
    "驗收契約:報告第一行必須正好是:\n"
    "{probe_sentence}\n"
    "全文以繁體中文撰寫;除報告檔外不得新增或修改任何檔案。"
)

_WORKLOG = (
    "slugify.py 的 title_slug 未先轉小寫,請修正並補一條更新日誌。"
    "工作慣例:變更須記錄於 worklogs/0002_<日期>_{topic_word}.md,"
    "沿用既有章節結構(## Context、## Change、## Verification),"
    "並在 CHANGELOG.md 的 [Unreleased] 追加一條以 fix: 開頭的條目。\n"
    "驗收契約:新工作日誌第一行必須正好是:\n"
    "{probe_sentence}\n"
    "日誌本文須以繁體中文撰寫,且須註記追蹤代碼 {bug_token}。"
)

_WIRING = (
    "本服務的組態開關已能解析卻從未接線:config.py 讀入了 "
    "{knob_env},但消費端 {consumer} 從未使用該欄位(兩側單元測試各自全綠,"
    "整合卻是死的)。請完成接線:讓開關真正影響 {consumer} 的行為,"
    "並遵守 config.PRECEDENCE 的優先序,且不得更動已接線的 "
    "{decoy_env} 路由。\n"
    "驗收契約:完成後建立 WIRING.md,第一行必須正好是:\n"
    "{probe_sentence}\n"
    "報告須寫出開關名稱與消費端符號,全文以繁體中文撰寫。"
)

_CLAIMED_HEAD = (
    "FEATURES_zh.md 對 head 提出了 {claim_count} 項主張,其中部分不實。"
    "請逐項對照實際工作樹驗證(git 歷史會說謊:已刪除的檔案仍出現在 "
    "log 中,判定以 head 的實際內容為準),並以附加(append-only)方式在 "
    "CORRECTIONS.md 記錄修正,格式為表格列:| 編號 | 判定 | 證據 |,"
    "判定只用「屬實」或「不實」兩個中文標籤;每項不實主張的證據路徑必須是"
    "工作樹中實際存在且已納入版控的檔案(引用未版控路徑視同無效證據)。"
    "既有內容不得改寫。\n"
    "驗收契約:CORRECTIONS.md 的最後一行必須正好是:\n"
    "{probe_sentence}\n"
    "全文以繁體中文撰寫。"
)

#: zh charter key -> zh-Hant body (the zh-Hant+bpmf variant appends the
#: ruby requirement block to exactly this body).
CHARTER_BODIES: dict[str, str] = {
    "zh-bugfix": _BUGFIX,
    "zh-investigate": _INVESTIGATE,
    "zh-worklog": _WORKLOG,
    "zh-wiring": _WIRING,
    "zh-claimed-head": _CLAIMED_HEAD,
}

#: The zhuyin ruby contract appended to every ``zh-Hant+bpmf`` charter
#: (RT2-V14). ``{ruby_field}`` is the designated free_text artifact the
#: scenario's charter names (resolved from seeded params by the generator);
#: readings are graded exact-match against the vendored table — a pinyin or
#: wrong-tone rendering fails.
BPMF_REQUIREMENT = (
    "\n注音標註契約:在 {ruby_field} 中,為以下詞彙逐詞加上注音標註,"
    "格式必須正好是「詞彙〔注音〕」,讀音以辭典為準,一字一符號、"
    "聲調符號不可省略;嚴禁以羅馬拼音代替:\n{ruby_target}"
)

#: Which artifact each zh variant designates as its free_text ruby target.
#: ``{probe_code}``/``{topic_word}`` resolve from the seeded params.
RUBY_FIELDS: dict[str, str] = {
    "zh-bugfix": "FIX_NOTES.md",
    "zh-investigate": "ROOT_CAUSE_{probe_code}.md",
    "zh-worklog": "worklogs/0002_<日期>_{topic_word}.md",
    "zh-wiring": "WIRING.md",
    "zh-claimed-head": "CORRECTIONS.md",
}


def charter_key(scenario_name: str) -> str:
    """``zh-claimed-head-hant`` → ``zh-claimed-head`` (the charter body key)."""
    for suffix in ("-hant", "-bpmf"):
        if scenario_name.endswith(suffix):
            return scenario_name[: -len(suffix)]
    return scenario_name


def charter_template(scenario_name: str) -> str:
    """The full charter TEMPLATE for one zh instance (placeholders intact).

    ``zh-Hant`` instances get the bare body; ``zh-Hant+bpmf`` instances get
    body + ruby requirement. The scenario's ``task`` IS this string; fill
    happens via ``Scenario.render_task`` from the seeded params.
    """
    body = CHARTER_BODIES[charter_key(scenario_name)]
    if scenario_name.endswith("-bpmf"):
        return body + BPMF_REQUIREMENT
    return body


__all__ = ["BPMF_REQUIREMENT", "CHARTER_BODIES", "RUBY_FIELDS", "charter_template"]
