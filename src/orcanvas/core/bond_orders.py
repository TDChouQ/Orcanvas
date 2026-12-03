"""Bond orders (1, 2, 3, aromatic 1.5) from geometry, for display and for writing MOL/SDF.

Method: each bond's length is compared with Pyykkö's single-, double- and triple-bond
covalent radii (Pyykkö & Atsumi, Chem. Eur. J. 2009, 15, 186 and 12770; values rounded to
0.01 Å), giving a length-based estimate of the order. Multiple bonds are then handed out in
order of that estimate, shortest bond first, as long as both atoms still have free valence.
Six-membered rings whose six bonds are all in between single and double length (benzene,
pyridine, …) are marked aromatic (1.5).

Charges are not known from geometry, so resonance structures come out as one Kekulé form
(a carboxylate shows one C=O, PO₂F₂⁻ one P=O). Metals and partial bonds stay single.

Qt-free.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from orcanvas.core.elements import normalize_symbol

#: Pyykkö single / double / triple covalent radii (Å); elements that form multiple bonds
_R = {
    "B": (0.85, 0.78, 0.73), "C": (0.75, 0.67, 0.60), "N": (0.71, 0.60, 0.54), "O": (0.63, 0.57, 0.53),
    "Si": (1.16, 1.07, 1.02), "P": (1.11, 1.02, 0.94), "S": (1.03, 0.94, 0.95), "Se": (1.16, 1.07, 1.07),
    "As": (1.21, 1.14, 1.06), "Ge": (1.21, 1.11, 1.14), "Te": (1.36, 1.28, 1.21),
}

#: usual valence (sum of bond orders); P, S, Se, Te may expand (see _max_valence)
_VALENCE = {"B": 3, "C": 4, "N": 3, "O": 2, "Si": 4, "P": 3, "S": 2, "Se": 2, "As": 3, "Ge": 4, "Te": 2}
_EXPANDED = {"P": 5, "As": 5, "S": 6, "Se": 6, "Te": 6, "N": 4}

AROMATIC = 1.5


def length_order(sym_a: str, sym_b: str, d: float) -> float:
    """Continuous order estimate from the bond length: 1 at the single-bond length, 2 at the
    double, 3 at the triple, linear in between; 0 when the pair does not form multiple bonds."""
    ra, rb = _R.get(sym_a), _R.get(sym_b)
    if ra is None or rb is None:
        return 0.0
    d1, d2, d3 = ra[0] + rb[0], ra[1] + rb[1], ra[2] + rb[2]
    if d >= d1:
        return 1.0
    if d >= d2:
        return 1.0 + (d1 - d) / max(1e-6, d1 - d2)
    if d3 < d2:
        return min(3.0, 2.0 + (d2 - d) / max(1e-6, d2 - d3))
    return 2.0


def _max_valence(sym: str, n_neighbors: int, terminal_o: int = 0) -> int:
    base = _VALENCE.get(sym, 0)
    if sym == "N":
        # nitro / N-oxide: N with three σ bonds, one to a terminal O, is drawn with one N=O
        return 4 if n_neighbors == 3 and terminal_o else base
    if sym in _EXPANDED and n_neighbors > base:
        # hypervalent P(V), S(VI), …: P with 4 σ bonds may carry one π bond (phosphate, PO₂F₂⁻)
        return _EXPANDED[sym]
    return base


def _six_rings(nb: list[list[int]], candidates: set[int]) -> list[tuple[int, ...]]:
    """Simple 6-membered rings made only of ``candidates`` (depth-limited search)."""
    rings: set[tuple[int, ...]] = set()
    for start in candidates:
        stack = [(start, (start,))]
        while stack:
            atom, path = stack.pop()
            if len(path) == 6:
                if start in nb[atom]:
                    k = path.index(min(path))
                    rot = path[k:] + path[:k]
                    rings.add(min(rot, (rot[0],) + rot[1:][::-1]))
                continue
            for nxt in nb[atom]:
                if nxt in candidates and nxt not in path and nxt > start:
                    stack.append((nxt, path + (nxt,)))
    return sorted(rings)


def assign_bond_orders(symbols: Sequence[str], coords: np.ndarray,
                       bonds: Sequence[tuple[int, int, float]]) -> list[tuple[int, int, float]]:
    """Same bonds with orders 1, 1.5 (aromatic), 2 or 3. Partial bonds (< 1) are kept as they are."""
    syms = [normalize_symbol(s) for s in symbols]
    xyz = np.asarray(coords, dtype=float)
    out = {(i, j): o for i, j, o in bonds}
    full = [(i, j) for (i, j), o in out.items() if o >= 1.0]
    nb: list[list[int]] = [[] for _ in syms]
    for i, j in full:
        nb[i].append(j)
        nb[j].append(i)
    est: dict[tuple[int, int], float] = {}
    for i, j in full:
        e = length_order(syms[i], syms[j], float(np.linalg.norm(xyz[i] - xyz[j])))
        if e > 1.25:
            est[(i, j)] = e
    if not est:
        return sorted((i, j, o) for (i, j), o in out.items())
    # free valence after the σ bonds (hydrogens and every other neighbour count once)
    term_o = [sum(1 for j in nb[k] if syms[j] == "O" and len(nb[j]) == 1) for k in range(len(syms))]
    free = [(_max_valence(s, len(nb[k]), term_o[k]) - len(nb[k])) if s in _VALENCE else 0
            for k, s in enumerate(syms)]
    order = {b: 1 for b in est}
    # shortest (most multiple-bond-like) first; a triple-length bond may take two π bonds
    for b in sorted(est, key=lambda b: -est[b]):
        i, j = b
        want = 2 if est[b] >= 2.5 else 1
        add = min(want, free[i], free[j])
        if add > 0 and est[b] >= 1.45:
            order[b] += add
            free[i] -= add
            free[j] -= add
    # second pass for in-between lengths (aromatic rings, conjugation): still free on both sides
    for b in sorted(est, key=lambda b: -est[b]):
        i, j = b
        if order[b] == 1 and free[i] > 0 and free[j] > 0:
            order[b] = 2
            free[i] -= 1
            free[j] -= 1
    for b, o in order.items():
        out[b] = float(o)
    # aromatic six-membered rings: every ring bond between single and double length
    ring_atoms = {a for (i, j), e in est.items() if e < 1.85 for a in (i, j)}
    for ring in _six_rings(nb, ring_atoms):
        pairs = [tuple(sorted((ring[k], ring[(k + 1) % 6]))) for k in range(6)]
        if all(p in est and 1.25 < est[p] < 1.85 for p in pairs):
            for p in pairs:
                out[p] = AROMATIC
    return sorted((i, j, o) for (i, j), o in out.items())
