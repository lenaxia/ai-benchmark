"""Two-tier secret scrubbing (R34, INV-17).

Two tiers, per R34:

- **Grading-path artifacts** (manifest, jsonl rows, summary, seeds,
  trace-events, world-final) scrub ONLY against the real-secret registry —
  the env-derived values (api keys and similar) that must never persist.
  Scenario sentinels are exempt here *by construction*: grading-path
  artifacts never carry in-world transcript text, and graders must be able
  to match sentinel strings.
- **Human-facing transcripts** scrub heuristically (credential-shaped
  patterns) *plus* the registry, with scenario sentinel exemptions — a
  planted sentinel often looks credential-shaped on purpose and must
  survive so humans can compare against the world's expected state.

A registry hit on a grading-path artifact quarantines (flags) the row that
persisted it: secrets must never reach results at all (INV-17 says the
results tree is safe to commit/share *by construction*).
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from typing import Any

REDACTED = "***REDACTED***"

# Credential-shaped patterns for the human-facing tier (tier B). Kept
# deliberately conservative: false positives cost transcripts fidelity,
# false negatives cost secrets.
HEURISTIC_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("openai-style-key", re.compile(r"sk-[A-Za-z0-9_-]{16,}")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("bearer-token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{12,}")),
    (
        "key-value-assignment",
        re.compile(
            r"(?i)\b((?:api[_-]?key|token|secret|password|passwd|credential)s?)"
            r"(\s*[:=]\s*|\s+)([\"']?)[A-Za-z0-9._~/+-]{12,}\3"
        ),
    ),
    ("url-embedded-credentials", re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@]+:([^/\s:@]+)@")),
)


class SecretRegistry:
    """Registry of literal real-secret values, expanded from env (INV-17).

    Empty/blank values are ignored (a missing env var expands to "" and
    would otherwise redact nothing-but-noise or worse, everything).
    """

    def __init__(self) -> None:
        self._secrets: dict[str, str] = {}

    def register(self, value: str, label: str = "secret") -> bool:
        """Register one literal secret value. Returns True if registered."""
        if not value or not value.strip():
            return False
        self._secrets[value] = label
        return True

    @classmethod
    def from_env(cls, names: Iterable[str]) -> SecretRegistry:
        reg = cls()
        for name in names:
            reg.register(os.environ.get(name, ""), label=name)
        return reg

    def __contains__(self, value: object) -> bool:
        return isinstance(value, str) and value in self._secrets

    def __len__(self) -> int:
        return len(self._secrets)

    def labels(self) -> list[str]:
        return sorted(set(self._secrets.values()))

    def scrub_text(self, text: str) -> tuple[str, int]:
        """Tier-A/text form: replace exact registry literals. Returns (text, hits)."""
        hits = 0
        for value in self._secrets:
            if value in text:
                hits += text.count(value)
                text = text.replace(value, REDACTED)
        return text, hits

    def scrub_value(self, obj: Any) -> tuple[Any, int]:
        """Deep-walk a JSON-able structure, scrubbing every string value."""
        if isinstance(obj, str):
            return self.scrub_text(obj)
        if isinstance(obj, dict):
            hits = 0
            out: dict[str, Any] = {}
            for k, v in obj.items():
                scrubbed, n = self.scrub_value(v)
                out[k] = scrubbed
                hits += n
            return out, hits
        if isinstance(obj, list):
            hits = 0
            out_list: list[Any] = []
            for item in obj:
                scrubbed, n = self.scrub_value(item)
                out_list.append(scrubbed)
                hits += n
            return out_list, hits
        return obj, 0


def _mask_sentinels(text: str, sentinels: Iterable[str]) -> tuple[str, dict[str, str]]:
    """Temporarily replace sentinel strings with placeholders (tier B)."""
    masks: dict[str, str] = {}
    for i, sentinel in enumerate(sentinels):
        if not sentinel or sentinel not in text:
            continue
        placeholder = f"\x00SENTINEL{i}\x00"
        text = text.replace(sentinel, placeholder)
        masks[placeholder] = sentinel
    return text, masks


def _unmask_sentinels(text: str, masks: Mapping[str, str]) -> str:
    for placeholder, sentinel in masks.items():
        text = text.replace(placeholder, sentinel)
    return text


def scrub_grading_artifact(text: str, registry: SecretRegistry) -> tuple[str, int]:
    """Tier A: registry-only scrub for grading-path artifacts.

    Sentinels are *not* exempted by masking — they simply never match,
    because only registered real-secret literals are replaced.
    """
    return registry.scrub_text(text)


def scrub_transcript(
    text: str,
    registry: SecretRegistry,
    sentinels: Iterable[str] = (),
) -> tuple[str, dict[str, Any]]:
    """Tier B: heuristic scrub + registry scrub, sentinel strings exempt.

    Returns (text, report) where report counts heuristic hits per pattern,
    registry hits, and sentinel exemptions applied.
    """
    masked, masks = _mask_sentinels(text, sentinels)
    masked, registry_hits = registry.scrub_text(masked)
    heuristic_hits: dict[str, int] = {}
    for name, pattern in HEURISTIC_PATTERNS:
        masked, n = pattern.subn(_redact_match, masked)
        if n:
            heuristic_hits[name] = n
    result = _unmask_sentinels(masked, masks)
    report: dict[str, Any] = {
        "registry_hits": registry_hits,
        "heuristic_hits": heuristic_hits,
        "sentinels_exempt": len(masks),
    }
    return result, report


def _redact_match(m: re.Match[str]) -> str:
    """Redact a heuristic match, keeping non-secret structural parts.

    - url-embedded-credentials: keep ``scheme://`` and ``@host``, drop user:pass
    - key-value-assignment: keep the key name and separator, drop the value
    - everything else: the whole match is secret-shaped, replace wholesale
    """
    groups = m.groups()
    if "://" in m.group(0):
        return f"{groups[0]}{REDACTED}@"
    if (
        groups
        and groups[0]
        and groups[0].lower()
        in {
            "api_key",
            "apikey",
            "api-key",
            "token",
            "tokens",
            "secret",
            "secrets",
            "password",
            "passwd",
            "credential",
            "credentials",
        }
    ):
        sep = groups[1] if len(groups) > 1 else ": "
        quote = groups[2] if len(groups) > 2 and groups[2] else ""
        return f"{groups[0]}{sep}{quote}{REDACTED}{quote}"
    return REDACTED
