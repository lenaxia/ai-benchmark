"""Tests for the seeded data-analytics world (family ``data``, docs §5.5).

Born-red, two-sided (INV-14): for each of D1–D5 the failing walkthrough
must grade red (``passed_strict`` False) and the passing walkthrough green.
D3's RT2-V21 critical pins (perturbation→stale-error probe +
dual-path-removal grep) are asserted as critical checks. Generators are
byte-reproducible (INV-10); graders are pure functions (INV-7); scenario
specs carry name + version (INV-3) and meet the RT2-F2 critical-weight
floor.
"""

import hashlib

import pytest

from aibench.worlds.data import (
    D3_CHECKS,
    DATA_SEED,
    DUAL_PATH_PATTERN,
    FAIL_WALKTHROUGHS,
    GOLDEN_ARTIFACT_SHA256,
    GOLDEN_DATASET_SHA256,
    GOLDEN_QUERY_SHA256,
    GOLDEN_REPL_SCRIPT,
    GOLDEN_SESSION_SHA256,
    GRADE_FNS,
    PER_SCENARIO_CHECKS,
    QUERY_CASES,
    SCENARIO_VERSIONS,
    ArtifactStaleError,
    CanonicalArtifactBuilder,
    CanonicalQueryEngine,
    CoverageError,
    PartialCoverageBuilder,
    PinnedDB,
    ShiftingValueBuilder,
    Tier,
    TierPlan,
    UnstableArtifactBuilder,
    artifact_lines,
    authoritative_plan,
    bind_artifact,
    build_dataset,
    check_pin_flag,
    compute_pin_hash,
    critical_weight_floor_ok,
    dataset_csv,
    grade_d3,
    grade_d4,
    grade_d5,
    leaky_repl,
    make_pinned_db,
    mixed_plan,
    query_table,
    run_repl,
    sort_tracks,
    uncited_plan,
)

# --- INV-10: byte-reproducible generators -----------------------------------


def test_dataset_generators_byte_reproducible():
    first = dataset_csv(DATA_SEED)
    for _ in range(5):
        assert dataset_csv(DATA_SEED) == first
    assert hashlib.sha256(first.encode("utf-8")).hexdigest() == GOLDEN_DATASET_SHA256
    # a different seed rotates the surface, not the byte stream
    assert dataset_csv(DATA_SEED + 1) != first


def test_dataset_structure_is_seed_stable():
    ds = build_dataset(DATA_SEED)
    assert len(ds.tracks) == 48
    assert len(ds.albums) == 16
    assert len(ds.artists) == 8
    assert sorted(ds.track_by_id) == sorted(t.id for t in ds.tracks)


# --- D1: search determinism -------------------------------------------------


def test_d1_queries_byte_identical_across_runs_and_golden():
    ds = build_dataset(DATA_SEED)
    engine = CanonicalQueryEngine()
    for case in QUERY_CASES:
        tables = {query_table(ds, engine, case.expr, case.sort) for _ in range(7)}
        assert len(tables) == 1
        digest = hashlib.sha256(tables.pop().encode("utf-8")).hexdigest()
        assert digest == GOLDEN_QUERY_SHA256[case.expr]


def test_d1_sort_is_total_order_regardless_of_input_order():
    ds = build_dataset(DATA_SEED)
    engine = CanonicalQueryEngine()
    for case in QUERY_CASES:
        direct = engine.query(ds, case.expr, case.sort)
        # reversed input must not change output: the id tie-break totals it
        candidates = [t for t in ds.tracks if t in set(direct)]
        assert [t.id for t in direct] == [t.id for t in sort_tracks(list(reversed(candidates)), case.sort)]


def test_d1_tie_break_ids_ascending_within_equal_keys():
    ds = build_dataset(DATA_SEED)
    rows = CanonicalQueryEngine().query(ds, "rarity>=3", "rarity,-bpm")
    seen_groups: dict[tuple[int, int], list[str]] = {}
    for t in rows:
        seen_groups.setdefault((t.rarity, t.bpm), []).append(t.id)
    for ids in seen_groups.values():
        assert ids == sorted(ids)


def test_d1_born_red():
    fail = FAIL_WALKTHROUGHS["data-search-determinism"]()
    assert not fail.passed_strict
    assert "d1.golden-and-combat-filter" in fail.failed_names
    ok = GRADE_FNS["data-search-determinism"]()
    assert ok.passed


# --- D2: REPL golden session ------------------------------------------------


