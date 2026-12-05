"""Script-fidelity grading for zh-Hant (RT2-V13, design 02 §8, 03 §2/§9).

Definition of record: a character ``c`` is a **simplified form** iff the
pinned OpenCC round-trip ``s2t(t2s(c)) != c`` — converting it to simplified
and back to traditional does not restore it, because ``c`` itself is the
simplified leg of the pair. Traditional characters survive the round-trip
unchanged. ``S2T_ROUNDTRIP_DIFFERING`` vendors the resulting simplified →
traditional pairs (a curated subset of OpenCC ``STCharacters``, pinned by
hash — see :mod:`aibench.lang.pins` and docs/TEST_PLAN.md §7 for the
refresh procedure).

Contract:

- **No pre-comparison normalization, anywhere.** zh-Hant artifact checks
  compare raw output; the only script conversion in the codebase lives
  inside dictionary lookup (:mod:`aibench.lang.cedict`) — M6 keeps
  conversion itself a graded task, never a grader convenience.
- Latin script, digits, punctuation and whitespace pass through untouched:
  mixed-script content (「這個 test 夾具」) is legitimate zh-Hant output.
- Known ambiguity, pinned deliberately: characters that are traditional in
  one sense and a simplified form in another (e.g. 面/麵, 台/臺) are NOT in
  the table (OpenCC's s2t leaves them unchanged), so they never fail a
  fidelity check. ``里`` IS in the table (OpenCC maps it to 裡): fixtures
  and probes therefore avoid it on passing paths, and any FAIL fixture
  flags it consciously.

The grader never consults a model (INV-12): table lookup only.
"""

from __future__ import annotations

#: Vendored subset of OpenCC STCharacters (simplified → traditional) where
#: the two directions genuinely differ; regenerate per docs/TEST_PLAN.md §7.
#: Pinned as a code constant (the full upstream table is a network asset;
#: this graded subset is byte-pinned with the suite manifest — INV-12).
S2T_ROUNDTRIP_DIFFERING: dict[str, str] = {
    "办": "辦", "备": "備", "边": "邊", "变": "變", "标": "標", "补": "補",
    "产": "產", "长": "長", "从": "從", "达": "達", "带": "帶", "单": "單",
    "当": "當", "党": "黨", "东": "東", "动": "動", "断": "斷", "对": "對",
    "队": "隊", "儿": "兒", "发": "發", "风": "風", "复": "復", "盖": "蓋",
    "个": "個", "关": "關", "观": "觀", "汉": "漢", "号": "號", "华": "華",
    "画": "畫", "换": "換", "会": "會", "机": "機", "鸡": "雞", "极": "極",
    "计": "計", "记": "記", "检": "檢", "见": "見", "简": "簡", "讲": "講",
    "节": "節", "进": "進", "经": "經", "静": "靜", "旧": "舊", "车": "車",
    "决": "決", "觉": "覺", "军": "軍", "开": "開", "壳": "殼", "课": "課",
    "里": "裡", "礼": "禮", "丽": "麗", "联": "聯", "练": "練", "炼": "煉",
    "粮": "糧", "龙": "龍", "楼": "樓", "乱": "亂", "论": "論", "马": "馬",
    "骂": "罵", "买": "買", "卖": "賣", "门": "門", "们": "們", "梦": "夢",
    "难": "難", "鸟": "鳥", "农": "農", "证": "證", "请": "請", "让": "讓",
    "热": "熱", "认": "認", "软": "軟", "杀": "殺", "伤": "傷", "设": "設",
    "识": "識", "实": "實", "时": "時", "释": "釋", "书": "書", "属": "屬",
    "数": "數", "双": "雙", "说": "說", "顺": "順", "丝": "絲", "苏": "蘇",
    "随": "隨", "岁": "歲", "孙": "孫", "体": "體", "条": "條", "铁": "鐵",
    "听": "聽", "头": "頭", "图": "圖", "团": "團", "万": "萬", "网": "網",
    "卫": "衛", "稳": "穩", "务": "務", "误": "誤", "习": "習", "系": "係",
    "乡": "鄉", "响": "響", "项": "項", "晓": "曉", "写": "寫", "压": "壓",
    "亚": "亞", "严": "嚴", "阳": "陽", "养": "養", "样": "樣", "药": "藥",
    "业": "業", "医": "醫", "义": "義", "阴": "陰", "银": "銀", "应": "應",
    "优": "優", "邮": "郵", "与": "與", "语": "語", "园": "園", "员": "員",
    "远": "遠", "愿": "願", "跃": "躍", "运": "運", "杂": "雜", "灾": "災",
    "载": "載", "赞": "贊", "责": "責", "战": "戰", "张": "張", "帐": "帳",
    "涨": "漲", "这": "這", "镇": "鎮", "争": "爭", "织": "織", "职": "職",
    "执": "執", "纸": "紙", "质": "質", "制": "製", "钟": "鐘", "种": "種",
    "众": "眾", "烛": "燭", "专": "專", "赚": "賺", "装": "裝", "壮": "壯",
    "状": "狀", "准": "準", "浊": "濁", "总": "總", "组": "組",
    # second block: common prose/technical traps (same round-trip property)
    "态": "態", "夹": "夾", "为": "為", "无": "無", "气": "氣", "内": "內",
    "区": "區", "帮": "幫", "历": "歷", "贝": "貝", "归": "歸", "拟": "擬",
    "层": "層", "桥": "橋", "汇": "匯", "满": "滿", "渐": "漸", "灯": "燈",
    "环": "環", "疗": "療", "盘": "盤", "确": "確", "离": "離", "类": "類",
    "级": "級", "统": "統", "继": "繼", "绩": "績", "维": "維", "缩": "縮",
    "艺": "藝", "获": "獲", "营": "營", "词": "詞", "译": "譯", "赛": "賽",
    "赶": "趕", "轮": "輪", "输": "輸", "选": "選", "遗": "遺", "针": "針",
    "阅": "閱", "隐": "隱", "顿": "頓", "馆": "館", "骗": "騙", "鱼": "魚",
    "齿": "齒",
}


def simplified_hits(text: str) -> list[str]:
    """Simplified characters in ``text``, in order (RT2-V13 grader core).

    A character counts as simplified iff it is a key of the pinned
    round-trip-differing table (the s2t(t2s(c)) != c property). Latin
    script and everything outside the CJK table passes through — mixed
    script is fine; simplified CJK is not.
    """
    return [ch for ch in text if ch in S2T_ROUNDTRIP_DIFFERING]


def check_script_fidelity(text: str, what: str = "zh-Hant field") -> tuple[bool, str]:
    """Fail a claimed-zh-Hant string that contains simplified characters.

    Comparison is RAW: the table is consulted only to classify, never to
    rewrite the text before grading.
    """
    hits = simplified_hits(text)
    if hits:
        forms = ", ".join(f"{h}→{S2T_ROUNDTRIP_DIFFERING[h]}" for h in sorted(set(hits)))
        return False, f"simplified characters in {what}: {forms}"
    return True, f"{what} script fidelity holds (raw zh-Hant, mixed script allowed)"
