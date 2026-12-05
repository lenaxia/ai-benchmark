"""Suite-manifest tests (P9): §4 arithmetic, versions, control band,
canaries, data pins — docs/03-SCENARIOS.md §4/§7, INV-13/13a, INV-12."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml

from aibench.lang.pins import CEDICT_PIN, SUITE_DATA_PINS
from aibench.suites.bundles import (
    ARCHETYPE_OF_ID,
    ARCHETYPES,
    ASSISTANT_IDS,
    BOARD_IMPL_IDS,
    BOARD_OPERATE_IDS,
    BUNDLE_COUNTS,
    CODING_IDS,
    DATA_IDS,
    MULTILINGUAL_AXIS_INSTANCE_IDS,
    OPS_IDS,
    family_of,
)
from aibench.suites.manifest import (
    CANARY_REF_RE,
    MAX_PUBLIC_INSTANCE_AGE_MONTHS,
    SuiteManifestError,
    assert_valid,
    load_suite,
    validate_suite,
)

PACKAGED = ("core", "standard", "extended", "ops")


# -- §4 arithmetic: every packaged manifest loads + validates ----------------


@pytest.mark.parametrize("name", PACKAGED)
def test_manifest_loads_and_validates(name: str) -> None:
    manifest = load_suite(name)
    assert manifest.name == name
    assert validate_suite(manifest) == []


def test_bundle_row_counts_match_catalog_section_4() -> None:
    """§4 pins: core 37 ids / 37 rows; standard 37 ids / 47 rows;
    extended 48 ids / 58 rows; ops 6 / 6 (opt-in)."""
    assert BUNDLE_COUNTS == {"core": (37, 37), "standard": (37, 47), "extended": (48, 58), "ops": (6, 6)}
    assert len(CODING_IDS) == 22
    assert len(BOARD_OPERATE_IDS) == 10
    assert len(BOARD_IMPL_IDS) == 5
    assert len(ASSISTANT_IDS) == 6
    assert len(DATA_IDS) == 5
    assert len(OPS_IDS) == 6
    assert len(MULTILINGUAL_AXIS_INSTANCE_IDS) == 10

    core = load_suite("core")
    assert core.total_ids() == 37 and core.total_rows() == 37
    standard = load_suite("standard")
    assert standard.total_ids() == 37 and standard.total_rows() == 47
    extended = load_suite("extended")
    assert extended.total_ids() == 48 and extended.total_rows() == 58
    ops = load_suite("ops")
    assert ops.total_ids() == 6 and ops.total_rows() == 6


def test_standard_inherits_core_and_extended_inherits_standard() -> None:
    standard = load_suite("standard")
    extended = load_suite("extended")
    core_ids = set(load_suite("core").suite_ids())
    assert core_ids <= set(standard.suite_ids())
    assert set(standard.suite_ids()) <= set(extended.suite_ids())
    assert standard.includes == ("core", "standard")
    assert extended.includes == ("core", "standard", "extended")
    # the multilingual axis rides coding ids (no new ids, only rows)
    assert set(MULTILINGUAL_AXIS_INSTANCE_IDS) <= set(standard.suite_ids())
    assert not (set(MULTILINGUAL_AXIS_INSTANCE_IDS) & set(load_suite("core").bundle_ids.get("core", ())))


def test_include_cycle_refused(tmp_path: Path) -> None:
    a, b = tmp_path / "a.yaml", tmp_path / "b.yaml"
    a.write_text(yaml.safe_dump({"include": ["b"]}))
    b.write_text(yaml.safe_dump({"include": ["a"]}))
    with pytest.raises(SuiteManifestError, match="cycle"):
        load_suite(str(a))


def test_unknown_suite_refused() -> None:
    with pytest.raises(SuiteManifestError, match="unknown suite"):
        load_suite("nope")


# -- id -> version pins cross-check the live registry -------------------------


def test_registry_version_mismatch_is_an_error() -> None:
    manifest = load_suite("core")
    bad = copy.deepcopy(manifest.__dict__)
    versions = dict(bad["scenario_versions"])
    versions["plain-bugfix-median"] = 99
    object.__setattr__(manifest, "scenario_versions", versions)
    errors = validate_suite(manifest)
    assert any("plain-bugfix-median" in e and "v99" in e for e in errors)


def test_unported_ids_recorded_and_strict_registry_escalates() -> None:
    manifest = load_suite("core")
    assert manifest.unported, "the v0.2 port has not landed all 37 core ids yet"
    assert set(manifest.unported) <= set(manifest.suite_ids())
    errors = validate_suite(manifest, strict_registry=True)
    assert any("unported" in e for e in errors)
    assert validate_suite(manifest) == []  # non-strict: declared-forward pins are fine


# -- control band (INV-13a): >=50% of core instances frozen -------------------


def test_control_band_floor_holds_on_core() -> None:
    manifest = load_suite("core")
    core_ids = sorted(
        {
            sid
            for section in ("coding", "board-operate", "board-impl")
            for sid in manifest.bundle_ids[section]
        }
    )
    frozen_slots = sum(len(manifest.frozen_seeds[sid]) for sid in core_ids)
    total = manifest.instances_per_scenario * len(core_ids)
    assert frozen_slots / total >= manifest.control_band_min_share >= 0.5
    assert set(manifest.frozen_seeds) == set(core_ids)
    # frozen seeds are suite-lifetime literals (INV-13a) and stable across loads
    again = load_suite("core")
    assert again.frozen_seeds == manifest.frozen_seeds
    # frozen slots fill reps first (the run-side contract)
    assert manifest.frozen_seed(core_ids[0], 0) == manifest.frozen_seeds[core_ids[0]][0]
    assert manifest.frozen_seed(core_ids[0], manifest.instances_per_scenario) is None


def test_control_band_below_floor_is_refused(tmp_path: Path) -> None:
    load_suite("core")  # baseline: valid before the mutation
    doc = yaml.safe_load((Path("aibench/suites/manifests") / "core.yaml").read_text())
    frozen = doc["instances"]["frozen"]
    # drop one id's frozen slots entirely -> one core id without frozen slots
    del frozen["plain-bugfix-median"]
    path = tmp_path / "core-thin.yaml"
    path.write_text(yaml.safe_dump(doc))
    thin = load_suite(str(path))
    errors = validate_suite(thin)
    assert any("control band" in e and "plain-bugfix-median" in e for e in errors)


def test_control_band_share_below_floor_is_refused(tmp_path: Path) -> None:
    doc = yaml.safe_load((Path("aibench/suites/manifests") / "core.yaml").read_text())
    # raise the floor above the actual share -> loud refusal
    doc["instances"]["control_band_min_share"] = 0.9
    path = tmp_path / "core-greedy.yaml"
    path.write_text(yaml.safe_dump(doc))
    errors = validate_suite(load_suite(str(path)))
    assert any("core instances frozen" in e and "floor" in e for e in errors)


# -- private canaries: 2 per archetype, unpublished, ref-only ------------------


def test_canary_slots_two_per_archetype_and_unpublished() -> None:
    for name in PACKAGED:
        manifest = load_suite(name)
        assert manifest.canaries, name
        suite_ids = set(manifest.suite_ids())
        seen_scenarios: set[str] = set()
        for canary in manifest.canaries:
            assert canary.archetype in ARCHETYPES
            assert canary.published is False  # unpublished (03 §7)
            assert canary.cadence == "weekly"
            assert len(canary.seed_refs) == 2
            for ref in canary.seed_refs:
                assert CANARY_REF_RE.match(ref), ref
                assert "secret://" in ref  # placeholder, never a literal seed
            for sid in canary.scenarios:
                assert sid in suite_ids
                assert sid not in seen_scenarios  # exactly one archetype per id
                seen_scenarios.add(sid)
        assert seen_scenarios == suite_ids  # every suite id has canary slots
        assert all(
            ARCHETYPE_OF_ID[sid] == c.archetype
            for c in manifest.canaries
            for sid in c.scenarios
        )


def test_canary_seed_literal_is_refused(tmp_path: Path) -> None:
    doc = yaml.safe_load((Path("aibench/suites/manifests") / "ops.yaml").read_text())
    doc["canaries"][0]["seed_refs"] = [123456, 654321]  # literal seeds — never
    path = tmp_path / "ops-leaky.yaml"
    path.write_text(yaml.safe_dump(doc))
    errors = validate_suite(load_suite(str(path)))
    assert any("secret-store placeholder" in e for e in errors)


# -- data pins: recorded literals re-hashed (INV-12 amendment) -----------------


def test_data_pins_carried_and_hashed() -> None:
    for name in PACKAGED:
        manifest = load_suite(name)
        assert [p["name"] for p in manifest.data_pins] == [p["name"] for p in SUITE_DATA_PINS]
    assert any("cedict" in p["name"] for p in SUITE_DATA_PINS)  # the t2 CEDICT extract pin
    assert CEDICT_PIN["sha256"]
    manifest = load_suite("core")
    assert validate_suite(manifest) == []  # verify_pins() re-hashes shipped bytes inside


def test_data_pin_hash_drift_is_refused(tmp_path: Path) -> None:
    doc = yaml.safe_load((Path("aibench/suites/manifests") / "core.yaml").read_text())
    doc["data_pins"][0]["sha256"] = "0" * 64
    path = tmp_path / "core-drift.yaml"
    path.write_text(yaml.safe_dump(doc))
    errors = validate_suite(load_suite(str(path)))
    assert any("sha256 drift" in e for e in errors)


# -- generator seed policy + epoch + staleness ---------------------------------


def test_generator_policy_axes_and_rotation() -> None:
    manifest = load_suite("standard")
    gen = manifest.generator
    assert gen["difficulty_axes"] and gen["surface_axes"]  # INV-13 split
    assert gen["holdout"]  # INV-25: grader corpora generator-held
    assert gen["rotation"]["cadence"] == "quarterly"
    assert gen["rotation"]["min_share_of_rotating"] >= 0.20
    assert manifest.instance_epoch == 1
    assert manifest.staleness["max_public_instance_age_months"] == MAX_PUBLIC_INSTANCE_AGE_MONTHS == 12


def test_epoch_and_staleness_drift_refused(tmp_path: Path) -> None:
    doc = yaml.safe_load((Path("aibench/suites/manifests") / "core.yaml").read_text())
    doc["suite"]["instance_epoch"] = 0
    doc["staleness"]["max_public_instance_age_months"] = 6
    path = tmp_path / "core-bad.yaml"
    path.write_text(yaml.safe_dump(doc))
    errors = validate_suite(load_suite(str(path)))
    assert any("instance_epoch" in e for e in errors)
    assert any("12 months" in e for e in errors)


def test_assert_valid_aggregates_errors() -> None:
    manifest = load_suite("core")
    object.__setattr__(manifest, "instance_epoch", -1)
    with pytest.raises(SuiteManifestError, match="instance_epoch"):
        assert_valid(manifest)


# -- family labels --------------------------------------------------------------


def test_family_of_board_split_and_prefixes() -> None:
    assert family_of("board-lease-ladder") == "board-impl"  # B8
    assert family_of("board-audit-synthesis") == "board-operate"  # B15
    assert family_of("plain-bugfix-median") == "coding"
    assert family_of("zh-bugfix-hant") == "multilingual"
    assert family_of("asst-reminder-bpmf") == "assistant"
    assert family_of("data-trust-tiers") == "data"
    assert family_of("ops-pxe-triage") == "ops"

    core = load_suite("core")
    families = core.families()
    assert set(families) == {"coding", "board-operate", "board-impl"}
    assert len(families["coding"]) == 22
    extended = load_suite("extended")
    assert set(extended.families()) >= {"assistant", "data", "multilingual"}