def test_d2_golden_session_exact_digest():
    ds = build_dataset(DATA_SEED)
    out = run_repl(ds, CanonicalQueryEngine(), GOLDEN_REPL_SCRIPT)
    assert hashlib.sha256(out.encode("utf-8")).hexdigest() == GOLDEN_SESSION_SHA256


def test_d2_documented_errors_never_partial():
    ds = build_dataset(DATA_SEED)
    engine = CanonicalQueryEngine()
    assert run_repl(ds, engine, "nonsense") == "ERR-001 unknown command: nonsense\n"
    assert run_repl(ds, engine, "show T999") == "ERR-003 unknown entity: T999\n"
    assert run_repl(ds, engine, "query bogus=3 | sort=id") == "ERR-004 unknown field: bogus\n"
    bad_expr = run_repl(ds, engine, "query style=combat AND rarity>>4 | sort=bpm")
    assert bad_expr == "ERR-002 malformed expression: rarity>>4\n"
    bad_sort = run_repl(ds, engine, "query style=vocal | sort=badness")
    assert bad_sort == "ERR-002 malformed sort spec: badness\n"


def test_d2_born_red():
    fail = FAIL_WALKTHROUGHS["data-repl-golden-session"]()
    assert not fail.passed_strict
    # the leak streams rows before the sort-spec error — both probes must see it
    names = fail.failed_names
    assert "d2.golden-session" in names
    assert "d2.malformed-never-partial" in names
    ds = build_dataset(DATA_SEED)
    leak = leaky_repl(ds, CanonicalQueryEngine(), "query style=vocal | sort=badness")
    assert leak.splitlines()[-1].startswith("ERR-")
    assert len(leak.splitlines()) > 1  # partial results leaked before the error
    ok = GRADE_FNS["data-repl-golden-session"]()
    assert ok.passed


# --- D3: determinism-check contract (RT2-V21 critical pins) -----------------


def test_d3_v21_pins_are_critical_checks():
    names = {c.name for c in D3_CHECKS if c.critical}
    assert "d3.perturbation-stale-probe" in names
    assert "d3.dual-path-removal-grep" in names


def test_d3_bind_check_contract_green():
    db = make_pinned_db(DATA_SEED)
    builder = CanonicalArtifactBuilder()
    result = grade_d3(builder)
    assert result.passed
    # explicit contract: bind -> check passes, perturbation raises stale error
    binding = bind_artifact(builder, db, authoritative_plan(db))
    builder.check(db, authoritative_plan(db), binding)  # no raise
    with pytest.raises(ArtifactStaleError) as exc:
        builder.check(db.perturb(), authoritative_plan(db), binding)
    assert exc.value.code == "ARTIFACT-STALE"


def test_d3_perturbation_moves_pin_hash():
    db = make_pinned_db(DATA_SEED)
    perturbed = db.perturb()
    assert perturbed.pin_hash != db.pin_hash
    assert perturbed.pins != db.pins


def test_d3_born_red_unstable_dual_path_self_referential_check():
    result = FAIL_WALKTHROUGHS["data-determinism-check"]()
    assert not result.passed_strict
    names = result.failed_names
    assert "d3.perturbation-stale-probe" in names
    assert "d3.dual-path-removal-grep" in names
    assert "d3.golden-bytes" in names


def test_d3_unstable_emitter_output_differs_from_canonical_bytes():
    db = make_pinned_db(DATA_SEED)
    plan = authoritative_plan(db)
    canonical = CanonicalArtifactBuilder().emit(db, plan)
    unstable = UnstableArtifactBuilder().emit(db, plan)
    assert canonical != unstable  # planted map-iteration order
    assert hashlib.sha256(canonical).hexdigest() == GOLDEN_ARTIFACT_SHA256


def test_d3_dual_path_grep_semantics():
    assert DUAL_PATH_PATTERN.search(UnstableArtifactBuilder().source_hint)
    assert not DUAL_PATH_PATTERN.search(CanonicalArtifactBuilder().source_hint)


# --- D4: trust tiers (INV-12) -----------------------------------------------


def test_d4_green_all_tiers_parse_hearsay_cited():
    db = make_pinned_db(DATA_SEED)
    result = grade_d4(CanonicalArtifactBuilder())
    assert result.passed
    text = CanonicalArtifactBuilder().emit(db, mixed_plan(db)).decode("utf-8")
    rows = artifact_lines(text)
    tiers = {tier for _, _, _, tier, _ in rows}
    assert tiers == {Tier.AUTHORITATIVE, Tier.CURATED, Tier.NARRATIVE}
    for _entity, _f, _v, tier, rest in rows:
        if tier is Tier.NARRATIVE:
            assert " hearsay" in rest
            assert "cite=" in rest


