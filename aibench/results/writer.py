"""Versioned results writers (schema v1) — the rebuilt prototype module.

Produces the design §3 results tree per run::

    results/<run_name>-<ts>/
    ├── manifest.json          # design §2 provenance + RT2 data_pins/attestation
    ├── perf.jsonl             # one row per request
    ├── agentic.jsonl          # one row per attempt
    ├── transcripts/           # per-attempt message logs (tier-B scrubbed)
    ├── trace-events/          # normalized harness trace per attempt
    ├── world-final/           # per-attempt final world state dumps
    ├── summary.json           # aggregates (medians, IQR, pass@k, pass^k)
    ├── seeds.json             # RT3-F5 seed manifest
    └── report.md              # human tables (rebuilt by report.py)

Schema v1 rules enforced here:

- every row/artifact is stamped ``schema_version`` and ``run_id`` (INV-2);
- rows missing required provenance are flagged ``non_comparable`` and are
  still persisted — never silently dropped (INV-1, R23);
- ``passed_strict`` is cross-checked against the ``checks[]`` verdicts and a
  mismatch flags the row (grader-integrity canary);
- ``score_points`` is derived from ``checks[]`` when absent (version-safe
  rebuild);
- scrubbing is two-tier per R34: grading-path artifacts scrub against the
  real-secret registry only; transcripts scrub heuristically with scenario
  sentinel exemptions; a registry hit on a grading-path artifact
  quarantines the row;
- the writer never samples wall-clock time (INV-19): all timestamps are
  caller-supplied from the injected clock.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess  # noqa: S404  # git describe only: fixed argv, no shell
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from aibench.metrics import percentile
from aibench.results.secrets import SecretRegistry, scrub_transcript
from aibench.scoring.frontier import ComparisonKey
from aibench.suites.bundles import family_of

SCHEMA_VERSION = 1

CHECK_KINDS = frozenset({"positive", "negative", "advisory"})

# §3 row additions. Identity/provenance fields must be present AND truthy;
# typed fields must be present with the declared type (seed may legitimately
# be None when sampling is server-default — INV-10; passed_strict may be
# False — that is a verdict, not a gap).
AGENTIC_IDENTITY_FIELDS: tuple[str, ...] = (
    "scenario",
    "scenario_version",
    "language",
    "harness",
    "attempt",
    "instance_seed",
    "started_at",
    "finished_at",
    "cost",
    "checks",
)
AGENTIC_TYPED_FIELDS: dict[str, tuple[type, ...]] = {
    "seed": (int, type(None)),
    "passed_strict": (bool,),
}
PERF_IDENTITY_FIELDS: tuple[str, ...] = ("workload", "started_at", "finished_at")
PERF_TYPED_FIELDS: dict[str, tuple[type, ...]] = {
    "seed": (int, type(None)),
    "concurrency": (int,),
}

PERF_AGGREGATE_FIELDS: tuple[str, ...] = (
    "decode_tps",
    "decode_tps_gross",
    "decode_chars_per_s",
    "decode_chars_per_s_gross",
    "prefill_tps",
    "ttft_ms",
    "total_ms",
    "itl_p50_ms",
    "itl_p95_ms",
)

# Design §2 required manifest fields (dotted paths). Values may be null
# (unknown truth) — nulls are recorded as provenance gaps, never dropped.
REQUIRED_MANIFEST_FIELDS: tuple[str, ...] = (
    "schema_version",
    "run_id",
    "aibench_version",
    "code_hash",
    "suite.name",
    "suite.version",
    "suite.birth_date",
    "suite.scenario_versions",
    "model.org",
    "model.name",
    "model.revision",
    "model.variant",
    "model.tokenizer",
    "engine.name",
    "engine.version",
    "engine.quant",
    "engine.kv_dtype",
    "engine.tp",
    "engine.pp",
    "engine.served_context",
    "engine.speculative",
    "engine.attestation.class",
    "engine.attestation.date",
    "endpoint.base_url",
    "endpoint.class",
    "endpoint.relay",
    "endpoint.health_at_start",
    "endpoint.health_at_end",
    "sampling.temperature",
    "sampling.top_p",
    "sampling.seed",
    "sampling.mode",
    "hardware.source",
    "hardware.gpus",
    "hardware.cpu",
    "hardware.ram_gb",
    "hardware.driver",
    "hardware.cuda",
    "harness.name",
    "harness.adapter_version",
    "harness.version",
    "harness.system_prompt_hash",
    "harness.notes",
    "data_pins",
    "started_at",
    "finished_at",
)


def sanitize_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "run"


def ts_suffix(timestamp: str) -> str:
    """Compact filesystem-safe suffix from an ISO timestamp."""
    compact = re.sub(r"[^0-9A-Za-z]+", "", timestamp)
    return compact[:15] or "unknown"


def run_id_for(config_echo: dict[str, Any], code_hash: str) -> str:
    """``sha256(config-echo + code-hash)[0:12]`` per design §2."""
    payload = json.dumps(config_echo, sort_keys=True, default=str) + "|" + code_hash
    return hashlib.sha256(payload.encode()).hexdigest()[:12]


def current_code_hash() -> str:
    """``git describe`` + dirty flag; ``unknown`` outside a git repo."""
    git = shutil.which("git")
    if git is None:
        return "unknown"
    try:
        out = subprocess.run(  # noqa: S603
            [git, "describe", "--always", "--tags", "--dirty"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return out.stdout.strip() or "unknown"


def resolve_aibench_version() -> str:
    """Installed package version, else the repo's pyproject declaration."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("aibench")
    except PackageNotFoundError:
        pass
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    try:
        import tomllib

        with pyproject.open("rb") as f:
            data = tomllib.load(f)
        return str(data["project"]["version"])
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError):
        return "unknown"


