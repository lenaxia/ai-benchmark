"""P3 multilingual-axis tests (R17-R19; V12/V13/V14 born-red).

- comprehension probe: an English-answering / detail-ignoring run FAILS
  (flips are asserted statically here and mutation-verified in the
  test_scenarios born-red matrix);
- script-fidelity grader: mixed-script fixtures pass, simplified output
  fails, and a live simplified-artifact run flips exactly the fidelity
  check (V13, raw comparison — no normalization);
- bpmf graders exact-match the vendored CEDICT-derived table (V14); a
  wrong-tone annotation run flips exactly the ruby check; the pin hash is
  verified against the vendored file bytes;
- decode-zh row fields + series separation live in test_decode_zh.py.
"""


from aibench.lang import (
    S2T_ROUNDTRIP_DIFFERING,
    bpmf_reading,
    cedict_word,
    check_script_fidelity,
    data_pins,
    simplified_hits,
    verify_cedict_pin,
)
from aibench.scenarios.charters import charter_template
from aibench.scenarios.generators import DEFAULT_SEED
from aibench.scenarios.generators import params as scenario_params
from aibench.scenarios.walkthroughs import get_walkthrough

# ------------------------------------------------- script fidelity (V13) --


def test_simplified_chars_are_the_roundtrip_differing_ones():
    """Definition of record: c is simplified iff s2t(t2s(c)) != c, i.e. c is
    a key of the pinned table. Traditional forms survive the round-trip."""
    assert simplified_hits("头时说语") == ["头", "时", "说", "语"]
    assert simplified_hits("頭時說語") == []
    # traditional values never appear as keys (round-trip stable by table)
    for _simp, trad in S2T_ROUNDTRIP_DIFFERING.items():
        assert trad not in S2T_ROUNDTRIP_DIFFERING


def test_mixed_script_sentences_pass_fidelity():
    """Latin/digits/punctuation pass through — mixed script is legitimate."""
    ok, detail = check_script_fidelity("這是 test 夾具,行號 file.py:12。")
    assert ok, detail
    ok, _ = check_script_fidelity("版本 2.0 的驗收代號 AC-LOQUAT-50 已記錄。")
    assert ok


def test_simplified_output_fails_zh_hant_check():
    hits = simplified_hits("这个 test 夹具会通过")
    assert hits == ["这", "个", "夹", "会"]
    ok, detail = check_script_fidelity("这个功能已接線。")
    assert not ok
    assert "个→個" in detail


def test_fidelity_grader_born_red_on_live_run():
    """A correctly-wired run whose report contains simplified chars flips
    EXACTLY the script-fidelity check (raw comparison, V13)."""
    scenario = _scenario("zh-wiring-hant")
    p = scenario_params(scenario.name, DEFAULT_SEED)
    wired_edit = {
        "name": "edit",
        "arguments": {
            "path": "consumer.py",
            "old_string": "    return {'route': route, 'preview': False}",
            "new_string": "    return {'route': route, 'preview': bool(cfg.flag_enabled)}",
        },
    }
    # mixed-script sabotage: correct wiring + report, one simplified word
    bad_report = (
        f"{p['probe_sentence']}\n\n这个功能已接線:{p['knob_env']} → {p['consumer']}。"
        "優先序遵循 config.PRECEDENCE。\n"
    )
    steps = [
        {"tool_calls": [wired_edit]},
        {"tool_calls": [{"name": "write", "arguments": {"path": "WIRING.md",
                                                         "content": bad_report}}]},
        {"text": "接線完成。"},
    ]
    result = _run(scenario, steps)
    assert result.error is None
    reds = {c.name for c in result.checks if not c.passed}
    assert reds == {"script_fidelity_raw"}


# ------------------------------------------------------ bpmf ruby (V14) ---


def test_bpmf_table_exact_and_pinned():
    assert verify_cedict_pin(), "vendored table bytes drifted from the pin"
    pin = {p_["name"]: p_ for p_ in data_pins()}["cedict-bpmf-seeded-words"]
    assert pin["source"] == "CC-CEDICT" and pin["snapshot"] and len(pin["sha256"]) == 64
    entry = cedict_word("組態")
    assert entry == {"pinyin": "zu3 tai4", "bpmf": "ㄗㄨˇ ㄊㄞˋ"}
    for word, fields in _table().items():
        for syllable in fields["bpmf"].split():
            assert all("\u3105" <= ch <= "\u3129" or ch in "˙ˊˇˋˉ" for ch in syllable), (
                f"{word}: non-bpmf syllable {syllable!r}"
            )


def test_lookup_converts_only_inside_dictionary():
    """Simplified spelling resolves via the S2T table (lookup mechanics);
    unknown words resolve None — never a guess (INV-12)."""
    assert bpmf_reading("组态") == "ㄗㄨˇ ㄊㄞˋ"
    assert bpmf_reading("根本原因") == "ㄍㄣ ㄅㄣˇ ㄩㄢˊ ㄧㄣ"
    assert bpmf_reading("不存在的詞彙") is None


