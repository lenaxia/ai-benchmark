"""aibench CLI (R27).

    aibench hardware [--json] [--manual FILE]   show detected GPU/CPU/RAM
    aibench scenarios [--json]                  list the scenario library
    aibench validate CONFIG.yaml                config/schema sanity checks
    aibench run CONFIG.yaml [flags]             run a benchmark suite
    aibench report RESULTS_DIR [DIR ...]        rebuild report.md (version-safe)

``run`` wires provider -> suite -> worlds -> results through the schema-v1
results writers (``aibench.results.writer``): every row/artifact is stamped
``schema_version`` + ``run_id``, provenance gaps are recorded (never
dropped, INV-1), and transcripts/trace-events/world-final are scrubbed
two-tier per R34. ``report`` rebuilds report.md from existing results dirs
and refuses to mix ``schema_version``/suite versions (R24, INV-2).

``validate`` is config/schema sanity (scenario weight policy, R12)
plus the P9 gates: suite-manifest validation (§4 arithmetic, versions,
control band, canaries, INV-12 data-pin hashes) and scenario selection
fenced by a referenced suite. The toolchain-pin checks (R31) land with
the offline-cache worlds work.

Fully offline operation is supported via the registered ``scripted``
provider type (:class:`aibench.testing.ScriptedProvider`) — the same path
the offline e2e tests and CI drive (R28).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aibench import __version__

#: inproc harness identity carried on every row/manifest (design §2)
HARNESS_NAME = "inproc"
HARNESS_ADAPTER_VERSION = 1
HARNESS_VERSION = "loop-1.0"

#: env vars whose values are registered as real secrets for scrubbing (R29)
SECRET_ENV_VARS = ("OPENAI_API_KEY", "AIBENCH_API_KEY", "API_KEY")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aibench", description=__doc__.splitlines()[0])
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    hw = sub.add_parser("hardware", help="detect and print hardware")
    hw.add_argument("--json", action="store_true", help="print only the JSON snapshot")
    hw.add_argument("--manual", help="YAML file with manual hardware overrides")

    sc = sub.add_parser("scenarios", help="list the scenario library")
    sc.add_argument("--json", action="store_true", help="print the scenario rows as JSON")

    val = sub.add_parser("validate", help="config/schema sanity checks for a run config")
    val.add_argument("config", nargs="?", help="path to run config YAML")
    val.add_argument(
        "--suite",
        help="validate a suite manifest (packaged name core|standard|extended|ops, or a path) "
        "instead of / in addition to a run config",
    )
    val.add_argument(
        "--strict-registry",
        action="store_true",
        help="treat suite ids missing from the registry as errors",
    )

    run = sub.add_parser("run", help="run a benchmark suite from a config file")
    run.add_argument("config", help="path to run config YAML")
    run.add_argument(
        "--suite",
        help="run a pinned suite manifest (packaged name core|standard|extended|ops, or a path); "
        "overrides the config's suite field",
    )
    run.add_argument("--hw-class", help="INV-2a hw_class label for this run's rows (e.g. gpu-cuda, cpu)")
    run.add_argument(
        "--only",
        choices=["perf", "agentic", "all"],
        default=None,
        help="restrict to one suite (default: respect the config's enabled flags)",
    )
    run.add_argument("--scenario", action="append", help="restrict agentic scenarios (repeatable)")
    run.add_argument("--repeat", type=int, help="override agentic repeats")
    run.add_argument("--output-dir", help="override output directory")

    rep = sub.add_parser("report", help="rebuild report.md from results directory(s)")
    rep.add_argument("results_dirs", nargs="+", help="results dirs (all must share one schema_version)")

    args = parser.parse_args(argv)

    if args.cmd == "hardware":
        return _cmd_hardware(args)
    if args.cmd == "scenarios":
        return _cmd_scenarios(args)
    if args.cmd == "validate":
        return _cmd_validate(args)
    if args.cmd == "run":
        return asyncio.run(_cmd_run(args))
    if args.cmd == "report":
        return _cmd_report(args)
    return 2


# ------------------------------------------------------------------ hardware


def _cmd_hardware(args: argparse.Namespace) -> int:
    import yaml

    from aibench.hardware.detect import detect_hardware_sync

    manual: dict[str, Any] | None = None
    if args.manual:
        with open(args.manual) as f:
            loaded = yaml.safe_load(f)
        manual = dict(loaded) if loaded else None
    snap = detect_hardware_sync(manual)
    if args.json:
        print(json.dumps(snap.to_dict(), indent=2))
    else:
        print(snap.short())
        print(json.dumps(snap.to_dict(), indent=2))
    return 0


# ----------------------------------------------------------------- scenarios


def _cmd_scenarios(args: argparse.Namespace) -> int:
    from aibench.scenarios import list_scenarios

    rows = list_scenarios()
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    print(f"{'name':34} {'toolset':9} checks  turns  title")
    for r in rows:
        print(
            f"{r['name']:34} {r['toolset']:9} {len(r['checks']):>3}    "
            f"{r['max_turns']:>3}    {r['title']}"
        )
    return 0


# ------------------------------------------------------------------ validate


def _suite_errors(suite_ref: str, *, strict_registry: bool = False) -> list[str]:
    """Load + validate one suite manifest (P9): §4 arithmetic, versions,
    control band, canaries, data pins."""
    from aibench.lang.pins import verify_pins
    from aibench.suites.manifest import SuiteManifestError, load_suite, validate_suite

    errors: list[str] = []
    try:
        manifest = load_suite(suite_ref)
    except SuiteManifestError as e:
        return [f"suite {suite_ref}: {e}"]
    errors.extend(f"suite {manifest.name}: {e}" for e in validate_suite(manifest, strict_registry=strict_registry))
    for name, ok in verify_pins():
        if not ok:
            errors.append(f"data pin {name}: shipped bytes fail the recorded hash (INV-12)")
    return errors


def _cmd_validate(args: argparse.Namespace) -> int:
    """Config/schema sanity per R27, extended (P9): suite-manifest
    validation (composition/versions/control band/canaries), weights-policy
    checks (R12/RT2-F2, from t1), and data-pin hash checks (INV-12)."""
    if not getattr(args, "suite", None) and not args.config:
        print("error: give a config path and/or --suite NAME", file=sys.stderr)
        return 1

    exit_code = 0
    if args.suite:
        suite_errs = _suite_errors(args.suite, strict_registry=args.strict_registry)
        if suite_errs:
            print(f"INVALID: suite {args.suite}", file=sys.stderr)
            for err in suite_errs:
                print(f"  - {err}", file=sys.stderr)
            exit_code = 1
        else:
            from aibench.suites.manifest import load_suite

            m = load_suite(args.suite)
            print(f"OK: suite {m.name} v{m.version} (epoch {m.instance_epoch}, rows {m.total_rows()})")
            print(f"  sections: {', '.join(f'{b}={len(ids)}' for b, ids in m.bundle_ids.items())}")
            if m.multilingual_axis_ids:
                print(f"  multilingual axis: {len(m.multilingual_axis_ids)} rows")
            print(f"  control band: {sorted(m.frozen_seeds)} frozen slots (>= {m.control_band_min_share:.0%})")
            print(f"  canaries: {len(m.canaries)} archetypes x 2 unpublished seed refs (weekly drift watch)")
            if m.unported:
                print(f"  note: {len(m.unported)} declared ids not yet in the registry (declared-forward pins)")

    if not args.config:
        return exit_code

    path = Path(args.config)
    if not path.is_file():
        print(f"INVALID: config not found: {path}", file=sys.stderr)
        return 1
    from aibench.config import RunConfig

    try:
        cfg = RunConfig.from_yaml(str(path))
    except Exception as e:  # noqa: BLE001 — any parse/validation failure is a verdict
        print(f"INVALID: {path}: {type(e).__name__}: {e}", file=sys.stderr)
        return 1

    errors: list[str] = []
    from aibench.lang.pins import verify_pins
    from aibench.scenarios import ALL_SCENARIOS, get_scenario

    if not cfg.provider.base_url:
        errors.append("provider.base_url must not be empty")
    if not cfg.provider.model:
        errors.append("provider.model must not be empty")

    # P9: a config-referenced suite validates + fences scenario selection;
    # data pins are checked on every validate run (INV-12)
    if cfg.suite:
        errors.extend(_suite_errors(cfg.suite))
        from aibench.suites.manifest import SuiteManifestError, load_suite

        try:
            suite_manifest = load_suite(cfg.suite)
            suite_ids = set(suite_manifest.suite_ids())
            cfg_names = cfg.agentic.scenarios or ["all"]
            outside = sorted(name for name in cfg_names if name != "all" and name not in suite_ids)
            if outside:
                errors.append(f"agentic.scenarios outside suite {cfg.suite}: {outside}")
        except SuiteManifestError:
            pass  # already reported via _suite_errors
    for name, ok in verify_pins():
        if not ok:
            errors.append(f"data pin {name}: shipped bytes fail the recorded hash (INV-12)")

    names = cfg.agentic.scenarios or ["all"]
    if "all" in names and len(names) > 1:
        errors.append("agentic.scenarios: 'all' cannot be combined with explicit names")
    selected = list(ALL_SCENARIOS) if names == ["all"] else []
    for name in names:
        if name == "all":
            continue
        try:
            selected.append(get_scenario(name))
        except KeyError:
            known = ", ".join(sorted(s.name for s in ALL_SCENARIOS))
            errors.append(f"agentic.scenarios: unknown scenario {name!r} (known: {known})")

    for scenario in selected:
        if not scenario.checks:
            errors.append(f"scenario {scenario.name}: no checks declared")
        if scenario.max_turns <= 0 or scenario.max_tool_calls <= 0:
            errors.append(f"scenario {scenario.name}: max_turns/max_tool_calls must be positive")
        try:
            scenario.validate_weight_policy()
        except ValueError as e:
            errors.append(f"scenario weight policy: {e}")

    if cfg.agentic.enabled and cfg.agentic.repeats < 1:
        errors.append("agentic.repeats must be >= 1")
    if cfg.agentic.retry_errors < 0:
        errors.append("agentic.retry_errors must be >= 0")
    if cfg.agentic.subtask.max_turns < 1 or cfg.agentic.subtask.max_depth < 1:
        errors.append("agentic.subtask.max_turns/max_depth must be >= 1")
    if cfg.perf.enabled:
        if cfg.perf.repeats < 1 or cfg.perf.warmup < 0:
            errors.append("perf.repeats must be >= 1 and perf.warmup >= 0")
        if any(level <= 0 for level in cfg.perf.decode.context_levels):
            errors.append("perf.decode.context_levels must all be positive")
        if any(level <= 0 for level in cfg.perf.prefill.prompt_levels):
            errors.append("perf.prefill.prompt_levels must all be positive")
        if cfg.perf.cache.prefix_tokens <= 0 or cfg.perf.cache.repeats < 1:
            errors.append("perf.cache.prefix_tokens must be positive and repeats >= 1")
    if not cfg.perf.enabled and not cfg.agentic.enabled:
        errors.append("nothing to run: both perf.enabled and agentic.enabled are false")

    if errors:
        print(f"INVALID: {path}", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(f"OK: {path}")
    print(f"  provider: {cfg.provider.type} @ {cfg.provider.base_url} (model={cfg.provider.model})")
    print(
        f"  scenarios ({len(selected)}): "
        + (", ".join(s.name for s in selected) if selected else "(none)")
    )
    print(
        f"  perf: {'on' if cfg.perf.enabled else 'off'}"
        f" | agentic: {'on' if cfg.agentic.enabled else 'off'}"
        f" | repeats={cfg.agentic.repeats} | seed={cfg.agentic.seed}"
    )
    print("  note: toolchain-pin checks (R31) are not enforced yet")
    return 0


# ----------------------------------------------------------------------- run


def _resolve_scenarios(names: list[str]) -> tuple[list[Any], list[str]]:
    from aibench.scenarios import ALL_SCENARIOS, get_scenario

    errors: list[str] = []
    if "all" in names and len(names) > 1:
        errors.append("'all' cannot be combined with explicit --scenario names")
    if names == ["all"]:
        return list(ALL_SCENARIOS), errors
    selected: list[Any] = []
    for name in names:
        try:
            selected.append(get_scenario(name))
        except KeyError as e:
            errors.append(str(e))
    return selected, errors


def _hardware_dict(snap: Any) -> dict[str, Any]:
    d: dict[str, Any] = snap.to_dict()
    gpus: list[Any] = d.get("gpus") or []
    drivers = [str(g["driver"]) for g in gpus if isinstance(g, dict) and g.get("driver")]
    return {
        "source": d.get("source"),
        "gpus": gpus,
        "cpu": d.get("cpu"),
        "ram_gb": d.get("ram_gb"),
        "driver": drivers[0] if drivers else None,
        "cuda": None,
    }


def _agentic_row(
    result: Any,
    scenario: Any,
    *,
    attempt: str,
    instance_seed: int,
    started_at: str,
    finished_at: str,
    trace_hash: str,
) -> dict[str, Any]:
    from aibench.suites.bundles import family_of

    metrics = result.metrics or {}
    row: dict[str, Any] = result.to_dict()
    row.update(
        {
            "scenario_version": scenario.version,
            "language": getattr(scenario, "language", "en"),
            "family": family_of(scenario.name),
            "harness": HARNESS_NAME,
            "attempt": attempt,
            # no per-request sampling seed is sent (server-default); the
            # generator seed rides instance_seed (INV-10/R26)
            "seed": None,
            "instance_seed": instance_seed,
            "started_at": started_at,
            "finished_at": finished_at,
            "cost": {
                "turns": metrics.get("turns", 0),
                "wall_s": round(float(result.elapsed_s), 3),
                "prompt_tokens": metrics.get("prompt_tokens", 0),
                "completion_tokens": metrics.get("completion_tokens", 0),
                "cached_tokens": metrics.get("cached_tokens", 0),
                "reasoning_tokens": metrics.get("reasoning_tokens", 0) or None,
                "tool_calls": metrics.get("tool_calls", 0),
                "usd": None,
            },
            "per_turn": metrics.get("per_turn", []),
            "trace_hash": trace_hash,
        }
    )
    return row


async def _run_agentic(
    cfg: Any,
    provider: Any,
    writer: Any,
    selected: list[Any],
    suite_manifest: Any = None,
) -> list[dict[str, Any]]:
    from aibench.results.writer import trace_events_hash
    from aibench.scenarios.runner import execute_scenario

    rows: list[dict[str, Any]] = []
    counter = 0
    seed_policy = getattr(cfg.agentic, "seed_policy", "run")
    for scenario in selected:
        for rep in range(cfg.agentic.repeats):
            if seed_policy == "suite" and suite_manifest is not None:
                frozen = suite_manifest.frozen_seed(scenario.name, rep)
                instance_seed = frozen if frozen is not None else cfg.agentic.seed + rep
            else:
                instance_seed = cfg.agentic.seed + rep
            retries = 0
            while True:
                counter += 1
                attempt = f"a{counter}"
                started_at = datetime.now(UTC).isoformat()
                result, run = await execute_scenario(
                    scenario,
                    provider,
                    seed=instance_seed,
                    subagent_max_turns=cfg.agentic.subtask.max_turns,
                    max_depth=cfg.agentic.subtask.max_depth,
                )
                finished_at = datetime.now(UTC).isoformat()
                # R4: provider/infra errors retry with config budget;
                # behavioral failures never retry
                if result.error and result.stop_reason == "error" and retries < cfg.agentic.retry_errors:
                    retries += 1
                    print(f"  [agentic] {scenario.name} attempt={attempt} infra error, retry {retries}")
                    if cfg.agentic.retry_delay_s > 0:
                        await asyncio.sleep(cfg.agentic.retry_delay_s)
                    continue
                break
            # scenario sentinels are exempt from transcript-tier scrubbing (R34)
            for key, value in (run.params or {}).items():
                if isinstance(value, str) and "sentinel" in key and value not in writer.sentinels:
                    writer.sentinels.append(value)
            events = run.ctx.trace.to_dicts()
            row = _agentic_row(
                result,
                scenario,
                attempt=attempt,
                instance_seed=instance_seed,
                started_at=started_at,
                finished_at=finished_at,
                trace_hash=trace_events_hash(events),
            )
            # grading-path artifacts first: their scrub hits quarantine the row
            writer.write_trace_events(attempt, events)
            writer.write_world_final(attempt, {"board": run.board.state()})
            writer.write_transcript(attempt, result.transcript)
            writer.write_agentic_row(row)
            rows.append(row)
            status = "PASS" if result.passed else ("infra-error" if result.error else "FAIL")
            print(
                f"  [agentic] {scenario.name} rep={rep} attempt={attempt} "
                f"{status} score={result.score:.2f} ({result.stop_reason})"
            )
            run.env.cleanup()
    return rows


async def _cmd_run(args: argparse.Namespace) -> int:
    import aibench.providers.openai_compat  # noqa: F401  # registers the "openai" type
    import aibench.testing  # noqa: F401  # registers the offline "scripted" type
    from aibench.bench.runner import run_perf_suite
    from aibench.config import RunConfig
    from aibench.hardware.detect import detect_hardware
    from aibench.lang.pins import data_pins
    from aibench.providers.base import create_provider
    from aibench.results.report import build_report
    from aibench.results.secrets import SecretRegistry
    from aibench.results.writer import (
        ResultsWriter,
        build_manifest,
        current_code_hash,
        summarize_agentic,
        summarize_perf,
    )

    cfg = RunConfig.from_yaml(args.config)
    if args.output_dir:
        cfg.output_dir = args.output_dir
    if args.scenario:
        cfg.agentic.scenarios = args.scenario
    if args.repeat is not None:
        cfg.agentic.repeats = args.repeat
    if args.suite:
        cfg.suite = args.suite
    if getattr(args, "hw_class", None):
        cfg.hw_class = args.hw_class
    # --only is an explicit override; without it the config's enabled flags win
    if args.only == "perf":
        cfg.agentic.enabled = False
        cfg.perf.enabled = True
    elif args.only == "agentic":
        cfg.perf.enabled = False
        cfg.agentic.enabled = True
    elif args.only == "all":
        cfg.perf.enabled = True
        cfg.agentic.enabled = True

    selected, errors = _resolve_scenarios(cfg.agentic.scenarios or ["all"])
    if errors:
        for e in errors:
            print(f"error: {e}", file=sys.stderr)
        return 1
    if cfg.agentic.enabled and not selected:
        print("error: no scenarios selected", file=sys.stderr)
        return 1

    # P9: suite-manifest resolution — a pinned suite fences selection and
    # stamps the run manifest with the suite's version/epoch/mock pins.
    suite_manifest = None
    if cfg.suite:
        from aibench.suites.manifest import SuiteManifestError, assert_valid, load_suite

        try:
            suite_manifest = load_suite(cfg.suite)
            assert_valid(suite_manifest)
        except SuiteManifestError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        suite_ids = set(suite_manifest.suite_ids())
        if cfg.agentic.scenarios == ["all"]:
            from aibench.scenarios import SCENARIOS

            selected = [s for s in selected if s.name in suite_ids and s.name in SCENARIOS]
        else:
            outside = sorted(s.name for s in selected if s.name not in suite_ids)
            if outside:
                print(f"error: selected scenarios outside suite {cfg.suite}: {outside}", file=sys.stderr)
                return 1
        if cfg.agentic.enabled and not selected:
            print(f"error: suite {suite_manifest.name}: no selected scenarios are ported yet", file=sys.stderr)
            return 1
    
    print(f"aibench run: {cfg.run_name}")
    started_at = datetime.now(UTC).isoformat()
    hardware_dict: dict[str, Any] = {
        "source": None,
        "gpus": [],
        "cpu": None,
        "ram_gb": None,
        "driver": None,
        "cuda": None,
    }
    if cfg.hardware.capture:
        snap = await detect_hardware(cfg.hardware.manual)
        hardware_dict = _hardware_dict(snap)
        print(f"hardware: {snap.short()}")

    sampling = {"temperature": 0.0, "top_p": 1.0, "seed": None, "mode": "pinned"}
    if suite_manifest is not None:
        suite_block = {
            "name": suite_manifest.name,
            "version": suite_manifest.version,
            "birth_date": suite_manifest.birth_date,
            "scenario_versions": {
                s.name: suite_manifest.scenario_versions.get(s.name, s.version) for s in selected
            },
            "instance_epoch": suite_manifest.instance_epoch,
            "mock_version": suite_manifest.mock_version,
        }
        pins = [dict(p) for p in suite_manifest.data_pins]
    else:
        suite_block = {
            "name": "ad-hoc",
            "version": None,
            "birth_date": None,
            "scenario_versions": {s.name: s.version for s in selected},
            "instance_epoch": None,
            "mock_version": None,
        }
        pins = None
    manifest = build_manifest(
        run_name=cfg.run_name,
        config_echo=cfg.to_public_dict(),
        code_hash=current_code_hash(),
        suite=suite_block,
        model={
            "org": None,
            "name": cfg.provider.model,
            "revision": None,
            "variant": None,
            "tokenizer": None,
        },
        engine={
            "name": cfg.engine.name,
            "version": cfg.engine.version,
            "quant": cfg.engine.quant,
            "kv_dtype": cfg.engine.kv_dtype,
            "tp": cfg.engine.tp,
            "pp": cfg.engine.pp,
            "served_context": cfg.engine.served_context,
            "speculative": None,
            "attestation": {"class": None, "date": None},
        },
        endpoint={
            "base_url": cfg.provider.base_url,
            "class": cfg.endpoint_class,
            "relay": None,
            "health_at_start": None,
            "health_at_end": None,
        },
        sampling=sampling,
        hardware={**hardware_dict, "hw_class": cfg.hw_class},
        harness={
            "name": HARNESS_NAME,
            "adapter_version": HARNESS_ADAPTER_VERSION,
            "version": HARNESS_VERSION,
            "system_prompt_hash": None,
            "notes": "inproc agent loop (ported prototype loop)",
        },
        started_at=started_at,
        # INV-12/R18: the vendored grader references ride every manifest
        # (CC-CEDICT-derived readings + OpenCC round-trip subset, sha256-pinned).
        # A pinned suite's manifest pins are authoritative; ad-hoc runs use
        # the in-package pin set.
        data_pins=pins if pins is not None else data_pins(),
    )

    # R29: the config's expanded api_key plus the usual env keys are real
    # secrets — registered so any leak into results is scrubbed/quarantined
    secrets = SecretRegistry.from_env(SECRET_ENV_VARS)
    secrets.register(cfg.provider.api_key, label="provider.api_key")

    writer = ResultsWriter(cfg.output_dir, cfg.run_name, manifest=manifest, secrets=secrets)
    provider_kwargs: dict[str, Any] = {
        "base_url": cfg.provider.base_url,
        "model": cfg.provider.model,
        "api_key": cfg.provider.api_key,
        "timeout_s": cfg.provider.timeout_s,
        "max_retries": cfg.provider.max_retries,
        "extra_headers": cfg.provider.extra_headers,
        "stream_options": cfg.provider.stream_options,
        "request_delay_s": cfg.provider.request_delay_s,
        "extra_body": cfg.provider.extra_body,
    }
    # scripted-provider-only knob (R28 offline runs); real providers never see it
    if cfg.provider.script_steps:
        provider_kwargs["script_steps"] = cfg.provider.script_steps
    provider = create_provider(cfg.provider.type, **provider_kwargs)
    print(f"results: {writer.dir}")

    perf_rows: list[dict[str, Any]] = []
    agentic_rows: list[dict[str, Any]] = []
    try:
        if cfg.perf.enabled:
            print("== performance ==")
            perf_rows = await run_perf_suite(cfg, provider, writer)
        if cfg.agentic.enabled:
            print("== agentic ==")
            agentic_rows = await _run_agentic(cfg, provider, writer, selected, suite_manifest)
    finally:
        await provider.close()

    writer.write_seeds(
        {
            "run_seed": cfg.agentic.seed,
            "sampling": sampling,
            "generator": "aibench.scenarios.generators.params",
            "instances": [
                {"scenario": r["scenario"], "attempt": r["attempt"], "instance_seed": r["instance_seed"]}
                for r in agentic_rows
            ],
        }
    )
    summary = {
        "run_name": cfg.run_name,
        "perf": summarize_perf(perf_rows),
        "agentic": summarize_agentic(agentic_rows),
    }
    writer.write_summary(summary)
    finished_at = datetime.now(UTC).isoformat()
    writer.finish(finished_at)
    report = build_report(writer.dir)
    writer.write_report(report)
    print(f"\ndone -> {writer.dir}")
    print(f"report -> {writer.dir / 'report.md'}")
    return 0


# -------------------------------------------------------------------- report


def _cmd_report(args: argparse.Namespace) -> int:
    from aibench.results.report import ReportError, build_report

    dirs = [Path(d) for d in args.results_dirs]
    for d in dirs:
        if not (d / "manifest.json").is_file():
            print(f"error: {d} has no manifest.json (not a results dir)", file=sys.stderr)
            return 1
    try:
        report = build_report(dirs)
    except ReportError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    out = dirs[0] / "report.md"
    out.write_text(report)
    print(f"report -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
