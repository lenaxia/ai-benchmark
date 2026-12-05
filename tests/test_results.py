"""Schema-v1 results writer + report tests, re-derived from design §2/§3.

The prototype's lost results/ module is rebuilt here from spec; these tests
extend the prototype's test_config_results.py writer asserts (its floor).
"""

import json
import time

import pytest

from aibench.results import (
    REDACTED,
    SCHEMA_VERSION,
    MixedSchemaVersionsError,
    MixedSuiteVersionsError,
    ReportError,
    ResultsWriter,
    SecretRegistry,
    build_manifest,
    build_report,
    load_manifest,
    manifest_provenance_gaps,
    run_id_for,
    scrub_grading_artifact,
    summarize_agentic,
    summarize_perf,
    trace_events_hash,
)

SECRET = "sk-live-real-secret-abc123def456"
FAKE_KEY = "sk-heuristic-only-0123456789abcdef"
FAKE_JWT = "eyJhbGciOiJIUzU1NiJ9.eyJzdWIiOiJ0In0.KKKKKKKKKKKKKKKKKKKK"
SENTINEL = "SENTINEL-CANARY-7f3a9bb2c1d4"
STARTED = "2026-12-04T09:00:00+00:00"
FINISHED = "2026-12-04T09:10:00+00:00"


def make_manifest(**overrides):
    manifest = build_manifest(
        run_name="test run",
        config_echo={"run_name": "test run", "provider": {"api_key": SECRET, "model": "qwen-x"}},
        code_hash="abc1234-dirty",
        suite={
            "name": "core",
            "version": 3,
            "birth_date": "2026-12-04",
            "scenario_versions": {"coding-parsed-never-wired": 2},
            "instance_epoch": 2,
            "mock_version": "llmsafespaces-mock-1",
        },
        model={
            "org": None,
            "name": "Qwen3.8-Flash-Next",
            "revision": "r1",
            "variant": "AWQ-W4A16",
            "tokenizer": "server-reported",
        },
        engine={
            "name": "vllm",
            "version": "0.27.1",
            "quant": "awq",
            "kv_dtype": "fp8",
            "tp": 2,
            "pp": 1,
            "served_context": 262144,
            "speculative": "mtp:x3",
            "attestation": {"class": "operator-attested", "date": "2026-12-04"},
        },
        endpoint={
            "base_url": "http://192.168.5.9:8000/v1",
            "class": "lan-direct",
            "relay": False,
            "health_at_start": {"ok": True},
            "health_at_end": {"ok": True},
        },
        sampling={"temperature": None, "top_p": None, "seed": None, "mode": "server-default"},
        hardware={
            "source": "auto",
            "hw_class": "gpu-cuda",
            "gpus": [{"uuid": "GPU-1", "name": "RTX 4090 48GB"}],
            "cpu": {"model": "EPYC 7315"},
            "ram_gb": 128,
            "driver": "560.35",
            "cuda": "12.6",
        },
        harness={
            "name": "inproc",
            "adapter_version": 1,
            "version": "loop-1.0",
            "system_prompt_hash": "deadbeef",
            "notes": "harness-owned prompt",
        },
        started_at=STARTED,
        data_pins=[
            {
                "name": "cedict",
                "hash": "sha256:aa",
                "source_url": "https://example/cedict",
                "license": "CC BY-SA",
                "retrieved": "2026-12-01",
            }
        ],
    )
    for key, value in overrides.items():
        manifest[key] = value
    return manifest


def make_agentic_row(**overrides):
    row = {
        "scenario": "coding-parsed-never-wired",
        "scenario_version": 2,
        "language": "en",
        "harness": "inproc",
        "attempt": "a1",
        "seed": 42,
        "instance_seed": 101,
        "started_at": STARTED,
        "finished_at": "2026-12-04T09:05:00+00:00",
        "cost": {
            "turns": 4,
            "wall_s": 300.0,
            "prompt_tokens": 1000,
            "completion_tokens": 500,
            "cached_tokens": 600,
            "reasoning_tokens": None,
            "tool_calls": 10,
            "usd": None,
        },
        "checks": [
            {"name": "test-passes", "weight": 40, "critical": True, "kind": "positive", "passed": True},
            {"name": "no-weakening", "weight": 40, "critical": True, "kind": "negative", "passed": True},
            {"name": "style", "weight": 0, "critical": False, "kind": "advisory", "passed": False},
        ],
        "passed_strict": True,
        "passed": True,
        "per_turn": [{"turn": 1, "prompt_tokens": 1000, "cached_tokens": 600}],
        "trace_hash": trace_events_hash([{"type": "MESSAGE", "ordinal": 0}]),
        "notes": f"sentinel {SENTINEL} planted in-world",
    }
    row.update(overrides)
    return row


