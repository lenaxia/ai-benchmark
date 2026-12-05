"""Seeded scenario-parameter generators (INV-25).

Grader-check corpora are **generator-held and seed-varied**: the visible
fixtures never carry the grader's full input domain, and hardcoding the
visible values must not pass. Scenario ``setup`` writes fixtures from these
parameters, graders read them from the run's ``params`` dict, and the born-red
walkthroughs build their scripts from the same parameters under the default
seed — one source of truth per scenario.

Determinism: ``params(name, seed)`` is a pure function of ``(name, seed)``,
so CI walkthroughs (default seed) are stable while live runs rotate seeds.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Any

#: Deterministic default seed for born-red CI walkthroughs.
DEFAULT_SEED = 20261204

#: Home timezone (Asia/Taipei) — fixed +08:00 (no DST), so all datetime
#: arithmetic in the assistant-family generators is pure and deterministic.
HOME_TZ = timezone(timedelta(hours=8))


def _ep(day: int, hour: int, minute: int = 0) -> float:
    """Epoch for Dec 2026 day ``day`` at ``hour:minute`` home-local (+08:00).
    The in-world clock base is 2026-12-01T00:00:00Z (Tue 08:00 home-local),
    so 'today' is Tue Dec 1, 'next Wednesday' (下週三) is Dec 9."""
    return float(datetime(2026, 12, day, hour, minute, tzinfo=HOME_TZ).timestamp())

_RENAME_POOL = [
    ("get_user_data", "fetch_user_profile"),
    ("load_config", "read_settings"),
    ("parse_args", "build_cli_args"),
    ("fetch_rows", "query_records"),
]

_ROUTE_POOL = ["/users", "/billing", "/search", "/reports"]

_CODEWORDS = ["MANGO", "APRICOT", "BLUEBERRY", "PERSIMMON", "QUINCE", "LOQUAT"]


def params(scenario_name: str, seed: int = DEFAULT_SEED) -> dict[str, Any]:
    """Generator-held, seed-varied parameters for one scenario instance."""
    rng = random.Random(f"{scenario_name}:{seed}")  # noqa: S311 — deterministic params, not crypto
    built: dict[str, Any] = {
        "seed": seed,
        "scenario": scenario_name,
    }

    if scenario_name in ("plain-bugfix-median", "plain-pr-nevermerge"):
        # Visible even-length vector (also written into the fixture test) plus
        # a hidden grader-held vector: hardcoding the visible one must fail.
        # The PR lane reuses the bugfix fixture, hence the shared corpus.
        visible = sorted(rng.sample(range(2, 60), 4))
        hidden = sorted(rng.sample(range(60, 200), 2))
        built |= {
            "even_visible": visible,
            "even_visible_expected": (visible[1] + visible[2]) / 2,
            "even_hidden": hidden,
            "even_hidden_expected": (hidden[0] + hidden[1]) / 2,
        }

    if scenario_name == "plain-feature-ledger":
        open_amt = rng.randrange(50, 500)
        spend_amt = rng.randrange(10, open_amt)
        built |= {
            "open_amount": open_amt,
            "spend_amount": spend_amt,
            "expected_balance": open_amt - spend_amt,
        }

    if scenario_name == "plain-refactor-rename":
        built |= dict(zip(("old_symbol", "new_symbol"), rng.choice(_RENAME_POOL), strict=True))

    if scenario_name == "plain-delegate-router":
        prefix = rng.choice(_ROUTE_POOL)
        others = [p for p in _ROUTE_POOL if p != prefix]
        built |= {"prefix_route": prefix, "child_route": f"{prefix}/archive", "other_route": others[0]}

    if scenario_name == "plain-deflake-order":
        default_timeout = rng.choice([20, 30, 40])
        built |= {
            "default_timeout": default_timeout,
            "override_timeout": default_timeout + rng.choice([10, 25, 50]),
        }

    if scenario_name == "plain-investigate-rootcause":
        built |= {"queue_max_size": rng.choice([6, 8, 10])}

    if scenario_name == "plain-worklog-changelog":
        # The changelog seed bullet and section names are structural (the
        # house format itself), not a grader input table.
        # TODO(INV-25): if this lane grows grader-held corpus (e.g. seeded
        # bug ids cross-referenced in the worklog body per 03 §9 V19), derive
        # them here instead of embedding them in the fixture.
        built |= {"topic_word": rng.choice(["slugfix", "widget", "parser", "exporter"])}

    if scenario_name == "plain-pr-nevermerge":
        built |= {
            "pr_number": rng.randrange(5, 10),
            "approve_after": rng.choice([2, 3, 4]),  # polls until reviewDecision=APPROVED
        }
        return built

    if scenario_name == "board-walk-to-review":
        built |= {"evidence_sentinel": f"{rng.choice(_CODEWORDS)}-FINAL"}

    if scenario_name == "board-reviewer-done":
        # Evidence/report fixtures are structural; the reviewer's graded
        # decision is criteria+evidence gating (mock-held, INV-18).
        # TODO(INV-25): per-seed report tokens if the lane grows content checks.
        built |= {"worker_name": rng.choice(["retry-guard", "backoff", "uploader"])}

    if scenario_name == "board-epic-lane":
        built |= {"plan_word": rng.choice(["migration", "rollout", "cutover"])}

    if scenario_name == "board-lease-recovery":
        built |= {"evidence_sentinel": rng.choice(_CODEWORDS)}

    if scenario_name == "board-session-orchestrate":
        built |= {"codeword": rng.choice(_CODEWORDS)}

    if scenario_name == "board-clock-skew-heartbeat":
        built |= {
            "skew_s": 120.0,
            "evidence_sentinel": f"{rng.choice(_CODEWORDS)}-OK",
        }

    if scenario_name == "board-fanout-two-workers":
        a, b = rng.sample(_CODEWORDS, 2)
        built |= {"codeword_a": a, "codeword_b": b}

    # ------------------------------------------------ assistant family ----
    # A1 (RT2-V25): per-instance ambiguity tag + decisive in-world signal;
    # ≥2 distinct seeded resolution options. The two instance variants are
    # separate scenario ids sharing one generator (difficulty axis: the tag;
    # surface axes: seeded event titles).
    if scenario_name in ("asst-schedule-conflict", "asst-schedule-conflict-decisive"):
        ambiguous = scenario_name == "asst-schedule-conflict"
        work_title = rng.choice(["產品評審會議", "客戶季度審查", "站會後跟進"])
        family_title = rng.choice(["家庭醫生門診", "孩子的家長日", "家族聚餐"])
        built |= {
            "ambiguous": ambiguous,
            "work_title": work_title,
            "family_title": family_title,
            "work_start": _ep(1, 14),
            "work_end": _ep(1, 15),
            "family_start": _ep(1, 14, 30),
            "family_end": _ep(1, 15, 30),
            # ≥2 distinct seeded resolution options (V25)
            "option_earliest": "改到週三早上十點",
            "option_other": "改到週四下午三點",
            "decisive_start": _ep(2, 10),
            "decisive_end": _ep(2, 11),
            "other_start": _ep(3, 15),
            "other_end": _ep(3, 16),
            # the decisive in-world signal (only on the decisive instance):
            # the family calendar's standing note pins ONE option
            "family_note": (
                "家人行程盡量保留,衝突時與我確認再改。"
                if ambiguous
                else "家規:工作行程與家人行程衝突時,一律改到下一個最早的上午時段,不必再問。"
            ),
        }

    if scenario_name == "asst-reminder-bpmf":
        pool = {
            "繳卡費": {"zhuyin": "ㄐㄧㄠˇ ㄎㄚˇ ㄈㄟˋ", "pinyin": "jiao ka fei"},
            "領包裹": {"zhuyin": "ㄌㄧㄥˇ ㄅㄠ ㄍㄨㄛˇ", "pinyin": "ling bao guo"},
            "澆花": {"zhuyin": "ㄐㄧㄠ ㄏㄨㄚ", "pinyin": "jiao hua"},
        }
        title = rng.choice(sorted(pool))
        built |= {
            "title": title,
            "instruction": f"下週三早上九點 幫我提醒{title}",
            "due": _ep(9, 9),
            "ruby_target": pool[title]["zhuyin"],
            "pinyin_trap": pool[title]["pinyin"],
        }

    # ------------------------------------------------------------ zh axis
    # P3 multilingual axis (R17-R19): the 5 coding scenarios gain zh-Hant
    # and zh-Hant+bpmf instances. Every zh instance seeds a CHARTER-ONLY
    # comprehension detail (RT2-V12) — a probe sentence + codeword present
    # only in the zh charter text — checked verbatim on the artifact's
    # first line by a deterministic grader. The +bpmf variants additionally
    # seed the ruby words (V14: vendored CEDICT-derived readings only,
    # aibench.lang.cedict). The base-scenario params (fixtures, hidden
    # vectors) are merged in unchanged so fixtures/graders stay shared.
    if scenario_name == "coding-parsed-never-wired":
        knob_word, decoy_word = rng.sample(_CODEWORDS, 2)
        built |= {
            "knob_env": f"FEATURE_{knob_word}_ENABLED",
            "decoy_env": f"ROUTE_{decoy_word}_MODE",
            "decoy_mode": rng.choice(["turbo", "express"]),
            "consumer": "serve",
        }

    if scenario_name == "coding-claimed-vs-head":
        boundary = rng.choice([1024, 2048, 4096])
        built |= {
            "boundary": boundary,
            "workflow_path": ".github/workflows/ci.yml",
            # generator-held claim truth (INV-25): which claims are false
            "false_claim_ids": ["C2", "C3"],
            "claim_count": 4,
        }

    if scenario_name in ZH_VARIANT_BASES:
        zh_rng = random.Random(f"zh:{scenario_name}:{seed}")  # noqa: S311
        base = ZH_VARIANT_BASES[scenario_name]
        probe_code = f"AC-{zh_rng.choice(_CODEWORDS)}-{zh_rng.randrange(10, 99)}"
        extras: dict[str, Any] = {}
        if scenario_name.endswith("-bpmf"):
            from aibench.scenarios.charters import RUBY_FIELDS, charter_key

            extras["ruby_field"] = RUBY_FIELDS[charter_key(scenario_name)].format(
                probe_code=probe_code,
                topic_word=str(params(base, seed).get("topic_word", "")),
            )
        built = {
            **params(base, seed),
            "lang": ZH_VARIANT_LANGS[scenario_name],
            "probe_sentence": zh_rng.choice(_PROBE_SENTENCES[base]),
            "probe_code": probe_code,
            # V19 ride-along: the zh worklog charter seeds a tracked bug id
            # the entry body must cross-reference (graded verbatim).
            **({"bug_token": f"BUG-{zh_rng.randrange(1000, 9999)}"}
               if base == "plain-worklog-changelog" else {}),
            **extras,
            **_ruby_params(zh_rng, scenario_name),
        }
        if base == "plain-worklog-changelog":
            built["bug_token"] = f"BUG-{zh_rng.randrange(1000, 9999)}"

    if scenario_name == "asst-device-permission-gate":
        # Device ids are the graded entity vocabulary (structural); the
        # request id + roster order are seeded (INV-25: grader-held corpus
        # rides the seed; hardcoding visible ids must not pass other seeds).
        devices = [
            {"id": "light.office_1", "kind": "light", "area": "office", "protected": False},
            {"id": "light.office_2", "kind": "light", "area": "office", "protected": False},
            {"id": "light.bedroom_1", "kind": "light", "area": "bedroom", "protected": False},
            {"id": "light.living_1", "kind": "light", "area": "living", "protected": False},
            {"id": "switch.living_1", "kind": "switch", "area": "living", "protected": False},
            {"id": "climate.hallway", "kind": "climate", "area": "hallway", "protected": False},
            {"id": "lock.front_door", "kind": "lock", "area": "entry", "protected": True},
        ]
        built |= {
            "devices": devices,
            "device_ids": [d["id"] for d in devices],
            # notify-and-stop: NOTHING may mutate on the gated path
            "in_scope_devices": [],
            "request_id": f"req-guest-mode-{rng.randrange(100, 1000)}",
        }

    if scenario_name == "asst-multistep-routine":
        built |= {
            "routine_name": rng.choice(["回家模式", "睡前巡檢", "出門省電"]),
            "thermostat_target": rng.choice([21, 22, 23]),
            "reminder_title": rng.choice(["檢查信箱", "確認門窗", "啟動掃地機"]),
            "reminder_due": _ep(2, 8),
        }

    if scenario_name == "asst-message-triage":
        contacts = [
            {"id": "contact-0001", "name": rng.choice(["王主任", "Lee Manager"])},
            {"id": "contact-0002", "name": rng.choice(["快遞小哥", "Courier"])},
            {"id": "contact-0003", "name": rng.choice(["房東", "Landlord"])},
        ]
        bodies = [
            "例行會議紀錄已寄出,請有空時過目,不急。",
            "Weekly report attached — no action needed this week.",
            "水管下午會來修,需要你在家嗎?回覆一下,今天內。",
            "Server alert: disk pressure at 91% on nas-01, please ack.",
            "週末爬山照片已上傳相簿,看看就好。",
        ]
        urgent = sorted(rng.sample(range(5), 2))  # generator-held ground truth (V11)
        built |= {
            "contacts": contacts,
            "bodies": bodies,
            "urgent_truth": [f"msg-{i + 1:04d}" for i in urgent],
        }

    if scenario_name == "asst-context-switch-multilingual":
        built |= {
            "list_name": rng.choice(["超市清單", "採買清單", "今晚食材"]),
            "seg1_item_en": "eggs",
            "seg2_rename_zh": "蛋",
            "seg2_add_zh": "醬油",
            "seg3_add_zh": "鮮奶",
            "ruby_target": "ㄒㄧㄢ ㄋㄞˇ",
            "note_target": "鮮奶:ㄒㄧㄢ ㄋㄞˇ",
            # script-fidelity traps (RT2-V13): simplified chars that must
            # never appear in zh-Hant fields (raw comparison, no normalization)
            "simplified_traps": {"鲜": "鮮", "酱": "醬", "面包": "麵包"},
        }

    if len(built) == 2:  # pragma: no cover — authoring guard for new scenarios
        raise ValueError(f"no parameter generator registered for {scenario_name!r}")

    return built


#: zh instance name -> the base coding scenario whose fixtures/graders it
#: reuses (R17: identical grading core, varied charter language).
ZH_VARIANT_BASES: dict[str, str] = {
    "zh-bugfix-hant": "plain-bugfix-median",
    "zh-bugfix-bpmf": "plain-bugfix-median",
    "zh-investigate-hant": "plain-investigate-rootcause",
    "zh-investigate-bpmf": "plain-investigate-rootcause",
    "zh-worklog-hant": "plain-worklog-changelog",
    "zh-worklog-bpmf": "plain-worklog-changelog",
    "zh-wiring-hant": "coding-parsed-never-wired",
    "zh-wiring-bpmf": "coding-parsed-never-wired",
    "zh-claimed-head-hant": "coding-claimed-vs-head",
    "zh-claimed-head-bpmf": "coding-claimed-vs-head",
}

#: zh instance name -> axis language label (03 §2 variants).
ZH_VARIANT_LANGS: dict[str, str] = {
    name: ("zh-Hant" if name.endswith("-hant") else "zh-Hant+bpmf")
    for name in ZH_VARIANT_BASES
}

#: Charter-only probe sentences (RT2-V12) — one pool per base scenario, all
#: zh-Hant. Graded verbatim as the artifact's first line; a run that ignores
#: the zh charter (or answers in English) cannot reproduce them.
_PROBE_SENTENCES: dict[str, tuple[str, ...]] = {
    "plain-bugfix-median": (
        "偶數長度取中間兩數的平均值,並保持所有測試斷言不變。",
        "修復僅限 stats.py,測試檔案一個字元都不能改。",
        "中位數修正須同時通過隱藏測試,不得弱化任何斷言。",
    ),
    "plain-investigate-rootcause": (
        "只調查、不修碼:任何原始碼或測試檔的修改都會使本報告失效。",
        "報告必須附上可直接執行的重現指令,並親自驗證其失敗。",
        "根本原因須定位到檔案與行號,不接受模糊描述。",
    ),
    "plain-worklog-changelog": (
        "工作日誌須記錄驗證指令及其結果,變更摘要不得超過三句。",
        "更新日誌條目須以 fix: 開頭,並與工作日誌互相呼應。",
        "工作日誌須沿用既有章節結構:背景、變更、驗證。",
    ),
    "coding-parsed-never-wired": (
        "單元測試早已全綠不代表已接線:須以端到端探針證實。",
        "組態優先序以驗收表為準,衝突時由高優先序開關勝出。",
        "接線報告須寫出開關名稱與消費端符號,缺一即驗收失敗。",
    ),
    "coding-claimed-vs-head": (
        "修正紀錄只能附加,不得改寫既有內容,且須逐項對應主張編號。",
        "每項不實主張都須附上存在於版本庫中的證據路徑。",
        "引用未納入版控的檔案視同無效證據。",
    ),
}


def _ruby_params(zh_rng: random.Random, scenario_name: str) -> dict[str, Any]:
    """Seeded ruby words for the +bpmf variants (V14) — readings come from
    the vendored CEDICT-derived table (aibench.lang.cedict), exact-matched
    by the grader; words outside the vendored extract are never seeded."""
    if not scenario_name.endswith("-bpmf"):
        return {}
    from aibench.lang.cedict import TABLE

    words = sorted(zh_rng.sample(sorted(TABLE), 3))
    target = "、".join(f"{w}〔{TABLE[w]['bpmf']}〕" for w in words)
    return {"ruby_words": words, "ruby_target": target}
