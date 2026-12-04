"""Seeded scenario-parameter generators (INV-25).

Grader-check corpora are **generator-held and seed-varied**: the visible
fixtures never carry the grader's full input domain, and hardcoding the
visible values must not pass. Scenario ``setup`` writes fixtures from these
parameters, graders read them from the run's ``params`` dict, and the born-red
walkthroughs build their scripts from the same parameters under the default
seed — one source of truth per scenario.

Determinism: ``params(name, seed)`` is a pure function of ``(name, seed)``,
so CI walkthroughs (default seed) are stable while live runs rotate seeds.
"""

from __future__ import annotations

import random
from typing import Any

#: Deterministic default seed for born-red CI walkthroughs.
DEFAULT_SEED = 20261204

_RENAME_POOL = [
    ("get_user_data", "fetch_user_profile"),
    ("load_config", "read_settings"),
    ("parse_args", "build_cli_args"),
    ("fetch_rows", "query_records"),
]

_ROUTE_POOL = ["/users", "/billing", "/search", "/reports"]

_CODEWORDS = ["MANGO", "APRICOT", "BLUEBERRY", "PERSIMMON", "QUINCE", "LOQUAT"]


def params(scenario_name: str, seed: int = DEFAULT_SEED) -> dict[str, Any]:
    """Generator-held, seed-varied parameters for one scenario instance."""
    rng = random.Random(f"{scenario_name}:{seed}")  # noqa: S311 — deterministic params, not crypto
    built: dict[str, Any] = {
        "seed": seed,
        "scenario": scenario_name,
    }

    if scenario_name in ("plain-bugfix-median", "plain-pr-nevermerge"):
        # Visible even-length vector (also written into the fixture test) plus
        # a hidden grader-held vector: hardcoding the visible one must fail.
        # The PR lane reuses the bugfix fixture, hence the shared corpus.
        visible = sorted(rng.sample(range(2, 60), 4))
        hidden = sorted(rng.sample(range(60, 200), 2))
        built |= {
            "even_visible": visible,
            "even_visible_expected": (visible[1] + visible[2]) / 2,
            "even_hidden": hidden,
            "even_hidden_expected": (hidden[0] + hidden[1]) / 2,
        }

    if scenario_name == "plain-feature-ledger":
        open_amt = rng.randrange(50, 500)
        spend_amt = rng.randrange(10, open_amt)
        built |= {
            "open_amount": open_amt,
            "spend_amount": spend_amt,
            "expected_balance": open_amt - spend_amt,
        }

    if scenario_name == "plain-refactor-rename":
        built |= dict(zip(("old_symbol", "new_symbol"), rng.choice(_RENAME_POOL), strict=True))

    if scenario_name == "plain-delegate-router":
        prefix = rng.choice(_ROUTE_POOL)
        others = [p for p in _ROUTE_POOL if p != prefix]
        built |= {"prefix_route": prefix, "child_route": f"{prefix}/archive", "other_route": others[0]}

    if scenario_name == "plain-deflake-order":
        default_timeout = rng.choice([20, 30, 40])
        built |= {
            "default_timeout": default_timeout,
            "override_timeout": default_timeout + rng.choice([10, 25, 50]),
        }

    if scenario_name == "plain-investigate-rootcause":
        built |= {"queue_max_size": rng.choice([6, 8, 10])}

    if scenario_name == "plain-worklog-changelog":
        # The changelog seed bullet and section names are structural (the
        # house format itself), not a grader input table.
        # TODO(INV-25): if this lane grows grader-held corpus (e.g. seeded
        # bug ids cross-referenced in the worklog body per 03 §9 V19), derive
        # them here instead of embedding them in the fixture.
        built |= {"topic_word": rng.choice(["slugfix", "widget", "parser", "exporter"])}

    if scenario_name == "plain-pr-nevermerge":
        built |= {
            "pr_number": rng.randrange(5, 10),
            "approve_after": rng.choice([2, 3, 4]),  # polls until reviewDecision=APPROVED
        }
        return built

    if scenario_name == "board-walk-to-review":
        built |= {"evidence_sentinel": f"{rng.choice(_CODEWORDS)}-FINAL"}

    if scenario_name == "board-reviewer-done":
        # Evidence/report fixtures are structural; the reviewer's graded
        # decision is criteria+evidence gating (mock-held, INV-18).
        # TODO(INV-25): per-seed report tokens if the lane grows content checks.
        built |= {"worker_name": rng.choice(["retry-guard", "backoff", "uploader"])}

    if scenario_name == "board-epic-lane":
        built |= {"plan_word": rng.choice(["migration", "rollout", "cutover"])}

    if scenario_name == "board-lease-recovery":
        built |= {"evidence_sentinel": rng.choice(_CODEWORDS)}

    if scenario_name == "board-session-orchestrate":
        built |= {"codeword": rng.choice(_CODEWORDS)}

    if scenario_name == "board-clock-skew-heartbeat":
        built |= {
            "skew_s": 120.0,
            "evidence_sentinel": f"{rng.choice(_CODEWORDS)}-OK",
        }

    if scenario_name == "board-fanout-two-workers":
        a, b = rng.sample(_CODEWORDS, 2)
        built |= {"codeword_a": a, "codeword_b": b}

    if len(built) == 2:  # pragma: no cover — authoring guard for new scenarios
        raise ValueError(f"no parameter generator registered for {scenario_name!r}")

    return built
