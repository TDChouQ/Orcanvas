"""Which ORCA versions Orcanvas is checked against.

Outputs are read by text markers, so an output from another version usually loads; it gets a
note asking to check the numbers when its major version is not listed here.  Inputs are written
in ORCA 6 syntax.  Adding a version means: rerun ``tests/integration`` with it, add sample
outputs under ``tests/data``, fix what differs, then list it here.
"""

from __future__ import annotations

TESTED_ORCA_MAJOR: tuple[int, ...] = (6,)
TESTED_LABEL = "6.0 / 6.1"


def major(version: str | None) -> int | None:
    if not version:
        return None
    try:
        return int(str(version).strip().split(".")[0])
    except ValueError:
        return None


def is_tested(version: str | None) -> bool:
    """True for a version in a tested series; False for another one or an unknown version."""
    m = major(version)
    return m is not None and m in TESTED_ORCA_MAJOR
