"""Perf workload base classes and the request record.

Every row carries the R32/INV-11 additions on top of the prototype shape:
``seed`` (corpus seed, INV-10), ``concurrency`` (R32: recorded on every
timing row; sequential v0.1 keeps it 1), and ``estimate_method`` (INV-11
hook: which sizing method built the prompt).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from aibench.providers.base import Provider
from aibench.types import ChatResponse


@dataclass
class RequestRecord:
    workload: str
    label: str
    target_prompt_tokens: int | None
    target_output_tokens: int | None
    response: ChatResponse
    # corpus seed behind this request (INV-10); None = not applicable
    seed: int | None = None
    # R32: concurrency recorded on every timing row (sequential v0.1 = 1)
    concurrency: int = 1
    # INV-11 hook: corpus sizing method, e.g. "chars-per-token:4.0"
    estimate_method: str | None = None
    language: str = "en"
    # provenance stamps (INV-1 wall-clock date), supplied by the runner's
    # clock — never used for any measurement or grading
    started_at: str | None = None
    finished_at: str | None = None
    derived: dict[str, Any] = field(default_factory=dict)

    def to_row(self) -> dict[str, Any]:
        r = self.response
        out_tok = r.output_tokens()
        prompt_tok = r.prompt_tokens()
        row: dict[str, Any] = {
            "workload": self.workload,
            "label": self.label,
            "target_prompt_tokens": self.target_prompt_tokens,
            "target_output_tokens": self.target_output_tokens,
            "error": r.error,
            "finish_reason": r.finish_reason,
            "prompt_tokens": prompt_tok,
            "output_tokens": out_tok,
            "cached_tokens": r.usage.cached_tokens if r.usage else None,
            "reasoning_tokens": r.usage.reasoning_tokens if r.usage else None,
            "timing": r.timing.to_dict(),
            "seed": self.seed,
            "concurrency": self.concurrency,
            "estimate_method": self.estimate_method,
            "language": self.language,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }
        row.update(self.derived)
        return row


class Workload(ABC):
    name: str = "workload"

    @abstractmethod
    async def run(
        self, provider: Provider, repeats: int, warmup: int
    ) -> list[RequestRecord]: ...
