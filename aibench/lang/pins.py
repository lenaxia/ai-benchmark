"""Suite-manifest data-source pins (design 03 §7, INV-12).

Every offline vendored grader reference ships with a recorded pin — source,
version/snapshot, sha256 over the vendored bytes, license — and these pins
land in the run manifest's ``data_pins`` section (results/writer.py) and in
the suite manifest. A pin is a promise: the graded references derive from
exactly these bytes; refreshing a table is a TEST_PLAN §7 procedure plus a
hash bump, never a quiet rewrite.

The sha256 values below are RECORDED LITERALS, not runtime derivations —
a runtime-computed hash would self-certify whatever bytes are present.
Tests re-hash the shipped bytes against these literals, so a silent table
edit fails CI. Refresh: run ``python -m aibench.lang.pins``, replace the
literals, update the snapshot fields, and follow docs/TEST_PLAN.md §7.
"""

from __future__ import annotations

import hashlib
import json
from importlib import resources

#: Pin for the vendored CC-CEDICT-derived readings (seeded words only).
CEDICT_PIN: dict[str, str] = {
    "name": "cedict-bpmf-seeded-words",
    "source": "CC-CEDICT",
    "snapshot": "2026-11-30",
    "path": "aibench/lang/data/cedict_bpmf.json",
    "license": "CC-BY-SA-4.0 (CC-CEDICT)",
    "sha256": "16a7d1453305c887298e6f06fd669c78449b32bef6157db1f4e6c9170fd6e30d",
}

#: Pin for the vendored OpenCC STCharacters round-trip subset — the graded
#: fidelity classification in script_fidelity.py, hashed over its canonical
#: JSON serialization (sort_keys, ensure_ascii=False).
OPENCC_ST_PIN: dict[str, str] = {
    "name": "opencc-st-roundtrip-subset",
    "source": "OpenCC STCharacters",
    "snapshot": "opencc-1.1.9 subset (curated)",
    "path": "aibench/lang/script_fidelity.py",
    "license": "Apache-2.0 (OpenCC), vendored subset",
    "sha256": "4b4e0f74835b1549b846ff4b865adca00877e96dd83ac67b4d3ae427b02e4675",
}

#: Everything the suite manifest and run manifests record (design 03 §7).
SUITE_DATA_PINS: list[dict[str, str]] = [CEDICT_PIN, OPENCC_ST_PIN]


def data_pins() -> list[dict[str, str]]:
    """The pins for manifest embedding (writer.build_manifest(data_pins=...))."""
    return [dict(p) for p in SUITE_DATA_PINS]


def _current_hash(pin: dict[str, str]) -> str:
    """Re-hash the current bytes a pin claims to describe."""
    if pin["name"] == "cedict-bpmf-seeded-words":
        raw = resources.files("aibench.lang.data").joinpath("cedict_bpmf.json").read_bytes()
        return hashlib.sha256(raw).hexdigest()
    from aibench.lang.script_fidelity import S2T_ROUNDTRIP_DIFFERING

    payload = json.dumps(S2T_ROUNDTRIP_DIFFERING, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def verify_pins() -> list[tuple[str, bool]]:
    """(pin name, ok) for every suite pin — the CI assertion surface."""
    return [(p["name"], _current_hash(p) == p["sha256"]) for p in SUITE_DATA_PINS]


if __name__ == "__main__":  # pragma: no cover — the TEST_PLAN §7 refresh helper
    for p in SUITE_DATA_PINS:
        print(f"# {p['name']} (recorded {p['sha256']})")
        print(f"#   current: {_current_hash(p)}")


def recompute_pins() -> list[dict[str, str]]:
    """The refresh helper (docs/TEST_PLAN.md §7): print the CURRENT pin set
    for the tables as shipped — paste these literals back into this module
    to re-pin after a documented table refresh."""
    import json

    raw = resources.files("aibench.lang.data").joinpath("cedict_bpmf.json").read_bytes()
    from aibench.lang.script_fidelity import S2T_ROUNDTRIP_DIFFERING

    payload = json.dumps(S2T_ROUNDTRIP_DIFFERING, ensure_ascii=False, sort_keys=True)
    return [
        {**CEDICT_PIN, "sha256": hashlib.sha256(raw).hexdigest()},
        {**OPENCC_ST_PIN, "sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest()},
    ]
