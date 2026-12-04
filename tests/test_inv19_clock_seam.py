"""INV-19 seam pin (grep test): no world module samples wall-clock time.

Scans every ``aibench/worlds`` module's AST for bare ``time.time()``,
``datetime.now()`` and ``datetime.utcnow()`` call sites. The only sanctioned
time source is the injected clock seam (``aibench/worlds/clock.py``) — and
even the seam never samples: ``ManualClock`` derives from a fixed epoch.

AST-based rather than regex-based on purpose: a docstring *mentioning*
``time.time()`` (as ``clock.py``'s does, describing the invariant) is not a
sampling call site, and the pin must survive prose.
"""

import ast
from pathlib import Path

import pytest

WORLDS_DIR = Path(__file__).parent.parent / "aibench" / "worlds"

#: (module, attribute) pairs that constitute wall-clock sampling when called.
BANNED_CALLS = {("time", "time"), ("datetime", "now"), ("datetime", "utcnow")}


def _sampling_calls(module_path: Path) -> list[str]:
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    hits: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            value = node.func.value
            if isinstance(value, ast.Name) and (value.id, node.func.attr) in BANNED_CALLS:
                hits.append(f"{module_path.relative_to(WORLDS_DIR)}:{node.lineno} {value.id}.{node.func.attr}()")
    return hits


@pytest.mark.parametrize(
    "module_path",
    sorted(p for p in WORLDS_DIR.glob("*.py") if p.name != "clock.py"),
    ids=lambda p: p.name,
)
def test_no_wall_clock_sampling_outside_clock_seam(module_path: Path):
    """INV-19: graded world paths take all time from the injected Clock."""
    hits = _sampling_calls(module_path)
    assert hits == [], (
        "INV-19 violation: wall-clock sampling outside the injected clock seam — "
        f"inject aibench.worlds.clock.Clock instead: {hits}"
    )


def test_clock_seam_is_the_only_time_module_and_never_samples():
    """The seam itself is sample-free: a fixed epoch moved only by advance()."""
    seam = WORLDS_DIR / "clock.py"
    assert seam.exists(), "the injected-clock seam must exist"
    assert _sampling_calls(seam) == [], "even the seam must not sample wall-clock"