def trace_events_hash(events: Sequence[dict[str, Any]]) -> str:
    """Order-sensitive hash of the normalized trace-event sequence.

    This is the ``trace_hash`` carried on agentic rows ("the graded
    trace-event sequence hash") so grading inputs are tamper-evident.
    """
    payload = json.dumps(list(events), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def _dotted(obj: dict[str, Any], path: str) -> Any:
    cur: Any = obj
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def manifest_provenance_gaps(manifest: dict[str, Any]) -> list[str]:
    """Required §2 fields that are absent or null (unknown truth).

    ``sampling.temperature/top_p/seed`` are exempt while ``sampling.mode`` is
    recorded: explicit ``server-default`` IS the provenance for them (INV-10).
    """
    sampling_ok = bool(_dotted(manifest, "sampling.mode"))
    gaps: list[str] = []
    for path in REQUIRED_MANIFEST_FIELDS:
        null = _dotted(manifest, path) is None
        if path.startswith("sampling.") and path != "sampling.mode":
            if null and not sampling_ok:
                gaps.append(path)
        elif null:
            gaps.append(path)
    return gaps


def comparison_key_skeleton(manifest: dict[str, Any]) -> dict[str, int | str] | None:
    """The run-level members of the INV-2a comparison tuple, from the manifest.

    Returns ``None`` when any run-level member is missing or null — the key
    is NEVER fabricated from scattered provenance (INV-2a); the writer owns
    the tuple and refuses incomplete ones. Per-row members
    (``scenario_version``, ``language``) are joined at row time.
    """
    suite = manifest.get("suite") or {}
    engine = manifest.get("engine") or {}
    endpoint = manifest.get("endpoint") or {}
    sampling = manifest.get("sampling") or {}
    hardware = manifest.get("hardware") or {}
    harness = manifest.get("harness") or {}
    members: dict[str, tuple[Any, type]] = {
        "suite_version": (suite.get("version"), int),
        "instance_epoch": (suite.get("instance_epoch"), int),
        "harness_name": (harness.get("name"), str),
        "harness_adapter_version": (harness.get("adapter_version"), int),
        "harness_version": (harness.get("version"), str),
        "sampling_mode": (sampling.get("mode"), str),
        "engine_quant": (engine.get("quant"), str),
        "engine_kv_dtype": (engine.get("kv_dtype"), str),
        "engine_tp": (engine.get("tp"), int),
        "engine_pp": (engine.get("pp"), int),
        "engine_version": (engine.get("version"), str),
        "served_context": (engine.get("served_context"), int),
        "endpoint_class": (endpoint.get("class"), str),
        "hw_class": (hardware.get("hw_class"), str),
        # "none" = no mock in play (owned default; board-family comparisons
        # without a pinned suite mock_version are refused at the frontier
        # anyway by their scenario_set grouping)
        "mock_version": (suite.get("mock_version") or "none", str),
    }
    skeleton: dict[str, int | str] = {}
    for name, (value, typ) in members.items():
        bad = value is None or isinstance(value, bool) or not isinstance(value, typ)
        if bad or (isinstance(value, str) and not value):
            return None
        skeleton[name] = value
    return skeleton


def _bundle_label(manifest: dict[str, Any], run_name: str) -> str:
    """The frontier competitor label for a run: its model (RT2-F2)."""
    model = manifest.get("model") or {}
    return str(model.get("name") or run_name)


def build_manifest(
    *,
    run_name: str,
    config_echo: dict[str, Any],
    code_hash: str,
    suite: dict[str, Any],
    model: dict[str, Any],
    engine: dict[str, Any],
    endpoint: dict[str, Any],
    sampling: dict[str, Any],
    hardware: dict[str, Any],
    harness: dict[str, Any],
    started_at: str,
    data_pins: list[dict[str, Any]] | None = None,
    aibench_version: str | None = None,
) -> dict[str, Any]:
    """Assemble a §2-complete manifest; unknown values stay null (recorded
    as provenance gaps, INV-1)."""
    attestation = engine.get("attestation") or {}
    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id_for(config_echo, code_hash),
        "run_name": run_name,
        "aibench_version": aibench_version or resolve_aibench_version(),
        "code_hash": code_hash,
        "config_echo": config_echo,
        "suite": {
            "name": suite.get("name"),
            "version": suite.get("version"),
            "birth_date": suite.get("birth_date"),
            "scenario_versions": suite.get("scenario_versions") or {},
            "instance_epoch": suite.get("instance_epoch"),
            "mock_version": suite.get("mock_version"),
        },
        "model": {
            "org": model.get("org"),
            "name": model.get("name"),
            "revision": model.get("revision"),
            "variant": model.get("variant"),
            "tokenizer": model.get("tokenizer"),
        },
        "engine": {
            "name": engine.get("name"),
            "version": engine.get("version"),
            "quant": engine.get("quant"),
            "kv_dtype": engine.get("kv_dtype"),
            "tp": engine.get("tp"),
            "pp": engine.get("pp"),
            "served_context": engine.get("served_context"),
            "speculative": engine.get("speculative"),
            "attestation": {
                "class": attestation.get("class"),
                "date": attestation.get("date"),
            },
        },
        "endpoint": {
            "base_url": endpoint.get("base_url"),
            "class": endpoint.get("class"),
            "relay": endpoint.get("relay"),
            "health_at_start": endpoint.get("health_at_start"),
            "health_at_end": endpoint.get("health_at_end"),
        },
        "sampling": {
            "temperature": sampling.get("temperature"),
            "top_p": sampling.get("top_p"),
            "seed": sampling.get("seed"),
            "mode": sampling.get("mode") or "server-default",
        },
        "hardware": {
            "source": hardware.get("source"),
            "hw_class": hardware.get("hw_class"),
            "gpus": hardware.get("gpus") or [],
            "cpu": hardware.get("cpu"),
            "ram_gb": hardware.get("ram_gb"),
            "driver": hardware.get("driver"),
            "cuda": hardware.get("cuda"),
        },
        "harness": {
            "name": harness.get("name"),
            "adapter_version": harness.get("adapter_version"),
            "version": harness.get("version"),
            "system_prompt_hash": harness.get("system_prompt_hash"),
            "notes": harness.get("notes"),
        },
        "data_pins": list(data_pins or []),
        "started_at": started_at,
        "finished_at": None,
    }
    manifest["provenance_gaps"] = [p for p in manifest_provenance_gaps(manifest) if p != "finished_at"]
    return manifest


