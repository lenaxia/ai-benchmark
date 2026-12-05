"""Pinned CC-CEDICT-derived readings for the zh-Hant variants (R18, INV-12).

Grader references for zhuyin (bpmf) readings come from THIS vendored table,
never from model output ("the model proposes, the dictionary disposes").
Offline constraint (R28): the repo vendors a small extract covering the
seeded probe words only; the owner-side network step that refreshes it from
a full CC-CEDICT snapshot is documented in docs/TEST_PLAN.md §7. The file
bytes are pinned by sha256, recorded in :mod:`aibench.lang.pins` and
asserted by tests — a silent table edit cannot pass CI.

Script conversion lives ONLY inside dictionary lookup (design §8): a
simplified spelling of a seeded word still resolves, because converting an
input spelling for lookup is dictionary mechanics — the graded artifacts are
still compared raw (M6 keeps conversion a graded task, never a grader
convenience). Unknown words resolve to ``None``; graders treat that as a
failed exact-match, never a guess (INV-12).
"""

from __future__ import annotations

import hashlib
import json
from importlib import resources
from typing import Any

from aibench.lang.script_fidelity import S2T_ROUNDTRIP_DIFFERING

_DATA_FILE = "cedict_bpmf.json"


def _load() -> dict[str, dict[str, str]]:
    raw = resources.files("aibench.lang.data").joinpath(_DATA_FILE).read_text(encoding="utf-8")
    doc: dict[str, Any] = json.loads(raw)
    words: dict[str, dict[str, str]] = doc["words"]
    return words


#: The vendored extract, loaded once at import (it is repo-pinned data).
TABLE: dict[str, dict[str, str]] = _load()


def cedict_word(word: str) -> dict[str, str] | None:
    """The pinned entry for ``word`` (traditional spelling), or None."""
    entry = TABLE.get(word)
    return dict(entry) if entry else None


def bpmf_reading(word: str) -> str | None:
    """Exact-match the vendored reading for ``word`` (INV-12: never a guess).

    Lookup mechanics may convert script: a simplified spelling resolves via
    the pinned S2T table (conversion happens ONLY here). Anything not in
    the vendored extract returns ``None`` — callers grade that as a miss.
    """
    if word in TABLE:
        return TABLE[word]["bpmf"]
    converted = "".join(S2T_ROUNDTRIP_DIFFERING.get(ch, ch) for ch in word)
    if converted != word and converted in TABLE:
        return TABLE[converted]["bpmf"]
    return None


def verify_cedict_pin() -> bool:
    """Re-hash the vendored file against the recorded pin (suite-manifest
    discipline: the recorded sha256 must equal the shipped bytes)."""
    import aibench.lang.pins as pins

    raw = resources.files("aibench.lang.data").joinpath(_DATA_FILE).read_bytes()
    return hashlib.sha256(raw).hexdigest() == pins.CEDICT_PIN["sha256"]