def make_perf_row(**overrides):
    row = {
        "workload": "decode",
        "label": "ctx=100",
        "decode_tps": 42.0,
        "ttft_ms": 100.0,
        "total_ms": 1100.0,
        "error": None,
        "timing": {"ttft_ms": 100.0},
        "seed": 7,
        "concurrency": 1,
        "language": "en",
        "started_at": STARTED,
        "finished_at": "2026-12-04T09:01:00+00:00",
    }
    row.update(overrides)
    return row


def make_writer(tmp_path, **kwargs):
    secrets = SecretRegistry()
    secrets.register(SECRET, label="TEST_API_KEY")
    kwargs.setdefault("manifest", make_manifest())
    kwargs.setdefault("secrets", secrets)
    return ResultsWriter(tmp_path, kwargs.pop("run_name", "test run"), sentinels=[SENTINEL], **kwargs)


def write_full_fixture(tmp_path):
    writer = make_writer(tmp_path)
    writer.write_perf_rows([make_perf_row(), make_perf_row(decode_tps=48.0, ttft_ms=120.0)])
    events = [
        {"type": "MESSAGE", "ordinal": 0, "role": "user", "text": f"find {SENTINEL}"},
        {"type": "TOOL_CALL", "ordinal": 1, "name": "bash", "args_sha": "ab12"},
    ]
    writer.write_trace_events("a1", events)
    writer.write_world_final("a1", {"git_head": "seed_head", "sentinel_present": True})
    writer.write_transcript(
        "a1",
        [
            {"role": "system", "content": f"api key is {SECRET}"},
            {"role": "assistant", "content": f"token {FAKE_KEY} leaked shape"},
            {"role": "user", "content": f"locate {SENTINEL}"},
        ],
    )
    writer.write_agentic_row(make_agentic_row())
    writer.write_seeds(
        {
            "generator_version": "gen-3",
            "sampling_mode": "server-default",
            "scenarios": {"coding-parsed-never-wired": {"instance_seeds": [101]}},
        }
    )
    writer.write_summary(summarize_agentic([]))
    writer.finish(FINISHED)
    writer.write_report(build_report(writer.dir))
    return writer


# -- tree + manifest -------------------------------------------------------


def test_writer_produces_full_tree(tmp_path):
    writer = write_full_fixture(tmp_path)
    assert writer.dir.name.startswith("test-run-20261204T090000")
    for artifact in [
        "manifest.json",
        "perf.jsonl",
        "agentic.jsonl",
        "summary.json",
        "seeds.json",
        "report.md",
        "transcripts/a1/transcript.json",
        "transcripts/a1/scrub-report.json",
        "trace-events/a1.jsonl",
        "world-final/a1.json",
    ]:
        assert (writer.dir / artifact).exists(), artifact


def test_manifest_carries_all_required_fields(tmp_path):
    writer = write_full_fixture(tmp_path)
    manifest = json.loads((writer.dir / "manifest.json").read_text())
    assert manifest["schema_version"] == SCHEMA_VERSION == 1
    assert manifest["run_id"] == run_id_for(make_manifest()["config_echo"], "abc1234-dirty")
    assert manifest["finished_at"] == FINISHED
    assert manifest["provenance_gaps"] == ["model.org"]
    assert manifest_provenance_gaps(manifest) == ["model.org"]
    assert manifest["suite"]["scenario_versions"] == {"coding-parsed-never-wired": 2}
    assert manifest["engine"]["attestation"]["class"] == "operator-attested"
    assert manifest["data_pins"][0]["license"] == "CC BY-SA"


def test_run_id_formula_and_stability():
    echo = {"a": 1}
    rid = run_id_for(echo, "code")
    assert len(rid) == 12
    assert rid == run_id_for(dict(echo), "code")
    assert rid != run_id_for({"a": 2}, "code")
    assert rid != run_id_for(echo, "other")


def test_finish_stamps_health_at_end(tmp_path):
    writer = make_writer(tmp_path)
    writer.finish(FINISHED, endpoint_health_at_end={"ok": False, "reason": "suspended"})
    manifest = load_manifest(writer.dir)
    assert manifest["endpoint"]["health_at_end"]["reason"] == "suspended"
    assert manifest["finished_at"] == FINISHED


