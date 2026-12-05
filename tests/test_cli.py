"""CLI tests (R27/R28): scenario listing, offline scripted e2e run, config
validation, version-safe report rebuild, and the worklog-name gate.

Everything here is fully offline (R28): the run e2e drives the real
``aibench run`` path — config YAML -> create_provider -> worlds -> results
writers — with the registered ``scripted`` provider replaying the
``plain-bugfix-median`` PASS walkthrough steps. No network, no server.
"""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

from aibench.cli import main
from aibench.providers.base import create_provider
from aibench.scenarios import ALL_SCENARIOS, get_walkthrough

REPO_ROOT = Path(__file__).resolve().parent.parent

WALKTHROUGH_SCENARIO = "plain-bugfix-median"


def scripted_config(run_name: str, output_dir: Path, *, scenario: str = WALKTHROUGH_SCENARIO,
                    perf: bool = True) -> dict[str, Any]:
    """A run config that replays the scenario's born-red PASS walkthrough.

    The perf and agentic suites share ONE provider, so when perf is enabled
    its provider calls would silently consume walkthrough steps from the
    ScriptedProvider's FIFO (ScriptedProvider pops one step per chat call).
    ``scripted_config`` therefore prepends exactly ``perf_call_count(perf)``
    filler steps for the perf leg, so the agentic loop replays the
    walkthrough canonically (steps 0..N, nothing skewed).
    """
    steps = [dataclasses.asdict(s) for s in get_walkthrough(scenario).pass_steps]
    perf_cfg: dict[str, Any] = {
        "enabled": perf,
        "repeats": 1,
        "warmup": 1,  # pinned: perf_call_count() must match the runtime value
        "decode": {"enabled": perf, "context_levels": [64], "output_tokens": 8},
        "prefill": {"enabled": False},
        "cache": {"enabled": False},
    }
    for _ in range(perf_call_count(perf_cfg) if perf else 0):
        steps.insert(0, {"text": "(perf-leg filler call)"})
    return {
        "run_name": run_name,
        "provider": {
            "type": "scripted",
            "base_url": "http://127.0.0.1:9/v1",  # loopback void — never contacted
            "model": "scripted-model",
            "api_key": "sk-e2e-fake-key-0123456789",
            "script_steps": steps,
        },
        "hardware": {"capture": False},
        # INV-2a key provenance: declared engine/hw_class make the run's
        # rows cell-eligible (a run without them is non-comparable, INV-2a)
        "hw_class": "cpu-test",
        "endpoint_class": "local",
        "suite": "core",
        "engine": {
            "name": "scripted-engine",
            "version": "0.0.0",
            "quant": "none",
            "kv_dtype": "f16",
            "tp": 1,
            "pp": 1,
            "served_context": 8192,
        },
        "perf": perf_cfg,
        "agentic": {
            "enabled": True,
            "scenarios": [scenario],
            "repeats": 1,
            "retry_delay_s": 0.0,
        },
        "output_dir": str(output_dir),
    }


def perf_call_count(perf: dict[str, Any]) -> int:
    """Provider calls the perf suite will make — must mirror the workloads'
    ``run(provider, repeats, warmup)`` call counts exactly:

    - decode/prefill: ``warmup + repeats x levels`` (warmup at the first
      level only);
    - cache: ``(warmup + repeats)`` misses + 1 hit/warmup reference +
      ``repeats`` hits.
    """
    calls = 0
    if perf["decode"]["enabled"]:
        calls += perf["warmup"] + perf["repeats"] * len(perf["decode"]["context_levels"])
    if perf["prefill"]["enabled"]:
        calls += perf["warmup"] + perf["repeats"] * len(perf["prefill"]["prompt_levels"])
    if perf["cache"]["enabled"]:
        calls += perf["cache"]["warmup"] + 2 * perf["cache"]["repeats"] + 1
    return calls


def _write_config(tmp_path: Path, name: str = "e2e-smoke", **kw: Any) -> Path:
    cfg_path = tmp_path / f"{name}.yaml"
    cfg = scripted_config(name, tmp_path / "results")
    cfg.update(kw)
    cfg_path.write_text(yaml.safe_dump(cfg))
    return cfg_path


