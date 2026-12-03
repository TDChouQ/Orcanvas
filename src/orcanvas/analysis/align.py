"""Superpose structures (Kabsch) and measure how far they differ.

Atoms are matched by their order (the usual case: conformers, the same molecule from different
calculations, the frames of a path). With ``heavy_only`` hydrogens are ignored for the fit
and the RMSD (they are still moved along).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from orcanvas.core.molecule import Molecule


class AlignError(ValueError):
    pass


@dataclass
class Alignment:
    coords: np.ndarray          # the moved structure, all atoms (Å)
    rmsd: float                 # over the atoms used for the fit
    max_dev: float              # largest single-atom deviation (same atoms)
    worst_atom: int


def kabsch(p: np.ndarray, q: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rotation R and centroids (cp, cq) minimising |(p − cp)Rᵀ − (q − cq)| (proper rotation)."""
    cp, cq = p.mean(axis=0), q.mean(axis=0)
    h = (p - cp).T @ (q - cq)
    u, _, vt = np.linalg.svd(h)
    d = np.sign(np.linalg.det(vt.T @ u.T)) or 1.0
    r = vt.T @ np.diag([1.0, 1.0, d]) @ u.T
    return r, cp, cq


def align(mobile: Molecule, reference: Molecule, *, heavy_only: bool = False) -> Alignment:
    """Move ``mobile`` onto ``reference`` (same atoms in the same order)."""
    if mobile.natoms != reference.natoms:
        raise AlignError("natoms")
    if [s.capitalize() for s in mobile.symbols] != [s.capitalize() for s in reference.symbols]:
        raise AlignError("order")
    p = np.asarray(mobile.coords, dtype=np.float64)
    q = np.asarray(reference.coords, dtype=np.float64)
    use = np.array([not (heavy_only and s.upper() == "H") for s in mobile.symbols])
    if use.sum() < 3:
        use[:] = True
    if use.sum() < 2:
        return Alignment(p.copy(), 0.0, 0.0, 0)
    r, cp, cq = kabsch(p[use], q[use])
    moved = (p - cp) @ r.T + cq
    dev = np.linalg.norm(moved[use] - q[use], axis=1)
    idx = np.nonzero(use)[0]
    return Alignment(moved, float(np.sqrt(np.mean(dev ** 2))), float(dev.max()), int(idx[int(np.argmax(dev))]))
