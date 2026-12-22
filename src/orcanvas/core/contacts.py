"""Hydrogen bonds and other close contacts between atoms that are not bonded.

* Hydrogen bond D–H···A: D is N, O or F (C, S … hold their H atoms too weakly to be counted without
  looking at the case), A is N, O, F, S, Cl, Br or I; H···A at most 2.5 Å (2.9 Å for the big
  acceptors) and the angle D–H···A at least 120°. IUPAC (2011) asks for more than 110°; 120° leaves
  out most of the accidental ones inside a molecule.
* Close contact: closer than the sum of the van der Waals radii and more than three bonds apart.

These are geometric rules for a picture, not statements about the strength of an interaction.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Sequence

import numpy as np

from orcanvas.core.elements import get_element

DONORS = frozenset({7, 8, 9})
ACCEPTORS = {7: 2.5, 8: 2.5, 9: 2.5, 16: 2.9, 17: 2.9, 35: 2.9, 53: 2.9}
MIN_ANGLE = 120.0
_CHUNK = 1500


@dataclass(frozen=True)
class HydrogenBond:
    donor: int
    hydrogen: int
    acceptor: int
    distance: float      # H···A, Å
    angle: float         # D–H···A, degrees


class ContactFinder:
    """Finds contacts for one molecule; ``bonds`` stay the same while the coordinates move."""

    def __init__(self, symbols: Sequence[str], bonds: Iterable[tuple[int, int, float]]) -> None:
        self.symbols = list(symbols)
        elements = [get_element(s) for s in symbols]
        self.z = np.array([e.number for e in elements], dtype=np.int64)
        self.vdw = np.array([e.vdw_radius for e in elements], dtype=np.float64)
        self.n = len(self.z)
        nb: dict[int, set[int]] = defaultdict(set)
        order: dict[tuple[int, int], float] = {}
        for i, j, o in bonds:
            nb[i].add(j)
            nb[j].add(i)
            order[(i, j)] = order[(j, i)] = o
        self._nb = nb
        # donor of every hydrogen that counts
        pairs = []
        for h in np.nonzero(self.z == 1)[0].tolist():
            full = [k for k in nb[h] if order[(h, k)] >= 1.0 and int(self.z[k]) in DONORS]
            if full:
                pairs.append((full[0], h))
        self._donors = np.array(pairs, dtype=np.int64).reshape(-1, 2)
        # an N with four neighbours (ammonium) has no lone pair left
        self._acceptors = np.array([k for k in range(self.n) if int(self.z[k]) in ACCEPTORS
                                    and not (self.z[k] == 7 and len(nb[k]) >= 4)], dtype=np.int64)
        self._limits = np.array([ACCEPTORS[int(self.z[k])] for k in self._acceptors], dtype=np.float64)
        self._near: np.ndarray | None = None

    def hydrogen_bonds(self, coords: np.ndarray) -> list[HydrogenBond]:
        xyz = np.asarray(coords, dtype=np.float64)
        out: list[HydrogenBond] = []
        if not len(self._donors) or not len(self._acceptors):
            return out
        acc = xyz[self._acceptors]
        for start in range(0, len(self._donors), _CHUNK):
            part = self._donors[start:start + _CHUNK]
            v = acc[None, :, :] - xyz[part[:, 1]][:, None, :]
            d = np.sqrt((v * v).sum(axis=2))
            for r, c in zip(*(ix.tolist() for ix in np.nonzero(d <= self._limits[None, :]))):
                donor, h = (int(k) for k in part[r])
                a = int(self._acceptors[c])
                if a == donor or a in self._nb[h] or a in self._nb[donor]:
                    continue
                u = xyz[donor] - xyz[h]
                cosine = float(u @ v[r, c] / (np.linalg.norm(u) * d[r, c]))
                angle = float(np.degrees(np.arccos(np.clip(cosine, -1.0, 1.0))))
                if angle >= MIN_ANGLE:
                    out.append(HydrogenBond(donor, h, a, float(d[r, c]), angle))
        return out

    def _within_three_bonds(self) -> np.ndarray:
        if self._near is None:
            codes = []
            for i in range(self.n):
                seen = {i}
                shell = {i}
                for _ in range(3):
                    shell = {k for a in shell for k in self._nb[a]} - seen
                    seen |= shell
                codes.extend(i * self.n + j for j in seen if j > i)
            self._near = np.array(sorted(codes), dtype=np.int64)
        return self._near

    def close_contacts(self, coords: np.ndarray, *, skip: Iterable[HydrogenBond] = ()) -> list[tuple[int, int, float]]:
        """(i, j, distance) of pairs nearer than the sum of their van der Waals radii; pairs that
        are close only because of one of the hydrogen bonds in ``skip`` are left out."""
        xyz = np.asarray(coords, dtype=np.float64)
        rows = []
        for start in range(0, self.n, _CHUNK):
            a = np.arange(start, min(self.n, start + _CHUNK))
            d2 = ((xyz[a][:, None, :] - xyz[None, :, :]) ** 2).sum(axis=2)
            lim = self.vdw[a][:, None] + self.vdw[None, :]
            r, c = np.nonzero((d2 < lim * lim) & (a[:, None] < np.arange(self.n)[None, :]))
            rows.append(np.column_stack([a[r], c, np.sqrt(d2[r, c])]))
        found = np.concatenate(rows) if rows else np.zeros((0, 3))
        pair = found[:, :2].astype(np.int64)
        keep = ~np.isin(pair[:, 0] * self.n + pair[:, 1], self._within_three_bonds())
        keep &= (self.z[pair[:, 0]] > 0) & (self.z[pair[:, 1]] > 0)
        known = set()
        for hb in skip:                                 # the atoms next to a hydrogen bond are close because of it
            left = {hb.hydrogen, hb.donor} | self._nb[hb.donor]
            right = {hb.acceptor} | self._nb[hb.acceptor]
            known |= {frozenset((i, j)) for i in left for j in right if i != j}
        return [(int(i), int(j), float(d)) for (i, j), d in zip(pair[keep], found[keep, 2])
                if frozenset((int(i), int(j))) not in known]
