"""Sampling configuration (RT-2 amendment): pinned by default, always recorded.

The default is ``temperature=0, top_p=1, mode=pinned``. An adapter config may
override the values (``mode="custom"``) or defer to the server default
(``mode="provider-default"``); whichever way, the effective configuration is
recorded on the run/row via :meth:`SamplingConfig.to_dict` so cross-sampling
comparisons can be flagged ``sampling: mixed`` downstream.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

MODES = ("pinned", "custom", "provider-default")


@dataclass
class SamplingConfig:
    temperature: float = 0.0
    top_p: float = 1.0
    mode: str = "pinned"

    def __post_init__(self) -> None:
        if self.mode not in MODES:
            raise ValueError(f"unknown sampling mode {self.mode!r}; expected one of {MODES}")

    @property
    def sends_explicit(self) -> bool:
        """pinned/custom send explicit temperature+top_p; provider-default does not."""
        return self.mode != "provider-default"

    def to_dict(self) -> dict[str, Any]:
        return {"temperature": self.temperature, "top_p": self.top_p, "mode": self.mode}
