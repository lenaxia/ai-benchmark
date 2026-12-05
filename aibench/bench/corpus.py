"""Prompt construction: token estimation and non-cachable filler text.

Every prefix-cache-aware benchmark needs prompts that genuinely differ in
their token prefix. We build filler from a random word stream (optionally
salted with a UUID) so no two "miss" requests share a token prefix, while
"hit" requests share one byte-identical prefix.
"""

from __future__ import annotations

import math
import random
import uuid
from typing import Any

# ~256 common english words; enough entropy that random sequences of these
# never collapse into a shared token prefix across requests.
_WORDS = (  # noqa: SIM905
    """
    river lantern orbit copper meadow signal granite thunder parcel velvet cinder
    harbor beacon marsh quiver tundra falcon orchard prism socket ladder ember
    willow cavern ripple bramble socket forge aster cascade hollow juniper slate
    mosaic pebble kindle vantage wicker zephyr anchor drift meadow lattice spur
    cobalt fathom glisten hinge ivoire jasper kettle lumen mantle nugget opal
    plume quill russet saffron thistle umber verdant whorl xenon yonder zodiac
    amber brine clove dune etch flint glade haven iris jade kelp loam mote nook
    oasis prow quest reed shale tidal urn vane warp yew apex bloom crest dale
    eld fern grove heath inlet jamb knoll loch mull nil ort pier quay ramp scon
    tarn vale wane yarn zeal atlas birch chalk dross ergo fern glee helm itch
    jolt keel lark moss numb onyx pivot quip rove sash trek urge vext wisp yoga
    zest arch bail cope doze eave fray gum hoard ink jam knot lob mew nip oar
    pact rim sob tap vow wry yak zone ale bid cog dew elm fig hop ice jet lux
    mig nod oak pad rig sap tux vow wax yam zen
    """
).split()


class TokenEstimator:
    """chars-per-token heuristic (default ~4.0 for english prose).

    If ``tiktoken`` is installed it is used for exact counts.  The estimate
    only sizes filler targets; real counts come back from server usage data.
    """

    def __init__(self, chars_per_token: float = 4.0, use_tiktoken: bool = True) -> None:
        self.chars_per_token = chars_per_token
        self._enc: Any = None
        if use_tiktoken:
            try:
                import tiktoken  # type: ignore[import-not-found]

                self._enc = tiktoken.get_encoding("cl100k_base")
            except Exception:  # noqa: BLE001 — tiktoken is optional, any failure degrades to heuristic
                self._enc = None

    def count(self, text: str) -> int:
        if self._enc is not None:
            return len(self._enc.encode(text))
        return max(1, math.ceil(len(text) / self.chars_per_token))

    @property
    def method(self) -> str:
        """Which sizing method drives filler construction (INV-11 hook).

        Recorded on every perf row as ``estimate_method``. The English
        heuristic is an estimate by name ("chars-per-token"); the zh
        tokenizer heuristic (design §6/§8) lands with the zh corpus.
        """
        if self._enc is not None:
            return "tiktoken:cl100k_base"
        return f"chars-per-token:{self.chars_per_token:g}"

    def filler(self, target_tokens: int, seed: int | None = None, unique: bool = False) -> str:
        """Random word filler of approximately ``target_tokens`` tokens.

        With ``unique=True`` a UUID sentence is prepended so the token prefix
        is guaranteed distinct from every other unique filler (defeats prefix
        caching). With a fixed ``seed`` the text is reproducible and stable —
        exactly what the cache-hit phase wants.
        """
        rng = random.Random(seed if seed is not None else uuid.uuid4().int)  # noqa: S311 — deterministic corpus sizing, not security
        prefix = ""
        if unique:
            prefix = f"[document-{uuid.uuid4().hex}] "
        # calibrate word count against the actual estimator (heuristic or tiktoken)
        words: list[str] = []
        approx_words = max(1, int(target_tokens * 0.65))
        for _ in range(3):  # converge from below; overshooting slightly is fine
            words = [rng.choice(_WORDS) for _ in range(approx_words)]
            text = prefix + " ".join(words)
            got = self.count(text)
            if got >= target_tokens:
                return text
            approx_words = int(approx_words * (target_tokens / max(1, got)) * 1.02) + 1
        return prefix + " ".join(words)

    def context_prompt(
        self,
        target_tokens: int,
        *,
        instruction: str,
        seed: int | None = None,
        unique: bool = False,
    ) -> str:
        """A user message of ~``target_tokens`` tokens ending in an instruction.

        The filler comes first (it is the prefix); the instruction lands at
        the end where it can't be confused with padding.
        """
        overhead = self.count(instruction) + 40
        filler = self.filler(max(1, target_tokens - overhead), seed=seed, unique=unique)
        return (
            "Background material follows; it is reference-only context.\n\n"
            f"{filler}\n\n"
            f"{instruction}"
        )


