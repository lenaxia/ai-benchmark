"""Suite manifests (docs/03-SCENARIOS.md §7, INV-13/13a; R24/R25).

A suite manifest pins, per suite: the scenario id → version map, the
generator seed policy, data-source pins with recorded hashes, the
``instance_epoch``, the control band (≥50% of core instances hold frozen
seeds for the suite's lifetime), and the private-canary slots (2 per
archetype, seed-derivable but unpublished — the manifest records
secret-store placeholder refs, NEVER seed literals).

Loading is version-safe: manifests resolve a single ``include:`` chain
(standard includes core; extended includes standard), and the validator
compares every manifest's arithmetic against ``bundles.BUNDLE_COUNTS`` (the
§4 table), the scenario registry's live versions, the control-band floor,
the canary grammar, and the data-pin hashes (INV-12 amendment: pins are
re-hashed, never trusted). A drifting manifest fails ``aibench validate``
and CI — never a quiet composition change.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from aibench.lang.pins import SUITE_DATA_PINS, verify_pins
from aibench.suites.bundles import (
    ARCHETYPE_OF_ID,
    ARCHETYPES,
    BUNDLE_COUNTS,
    MULTILINGUAL_AXIS_INSTANCE_IDS,
    family_of,
)

#: Package-rooted manifest directory (importlib.resources — offline-safe).
MANIFESTS_PKG = "aibench.suites.manifests"

#: Canary seed refs are secret-store PLACEHOLDERS (03 §7, RT-14): the seed
#: lives in the platform secret store; the manifest records only the ref.
CANARY_REF_RE = re.compile(r"^secret://aibench/canaries/[a-z0-9+._-]+/[12]$")

CANARIES_PER_ARCHETYPE = 2

#: Staleness policy floor (03 §7): reports flag public instances older than
#: 12 months; staleness is measured on max(public-instance age), never on
#: suite birth.
MAX_PUBLIC_INSTANCE_AGE_MONTHS = 12

#: §4 vocabulary: suite name -> required bundle sections.
SUITE_SECTIONS: dict[str, tuple[str, ...]] = {
    "core": ("coding", "board-operate", "board-impl"),
    "standard": ("coding", "board-operate", "board-impl"),
    "extended": ("coding", "board-operate", "board-impl", "assistant", "data"),
    "ops": ("ops",),
}


class SuiteManifestError(ValueError):
    """A suite manifest failed validation (aggregated message)."""


@dataclass(frozen=True)
class CanarySlots:
    """One archetype's private-canary slots (2, unpublished, weekly)."""

    archetype: str
    scenarios: tuple[str, ...]
    seed_refs: tuple[str, ...]
    cadence: str
    published: bool


@dataclass(frozen=True)
class SuiteManifest:
    """A loaded suite manifest — validate with :func:`validate_suite`."""

    name: str
    version: int
    birth_date: str
    instance_epoch: int
    mock_version: str
    generator: dict[str, Any]
    scenario_versions: dict[str, int]
    bundle_ids: dict[str, tuple[str, ...]]
    multilingual_axis_ids: tuple[str, ...]
    instances_per_scenario: int
    control_band_min_share: float
    frozen_seeds: dict[str, tuple[int, ...]]
    canaries: tuple[CanarySlots, ...]
    data_pins: list[dict[str, str]]
    staleness: dict[str, Any]
    source: str
    includes: tuple[str, ...] = ()
    unported: tuple[str, ...] = ()

    # -- runtime helpers ---------------------------------------------------

    def total_ids(self) -> int:
        """§4 ids: the union over the suite's bundle sections."""
        return len({i for ids_ in self.bundle_ids.values() for i in ids_})

    def total_rows(self) -> int:
        """§4 run-rows: section ids, plus axis rows when the suite has them."""
        rows = sum(len(ids_) for ids_ in self.bundle_ids.values())
        return rows + len(self.multilingual_axis_ids)

    def frozen_seed(self, scenario_id: str, rep: int) -> int | None:
        """The control-band seed for instance ``rep`` of a scenario, if any.

        Frozen slots fill first (INV-13a): reps below the frozen-slot count
        run the suite-lifetime seed; later reps fall to the run's own
        rotating policy.
        """
        frozen = self.frozen_seeds.get(scenario_id)
        if frozen and rep < len(frozen):
            return frozen[rep]
        return None

    def suite_ids(self) -> list[str]:
        """Every id the suite declares (bundle ids + axis instance ids)."""
        ids = {i for ids_ in self.bundle_ids.values() for i in ids_}
        ids.update(self.multilingual_axis_ids)
        return sorted(ids)

    def families(self) -> dict[str, tuple[str, ...]]:
        """Suite ids grouped by family label (report per-family tables)."""
        out: dict[str, list[str]] = {}
        for ids_ in self.bundle_ids.values():
            for sid in ids_:
                out.setdefault(family_of(sid), []).append(sid)
        for sid in self.multilingual_axis_ids:
            out.setdefault("multilingual", []).append(sid)
        return {f: tuple(sorted(v)) for f, v in sorted(out.items())}


