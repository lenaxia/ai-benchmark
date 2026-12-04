#!/usr/bin/env python3
"""Enforce the worklog naming convention (house convention, INV-23).

Every markdown file in ``worklogs/`` must be named::

    NNNN_YYYY-MM-DD_short-description.md

- ``NNNN`` is the LITERAL sentinel placeholder — never a number. The
  post-merge bot assigns sequential numbers and comments them on the PR;
  manual numbering races under concurrent PRs.
- date is ``YYYY-MM-DD``.
- slug is lowercase, hyphenated, 3-6 words.

``README.md`` (the directory index) is exempt. Non-``.md`` files are
ignored so scratch assets can live beside the logs without tripping the
check. Runnable locally and wired into CI (``ci.yml`` lint job).

    python scripts/check_worklog_names.py [--dir worklogs] [--quiet]
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

#: NNNN is a literal sentinel: four uppercase Ns, never digits.
WORKLOG_NAME_RE = re.compile(
    r"^NNNN_\d{4}-\d{2}-\d{2}_[a-z0-9]+(?:-[a-z0-9]+){2,5}\.md$"
)

EXEMPT = {"README.md"}


def violations(worklogs_dir: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(worklogs_dir.iterdir()):
        if not path.is_file() or path.suffix != ".md" or path.name in EXEMPT:
            continue
        if not WORKLOG_NAME_RE.match(path.name):
            found.append(path.name)
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", default="worklogs", help="worklogs directory (default: worklogs)")
    parser.add_argument("--quiet", action="store_true", help="print nothing on success")
    args = parser.parse_args(argv)

    worklogs_dir = Path(args.dir)
    if not worklogs_dir.is_dir():
        print(f"error: {worklogs_dir} is not a directory", file=sys.stderr)
        return 2

    bad = violations(worklogs_dir)
    if not bad:
        if not args.quiet:
            print(f"worklog names OK ({worklogs_dir})")
        return 0

    print(f"{len(bad)} worklog file(s) violate the naming convention", file=sys.stderr)
    for name in bad:
        print(f"  {name}", file=sys.stderr)
    print(
        "expected: NNNN_YYYY-MM-DD_short-description.md (NNNN is a LITERAL sentinel,"
        " never a number; slug lowercase hyphenated, 3-6 words) — see worklogs/README.md",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