DECODE_INSTRUCTION = (
    "Now count upward from 1, one number per line, without stopping, until you reach 200."
)

SUMMARIZE_INSTRUCTION = (
    "In one short sentence, state how many paragraphs of background material "
    "were provided above. Answer immediately."
)

CACHE_PROBE_INSTRUCTION = (
    "What is the first word of the background material above? Answer with just that word."
)

# ------------------------------------------------------------- zh corpus --
# The zh decode series (R19/INV-11): CJK-aware filler, never merged into the
# English decode series (separate workload, labeled rows). Filler mixes
# zh-Hant prose with zhuyin-annotated lines per design 02 §8.

_ZH_SENTENCES: tuple[str, ...] = (  # noqa: SIM905 — literal corpus, not crypto
    "服務組態的修正紀錄必須逐項附上證據路徑,且只能附加、不得改寫。",
    "工作日誌記錄了這次佈線的驗收代號與測試結果,錯誤已在清單中標註。",
    "組態開關雖然能解析,但消費端從未使用該欄位,整合測試因此失效。",
    "錯誤報告須定位到檔案與行號,並附上可重現的根本原因說明。",
    "ㄒㄧㄣ ㄗㄜㄥ ㄗㄨˇ ㄊㄞˋ ㄉㄜˊ ㄐㄧㄢˇ ㄘㄜˋ ㄐㄧㄝˊ ㄍㄨㄛˇ ㄩˇ ㄓㄥˋ ㄐㄩˋ",
    "檔案中的變數名稱已全部改寫,舊符號在專案中不應再出現。",
    "驗收表列出了優先序:衝突時由高優先序的組態來源勝出。",
    "工作日誌的章節結構為背景、變更、驗證,每節都要具體記錄。",
    "ㄐㄧˋ ㄌㄨˋ ㄍㄨㄥ ㄗㄨㄛˋ ㄖˋ ㄓˋ ㄕˊ ㄅㄨ˙ ㄉㄜˊ ㄕㄢ ㄔㄨˊ ㄓㄥˋ ㄐㄩˋ",
    "修正說明必須以繁體中文撰寫,並保持所有測試斷言不變。",
    "連結與標註是文件審閱的兩個基本動作,缺一即驗收失敗。",
    "測試早已全綠並不代表已接線:須以端到端探針證實行為改變。",
)

DECODE_INSTRUCTION_ZH = (
    "以上為背景資料,僅供參考。現在請從 1 開始,每行一個數字,"
    "依序數到 200,不要停。"
)


class CjkTokenEstimator(TokenEstimator):
    """CJK-aware sizing (R19/INV-11): zh text is ~1-2 tokens per CHAR.

    The English default (≈4 chars/token) badly under-counts zh prompts.
    When tiktoken is unavailable the heuristic runs at 1.5 chars/token and
    its ``method`` is a FLAGGED estimate — every perf row records the flag
    via ``estimate_method``.
    """

    def __init__(self, chars_per_token: float = 1.5, use_tiktoken: bool = True) -> None:
        super().__init__(chars_per_token=chars_per_token, use_tiktoken=use_tiktoken)

    @property
    def method(self) -> str:
        if self._enc is not None:
            return "tiktoken:cl100k_base"
        return f"chars-per-token:{self.chars_per_token:g} (flagged estimate: zh/CJK)"

    def filler_zh(self, target_tokens: int, seed: int | None = None, unique: bool = False) -> str:
        """Seeded zh-Hant/zhuyin filler of ~``target_tokens`` tokens.

        Sentences are drawn from a fixed pool with a seeded RNG; with
        ``unique=True`` a UUID sentence is prepended so no two "miss"
        requests share a token prefix (same discipline as the English
        filler). Deterministic under a fixed seed (INV-10).
        """
        rng = random.Random(seed if seed is not None else uuid.uuid4().int)  # noqa: S311
        prefix = ""
        if unique:
            prefix = f"[文件-{uuid.uuid4().hex}] "
        sentences: list[str] = []
        text = ""
        for _ in range(64):  # bounded convergence, same shape as ``filler``
            while self.count(text) < target_tokens:
                sentences.append(rng.choice(_ZH_SENTENCES))
                text = prefix + "".join(sentences)
            if self.count(text) >= target_tokens:
                return text
        return prefix + "".join(sentences)

    def context_prompt_zh(
        self,
        target_tokens: int,
        *,
        seed: int | None = None,
        unique: bool = False,
    ) -> str:
        """A zh user message of ~``target_tokens`` tokens ending in the zh
        decode instruction (filler first = cold prefix, instruction last)."""
        overhead = self.count(DECODE_INSTRUCTION_ZH) + 40
        filler = self.filler_zh(
            max(1, target_tokens - overhead), seed=seed, unique=unique
        )
        return (
            "以下為背景資料,僅供參考。\n\n"
            f"{filler}\n\n"
            f"{DECODE_INSTRUCTION_ZH}"
        )
