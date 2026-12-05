"""decode-zh perf workload tests (R19/INV-11).

Asserted here: the zh series is a SEPARATE labeled workload (never merged
into the English decode series), rows carry the chars/s dual column +
``estimate_method`` from the CJK-aware estimator, and the zh filler corpus
is seed-reproducible (INV-10).
"""

import pytest

from aibench.bench.corpus import CjkTokenEstimator, TokenEstimator
from aibench.bench.workloads import DecodeAtContextWorkload, DecodeZhAtContextWorkload
from aibench.results.writer import summarize_perf as summarize_perf_writer
from aibench.testing import ScriptedProvider, Step


def _provider(text: str = "1\n2\n3\n4\n5") -> ScriptedProvider:
    return ScriptedProvider(
        steps=[Step(text=text, usage={"prompt_tokens": 150, "completion_tokens": 8})]
    )


def test_estimate_method_flagged_without_tokenizer():
    """INV-11: without a tokenizer the zh heuristic is a FLAGGED estimate."""
    est = CjkTokenEstimator(use_tiktoken=False)
    assert "flagged estimate" in est.method
    assert "1.5" in est.method
    # the English estimator stays honest about being an estimate too
    en = TokenEstimator(use_tiktoken=False)
    assert en.method.startswith("chars-per-token:")


def test_zh_sizing_is_not_english_chars_per_token():
    """INV-11 core: zh sizing must never assume ~4 chars/token."""
    zh = CjkTokenEstimator(use_tiktoken=False)
    text = "組態開關雖然能解析,但消費端從未使用該欄位,整合測試因此失效。" * 10
    assert zh.count(text) >= len(text) / 2.5  # CJK is far denser than 4 c/t
    en = TokenEstimator(use_tiktoken=False)
    assert zh.count(text) > en.count(text) * 2


def test_filler_zh_seed_reproducible():
    """INV-10: fixed seed regenerates the corpus byte-identically."""
    a = CjkTokenEstimator(use_tiktoken=False).filler_zh(200, seed=42)
    b = CjkTokenEstimator(use_tiktoken=False).filler_zh(200, seed=42)
    assert a == b
    assert len(a) > 100
    assert any("\u3130" <= ch <= "\u318f" or ch in "ㄅㄆㄇㄈ" for ch in a) or any(
        ord(ch) > 0x4E00 for ch in a
    )  # zh-Hant/zhuyin content, not latin filler
    assert CjkTokenEstimator(use_tiktoken=False).filler_zh(200, seed=43) != a


async def test_decode_zh_rows_carry_dual_axis_and_estimate_method():
    wl = DecodeZhAtContextWorkload(
        context_levels=[150], output_tokens=8,
        estimator=CjkTokenEstimator(use_tiktoken=False),
    )
    rows = await wl.run(_provider(), repeats=1, warmup=0)
    assert len(rows) == 1
    rec = rows[0]
    # labeled series + language axis + INV-11 hook
    assert rec.workload == "decode-zh"
    assert rec.language == "zh-Hant"
    assert rec.estimate_method is not None and "flagged estimate" in rec.estimate_method
    # the chars/s DUAL column rides tok/s on every row
    assert "decode_chars_per_s" in rec.derived
    assert "decode_chars_per_s_gross" in rec.derived
    assert "decode_tps" in rec.derived
    assert rec.derived["decode_chars_per_s_gross"] > 0
    assert (rec.derived["decode_chars_per_s"] is None) == (rec.derived["decode_tps"] is None)
    text_len = len(rec.response.text)
    assert rec.derived["output_chars"] == text_len
    gross = rec.derived["decode_chars_per_s_gross"]
    gross_tok = rec.derived["decode_tps_gross"]
    if gross_tok and text_len != rec.response.output_tokens():
        # chars/s and tok/s are different axes for CJK — they must differ
        assert abs(gross - gross_tok) > 1e-6


async def test_decode_zh_never_merged_into_en_series():
    """The separation contract: distinct workload series, distinct language
    labels, no row crossover in either direction."""
    zh = DecodeZhAtContextWorkload(
        context_levels=[100, 150], output_tokens=8,
        estimator=CjkTokenEstimator(use_tiktoken=False),
    )
    en = DecodeAtContextWorkload(
        context_levels=[100, 150], output_tokens=8,
        estimator=TokenEstimator(use_tiktoken=False),
    )
    zh_rows = await zh.run(_provider(), repeats=1, warmup=0)
    en_rows = await en.run(_provider(), repeats=1, warmup=0)
    assert {r.workload for r in zh_rows} == {"decode-zh"}
    assert {r.workload for r in en_rows} == {"decode"}
    assert {r.language for r in zh_rows} == {"zh-Hant"}
    assert {r.language for r in en_rows} == {"en"}

    all_rows = [r.to_row() for r in (*zh_rows, *en_rows)]
    series = summarize_perf_writer(all_rows)
    assert set(series) == {"decode", "decode-zh"}  # separate series, never merged
    assert set(series["decode-zh"]) == {"ctx=100", "ctx=150"}
    # chars/s aggregates exist for the zh series only where rows carry them
    assert any("decode_chars_per_s_gross_median" in agg for agg in series["decode-zh"].values())
    # the report table renders both series under their own names
    from aibench.results.report import _perf_section

    section = _perf_section([all_rows])
    assert "| decode-zh |" in section
    assert "| decode |" in section
    # and the chars/s column header exists for the dual axis
    assert "chars/s" in section


def test_decode_zh_registered_in_workload_module():
    from aibench.bench.workloads import DecodeZhAtContextWorkload as exported

    assert exported is DecodeZhAtContextWorkload


@pytest.mark.parametrize("level", [100, 200])
async def test_decode_zh_seed_discipline(level: int):
    """INV-10: the corpus seed is per-level and recorded on every row."""
    wl = DecodeZhAtContextWorkload(
        context_levels=[level], output_tokens=8,
        estimator=CjkTokenEstimator(use_tiktoken=False),
    )
    rows = await wl.run(_provider(), repeats=1, warmup=0)
    assert rows[0].seed == 3000 + level
    assert rows[0].concurrency == 1