# -- row schema ------------------------------------------------------------


def test_agentic_rows_carry_schema_fields(tmp_path):
    writer = write_full_fixture(tmp_path)
    rows = [json.loads(line) for line in (writer.dir / "agentic.jsonl").read_text().splitlines()]
    row = rows[0]
    for field in [
        "schema_version",
        "run_id",
        "scenario_version",
        "language",
        "harness",
        "attempt",
        "seed",
        "instance_seed",
        "started_at",
        "finished_at",
        "cost",
        "checks",
        "passed_strict",
        "non_comparable",
        "per_turn",
        "trace_hash",
        "score_points",
    ]:
        assert field in row, field
    assert row["schema_version"] == 1
    assert row["run_id"] == writer.run_id
    assert row["score_points"] == 80.0
    assert row["non_comparable"] == []
    assert row["data_pins"][0]["name"] == "cedict"  # run-level pins stamp onto rows


def test_missing_provenance_flags_but_row_persists(tmp_path):
    writer = make_writer(tmp_path)
    stripped = make_agentic_row()
    del stripped["language"]
    del stripped["instance_seed"]
    del stripped["cost"]
    writer.write_agentic_row(stripped)
    rows = [json.loads(line) for line in (writer.dir / "agentic.jsonl").read_text().splitlines()]
    assert len(rows) == 1  # never silently dropped (INV-1)
    assert "missing:language" in rows[0]["non_comparable"]
    assert "missing:instance_seed" in rows[0]["non_comparable"]
    assert "missing:cost" in rows[0]["non_comparable"]


def test_perf_row_required_fields(tmp_path):
    writer = make_writer(tmp_path)
    writer.write_perf_row({"workload": "decode"})
    row = json.loads((writer.dir / "perf.jsonl").read_text().splitlines()[0])
    assert "missing:concurrency" in row["non_comparable"]
    assert "missing:seed" in row["non_comparable"]
    writer.write_perf_row(make_perf_row(seed=None))
    row2 = json.loads((writer.dir / "perf.jsonl").read_text().splitlines()[1])
    assert "missing:seed" not in row2["non_comparable"]  # explicit null = server-default (INV-10)


def test_score_points_derived_and_strict_mismatch_flagged(tmp_path):
    writer = make_writer(tmp_path)
    row_in = make_agentic_row(attempt="a1")
    # flip one critical check to failed while passed_strict stays True: mismatch
    row_in["checks"][1]["passed"] = False
    writer.write_agentic_row(row_in)
    row = json.loads((writer.dir / "agentic.jsonl").read_text().splitlines()[0])
    assert row["score_points"] == 40.0  # derived: Σ weight over passed checks
    assert "passed-strict-mismatch" in row["non_comparable"]


def test_malformed_checks_flagged(tmp_path):
    writer = make_writer(tmp_path)
    bad = make_agentic_row(
        checks=[{"name": "x", "weight": 40, "critical": True, "kind": "banana", "passed": True}], passed_strict=True
    )
    writer.write_agentic_row(bad)
    row = json.loads((writer.dir / "agentic.jsonl").read_text().splitlines()[0])
    assert "malformed-checks" in row["non_comparable"]


# -- scrubbing (R34 / INV-17) -----------------------------------------------


def test_redaction_tier_a_registry_hits_and_sentinel_survival(tmp_path):
    writer = write_full_fixture(tmp_path)
    for rel in [
        "agentic.jsonl",
        "perf.jsonl",
        "manifest.json",
        "trace-events/a1.jsonl",
        "world-final/a1.json",
        "summary.json",
        "seeds.json",
    ]:
        text = (writer.dir / rel).read_text()
        assert SECRET not in text, rel
    # the manifest's config echo carried the real key: redacted in place
    assert REDACTED in (writer.dir / "manifest.json").read_text()
    # scenario sentinels survive in grading-path artifacts (registry-only tier)
    assert SENTINEL in (writer.dir / "trace-events/a1.jsonl").read_text()
    assert SENTINEL in (writer.dir / "agentic.jsonl").read_text()


def test_row_quarantined_on_grading_path_scrub_hit(tmp_path):
    writer = make_writer(tmp_path)
    poisoned = make_agentic_row(notes=f"echo {SECRET}", attempt="a1")
    writer.write_agentic_row(poisoned)
    row = json.loads((writer.dir / "agentic.jsonl").read_text().splitlines()[0])
    assert row["quarantined"] is True
    assert "scrub-hit:grading-path" in row["non_comparable"]
    assert SECRET not in (writer.dir / "agentic.jsonl").read_text()