def _check_ok(chk: Any) -> bool:
    """A check carries name/weight/critical/kind/passed per §3."""
    if not isinstance(chk, dict):
        return False
    name = chk.get("name")
    weight = chk.get("weight")
    return (
        isinstance(name, str)
        and bool(name)
        and isinstance(weight, (int, float))
        and not isinstance(weight, bool)
        and isinstance(chk.get("critical"), bool)
        and chk.get("kind") in CHECK_KINDS
        and isinstance(chk.get("passed"), bool)
    )


def _strict_from_checks(checks: list[dict[str, Any]]) -> bool:
    """``passed_strict`` per §7: all critical checks passed."""
    return all((not chk["critical"]) or chk["passed"] for chk in checks)


def score_points_from_checks(checks: list[dict[str, Any]]) -> float:
    """§7 ``score_points``: Σ weight over passed checks."""
    return float(sum(chk["weight"] for chk in checks if chk["passed"] and chk["weight"] > 0))


class ResultsWriter:
    """Writes one run's §3 results tree under ``<output_root>/<run_name>-<ts>``.

    All timestamps come from the caller (injected clock, INV-19); the writer
    itself never samples wall-clock time.
    """

    def __init__(
        self,
        output_root: str | Path,
        run_name: str,
        *,
        manifest: dict[str, Any],
        secrets: SecretRegistry | None = None,
        sentinels: Sequence[str] = (),
    ) -> None:
        if manifest.get("run_id") is None:
            raise ValueError("manifest must carry run_id (build it with build_manifest)")
        self.run_name = run_name
        self.manifest = manifest
        self.schema_version = SCHEMA_VERSION
        self.run_id = str(manifest["run_id"])
        self.secrets = secrets or SecretRegistry()
        self.sentinels = list(sentinels)
        self.data_pins: list[dict[str, Any]] = list(manifest.get("data_pins") or [])
        started_at = str(manifest.get("started_at") or "")
        self.dir = Path(output_root) / f"{sanitize_name(run_name)}-{ts_suffix(started_at)}"
        (self.dir / "transcripts").mkdir(parents=True, exist_ok=True)
        (self.dir / "trace-events").mkdir(parents=True, exist_ok=True)
        (self.dir / "world-final").mkdir(parents=True, exist_ok=True)
        # per-attempt scrub accounting for the per-attempt scrub report (R34)
        self._grading_hits: dict[str, int] = {}
        self._grading_artifacts: dict[str, list[str]] = {}
        # INV-2a: the writer/joiner owns the comparison tuple — read once
        # from the manifest, stamped per row (never reconstructed per report)
        self.comparison_skeleton = comparison_key_skeleton(manifest)
        suite = manifest.get("suite") or {}
        self.scenario_set = str(suite.get("name") or "ad-hoc")
        self.instance_epoch = suite.get("instance_epoch")
        self.bundle = _bundle_label(manifest, run_name)
        self._write_manifest()

    # -- manifest ---------------------------------------------------------

    def _write_manifest(self) -> None:
        scrubbed, hits = self.secrets.scrub_value(self.manifest)
        if hits:
            scrubbed.setdefault("non_comparable_notes", []).append("scrub-hit:secret-in-manifest")
        (self.dir / "manifest.json").write_text(json.dumps(scrubbed, indent=2, sort_keys=True, default=str) + "\n")

    def finish(
        self,
        finished_at: str,
        *,
        endpoint_health_at_end: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Stamp ``finished_at`` (+ end-of-run endpoint health, INV-4) and
        rewrite the manifest."""
        self.manifest["finished_at"] = finished_at
        if endpoint_health_at_end is not None:
            self.manifest.setdefault("endpoint", {})["health_at_end"] = endpoint_health_at_end
        self.manifest["provenance_gaps"] = manifest_provenance_gaps(self.manifest)
        self._write_manifest()
        return self.manifest

    # -- rows ---------------------------------------------------------------

    def _stamp_join_fields(self, out: dict[str, Any], flags: list[str]) -> None:
        """Stamp the join fields cells/frontiers partition by (INV-2a).

        ``comparison_key`` is the writer-owned enumerated tuple: caller-
        supplied keys are validated as-is; otherwise the run-level skeleton
        from the manifest combines with the row's ``scenario_version`` +
        ``language``. Incomplete provenance flags the row — it persists and
        renders in per-scenario tables but never joins a cell (INV-2a:
        never reconstructed, never fabricated).
        """
        if not out.get("bundle"):
            out["bundle"] = self.bundle
        if not out.get("scenario_set"):
            out["scenario_set"] = self.scenario_set
        if out.get("instance_epoch") is None:
            out["instance_epoch"] = self.instance_epoch
        if not out.get("family"):
            out["family"] = family_of(str(out.get("scenario") or ""))
        if isinstance(out.get("comparison_key"), dict):
            try:
                ComparisonKey.from_row(out)
            except ValueError as e:
                flags.append(f"bad:comparison_key ({e})")
            return
        scenario_version = out.get("scenario_version")
        language = out.get("language")
        if (
            self.comparison_skeleton is None
            or not isinstance(scenario_version, int)
            or isinstance(scenario_version, bool)
            or not isinstance(language, str)
            or not language
        ):
            flags.append("missing:comparison_key")
            return
        out["comparison_key"] = {**self.comparison_skeleton, "scenario_version": scenario_version, "language": language}

    def _flag_missing(self, row: dict[str, Any]) -> list[str]:
        flags: list[str] = []
        for field in AGENTIC_IDENTITY_FIELDS:
            if not row.get(field):
                flags.append(f"missing:{field}")
        for field, types in AGENTIC_TYPED_FIELDS.items():
            if field not in row:
                flags.append(f"missing:{field}")
            elif not isinstance(row[field], types):
                flags.append(f"bad-type:{field}")
        return flags

    def _prepare_row(self, row: dict[str, Any], kind: str) -> dict[str, Any]:
        out = dict(row)
        out["schema_version"] = SCHEMA_VERSION
        out["run_id"] = self.run_id
        flags = [str(f) for f in (out.get("non_comparable") or [])]
        if kind == "agentic":
            self._stamp_join_fields(out, flags)
            flags.extend(self._flag_missing(out))
            checks = out.get("checks")
            checks_ok = isinstance(checks, list) and bool(checks) and all(_check_ok(c) for c in checks)
            if checks_ok and isinstance(checks, list):
                if out.get("score_points") is None:
                    out["score_points"] = score_points_from_checks(checks)
                if isinstance(out.get("passed_strict"), bool) and out["passed_strict"] != _strict_from_checks(checks):
                    flags.append("passed-strict-mismatch")
            elif "checks" in out and checks != []:
                flags.append("malformed-checks")
            if self.data_pins and not out.get("data_pins"):
                out["data_pins"] = self.data_pins
        else:
            for field in PERF_IDENTITY_FIELDS:
                if not out.get(field):
                    flags.append(f"missing:{field}")
            for field, types in PERF_TYPED_FIELDS.items():
                if field not in out:
                    flags.append(f"missing:{field}")
                elif not isinstance(out[field], types):
                    flags.append(f"bad-type:{field}")
        # two-tier scrubbing, tier A: registry-only on grading-path rows;
        # a registry hit quarantines the row (R34)
        scrubbed, hits = self.secrets.scrub_value(out)
        out_scrubbed: dict[str, Any] = scrubbed
        attempt = str(out.get("attempt") or "")
        prior = self._grading_hits.get(attempt, 0) if kind == "agentic" else 0
        if hits or prior:
            out_scrubbed["quarantined"] = True
            flags.append("scrub-hit:grading-path")
        out_scrubbed["non_comparable"] = sorted(set(flags))
        return out_scrubbed

    def _append_jsonl(self, name: str, rows: Iterable[dict[str, Any]]) -> None:
        path = self.dir / name
        lines = [json.dumps(r, sort_keys=True, default=str) for r in rows]
        with path.open("a") as f:
            for line in lines:
                f.write(line + "\n")

    def write_agentic_rows(self, rows: Sequence[dict[str, Any]]) -> None:
        self._append_jsonl("agentic.jsonl", (self._prepare_row(r, "agentic") for r in rows))

    def write_agentic_row(self, row: dict[str, Any]) -> None:
        self.write_agentic_rows([row])

    def write_perf_rows(self, rows: Sequence[dict[str, Any]]) -> None:
        self._append_jsonl("perf.jsonl", (self._prepare_row(r, "perf") for r in rows))

    def write_perf_row(self, row: dict[str, Any]) -> None:
        self.write_perf_rows([row])

    # -- per-attempt artifacts ---------------------------------------------

    def write_trace_events(self, attempt: str, events: Sequence[dict[str, Any]]) -> None:
        path = self.dir / "trace-events" / f"{sanitize_name(attempt)}.jsonl"
        hits_total = 0
        lines = []
        for event in events:
            scrubbed, hits = self.secrets.scrub_value(event)
            hits_total += hits
            lines.append(json.dumps(scrubbed, sort_keys=True, default=str))
        path.write_text("\n".join(lines) + ("\n" if lines else ""))
        self._record_grading_hits(attempt, hits_total, f"trace-events/{path.name}")

    def write_world_final(self, attempt: str, dump: dict[str, Any]) -> None:
        scrubbed, hits = self.secrets.scrub_value(dump)
        path = self.dir / "world-final" / f"{sanitize_name(attempt)}.json"
        path.write_text(json.dumps(scrubbed, indent=2, sort_keys=True, default=str) + "\n")
        self._record_grading_hits(attempt, hits, path.name)

    def _record_grading_hits(self, attempt: str, hits: int, artifact: str) -> None:
        if hits:
            self._grading_hits[attempt] = self._grading_hits.get(attempt, 0) + hits
        self._grading_artifacts.setdefault(attempt, []).append(artifact)

    def write_transcript(self, attempt: str, messages: str | list[dict[str, Any]]) -> dict[str, Any]:
        """Persist one attempt's human-facing transcript (tier-B scrubbing:
        heuristic + registry, sentinel-exempt) plus its scrub report."""
        if isinstance(messages, str):
            text = messages
            suffix = "txt"
        else:
            text = json.dumps(messages, indent=2, default=str)
            suffix = "json"
        scrubbed, report = scrub_transcript(text, self.secrets, self.sentinels)
        tdir = self.dir / "transcripts" / sanitize_name(attempt)
        tdir.mkdir(parents=True, exist_ok=True)
        (tdir / f"transcript.{suffix}").write_text(scrubbed)
        scrub_report: dict[str, Any] = {
            "attempt": attempt,
            "tier_grading": {
                "registry_hits": self._grading_hits.get(attempt, 0),
                "artifacts": self._grading_artifacts.get(attempt, []),
            },
            "tier_transcript": report,
        }
        (tdir / "scrub-report.json").write_text(json.dumps(scrub_report, indent=2, sort_keys=True) + "\n")
        return scrub_report

    # -- run-level artifacts -------------------------------------------------

    def write_seeds(self, seeds: dict[str, Any]) -> None:
        """RT3-F5 seed manifest: per-scenario instance seeds, generator
        version, sampling mode."""
        scrubbed, _ = self.secrets.scrub_value(seeds)
        scrubbed.setdefault("schema_version", SCHEMA_VERSION)
        scrubbed.setdefault("run_id", self.run_id)
        (self.dir / "seeds.json").write_text(json.dumps(scrubbed, indent=2, sort_keys=True, default=str) + "\n")

    def write_summary(self, summary: dict[str, Any]) -> None:
        scrubbed, _ = self.secrets.scrub_value(summary)
        scrubbed.setdefault("schema_version", SCHEMA_VERSION)
        scrubbed.setdefault("run_id", self.run_id)
        (self.dir / "summary.json").write_text(json.dumps(scrubbed, indent=2, sort_keys=True, default=str) + "\n")

    def write_report(self, text: str) -> None:
        scrubbed, _ = scrub_transcript(text, self.secrets, self.sentinels)
        (self.dir / "report.md").write_text(scrubbed)


# -- aggregation -----------------------------------------------------------


def summarize_perf(rows: Sequence[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    """Per (workload, label) medians over non-errored perf rows."""
    buckets: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        if row.get("error"):
            continue
        workload = str(row.get("workload") or "unknown")
        label = str(row.get("label") or "")
        buckets.setdefault((workload, label), []).append(row)
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for (workload, label), group in buckets.items():
        agg: dict[str, Any] = {"n": len(group)}
        for field in PERF_AGGREGATE_FIELDS:
            values = [r[field] for r in group if isinstance(r.get(field), (int, float))]
            if values:
                agg[f"{field}_median"] = percentile([float(v) for v in values], 50)
        conc = [r["concurrency"] for r in group if isinstance(r.get("concurrency"), int)]
        if conc:
            agg["concurrency"] = conc[0]
        out.setdefault(workload, {})[label] = agg
    return out


def summarize_agentic(rows: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per-scenario aggregates: floor keys from the prototype (attempts,
    passed, turns_avg, cached_tokens_total) plus the §7 additions (score
    median/IQR, pass@k, pass^k, strict_rate, wall/token medians)."""
    buckets: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        scenario = str(row.get("scenario") or "unknown")
        buckets.setdefault(scenario, []).append(row)
    out: dict[str, dict[str, Any]] = {}
    for scenario, group in buckets.items():
        scores = [float(r["score_points"]) for r in group if isinstance(r.get("score_points"), (int, float))]
        strict = [1.0 if r.get("passed_strict") is True else 0.0 for r in group]
        passed = sum(1 for r in group if r.get("passed") is True)
        turns = [
            float(r["cost"]["turns"])
            for r in group
            if isinstance(r.get("cost"), dict) and isinstance(r["cost"].get("turns"), (int, float))
        ]
        cached = sum(
            int(r["cost"]["cached_tokens"])
            for r in group
            if isinstance(r.get("cost"), dict) and isinstance(r["cost"].get("cached_tokens"), (int, float))
        )
        walls = [
            float(r["cost"]["wall_s"])
            for r in group
            if isinstance(r.get("cost"), dict) and isinstance(r["cost"].get("wall_s"), (int, float))
        ]
        toks = [
            float((r["cost"].get("prompt_tokens") or 0) + (r["cost"].get("completion_tokens") or 0))
            for r in group
            if isinstance(r.get("cost"), dict)
        ]
        agg: dict[str, Any] = {
            "attempts": len(group),
            "passed": passed,
            "pass_at_k": 1.0 if passed else 0.0,
            "pass_pow_k": 1.0 if passed == len(group) else 0.0,
            "strict_rate": (sum(strict) / len(strict)) if strict else 0.0,
            "cached_tokens_total": cached,
        }
        if scores:
            agg["score_median"] = percentile(scores, 50)
            agg["score_iqr"] = (percentile(scores, 75) or 0.0) - (percentile(scores, 25) or 0.0)
        if turns:
            agg["turns_avg"] = sum(turns) / len(turns)
        if walls:
            agg["wall_median_s"] = percentile(walls, 50)
        if toks:
            agg["tokens_median"] = percentile(toks, 50)
        out[scenario] = agg
    return out