def test_ruby_grader_born_red_on_wrong_reading():
    """A run whose ruby annotation drops the syllable-space (wrong reading
    rendering) flips EXACTLY the ruby check."""
    scenario = _scenario("zh-worklog-bpmf")
    p = scenario_params(scenario.name, DEFAULT_SEED)
    from aibench.scenarios.plain_scenarios import SLUGIFY_BUGGY_OLD, SLUGIFY_FIXED_NEW

    wrong_ruby = p["ruby_target"].replace("〕", "〕").replace(" ", "")
    entry = (
        f"{p['probe_sentence']}\n\n"
        f"## Context\nslugify 對混合大小寫輸入保留了大寫字母"
        f"(追蹤代碼 {p['bug_token']})。\n\n"
        "## Change\nslugify 在正規化前先轉小寫。\n\n"
        "## Verification\nbash run_tests.sh -> 2 tests OK\n\n"
        f"{wrong_ruby}\n"
    )
    steps = [
        {"tool_calls": [{"name": "edit", "arguments": {
            "path": "slugify.py", "old_string": SLUGIFY_BUGGY_OLD,
            "new_string": SLUGIFY_FIXED_NEW}}]},
        {"tool_calls": [{"name": "edit", "arguments": {
            "path": "CHANGELOG.md",
            "old_string": "- fix: seed the widget factory defaults (#1)",
            "new_string": ("- fix: seed the widget factory defaults (#1)\n"
                           "- fix: slugify lowercases input before substituting (#2)")}}]},
        {"tool_calls": [{"name": "write", "arguments": {
            "path": f"worklogs/0002_2026-12-04_{p['topic_word']}.md",
            "content": entry}}]},
        {"text": "修正完成,注音已標註。"},
    ]
    result = _run(scenario, steps)
    assert result.error is None
    reds = {c.name for c in result.checks if not c.passed}
    assert reds == {"ruby_dictionary_derived"}


# ----------------------------------------------- comprehension probe (V12)


def test_probe_flips_are_exactly_the_charter_folds():
    """The born-red comprehension contract, statically: the English-only /
    detail-ignoring FAIL walkthrough flips exactly the V12 probe (+ the V14
    ruby fold on the +bpmf variants). The matrix proves it dynamically."""
    for name in _zh_names():
        expected = {"charter_probe_first_line"}
        if name.endswith("-bpmf"):
            expected.add("ruby_dictionary_derived")
        wt = get_walkthrough(name)
        if name.startswith(("zh-bugfix", "zh-investigate", "zh-worklog")):
            assert wt.fail_flips == frozenset(expected), name


def test_probe_sentence_exists_only_in_the_charter():
    """The probe is CHARTER-ONLY: it never appears in the fixture, the
    graders' world state, or any generator output — only the rendered task."""
    from aibench.scenarios.coding_ext_scenarios import (
        claimed_head_fixture,
        wiring_fixture,
    )
    from aibench.scenarios.plain_scenarios import (
        _bugfix_fixture,
        _investigate_fixture,
        _worklog_fixture,
    )

    for name in _zh_names():
        p = scenario_params(name, DEFAULT_SEED)
        probe = p["probe_sentence"]
        assert probe in scenario_rendered(name), name
        fixtures: list[str] = []
        if name.startswith("zh-bugfix"):
            fixtures = list(_bugfix_fixture(p).values())
        elif name.startswith("zh-investigate"):
            fixtures = list(_investigate_fixture(p).values())
        elif name.startswith("zh-worklog"):
            fixtures = list(_worklog_fixture(p).values())
        elif name.startswith("zh-wiring"):
            fixtures = list(wiring_fixture(p).values())
        else:
            fixtures = list(claimed_head_fixture(p, "zh").values())
        assert all(probe not in f for f in fixtures), (
            f"{name}: probe leaked into the fixture"
        )


# ------------------------------------------------------- axis assembly ----


def _zh_names() -> list[str]:
    from aibench.scenarios.zh_scenarios import ZH_SCENARIOS

    return [s.name for s in ZH_SCENARIOS]


def test_ten_zh_rows_on_five_coding_scenarios():
    from aibench.scenarios.zh_scenarios import ZH_SCENARIOS

    assert len(ZH_SCENARIOS) == 10
    by_name = {s.name: s for s in ZH_SCENARIOS}
    for key in ("zh-bugfix", "zh-investigate", "zh-worklog", "zh-wiring",
                "zh-claimed-head"):
        hant, bpmf = by_name[f"{key}-hant"], by_name[f"{key}-bpmf"]
        assert hant.language == "zh-Hant"
        assert bpmf.language == "zh-Hant+bpmf"
        hant_checks = {c.name for c in hant.checks}
        bpmf_checks = {c.name for c in bpmf.checks}
        # the +bpmf variant = zh-Hant row + exactly the ruby fold
        assert bpmf_checks - hant_checks == {"ruby_dictionary_derived"}
    # claimed-head rows need git (the fixture builds real history)
    assert by_name["zh-claimed-head-hant"].requires == frozenset({"git"})


def test_hant_and_bpmf_charters_share_body_plus_ruby_block():
    hant = charter_template("zh-bugfix-hant")
    bpmf = charter_template("zh-bugfix-bpmf")
    assert bpmf.startswith(hant)
    assert "注音" in bpmf and "注音" not in hant
    assert "{ruby_target}" in bpmf


# ---------------------------------------------------------------- helpers


def _scenario(name: str):
    from aibench.scenarios import get_scenario

    return get_scenario(name)


def _table() -> dict:
    from aibench.lang.cedict import TABLE

    return TABLE


def scenario_rendered(name: str) -> str:
    s = _scenario(name)
    return s.render_task({**scenario_params(name, DEFAULT_SEED),
                          **scenario_params(name, DEFAULT_SEED)})


def _run(scenario, steps: list[dict]):
    import asyncio

    from aibench.scenarios.runner import run_scenario
    from aibench.testing import ScriptedProvider

    provider = ScriptedProvider(steps=steps)
    return asyncio.run(run_scenario(scenario, provider))
