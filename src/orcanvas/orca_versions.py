"""Which ORCA versions Orcanvas is checked against.

Outputs of ORCA 6 and 7 are both read by text markers, so an output from another version usually
loads too; it gets a note asking to check the numbers when its major version is not listed here.
Inputs are written for the chosen ORCA version through ``orcanvas.inputgen.versions``
(``inputgen/versions.py``).  Adding a version means: rerun ``tests/integration`` with it, add
sample outputs under ``tests/data``, fix what differs, then list it here.
"""

from __future__ import annotations

TESTED_ORCA_MAJOR: tuple[int, ...] = (6, 7)
TESTED_LABEL = "6.0 / 6.1 / 7.0"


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
