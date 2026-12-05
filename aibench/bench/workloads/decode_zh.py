"""Decode throughput at context levels — the zh series (R19/INV-11).

A SEPARATE, labeled workload: zh-Hant filler corpus + zh instruction. Rows
carry ``language="zh-Hant"``, ``estimate_method`` from the CJK-aware
estimator, and BOTH throughput axes — ``decode_tps`` (tokens/s) AND
``decode_chars_per_s`` (chars/s) — because CJK is 1-2 tokens per char and a
tok/s column alone is not comparable across scripts. The English decode
series (:class:`DecodeAtContextWorkload`) is never merged with these rows;
``tests/test_decode_zh.py`` asserts the separation.
"""

from __future__ import annotations

from aibench.bench.corpus import CjkTokenEstimator
from aibench.bench.workloads.base import RequestRecord, Workload
from aibench.metrics import (
    decode_cps,
    decode_cps_gross,
    decode_tps,
    decode_tps_gross,
    is_burst_stream,
    prefill_tps,
)
from aibench.providers.base import Provider


class DecodeZhAtContextWorkload(Workload):
    name = "decode-zh"

    def __init__(
        self,
        context_levels: list[int],
        output_tokens: int = 256,
        estimator: CjkTokenEstimator | None = None,
        temperature: float | None = None,
    ) -> None:
        self.context_levels = sorted(context_levels)
        self.output_tokens = output_tokens
        self.estimator = estimator or CjkTokenEstimator()
        self.temperature = temperature

    async def _one(self, provider: Provider, level: int, seq: int) -> RequestRecord:
        prompt = self.estimator.context_prompt_zh(
            level, seed=3000 + level, unique=True
        )
        resp = await provider.chat(
            messages=[{"role": "user", "content": prompt}],
            max_tokens=self.output_tokens,
            temperature=self.temperature,
        )
        out_tok = resp.output_tokens()
        out_chars = len(resp.text)
        rec = RequestRecord(
            workload=self.name,
            label=f"ctx={level}",
            target_prompt_tokens=level,
            target_output_tokens=self.output_tokens,
            response=resp,
            seed=3000 + level,
            estimate_method=self.estimator.method,
        )
        rec.language = "zh-Hant"
        burst = is_burst_stream(resp.timing)
        rec.derived["decode_tps"] = None if burst else decode_tps(resp.timing, out_tok)
        rec.derived["decode_tps_gross"] = decode_tps_gross(resp.timing, out_tok)
        # INV-11 dual axis: chars/s rides every zh row (CJK is 1-2 tok/char)
        rec.derived["decode_chars_per_s"] = (
            None if burst else decode_cps(resp.timing, out_chars)
        )
        rec.derived["decode_chars_per_s_gross"] = decode_cps_gross(resp.timing, out_chars)
        rec.derived["burst_stream"] = burst
        rec.derived["output_chars"] = out_chars
        if resp.prompt_tokens():
            rec.derived["prefill_tps"] = prefill_tps(
                resp.timing, resp.prompt_tokens(), resp.usage.cached_tokens if resp.usage else None
            )
        return rec

    async def run(self, provider: Provider, repeats: int, warmup: int) -> list[RequestRecord]:
        records: list[RequestRecord] = []
        first = self.context_levels[0] if self.context_levels else 512
        for _ in range(warmup):
            await self._one(provider, first, -1)
        for level in self.context_levels:
            for rep in range(repeats):
                records.append(await self._one(provider, level, rep))
        return records