# -- loading ---------------------------------------------------------------


def _is_resource_ref(ref: str) -> bool:
    """A bare suite name (package resource), not a filesystem path."""
    return "/" not in ref and "\\" not in ref and not ref.endswith((".yaml", ".yml"))


def _read_yaml(ref: str) -> dict[str, Any]:
    if _is_resource_ref(ref):
        res = resources.files(MANIFESTS_PKG).joinpath(f"{ref}.yaml")
        if not res.is_file():
            known = sorted(
                p.name.removesuffix(".yaml")
                for p in resources.files(MANIFESTS_PKG).iterdir()
                if p.name.endswith(".yaml")
            )
            raise SuiteManifestError(
                f"unknown suite {ref!r}; packaged suites: {', '.join(known)}"
            )
        with res.open("rb") as f:
            loaded = yaml.safe_load(f)
    else:
        path = Path(ref)
        if not path.is_file():
            raise SuiteManifestError(f"suite manifest not found: {path}")
        loaded = yaml.safe_load(path.read_text())
    if not isinstance(loaded, dict):
        raise SuiteManifestError(f"suite manifest {ref} must be a YAML mapping")
    return loaded


def load_suite(name_or_path: str) -> SuiteManifest:
    """Load one suite manifest, resolving its ``include:`` chain.

    Includes are layered parent-first: the child's blocks replace the
    parent's whole blocks. The returned manifest records the resolved
    ``includes`` chain (child last) and the registry cross-check's
    ``unported`` set (ids declared but not yet in the scenario registry).
    """
    chain: list[tuple[str, dict[str, Any]]] = []
    seen: set[str] = set()

    def _walk(ref: str, base_dir: str | None) -> None:
        filename = ref if ref.endswith((".yaml", ".yml")) else f"{ref}.yaml"
        candidate = str(Path(base_dir) / filename) if base_dir is not None else ref
        if base_dir is not None and Path(candidate).is_file():
            resolved = candidate  # a filesystem parent's children resolve beside it
        elif _is_resource_ref(ref):
            resolved = ref  # bare name -> packaged manifest
        else:
            resolved = candidate
        key = str(Path(resolved)) if not _is_resource_ref(resolved) else resolved
        if key in seen:
            raise SuiteManifestError(f"suite include cycle at {resolved!r}")
        seen.add(key)
        raw = _read_yaml(resolved)
        child_base = str(Path(resolved).parent) if not _is_resource_ref(resolved) else None
        for parent in raw.get("include") or []:
            if not isinstance(parent, str):
                raise SuiteManifestError(f"{resolved}: include entries must be suite names")
            _walk(parent, child_base)
        chain.append((resolved, raw))

    _walk(name_or_path, None)

    merged: dict[str, Any] = {}
    for _ref, raw in chain:
        merged.update({k: v for k, v in raw.items() if k != "include"})

    suite = merged.get("suite") or {}
    name = str(suite.get("name") or name_or_path)

    from aibench.scenarios import SCENARIOS

    manifest = SuiteManifest(
        name=name,
        version=int(suite.get("version") or 0),
        birth_date=str(suite.get("birth_date") or ""),
        instance_epoch=int(suite.get("instance_epoch") or 0),
        mock_version=str(suite.get("mock_version") or ""),
        generator=dict(merged.get("generator") or {}),
        scenario_versions={str(k): int(v) for k, v in (merged.get("scenario_versions") or {}).items()},
        bundle_ids={
            b: tuple(str(i) for i in (blk.get("ids") or []))
            for b, blk in (merged.get("bundles") or {}).items()
            if isinstance(blk, dict)
        },
        multilingual_axis_ids=tuple(
            str(i) for i in ((merged.get("multilingual_axis") or {}).get("instance_ids") or [])
        ),
        instances_per_scenario=int((merged.get("instances") or {}).get("per_scenario") or 0),
        control_band_min_share=float((merged.get("instances") or {}).get("control_band_min_share") or 0.0),
        frozen_seeds={
            str(k): tuple(int(s) for s in v)
            for k, v in ((merged.get("instances") or {}).get("frozen") or {}).items()
        },
        canaries=tuple(
            CanarySlots(
                archetype=str(c.get("archetype") or ""),
                scenarios=tuple(str(s) for s in (c.get("scenarios") or [])),
                seed_refs=tuple(str(r) for r in (c.get("seed_refs") or [])),
                cadence=str(c.get("cadence") or ""),
                published=bool(c.get("published")),
            )
            for c in (merged.get("canaries") or [])
        ),
        data_pins=[dict(p) for p in (merged.get("data_pins") or [])],
        staleness=dict(merged.get("staleness") or {}),
        source=name_or_path,
        includes=tuple(ref for ref, _ in chain),
    )
    object.__setattr__(
        manifest, "unported", tuple(sorted(sid for sid in manifest.suite_ids() if sid not in SCENARIOS))
    )
    return manifest


