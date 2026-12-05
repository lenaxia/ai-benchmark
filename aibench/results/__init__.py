"""Versioned results: schema-v1 writers, scrubbing, report builder (R23/R24/R34)."""

from aibench.results.report import (
    MixedSchemaVersionsError,
    MixedSuiteVersionsError,
    ReportError,
    UnlabeledComparativeRowError,
    build_report,
    load_manifest,
    load_rows,
)
from aibench.results.secrets import (
    REDACTED,
    SecretRegistry,
    scrub_grading_artifact,
    scrub_transcript,
)
from aibench.results.writer import (
    SCHEMA_VERSION,
    ResultsWriter,
    build_manifest,
    current_code_hash,
    manifest_provenance_gaps,
    resolve_aibench_version,
    run_id_for,
    summarize_agentic,
    summarize_perf,
    trace_events_hash,
)

__all__ = [
    "REDACTED",
    "SCHEMA_VERSION",
    "MixedSchemaVersionsError",
    "MixedSuiteVersionsError",
    "ReportError",
    "UnlabeledComparativeRowError",
    "ResultsWriter",
    "SecretRegistry",
    "build_manifest",
    "build_report",
    "current_code_hash",
    "load_manifest",
    "load_rows",
    "manifest_provenance_gaps",
    "resolve_aibench_version",
    "run_id_for",
    "scrub_grading_artifact",
    "scrub_transcript",
    "summarize_agentic",
    "summarize_perf",
    "trace_events_hash",
]