def _only_run_dir(tmp_path: Path) -> Path:
    run_dirs = list((tmp_path / "results").iterdir())
    assert len(run_dirs) == 1
    return run_dirs[0]


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _run_scripted(tmp_path: Path, name: str) -> Path:
    rc = main(["run", str(_write_config(tmp_path, name))])
    assert rc == 0
    return _only_run_dir(tmp_path)


# ----------------------------------------------------------- scenarios (R27)


def test_scenarios_lists_the_full_library(capsys: Any) -> None:
    # 15 ported (8 plain + 7 board) + 7 assistant (home world, A1a/A1b/A2–A6)
    assert len(ALL_SCENARIOS) == 34  # 15 ported + 7 assistant + 2 coding-ext + 10 zh-axis
    rc = main(["scenarios"])
    assert rc == 0
    out = capsys.readouterr().out
    for scenario in ALL_SCENARIOS:
        assert scenario.name in out
        assert scenario.title in out
    assert "toolset" in out  # the table header


def test_scenarios_json_lists_the_full_library(capsys: Any) -> None:
    rc = main(["scenarios", "--json"])
    assert rc == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 34
    assert {r["name"] for r in rows} == {s.name for s in ALL_SCENARIOS}
    assert {r["toolset"] for r in rows} == {"plain", "safespace", "home"}


# --------------------------------------------------- offline scripted e2e run


def test_offline_scripted_run_end_to_end_full_tree(tmp_path: Path, capsys: Any) -> None:
    rc = main(["run", str(_write_config(tmp_path))])
    assert rc == 0
    assert "report ->" in capsys.readouterr().out
    d = _only_run_dir(tmp_path)

    # design §3 results tree; frontier.json lands with the scoring milestone (P5)
    for name in (
        "manifest.json",
        "perf.jsonl",
        "agentic.jsonl",
        "summary.json",
        "seeds.json",
        "report.md",
    ):
        assert (d / name).is_file(), f"missing {name}"
    for sub in ("transcripts", "trace-events", "world-final"):
        assert (d / sub).is_dir(), f"missing dir {sub}"
        assert any((d / sub).iterdir()), f"empty dir {sub}"

    manifest = json.loads((d / "manifest.json").read_text())
    assert manifest["schema_version"] == 1
    assert manifest["run_id"]
    # R29: the expanded api_key never persists
    assert manifest["config_echo"]["provider"]["api_key"] == "***redacted***"
    assert manifest["suite"]["scenario_versions"] == {WALKTHROUGH_SCENARIO: 1}
    # P9: the pinned suite stamps its version/epoch/mock pins on the manifest
    assert manifest["suite"]["name"] == "core"
    assert manifest["suite"]["version"] == 1
    assert manifest["suite"]["instance_epoch"] == 1
    assert manifest["suite"]["mock_version"] == "llmsafespaces-mock-1"
    assert manifest["hardware"]["hw_class"] == "cpu-test"
    assert manifest["endpoint"]["class"] == "local"
    assert manifest["harness"]["name"] == "inproc"
    assert manifest["finished_at"]

    agentic_rows = _read_jsonl(d / "agentic.jsonl")
    assert len(agentic_rows) == 1
    row = agentic_rows[0]
    assert row["scenario"] == WALKTHROUGH_SCENARIO
    assert row["passed"] is True and row["passed_strict"] is True
    assert row["schema_version"] == 1
    assert row["run_id"] == manifest["run_id"]
    assert row["harness"] == "inproc"
    assert row["attempt"] == "a1"
    assert row["instance_seed"] == 20261204  # the born-red walkthrough seed
    assert row["seed"] is None  # no per-request sampling seed (INV-10)
    assert row["trace_hash"]
    # canonical walkthrough replay: perf consumed its filler steps, the loop
    # saw exactly the PASS script (turns == steps) — no FIFO skew
    assert row["cost"]["turns"] == len(get_walkthrough(WALKTHROUGH_SCENARIO).pass_steps)
    assert row["non_comparable"] == []
    assert "quarantined" not in row
    # P9: INV-2a join fields — the writer owns the enumerated comparison tuple
    key = row["comparison_key"]
    assert key["suite_version"] == 1 and key["instance_epoch"] == 1
    assert key["hw_class"] == "cpu-test" and key["endpoint_class"] == "local"
    assert key["engine_quant"] == "none" and key["mock_version"] == "llmsafespaces-mock-1"
    assert row["bundle"] == "scripted-model"  # the frontier competitor label
    assert row["scenario_set"] == "core"
    assert row["family"] == "coding"

    perf_rows = _read_jsonl(d / "perf.jsonl")
    assert perf_rows and perf_rows[0]["workload"] == "decode"
    assert perf_rows[0]["concurrency"] == 1  # R32
    assert perf_rows[0]["schema_version"] == 1

    seeds = json.loads((d / "seeds.json").read_text())
    assert seeds["instances"] == [
        {"scenario": WALKTHROUGH_SCENARIO, "attempt": "a1", "instance_seed": 20261204}
    ]

    summary = json.loads((d / "summary.json").read_text())
    assert summary["agentic"][WALKTHROUGH_SCENARIO]["passed"] == 1

    report = (d / "report.md").read_text()
    assert "# aibench report" in report
    assert "## Agentic" in report and WALKTHROUGH_SCENARIO in report
    assert "## Performance" in report
    # P9: scoring-integrated report sections + formula headers
    assert "## Scoring formulas" in report
    assert "## Family aggregates" in report
    assert "## Harness comparison" in report
    assert "## Frontier (per hw_class)" in report
    assert "hw_class `cpu-test`" in report
    assert "| model-alpha |" in report or "| scripted-model |" in report  # bundle renders

    transcript_dir = d / "transcripts" / "a1"
    assert (transcript_dir / "transcript.json").is_file()
    assert json.loads((transcript_dir / "scrub-report.json").read_text())["attempt"] == "a1"


