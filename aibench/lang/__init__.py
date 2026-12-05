"""Multilingual primitives (R17-R19, design 02 §8).

Language-axis plumbing shared by the zh-Hant scenario variants and the
zh perf corpus:

- :mod:`aibench.lang.script_fidelity` — the RT2-V13 grader core: characters
  whose pinned OpenCC round-trip (s2t ∘ t2s) differs are simplified forms,
  so a string claimed zh-Hant that contains them fails. **No normalization
  is ever applied before comparison** — zh-Hant checks compare raw output.
- :mod:`aibench.lang.cedict` — the pinned CC-CEDICT-derived reading table
  (seeded words only, vendored offline; INV-12: the dictionary disposes).
  Script conversion happens ONLY inside dictionary lookup (design §8; M6
  keeps conversion itself a graded task, never a grader convenience).
- :mod:`aibench.lang.pins` — the suite-manifest data-source pins (source,
  version, sha256) for the vendored offline tables (design 03 §7, INV-12).
"""

from aibench.lang.cedict import bpmf_reading, cedict_word, verify_cedict_pin
from aibench.lang.pins import SUITE_DATA_PINS, data_pins
from aibench.lang.script_fidelity import (
    S2T_ROUNDTRIP_DIFFERING,
    check_script_fidelity,
    simplified_hits,
)

__all__ = [
    "S2T_ROUNDTRIP_DIFFERING",
    "SUITE_DATA_PINS",
    "bpmf_reading",
    "cedict_word",
    "check_script_fidelity",
    "data_pins",
    "simplified_hits",
    "verify_cedict_pin",
]
