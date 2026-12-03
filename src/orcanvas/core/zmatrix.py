"""Internal coordinates (Z-matrix) → Cartesian coordinates.

One row per atom: ``(symbol, bond_ref, r, angle_ref, angle, dihedral_ref, dihedral)`` with
0-based references to earlier atoms (``None`` where not used), lengths in Angstrom and
angles in degrees. The angle is ``atom–bond_ref–angle_ref`` and the dihedral
``atom–bond_ref–angle_ref–dihedral_ref`` (IUPAC sign convention, as in Gaussian and ORCA).

The first atom is placed at the origin, the second on +z and the third in the xz plane
(the same standard placement Gaussian uses); programs reorient anyway.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


class ZMatrixError(ValueError):
    """Raised for an inconsistent Z-matrix (bad reference, collinear frame, ...)."""


@dataclass
class ZRow:
    symbol: str
    bond_ref: int | None = None
    r: float = 0.0
    angle_ref: int | None = None
    angle: float = 0.0
    dihedral_ref: int | None = None
    dihedral: float = 0.0


def _unit(v: np.ndarray, what: str) -> np.ndarray:
    n = float(np.linalg.norm(v))
    if n < 1e-10:
        raise ZMatrixError(f"degenerate reference frame ({what})")
    return v / n


def zmatrix_to_cartesian(rows: list[ZRow]) -> np.ndarray:
    """Convert Z-matrix rows to an ``(n, 3)`` array in Angstrom."""
    n = len(rows)
    xyz = np.zeros((n, 3), dtype=np.float64)
    for i, row in enumerate(rows):
        needed = min(i, 3)
        refs = [row.bond_ref, row.angle_ref, row.dihedral_ref][:needed]
        for ref in refs:
            if ref is None or not 0 <= ref < i:
                raise ZMatrixError(f"atom {i + 1} ({row.symbol}): reference {ref if ref is None else ref + 1} "
                                   f"must be an earlier atom")
        if len(set(refs)) != len(refs):
            raise ZMatrixError(f"atom {i + 1} ({row.symbol}): repeated reference atoms")
        if i >= 1 and row.r <= 0.0:
            raise ZMatrixError(f"atom {i + 1} ({row.symbol}): bond length must be positive")
        if i == 0:
            continue
        if i == 1:
            xyz[1] = xyz[row.bond_ref] + np.array([0.0, 0.0, row.r])
            continue
        th = np.radians(row.angle)
        c, b = xyz[row.bond_ref], xyz[row.angle_ref]
        bc = _unit(c - b, f"atom {i + 1}")
        if i == 2:
            # third atom in the xz plane
            perp = np.cross(bc, np.array([0.0, 1.0, 0.0]))
            if float(np.linalg.norm(perp)) < 1e-8:
                perp = np.cross(bc, np.array([1.0, 0.0, 0.0]))
            m = _unit(np.cross(np.cross(bc, perp), bc), f"atom {i + 1}")
            # choose the in-plane direction with positive x for a familiar picture
            if m[0] < 0:
                m = -m
            xyz[2] = c + row.r * (-np.cos(th) * bc + np.sin(th) * m)
            continue
        a = xyz[row.dihedral_ref]
        nrm = _unit(np.cross(b - a, bc), f"atom {i + 1}: reference atoms are collinear")
        m = np.cross(nrm, bc)
        ph = np.radians(row.dihedral)
        d = np.array([-row.r * np.cos(th), row.r * np.sin(th) * np.cos(ph), row.r * np.sin(th) * np.sin(ph)])
        xyz[i] = c + d[0] * bc + d[1] * m + d[2] * nrm
    return xyz