def test_run_unknown_scenario_fails_cleanly(tmp_path: Path, capsys: Any) -> None:
    cfg_path = _write_config(tmp_path, "bad-sel")
    rc = main(["run", str(cfg_path), "--scenario", "definitely-not-a-scenario"])
    assert rc == 1
    assert "definitely-not-a-scenario" in capsys.readouterr().err


def test_run_only_agentic_skips_perf(tmp_path: Path) -> None:
    cfg_path = _write_config(tmp_path, "agentic-only")
    rc = main(["run", str(cfg_path), "--only", "agentic"])
    assert rc == 0
    d = _only_run_dir(tmp_path)
    assert (d / "agentic.jsonl").is_file()
    assert not (d / "perf.jsonl").exists()
    assert "## Agentic" in (d / "report.md").read_text()


def test_run_respects_config_enabled_flags_without_only(tmp_path: Path) -> None:
    """--only is an explicit override; the config's enabled flags win alone."""
    cfg = scripted_config("config-flags", tmp_path / "results")
    cfg["perf"]["enabled"] = False
    cfg_path = tmp_path / "config-flags.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg))
    rc = main(["run", str(cfg_path)])
    assert rc == 0
    d = _only_run_dir(tmp_path)
    assert (d / "agentic.jsonl").is_file()
    assert not (d / "perf.jsonl").exists()


def test_run_only_all_forces_both_suites(tmp_path: Path) -> None:
    cfg = scripted_config("forced-all", tmp_path / "results")
    cfg["perf"]["enabled"] = False
    cfg_path = tmp_path / "forced-all.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg))
    rc = main(["run", str(cfg_path), "--only", "all"])
    assert rc == 0
    d = _only_run_dir(tmp_path)
    assert (d / "perf.jsonl").is_file()
    assert (d / "agentic.jsonl").is_file()


# ------------------------------------------------------- report (R24/INV-2)


def test_report_rebuild_from_results_dir(tmp_path: Path, capsys: Any) -> None:
    d = _run_scripted(tmp_path, "rebuild-me")
    (d / "report.md").unlink()
    rc = main(["report", str(d)])
    assert rc == 0
    assert "report ->" in capsys.readouterr().out
    text = (d / "report.md").read_text()
    assert "# aibench report" in text
    assert WALKTHROUGH_SCENARIO in text


def test_report_refuses_mixed_schema_versions(tmp_path: Path, capsys: Any) -> None:
    d = _run_scripted(tmp_path, "mixed")
    lines = (d / "agentic.jsonl").read_text().splitlines()
    row = json.loads(lines[0])
    row["schema_version"] = 2
    (d / "agentic.jsonl").write_text(json.dumps(row) + "\n")
    rc = main(["report", str(d)])
    assert rc == 1
    assert "schema_versions" in capsys.readouterr().err


def test_report_refuses_non_results_dir(tmp_path: Path, capsys: Any) -> None:
    rc = main(["report", str(tmp_path)])
    assert rc == 1
    assert "manifest.json" in capsys.readouterr().err