# -- validation ------------------------------------------------------------


def validate_suite(manifest: SuiteManifest, *, strict_registry: bool = False) -> list[str]:
    """Full manifest validation; returns the error list (empty = valid).

    ``strict_registry`` escalates unported (registry-absent) ids to errors —
    used by CI once a suite's port is declared complete.
    """
    errors: list[str] = []
    suite_ids = manifest.suite_ids()

    # -- header --------------------------------------------------------------
    if manifest.version < 1:
        errors.append(f"suite.version must be >= 1, got {manifest.version}")
    if manifest.instance_epoch < 1:
        errors.append(f"suite.instance_epoch must be >= 1, got {manifest.instance_epoch}")
    if not manifest.birth_date:
        errors.append("suite.birth_date is required (staleness measures instance age, not suite birth)")

    # -- §4 arithmetic + section composition ---------------------------------
    want = BUNDLE_COUNTS.get(manifest.name)
    if want is None:
        errors.append(f"unknown suite name {manifest.name!r} (§4 vocabulary: core/standard/extended/ops)")
    else:
        if manifest.total_ids() != want[0]:
            errors.append(f"suite {manifest.name}: {manifest.total_ids()} ids, §4 pins {want[0]}")
        if manifest.total_rows() != want[1]:
            errors.append(f"suite {manifest.name}: {manifest.total_rows()} run-rows, §4 pins {want[1]}")
    sections = SUITE_SECTIONS.get(manifest.name)
    if sections is None:
        errors.append(f"unknown suite name {manifest.name!r} (§4: core/standard/extended/ops)")
    else:
        for section in sections:
            if section not in manifest.bundle_ids:
                errors.append(f"suite {manifest.name}: missing bundle section {section!r}")
        if manifest.name in ("standard", "extended") and not manifest.multilingual_axis_ids:
            errors.append(f"{manifest.name}: multilingual_axis.instance_ids required (§4 row pin)")

    # -- §4/§5 anchoring: composition must match the catalog sets ------------
    from aibench.suites.bundles import (
        ASSISTANT_IDS,
        BOARD_IMPL_IDS,
        BOARD_OPERATE_IDS,
        CODING_IDS,
        DATA_IDS,
        OPS_IDS,
    )

    catalog: dict[str, frozenset[str]] = {
        "coding": frozenset(CODING_IDS),
        "board-operate": frozenset(BOARD_OPERATE_IDS),
        "board-impl": frozenset(BOARD_IMPL_IDS),
        "assistant": frozenset(ASSISTANT_IDS),
        "data": frozenset(DATA_IDS),
        "ops": frozenset(OPS_IDS),
    }
    for bundle, ids in manifest.bundle_ids.items():
        expected = catalog.get(bundle)
        if expected and frozenset(ids) != expected:
            missing_ids = sorted(expected - set(ids))
            extra_ids = sorted(set(ids) - expected)
            errors.append(f"bundle {bundle}: composition drift vs §4/§5 (missing={missing_ids} extra={extra_ids})")
    if manifest.multilingual_axis_ids and manifest.multilingual_axis_ids != MULTILINGUAL_AXIS_INSTANCE_IDS:
        errors.append(
            "multilingual_axis.instance_ids drift vs the 10-row §4 axis "
            f"(got {len(manifest.multilingual_axis_ids)})"
        )

    # -- versions cover every id; registry cross-check -------------------------
    for sid in suite_ids:
        ver = manifest.scenario_versions.get(sid)
        if ver is None:
            errors.append(f"scenario_versions: missing pin for {sid}")
        elif ver < 1:
            errors.append(f"scenario_versions[{sid}] must be >= 1")
    from aibench.scenarios import SCENARIOS

    for sid, ver in manifest.scenario_versions.items():
        live = SCENARIOS.get(sid)
        if live is not None and live.version != ver:
            errors.append(
                f"scenario_versions[{sid}]: manifest pins v{ver}, registry has v{live.version} "
                "(a version bump is a suite-manifest change — INV-3)"
            )
    if strict_registry and manifest.unported:
        errors.append(f"strict registry: unported ids in suite {manifest.name}: {', '.join(manifest.unported)}")

    # -- generator seed policy (INV-13) ----------------------------------------
    gen = manifest.generator
    if not gen.get("difficulty_axes") or not gen.get("surface_axes"):
        errors.append(
            "generator: difficulty_axes and surface_axes must both be declared "
            "(INV-13: difficulty pinned per scenario-version, surface seed-rotated)"
        )
    if not gen.get("holdout"):
        errors.append(
            "generator: holdout policy required (INV-25: grader corpora are generator-held, never agent-visible)"
        )
    rot = gen.get("rotation") or {}
    if rot.get("cadence") != "quarterly":
        errors.append("generator.rotation.cadence must be 'quarterly' (03 §7)")
    share = rot.get("min_share_of_rotating")
    if not isinstance(share, (int, float)) or isinstance(share, bool) or not 0.20 <= float(share) <= 1.0:
        errors.append("generator.rotation.min_share_of_rotating must be >= 0.20 (03 §7: >=20% of non-control rotates)")
    if not isinstance(gen.get("default_seed"), int) or isinstance(gen.get("default_seed"), bool):
        errors.append("generator.default_seed must be an int (the run-level fallback seed)")
    if not gen.get("instance_seed_policy"):
        errors.append("generator.instance_seed_policy text required (how run seeds map to instance slots)")

    # -- control band (INV-13a): >=50% of CORE instances frozen ----------------
    core_ids: tuple[str, ...] = ()
    if manifest.name in ("core", "standard", "extended"):
        core_ids = tuple(
            sorted(
                {
                    sid
                    for section in ("coding", "board-operate", "board-impl")
                    for sid in manifest.bundle_ids.get(section, ())
                }
            )
        )
    elif manifest.name == "ops":
        core_ids = manifest.bundle_ids.get("ops", ())
    if manifest.instances_per_scenario < 1:
        errors.append("instances.per_scenario must be >= 1")
    if manifest.control_band_min_share < 0.5:
        errors.append(f"instances.control_band_min_share must be >= 0.5, got {manifest.control_band_min_share}")
    per = max(manifest.instances_per_scenario, 1)
    for sid, seeds in manifest.frozen_seeds.items():
        if len(set(seeds)) != len(seeds):
            errors.append(f"instances.frozen[{sid}]: duplicate seeds {list(seeds)}")
        if len(seeds) > per:
            errors.append(f"instances.frozen[{sid}]: {len(seeds)} slots > per_scenario {per}")
        if any(s < 0 for s in seeds):
            errors.append(f"instances.frozen[{sid}]: seeds must be non-negative ints")
    if core_ids:
        missing_frozen: list[str] = sorted(set(core_ids) - set(manifest.frozen_seeds))
        if missing_frozen:
            errors.append(f"control band: core ids without frozen slots: {missing_frozen}")
        total = per * len(core_ids)
        frozen_n = sum(len(manifest.frozen_seeds.get(sid, ())) for sid in core_ids)
        actual = frozen_n / total if total else 0.0
        if actual < manifest.control_band_min_share:
            errors.append(
                f"control band: {frozen_n}/{total} core instances frozen ({actual:.0%}) < "
                f"{manifest.control_band_min_share:.0%} floor (INV-13a: cross-epoch claims ride the control band)"
            )

    # -- private canaries (03 §7): 2 per archetype, unpublished, ref-only ------
    by_archetype: dict[str, list[str]] = {}
    for sid in suite_ids:
        by_archetype.setdefault(ARCHETYPE_OF_ID.get(sid, ""), []).append(sid)
    if "" in by_archetype:
        errors.append(f"canaries: ids without an §6 archetype mapping: {by_archetype['']}")
    canary_map = {c.archetype: c for c in manifest.canaries}
    for archetype, arch_ids in sorted(by_archetype.items()):
        entry = canary_map.get(archetype)
        if entry is None:
            errors.append(f"canaries: no entry for archetype {archetype!r} (ids: {sorted(arch_ids)})")
            continue
        if tuple(sorted(entry.scenarios)) != tuple(sorted(arch_ids)):
            errors.append(
                f"canaries[{archetype}]: scenarios {sorted(entry.scenarios)} != suite ids sharing the "
                f"archetype {sorted(arch_ids)}"
            )
        if len(entry.seed_refs) != CANARIES_PER_ARCHETYPE:
            errors.append(
                f"canaries[{archetype}]: {len(entry.seed_refs)} seed_refs, §7 pins "
                f"{CANARIES_PER_ARCHETYPE} per archetype"
            )
        for ref in entry.seed_refs:
            if not CANARY_REF_RE.match(ref):
                errors.append(
                    f"canaries[{archetype}]: seed ref {ref!r} is not a secret-store placeholder "
                    "(secret://aibench/canaries/<archetype>/[1|2]) — seed literals are never published (RT-14)"
                )
        if entry.published:
            errors.append(f"canaries[{archetype}]: published must be false (unpublished canaries, 03 §7)")
        if entry.cadence != "weekly":
            errors.append(f"canaries[{archetype}]: cadence must be 'weekly' (drift monitoring, TEST_PLAN §10)")
    unknown_archetypes = sorted(set(canary_map) - set(ARCHETYPES))
    if unknown_archetypes:
        errors.append(f"canaries: archetypes outside the §6 index: {unknown_archetypes}")

    # -- data pins (INV-12 amendment): recorded literals + re-hash -------------
    pin_names = [str(p.get("name")) for p in manifest.data_pins]
    if sorted(pin_names) != sorted(p["name"] for p in SUITE_DATA_PINS):
        errors.append(
            f"data_pins: {sorted(pin_names)} != the pinned set "
            f"{sorted(p['name'] for p in SUITE_DATA_PINS)} (a pin is a promise — INV-12)"
        )
    for recorded, canonical in zip(
        sorted(manifest.data_pins, key=lambda p: str(p.get("name"))),
        sorted(SUITE_DATA_PINS, key=lambda p: p["name"]),
        strict=False,
    ):
        if recorded.get("sha256") != canonical["sha256"]:
            errors.append(
                f"data_pins[{recorded.get('name')}]: sha256 drift vs the recorded literal "
                "(refresh = TEST_PLAN §7 procedure + a hash bump, never a quiet rewrite)"
            )
    for name, ok in verify_pins():
        if not ok:
            errors.append(f"data_pins[{name}]: shipped bytes fail the recorded hash (INV-12 amendment)")

    # -- staleness (03 §7) -------------------------------------------------------
    if manifest.staleness.get("max_public_instance_age_months") != MAX_PUBLIC_INSTANCE_AGE_MONTHS:
        errors.append(
            f"staleness.max_public_instance_age_months must be {MAX_PUBLIC_INSTANCE_AGE_MONTHS} "
            "(03 §7: reports flag instances older than 12 months)"
        )

    return errors


def assert_valid(manifest: SuiteManifest) -> None:
    """Validate and raise :class:`SuiteManifestError` on any error."""
    errors = validate_suite(manifest)
    if errors:
        raise SuiteManifestError(
            f"suite manifest {manifest.name!r} failed validation:\n" + "\n".join(f"  - {e}" for e in errors)
        )


__all__ = [
    "CANARIES_PER_ARCHETYPE",
    "CANARY_REF_RE",
    "MAX_PUBLIC_INSTANCE_AGE_MONTHS",
    "SUITE_SECTIONS",
    "CanarySlots",
    "SuiteManifest",
    "SuiteManifestError",
    "assert_valid",
    "load_suite",
    "validate_suite",
]