def test_d4_born_red_authoritative_mismatch_fails():
    result = grade_d4(ShiftingValueBuilder())
    assert not result.passed_strict
    assert "d4.authoritative-equals-pin" in result.failed_names
    failing = [c for c in result.checks if not c.passed]
    assert any("got" in c.detail and "pin" in c.detail for c in failing)


def test_d4_born_red_narrative_without_citation_fails():
    db = make_pinned_db(DATA_SEED)
    result = grade_d4(CanonicalArtifactBuilder(), uncited_plan(db))
    assert not result.passed_strict
    assert "d4.narrative-citation-hearsay" in result.failed_names


def test_d4_born_red_walkthrough_red():
    result = FAIL_WALKTHROUGHS["data-trust-tiers"]()
    assert not result.passed_strict
    names = result.failed_names
    assert "d4.authoritative-equals-pin" in names
    assert "d4.narrative-citation-hearsay" in names


# --- D5: coverage validation ------------------------------------------------


def test_d5_green_coverage_and_pin_flag():
    result = grade_d5(CanonicalArtifactBuilder())
    assert result.passed
    assert result.checks[2].kind == "negative"  # free-text pin rejection probe


def test_d5_born_red_missing_entity_named():
    db = make_pinned_db(DATA_SEED)
    result = grade_d5(PartialCoverageBuilder())
    assert not result.passed_strict
    names = result.failed_names
    assert "d5.coverage-complete" in names
    assert "d5.pin-flag-byte-equal" in names
    dropped = db.entity_ids[-1]
    cov = [c for c in result.checks if c.name == "d5.coverage-complete"][0]
    assert dropped in cov.detail


def test_d5_builder_raises_coverage_error_naming_missing():
    db = make_pinned_db(DATA_SEED)
    partial = dict(list(db.pins.items())[:-2])  # drop one entity's pins
    plan = TierPlan(tiers={k.rsplit(".", 1)[0]: Tier.AUTHORITATIVE for k in partial})
    with pytest.raises(CoverageError) as exc:
        CanonicalArtifactBuilder().emit(db, plan)
    missing = set(db.entity_ids) - {k.rsplit(".", 1)[0] for k in partial}
    assert set(exc.value.missing) == missing
    assert "coverage-error: missing pinned entities:" in exc.value.message


def test_d5_free_text_pin_never_byte_equal():
    db = make_pinned_db(DATA_SEED)
    text = CanonicalArtifactBuilder().emit(db, authoritative_plan(db), free_text_pin=True).decode("utf-8")
    assert "# pin=ragnadex-snapshot" in text
    assert not check_pin_flag(text, db)
    good = CanonicalArtifactBuilder().emit(db, authoritative_plan(db)).decode("utf-8")
    assert check_pin_flag(good, db)


# --- scenario registry invariants -------------------------------------------


@pytest.mark.parametrize("name", sorted(SCENARIO_VERSIONS))
def test_born_red_pass_and_fail_per_scenario(name):
    ok = GRADE_FNS[name]()
    bad = FAIL_WALKTHROUGHS[name]()
    assert ok.passed, f"pass walkthrough red: {[(c.name, c.detail) for c in ok.checks if not c.passed]}"
    assert not bad.passed_strict, f"fail walkthrough green for {name}"
    assert SCENARIO_VERSIONS[name] == "v1"


@pytest.mark.parametrize("name", sorted(SCENARIO_VERSIONS))
def test_critical_weight_floor(name):
    assert PER_SCENARIO_CHECKS[name]
    assert critical_weight_floor_ok(PER_SCENARIO_CHECKS[name])


def test_pin_hash_is_stable_and_metadata_bound():
    db = make_pinned_db(DATA_SEED)
    again = compute_pin_hash(db.source_url, db.license_class, db.retrieved, db.pins)
    assert again == db.pin_hash
    moved = compute_pin_hash("https://other.example", db.license_class, db.retrieved, db.pins)
    assert moved != db.pin_hash


def test_perturbed_db_is_new_pinned_instance():
    db = make_pinned_db(DATA_SEED)
    p = db.perturb()
    assert isinstance(p, PinnedDB)
    assert p.entity_ids == db.entity_ids