# ------------------------------------------------------------- validate (R27)


def test_validate_accepts_a_sane_config(tmp_path: Path, capsys: Any) -> None:
    cfg_path = _write_config(tmp_path, "sane")
    rc = main(["validate", str(cfg_path)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "OK:" in out
    assert "toolchain-pin" in out  # honest scope statement (R31 comes later)


def test_validate_rejects_unknown_scenario(tmp_path: Path, capsys: Any) -> None:
    cfg = scripted_config("bad", tmp_path / "results")
    cfg["agentic"]["scenarios"] = ["nope-does-not-exist"]
    cfg_path = tmp_path / "bad.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg))
    rc = main(["validate", str(cfg_path)])
    assert rc == 1
    assert "unknown scenario" in capsys.readouterr().err


def test_validate_rejects_unparseable_or_missing_config(tmp_path: Path, capsys: Any) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("provider: [unclosed")
    assert main(["validate", str(bad)]) == 1
    assert "INVALID" in capsys.readouterr().err
    assert main(["validate", str(tmp_path / "nope.yaml")]) == 1


# ----------------------------------------------------- scripted provider (R28)


async def test_scripted_provider_registered_and_config_driven() -> None:
    provider = create_provider("scripted", script_steps=[{"text": "hello"}])
    resp = await provider.chat(messages=[{"role": "user", "content": "hi"}])
    assert resp.text == "hello"
    await provider.close()
    empty = create_provider("scripted")  # no steps: graceful scripted end
    resp = await empty.chat(messages=[{"role": "user", "content": "hi"}])
    assert resp.text == "(scripted end)"
    await empty.close()


# --------------------------------------------------------- worklog gate (INV-23)


def test_worklog_names_pass_on_current_repo() -> None:
    proc = subprocess.run(  # noqa: S603
        [sys.executable, str(REPO_ROOT / "scripts" / "check_worklog_names.py")],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_worklog_names_reject_nonconforming_name(tmp_path: Path) -> None:
    (tmp_path / "2026-12-04-old-style-name.md").write_text("stale")
    (tmp_path / "NNNN_2026-12-04_fine-name-here.md").write_text("ok")
    proc = subprocess.run(  # noqa: S603
        [sys.executable, str(REPO_ROOT / "scripts" / "check_worklog_names.py"),
         "--dir", str(tmp_path), "--quiet"],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    assert proc.returncode == 1
    assert "2026-12-04-old-style-name.md" in proc.stderr


# ------------------------------------------------- suite manifests (P9)


def test_validate_suite_ok_all_four() -> None:
    """§4 arithmetic + control band + canaries + pins validate on all four."""
    for name in ("core", "standard", "extended", "ops"):
        assert main(["validate", "--suite", name]) == 0


def test_validate_suite_strict_registry_flags_unported(capsys: Any) -> None:
    rc = main(["validate", "--suite", "core", "--strict-registry"])
    assert rc == 1
    assert "unported" in capsys.readouterr().err


def test_validate_unknown_suite_fails(capsys: Any) -> None:
    assert main(["validate", "--suite", "nope"]) == 1
    assert "unknown suite" in capsys.readouterr().err


def test_validate_no_target_fails() -> None:
    assert main(["validate"]) == 1


def test_validate_config_with_suite_fences_selection(tmp_path: Path, capsys: Any) -> None:
    """A config-referenced suite fences scenario selection (P9)."""
    cfg = scripted_config("suite-fence", tmp_path / "results")
    cfg["agentic"]["scenarios"] = ["asst-message-triage"]  # exists, but not in core
    cfg["suite"] = "core"
    path = tmp_path / "suite-fence.yaml"
    path.write_text(yaml.safe_dump(cfg))
    rc = main(["validate", str(path)])
    assert rc == 1
    assert "outside suite core" in capsys.readouterr().err


def test_validate_config_with_suite_and_member_scenario_ok(tmp_path: Path) -> None:
    cfg = scripted_config("suite-ok", tmp_path / "results")
    cfg["agentic"]["scenarios"] = [WALKTHROUGH_SCENARIO]  # core member
    cfg["suite"] = "core"
    path = tmp_path / "suite-ok.yaml"
    path.write_text(yaml.safe_dump(cfg))
    assert main(["validate", str(path)]) == 0