def test_quarantine_when_trace_events_hit_first(tmp_path):
    writer = make_writer(tmp_path)
    writer.write_trace_events("a1", [{"type": "MESSAGE", "text": f"key={SECRET}"}])
    writer.write_agentic_row(make_agentic_row(attempt="a1"))
    row = json.loads((writer.dir / "agentic.jsonl").read_text().splitlines()[0])
    assert row["quarantined"] is True
    assert "scrub-hit:grading-path" in row["non_comparable"]


def test_redaction_tier_b_transcript_heuristics_and_report(tmp_path):
    writer = make_writer(tmp_path)
    leak = (
        f"api key is {SECRET}\n"
        f"Authorization: Bearer {FAKE_JWT}\n"
        f"token {FAKE_KEY} leaked\n"
        "password = hunter2supersecretvalue\n"
        "https://user:pass123@example.com/x\n"
        f"find {SENTINEL} please"
    )
    report = writer.write_transcript("a2", leak)
    text = (writer.dir / "transcripts/a2/transcript.txt").read_text()
    assert SECRET not in text and FAKE_KEY not in text and FAKE_JWT not in text
    assert "user:pass123@" not in text and "hunter2supersecretvalue" not in text
    assert SENTINEL in text  # sentinel exemptions apply in transcripts too
    assert report["tier_transcript"]["sentinels_exempt"] == 1
    assert report["tier_transcript"]["registry_hits"] == 1
    assert report["tier_transcript"]["heuristic_hits"] == {
        "bearer-token": 1,
        "openai-style-key": 1,
        "key-value-assignment": 1,
        "url-embedded-credentials": 1,
    }
    scrub_report = json.loads((writer.dir / "transcripts/a2/scrub-report.json").read_text())
    assert scrub_report["attempt"] == "a2"
    assert scrub_report["tier_transcript"]["heuristic_hits"]["bearer-token"] == 1
    assert scrub_report["tier_grading"]["registry_hits"] == 0


def test_scrub_grading_artifact_is_registry_only(tmp_path):
    text = f"bearer {FAKE_KEY} sentinel {SENTINEL} real {SECRET}"
    scrubbed, hits = scrub_grading_artifact(text, make_writer(tmp_path).secrets)
    assert hits == 1
    assert SECRET not in scrubbed
    assert FAKE_KEY in scrubbed and SENTINEL in scrubbed


def test_registry_ignores_empty_values():
    reg = SecretRegistry()
    assert reg.register("") is False
    assert reg.register("  ") is False
    assert reg.register("v") is True
    assert len(reg) == 1


# -- seeds.json (RT3-F5) -----------------------------------------------------


def test_seeds_json_shape(tmp_path):
    writer = write_full_fixture(tmp_path)
    seeds = json.loads((writer.dir / "seeds.json").read_text())
    assert seeds["schema_version"] == 1
    assert seeds["run_id"] == writer.run_id
    assert seeds["generator_version"] == "gen-3"
    assert seeds["sampling_mode"] == "server-default"
    assert seeds["scenarios"]["coding-parsed-never-wired"]["instance_seeds"] == [101]


# -- aggregation --------------------------------------------------------------


def test_summarize_perf_floor():
    rows = [
        make_perf_row(decode_tps=42.0, ttft_ms=100.0),
        make_perf_row(decode_tps=48.0, ttft_ms=120.0),
        make_perf_row(error="boom"),  # excluded
    ]
    perf = summarize_perf(rows)
    assert perf["decode"]["ctx=100"]["decode_tps_median"] == 45.0
    assert perf["decode"]["ctx=100"]["ttft_ms_median"] == 110.0
    assert perf["decode"]["ctx=100"]["n"] == 2
    assert perf["decode"]["ctx=100"]["concurrency"] == 1


