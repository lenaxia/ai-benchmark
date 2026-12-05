"""Suite manifests (P9): §4 bundles, §7 versioning/rotation/canaries.

- ``bundles`` — the §4-anchored constants (id sets, row counts, archetypes);
- ``manifest`` — :class:`SuiteManifest` loading + validation (INV-13/13a).

A suite manifest pins composition (id → version), the generator seed
policy, data pins with recorded hashes, the ``instance_epoch``, the control
band, and the private-canary secret-store refs. Validation is total: drift
against §4 arithmetic, the registry's live versions, or the pin hashes is
an error list, never a quiet composition change.
"""

from aibench.suites.bundles import (
    ARCHETYPE_OF_ID,
    ARCHETYPES,
    BUNDLE_COUNTS,
    FAMILIES,
    family_of,
)
from aibench.suites.manifest import (
    CANARIES_PER_ARCHETYPE,
    CANARY_REF_RE,
    MAX_PUBLIC_INSTANCE_AGE_MONTHS,
    CanarySlots,
    SuiteManifest,
    SuiteManifestError,
    assert_valid,
    load_suite,
    validate_suite,
)

__all__ = [
    "ARCHETYPES",
    "ARCHETYPE_OF_ID",
    "BUNDLE_COUNTS",
    "CANARIES_PER_ARCHETYPE",
    "CANARY_REF_RE",
    "FAMILIES",
    "MAX_PUBLIC_INSTANCE_AGE_MONTHS",
    "CanarySlots",
    "SuiteManifest",
    "SuiteManifestError",
    "assert_valid",
    "family_of",
    "load_suite",
    "validate_suite",
]
