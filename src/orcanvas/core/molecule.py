"""Molecular structure and trajectory frame data models."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from orcanvas.core.bonds import perceive_bonds
from orcanvas.core.elements import atomic_mass, normalize_symbol


def apply_overrides(bonds, overrides: dict[tuple[int, int], float], natoms: int) -> list[tuple[int, int, float]]:
    """``bonds`` with user overrides applied (order 0 deletes a bond)."""
    if not overrides:
        return list(bonds)
    out = {(i, j): o for i, j, o in bonds}
    for (i, j), o in overrides.items():
        if not (0 <= i < natoms and 0 <= j < natoms) or i == j:
            continue
        key = (min(i, j), max(i, j))
        if o <= 0:
            out.pop(key, None)
        else:
            out[key] = float(o)
    return sorted((i, j, o) for (i, j), o in out.items())


@dataclass
class Molecule:
    """3D molecular geometry in Angstrom."""

    symbols: list[str]
    coords: np.ndarray
    charge: int = 0
    multiplicity: int = 1
    bonds: list[tuple[int, int, float]] | None = None
    #: bonds set by the user in the builder: ``{(i, j): order}`` with ``i < j``; order 0 removes
    #: a bond the geometry would give, any other order adds or changes one. Applied on top of
    #: the perceived bonds by :meth:`ensure_bonds` and carried through edits.
    bond_overrides: dict[tuple[int, int], float] = field(default_factory=dict)
    #: periodic cell: rows are the lattice vectors a, b, c in Å (None: a molecule)
    cell: np.ndarray | None = None

    def __post_init__(self) -> None:
        self.symbols = list(self.symbols)
        arr = np.asarray(self.coords, dtype=np.float64)
        if arr.size == 0 and len(self.symbols) == 0:
            arr = np.zeros((0, 3), dtype=np.float64)
        if arr.ndim != 2 or arr.shape != (len(self.symbols), 3):
            raise ValueError(
                f"coords must have shape ({len(self.symbols)}, 3), got {arr.shape}"
            )
        self.coords = arr
        if self.bonds is not None:
            self.bonds = [(int(i), int(j), float(o)) for i, j, o in self.bonds]
        if self.cell is not None:
            cell = np.asarray(self.cell, dtype=np.float64)
            if cell.shape != (3, 3):
                raise ValueError(f"cell must be 3x3, got {cell.shape}")
            self.cell = cell

    @property
    def natoms(self) -> int:
        """Number of atoms in the molecule."""
        return len(self.symbols)

    def copy(self) -> Molecule:
        """Return a deep copy of this molecule."""
        return Molecule(
            symbols=list(self.symbols),
            coords=self.coords.copy(),
            charge=self.charge,
            multiplicity=self.multiplicity,
            bonds=list(self.bonds) if self.bonds is not None else None,
            bond_overrides=dict(self.bond_overrides),
            cell=None if self.cell is None else self.cell.copy(),
        )

    def ensure_bonds(self, tolerance: float = 0.45) -> list[tuple[int, int, float]]:
        """Perceive bonds and their orders if ``self.bonds`` is None and return the bond list
        (``(i, j, order)``, ``i < j``; order 1, 1.5 aromatic, 2, 3, or 0.5 for a partial bond)."""
        if self.bonds is None:
            from orcanvas.core.bond_orders import assign_bond_orders

            bonds = perceive_bonds(self.symbols, self.coords, tolerance=tolerance)
            self.bonds = apply_overrides(assign_bond_orders(self.symbols, self.coords, bonds),
                                         self.bond_overrides, self.natoms)
        return self.bonds

    def distance(self, i: int, j: int) -> float:
        """Euclidean distance between atoms ``i`` and ``j`` in Angstrom."""
        vec = self.coords[j] - self.coords[i]
        return float(np.linalg.norm(vec))

    def angle(self, i: int, j: int, k: int) -> float:
        """Bond angle ``i-j-k`` in degrees in ``[0, 180]``."""
        v1 = self.coords[i] - self.coords[j]
        v2 = self.coords[k] - self.coords[j]
        n1 = float(np.linalg.norm(v1))
        n2 = float(np.linalg.norm(v2))
        if n1 == 0.0 or n2 == 0.0:
            raise ValueError("Cannot compute angle with coincident atoms.")
        cos_theta = float(np.dot(v1, v2) / (n1 * n2))
        cos_theta = max(-1.0, min(1.0, cos_theta))
        return float(np.degrees(np.arccos(cos_theta)))

    def dihedral(self, i: int, j: int, k: int, l: int) -> float:
        """Signed IUPAC dihedral (torsion) angle ``i-j-k-l`` in degrees in ``(-180, 180]``.

        Looking along the central bond from ``j`` to ``k``, a clockwise rotation
        that brings bond ``j-i`` onto bond ``k-l`` is positive.
        """
        b1 = self.coords[j] - self.coords[i]
        b2 = self.coords[k] - self.coords[j]
        b3 = self.coords[l] - self.coords[k]

        n_b2 = float(np.linalg.norm(b2))
        if n_b2 == 0.0:
            raise ValueError("Cannot compute dihedral when central atoms j and k coincide.")
        u2 = b2 / n_b2

        n1 = np.cross(b1, b2)
        n2 = np.cross(b2, b3)
        if float(np.linalg.norm(n1)) == 0.0 or float(np.linalg.norm(n2)) == 0.0:
            raise ValueError("Cannot compute dihedral for collinear atom triples.")

        x = float(np.dot(n1, n2))
        y = float(np.dot(u2, np.cross(n1, n2)))
        deg = float(np.degrees(np.arctan2(y, x)))
        if abs(deg + 180.0) < 1e-12:
            deg = 180.0
        return deg

    def center_of_mass(self) -> np.ndarray:
        """Return mass-weighted center of mass in Angstrom.

        Falls back to the unweighted geometric centroid if total mass is zero.
        """
        if self.natoms == 0:
            return np.zeros(3, dtype=np.float64)
        masses = np.array([atomic_mass(s) for s in self.symbols], dtype=np.float64)
        total = float(np.sum(masses))
        if total <= 0.0:
            return np.mean(self.coords, axis=0)
        return np.sum(masses[:, None] * self.coords, axis=0) / total

    def to_xyz_string(self, comment: str = "") -> str:
        """Serialize the molecule to standard XYZ text."""
        lines = [str(self.natoms), comment.replace("\n", " ")]
        for sym, (x, y, z) in zip(self.symbols, self.coords):
            lines.append(f"{sym:<4s} {x:15.8f} {y:15.8f} {z:15.8f}")
        return "\n".join(lines) + "\n"

    def formula(self) -> str:
        """Return the molecular formula in Hill system order.

        If carbon is present: ``C``, then ``H``, then remaining elements
        alphabetically. Otherwise all elements in strict alphabetical order.
        """
        if not self.symbols:
            return ""
        counts = Counter(normalize_symbol(s) for s in self.symbols)
        if "C" in counts:
            ordered = ["C"]
            if "H" in counts:
                ordered.append("H")
            ordered.extend(sorted(el for el in counts if el not in ("C", "H")))
        else:
            ordered = sorted(counts)
        parts = [f"{el}{counts[el] if counts[el] > 1 else ''}" for el in ordered]
        return "".join(parts)


@dataclass
class Frame:
    """Single geometry frame (e.g. from an XYZ trajectory or scan)."""

    molecule: Molecule
    energy: float | None = None
    comment: str = ""