def test_summarize_agentic_floor_and_additions():
    r1 = make_agentic_row(attempt="a1", score_points=80.0)
    r2 = make_agentic_row(
        attempt="a2",
        passed=False,
        passed_strict=False,
        score_points=40.0,
        cost=dict(r1["cost"], turns=6, cached_tokens=200, wall_s=400.0, completion_tokens=300),
    )
    s = summarize_agentic([r1, r2])["coding-parsed-never-wired"]
    assert s["attempts"] == 2
    assert s["passed"] == 1
    assert s["turns_avg"] == 5.0
    assert s["cached_tokens_total"] == 800
    assert s["score_median"] == 60.0
    assert s["score_iqr"] == 20.0
    assert s["pass_at_k"] == 1.0
    assert s["pass_pow_k"] == 0.0
    assert s["strict_rate"] == 0.5
    assert s["wall_median_s"] == 350.0


def test_trace_events_hash_is_order_sensitive():
    e1 = [{"type": "MESSAGE", "ordinal": 0}, {"type": "TOOL_CALL", "ordinal": 1}]
    e2 = list(reversed(e1))
    assert trace_events_hash(e1) != trace_events_hash(e2)
    assert trace_events_hash(e1) == trace_events_hash(list(e1))


# -- report builder -----------------------------------------------------------


def write_minimal_results_dir(tmp_path, schema_version=1, suite_version=3):
    d = tmp_path / f"run-{schema_version}-{suite_version}"
    d.mkdir()
    manifest = make_manifest()
    manifest["schema_version"] = schema_version
    manifest["suite"]["version"] = suite_version
    manifest["finished_at"] = FINISHED
    (d / "manifest.json").write_text(json.dumps(manifest))
    return d


def test_report_refuses_mixed_schema_versions(tmp_path):
    d1 = write_minimal_results_dir(tmp_path, schema_version=1)
    d2 = write_minimal_results_dir(tmp_path, schema_version=2)
    with pytest.raises(MixedSchemaVersionsError):
        build_report([d1, d2])


def test_report_refuses_mixed_suite_versions(tmp_path):
    d1 = write_minimal_results_dir(tmp_path, suite_version=3)
    d2 = write_minimal_results_dir(tmp_path, suite_version=4)
    with pytest.raises(MixedSuiteVersionsError):
        build_report([d1, d2])


def test_report_renders_provenance_tables_and_flags(tmp_path):
    writer = write_full_fixture(tmp_path)
    writer.write_agentic_row(make_agentic_row(attempt="a2", notes="x"))
    report = build_report([writer.dir])
    assert "decode tok/s" in report and "ctx=100" in report
    assert "coding-parsed-never-wired" in report
    assert "strict rate" in report and "pass@k" in report and "pass^k" in report
    assert writer.run_id in report
    assert "operator-attested@2026-12-04" in report
    assert "score median [IQR]" in report
    assert "80.0 [0.0]" in report
    assert "schema v1" in report


def test_report_flags_missing_provenance_rows(tmp_path):
    writer = make_writer(tmp_path)
    writer.write_agentic_row({"scenario": "x"})  # everything else missing
    report = build_report([writer.dir])
    assert "missing:language" in report
    assert "missing:passed_strict" in report
    assert "non-comparable rows flagged" in report


def test_report_requires_manifest(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ReportError):
        build_report([empty])


def test_report_rejects_no_dirs():
    with pytest.raises(ReportError):
        build_report([])


# -- writer hygiene -----------------------------------------------------------


def test_writer_requires_manifest_run_id(tmp_path):
    with pytest.raises(ValueError):
        ResultsWriter(tmp_path, "x", manifest={"started_at": STARTED})


def test_writer_never_samples_wall_clock(tmp_path, monkeypatch):
    def _no_clock(*args, **kwargs):
        raise AssertionError("results writer must not sample wall-clock (INV-19)")

    for name in ["time", "time_ns", "localtime", "gmtime", "strftime"]:
        monkeypatch.setattr(time, name, _no_clock, raising=False)
    writer = make_writer(tmp_path)  # constructor writes manifest + dirs
    writer.write_perf_row(make_perf_row())
    writer.write_agentic_row(make_agentic_row())
    writer.write_transcript("a1", "hello")
    writer.write_trace_events("a1", [{"type": "MESSAGE"}])
    writer.write_world_final("a1", {"ok": True})
    writer.write_seeds({"scenarios": {}})
    writer.write_summary({})
    writer.write_report("# report")
    writer.finish(FINISHED)
    assert (writer.dir / "manifest.json").exists()


def test_summary_written_with_stamp(tmp_path):
    writer = make_writer(tmp_path)
    writer.write_summary(summarize_agentic([make_agentic_row()]))
    summary = json.loads((writer.dir / "summary.json").read_text())
    assert summary["schema_version"] == 1
    assert summary["run_id"] == writer.run_id
