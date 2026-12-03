"""Structure edits (pure numpy, no Qt). Every function returns a new :class:`Molecule`.

Indices are 0-based. Bonds are re-perceived after each edit (bond orders from files are
not kept), so the result is what the 3-D view would draw. Bonds the user set explicitly
(:attr:`Molecule.bond_overrides`, see :func:`set_bond_order`) follow their atoms through
every edit.
"""

from __future__ import annotations

from collections import deque
from typing import Iterable, Sequence

import numpy as np

from orcanvas.builder.groups import GROUPS
from orcanvas.core.elements import covalent_radius, get_element, normalize_symbol
from orcanvas.core.molecule import Molecule


class EditError(ValueError):
    """An edit that cannot be done; ``code`` is stable for translation."""

    def __init__(self, code: str, **params) -> None:
        super().__init__(code)
        self.code = code
        self.params = params


#: usual number of bonds (sum of bond orders) for adding hydrogens
VALENCE = {"H": 1, "B": 3, "C": 4, "N": 3, "O": 2, "F": 1, "Si": 4, "P": 3, "S": 2, "Cl": 1,
           "Ge": 4, "As": 3, "Se": 2, "Br": 1, "Sn": 4, "Sb": 3, "Te": 2, "I": 1, "Al": 3}
#: lone pairs that take a position in the VSEPR geometry
LONE_PAIRS = {"N": 1, "P": 1, "As": 1, "Sb": 1, "O": 2, "S": 2, "Se": 2, "Te": 2,
              "F": 3, "Cl": 3, "Br": 3, "I": 3}
#: X–H bond lengths (Angstrom)
XH_LENGTH = {"H": 0.74, "B": 1.19, "C": 1.09, "N": 1.01, "O": 0.96, "F": 0.92, "Si": 1.48,
             "P": 1.42, "S": 1.34, "Cl": 1.27, "Ge": 1.53, "As": 1.52, "Se": 1.46, "Br": 1.41, "I": 1.61}

_TETRA = np.degrees(np.arccos(-1.0 / 3.0))  # 109.47


def _fresh(symbols: Sequence[str], coords: np.ndarray, like: Molecule,
           old_to_new: dict[int, int] | None = None) -> Molecule:
    """New molecule with ``like``'s charge, multiplicity, user-set bonds and periodic cell.
    ``old_to_new`` maps atom indices of ``like`` to the new ones (default: unchanged, for edits
    that keep every atom where it is and only append)."""
    out = Molecule(list(symbols), np.asarray(coords, dtype=np.float64).reshape(-1, 3),
                   charge=like.charge, multiplicity=like.multiplicity,
                   cell=None if like.cell is None else np.array(like.cell, dtype=np.float64))
    for (i, j), o in like.bond_overrides.items():
        a, b = (old_to_new.get(i), old_to_new.get(j)) if old_to_new is not None else (i, j)
        if a is not None and b is not None and a < out.natoms and b < out.natoms:
            out.bond_overrides[(min(a, b), max(a, b))] = o
    return out


def _neighbors(mol: Molecule) -> list[list[int]]:
    nb: list[list[int]] = [[] for _ in range(mol.natoms)]
    for i, j, order in mol.copy().ensure_bonds() if mol.bonds is None else mol.bonds:
        if order < 1.0:  # partial (TS-like) contacts do not count for valence
            continue
        nb[i].append(j)
        nb[j].append(i)
    return nb


def _unit(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else v


def _perp(a: np.ndarray, hint: np.ndarray | None = None) -> np.ndarray:
    """A unit vector perpendicular to ``a`` (the part of ``hint`` perpendicular to it, if usable)."""
    if hint is not None:
        p = hint - (hint @ a) * a
        if float(np.linalg.norm(p)) > 1e-3:
            return _unit(p)
    trial = np.array([1.0, 0.0, 0.0]) if abs(a[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    return _unit(np.cross(a, trial))


def _rotate(v: np.ndarray, axis: np.ndarray, deg: float) -> np.ndarray:
    """Rodrigues rotation of vectors ``v`` (n×3 or 3) about unit ``axis``."""
    t = np.radians(deg)
    k = _unit(axis)
    v = np.asarray(v, dtype=np.float64)
    return v * np.cos(t) + np.cross(k, v) * np.sin(t) + np.outer(v @ k, k).reshape(v.shape) * (1 - np.cos(t))


def free_directions(neighbor_dirs: Sequence[np.ndarray], steric: int, hint: np.ndarray | None = None) -> list[np.ndarray]:
    """Unit vectors for the empty positions of an ideal VSEPR shape around an atom.

    ``neighbor_dirs``: unit vectors to the existing neighbours; ``steric``: total positions
    (4 tetrahedral, 3 trigonal, 2 linear, 1). ``hint`` orients the new positions when only
    one neighbour exists (a vector from that neighbour to one of *its* neighbours).
    """
    d = [_unit(np.asarray(x, dtype=np.float64)) for x in neighbor_dirs]
    k = len(d)
    if k >= steric:
        return []
    if steric == 1:
        return [np.array([1.0, 0.0, 0.0])]
    if steric == 2:
        return [-d[0]] if k == 1 else [np.array([1.0, 0.0, 0.0]), np.array([-1.0, 0.0, 0.0])]
    if steric == 3:
        if k == 0:
            return [np.array([np.cos(a), np.sin(a), 0.0]) for a in np.radians([0, 120, 240])]
        if k == 1:
            a = d[0]
            p = _perp(a, hint)  # in the plane of the neighbour's neighbours (conjugation)
            return [_unit(-0.5 * a + s * np.sqrt(0.75) * p) for s in (1.0, -1.0)]
        return [_unit(-(d[0] + d[1]))]
    # tetrahedral
    if k == 0:
        return [_unit(np.array(v, dtype=np.float64)) for v in ((1, 1, 1), (1, -1, -1), (-1, 1, -1), (-1, -1, 1))]
    if k == 1:
        a = d[0]
        p = -_perp(a, hint)  # staggered against the neighbour's substituents
        c, s = np.cos(np.radians(_TETRA)), np.sin(np.radians(_TETRA))
        return [_unit(c * a + s * _rotate(p, a, ang)) for ang in (0.0, 120.0, 240.0)]
    if k == 2:
        m = _unit(-(d[0] + d[1]))
        n = _unit(np.cross(d[0], d[1]))
        if float(np.linalg.norm(n)) < 1e-6:
            n = _perp(d[0])
        half = np.radians(_TETRA / 2.0)
        return [_unit(np.cos(half) * m + s * np.sin(half) * n) for s in (1.0, -1.0)]
    return [_unit(-(d[0] + d[1] + d[2]))]


def _bond_order_guess(sym_a: str, sym_b: str, dist: float) -> int:
    """1, 2 or 3 from how short the bond is relative to single-bond radii (C, N, O, S, P only)."""
    if sym_a not in ("C", "N", "O", "S", "P") or sym_b not in ("C", "N", "O", "S", "P"):
        return 1
    ratio = dist / (covalent_radius(sym_a) + covalent_radius(sym_b))
    if ratio < 0.83:
        return 3
    if ratio < 0.895:  # C=C 0.88, C=O 0.85; aromatic C–C (0.91) counts as single here
        return 2
    return 1


def _missing_hydrogens(mol: Molecule, i: int, nb: list[list[int]]) -> tuple[int, int]:
    """(number of H to add, steric number) for atom ``i``."""
    sym = normalize_symbol(mol.symbols[i])
    val = VALENCE.get(sym)
    if val is None:
        return 0, 0
    ov = mol.bond_overrides
    user = {j: ov[(min(i, j), max(i, j))] for j in nb[i] if (min(i, j), max(i, j)) in ov}
    if user:
        # the user set some bonds of this atom: take the others from the full bond-order
        # assignment (consistent with what is drawn), not from the quick length guess
        assigned = {(a, b): o for a, b, o in mol.copy().ensure_bonds()}
        orders = [user.get(j, assigned.get((min(i, j), max(i, j)), 1.0)) for j in nb[i]]
    else:
        orders = [_bond_order_guess(sym, normalize_symbol(mol.symbols[j]), mol.distance(i, j)) for j in nb[i]]
    if user:
        pass  # the user said what the bonds are: no guessing from the geometry
    elif sym == "C" and len(nb[i]) == 2 and max(orders, default=1) == 1:
        ang = mol.angle(nb[i][0], i, nb[i][1])
        if ang > 165:
            orders = [2, 2] if all(normalize_symbol(mol.symbols[j]) == "C" for j in nb[i]) else [3, 1]
        elif ang > 116 or (ang > 100 and any(
                mol.distance(i, j) / (covalent_radius("C") + covalent_radius(normalize_symbol(mol.symbols[j]))) < 0.93
                for j in nb[i])):
            orders = [2, 1]  # sp2 carbon (aromatic ring, also five-membered) without a clear double bond
    if not user and sym == "N" and len(nb[i]) == 2 and max(orders, default=1) == 1:
        ang = mol.angle(nb[i][0], i, nb[i][1])
        if ang > 112 and all(mol.distance(i, j) < 1.38 for j in nb[i]):
            orders = [2, 1]  # pyridine-type nitrogen: no H
    if not user and sym == "C" and len(nb[i]) == 3 and max(orders) == 1:
        a, b, c = nb[i]
        if mol.angle(a, i, b) + mol.angle(b, i, c) + mol.angle(a, i, c) > 350:
            orders = [2, 1, 1]
    missing = max(0, int(round(val - sum(orders))))
    # VSEPR positions: σ bonds (existing + new H) and lone pairs; π bonds take none
    steric = len(nb[i]) + missing + LONE_PAIRS.get(sym, 0)
    return missing, max(1, min(4, steric))


def add_hydrogens(mol: Molecule, atoms: Iterable[int] | None = None) -> tuple[Molecule, list[int]]:
    """Fill open valences with hydrogens. Returns the new molecule and the new H indices."""
    targets = range(mol.natoms) if atoms is None else sorted(set(atoms))
    nb = _neighbors(mol)
    symbols = list(mol.symbols)
    coords = [c for c in mol.coords]
    new: list[int] = []
    for i in targets:
        sym = normalize_symbol(mol.symbols[i])
        if sym == "H":
            continue
        n_h, steric = _missing_hydrogens(mol, i, nb)
        if n_h == 0:
            continue
        dirs_nb = [mol.coords[j] - mol.coords[i] for j in nb[i]]
        hint = None
        if len(nb[i]) == 1:
            j = nb[i][0]
            others = [k for k in nb[j] if k != i]
            if others:
                hint = mol.coords[others[0]] - mol.coords[j]
        free = free_directions(dirs_nb, steric, hint)
        length = XH_LENGTH.get(sym, covalent_radius(sym) + 0.31)
        for v in free[:n_h]:
            symbols.append("H")
            coords.append(mol.coords[i] + length * v)
            new.append(len(symbols) - 1)
    return _fresh(symbols, np.array(coords), mol), new


def set_element(mol: Molecule, atoms: Iterable[int], symbol: str) -> Molecule:
    """Change element; a terminal atom is moved along its bond to a typical bond length."""
    el = get_element(symbol)
    if el.number <= 0:
        raise EditError("bad_element", symbol=symbol)
    atoms = list(atoms)
    nb = _neighbors(mol)
    symbols = list(mol.symbols)
    coords = mol.coords.copy()
    for i in atoms:
        symbols[i] = el.symbol
    for i in atoms:
        if len(nb[i]) != 1:
            continue
        j = nb[i][0]
        other = normalize_symbol(symbols[j])
        if el.symbol == "H":
            length = XH_LENGTH.get(other, covalent_radius(other) + 0.31)
        elif other == "H":
            length = XH_LENGTH.get(el.symbol, covalent_radius(el.symbol) + 0.31)
        else:
            length = covalent_radius(el.symbol) + covalent_radius(other)
        coords[i] = coords[j] + length * _unit(coords[i] - coords[j])
    return _fresh(symbols, coords, mol)


def delete_atoms(mol: Molecule, atoms: Iterable[int]) -> Molecule:
    drop = set(atoms)
    keep = [i for i in range(mol.natoms) if i not in drop]
    if not keep:
        raise EditError("empty")
    return _fresh([mol.symbols[i] for i in keep], mol.coords[keep], mol, {old: new for new, old in enumerate(keep)})


def _side(nb: list[list[int]], start: int, blocked: int) -> set[int]:
    """Atoms reachable from ``start`` without passing through ``blocked``."""
    seen = {start}
    queue = deque([start])
    while queue:
        a = queue.popleft()
        for b in nb[a]:
            if b != blocked and b not in seen:
                seen.add(b)
                queue.append(b)
    return seen


def _moving_part(nb: list[list[int]], fixed: int, end: int, protect: Sequence[int]) -> set[int]:
    """The end-side fragment; in a ring, just ``end`` and its terminal atoms."""
    part = _side(nb, end, fixed)
    if fixed in part or any(p in part for p in protect):
        part = {end} | {k for k in nb[end] if len(nb[k]) == 1 and k != fixed}
    return part


def set_distance(mol: Molecule, i: int, j: int, value: float) -> Molecule:
    if value <= 0.1:
        raise EditError("bad_value")
    nb = _neighbors(mol)
    part = _moving_part(nb, i, j, [])
    u = _unit(mol.coords[j] - mol.coords[i])
    shift = (value - mol.distance(i, j)) * u
    coords = mol.coords.copy()
    idx = sorted(part)
    coords[idx] += shift
    return _fresh(mol.symbols, coords, mol)


def set_angle(mol: Molecule, i: int, j: int, k: int, value: float) -> Molecule:
    if not 0.5 < value < 179.5:
        raise EditError("bad_value")
    nb = _neighbors(mol)
    part = _moving_part(nb, j, k, [i])
    a = mol.coords[i] - mol.coords[j]
    b = mol.coords[k] - mol.coords[j]
    axis = np.cross(a, b)
    if float(np.linalg.norm(axis)) < 1e-6:
        axis = _perp(_unit(a))
    delta = value - mol.angle(i, j, k)
    coords = mol.coords.copy()
    idx = sorted(part)
    coords[idx] = mol.coords[j] + _rotate(coords[idx] - mol.coords[j], axis, delta)
    return _fresh(mol.symbols, coords, mol)


def set_dihedral(mol: Molecule, i: int, j: int, k: int, l: int, value: float) -> Molecule:
    nb = _neighbors(mol)
    part = _moving_part(nb, j, k, [i])
    part.discard(k)  # k is on the axis
    if l not in part:
        part = {l} | {m for m in nb[l] if len(nb[m]) == 1 and m != k}
    delta = value - mol.dihedral(i, j, k, l)
    axis = mol.coords[k] - mol.coords[j]
    coords = mol.coords.copy()
    idx = sorted(part)
    coords[idx] = mol.coords[k] + _rotate(coords[idx] - mol.coords[k], axis, delta)
    return _fresh(mol.symbols, coords, mol)


def _template(group: str) -> tuple[tuple[str, float, float, float], ...]:
    """A substituent template, or a single atom when ``group`` is an element symbol."""
    if group in GROUPS:
        return GROUPS[group]
    el = get_element(group)
    if el.number <= 0:
        raise EditError("bad_group", group=group)
    return ((el.symbol, 0.0, 0.0, 0.0),)


def _place_group(mol: Molecule, parent: int, direction: np.ndarray, group: str,
                 skip: Sequence[int] = ()) -> tuple[list[str], np.ndarray]:
    tmpl = _template(group)
    syms = [t[0] for t in tmpl]
    local = np.array([t[1:] for t in tmpl], dtype=np.float64)
    u = _unit(direction)
    d = covalent_radius(normalize_symbol(mol.symbols[parent])) + covalent_radius(syms[0])
    if syms[0] == "H":
        d = XH_LENGTH.get(normalize_symbol(mol.symbols[parent]), d)
    # rotation taking +z to u
    z = np.array([0.0, 0.0, 1.0])
    v = np.cross(z, u)
    s, c = float(np.linalg.norm(v)), float(z @ u)
    if s < 1e-9:
        rot = np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
    else:
        vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
        rot = np.eye(3) + vx + vx @ vx * ((1 - c) / s ** 2)
    base = local @ rot.T
    anchor = mol.coords[parent] + d * u
    others = np.array([mol.coords[m] for m in range(mol.natoms) if m != parent and m not in skip]).reshape(-1, 3)
    best, best_score = None, -1.0
    for ang in range(0, 360, 15):
        pts = anchor + _rotate(base, u, float(ang))
        score = float(np.min(np.linalg.norm(pts[:, None] - others[None], axis=-1))) if len(others) else 1e9
        if score > best_score + 1e-6:
            best, best_score = pts, score
    return syms, best


def substitute(mol: Molecule, atom: int, group: str) -> tuple[Molecule, list[int]]:
    """Replace terminal ``atom`` (e.g. an H) with ``group``; on a non-terminal atom, attach
    the group to it in a free direction instead. Returns the molecule and the new atoms."""
    _template(group)  # raises for an unknown name
    nb = _neighbors(mol)
    if len(nb[atom]) == 1:
        parent = nb[atom][0]
        direction = mol.coords[atom] - mol.coords[parent]
        syms, pts = _place_group(mol, parent, direction, group, skip=[atom])
        base = delete_atoms(mol, [atom]) if mol.natoms > 1 else None
        symbols = list(base.symbols) + syms
        coords = np.vstack([base.coords, pts])
        start = base.natoms
        out = _fresh(symbols, coords, base)  # base already has the user's bonds renumbered
        return out, list(range(start, out.natoms))
    else:
        dirs_nb = [mol.coords[j] - mol.coords[atom] for j in nb[atom]]
        n_h, steric = _missing_hydrogens(mol, atom, nb)
        free = free_directions(dirs_nb, max(steric, len(dirs_nb) + 1))
        direction = free[0] if free else -np.sum([_unit(v) for v in dirs_nb], axis=0)
        if float(np.linalg.norm(direction)) < 1e-6:
            direction = np.array([1.0, 0.0, 0.0])
        syms, pts = _place_group(mol, atom, direction, group)
        symbols = list(mol.symbols) + syms
        coords = np.vstack([mol.coords, pts])
        start = mol.natoms
    out = _fresh(symbols, coords, mol)
    return out, list(range(start, out.natoms))


def place_fragment(mol: Molecule | None, target: int | None, point, kind: str, value: str
                   ) -> tuple[Molecule, list[int]]:
    """Click-to-build: put an element (``kind="element"``, hydrogens added to it) or a group
    (``kind="group"``) on atom ``target`` — replacing it when it is terminal — or, with
    ``target=None``, as a new separate fragment whose first atom sits at ``point`` (Å).
    """
    if kind not in ("element", "group"):
        raise ValueError(kind)
    if kind == "element":
        el = get_element(value)
        if el.number <= 0:
            raise EditError("bad_element", symbol=value)
        value = el.symbol
    if target is not None:
        if mol is None:
            raise EditError("empty")
        nb = _neighbors(mol)
        if len(nb[target]) > 1 and _missing_hydrogens(mol, target, nb)[0] == 0:
            raise EditError("saturated", atom=f"{mol.symbols[target]}{target}")
        out, new = substitute(mol, target, value)
        if kind == "element" and value != "H":
            out, hs = add_hydrogens(out, [new[0]])
            new = new + hs
        return out, new
    tmpl = _template(value)
    syms = [t[0] for t in tmpl]
    local = np.array([t[1:] for t in tmpl], dtype=np.float64)
    pts = np.asarray(point, dtype=np.float64).reshape(3) + local
    base_syms = list(mol.symbols) if mol is not None else []
    base_xyz = mol.coords if mol is not None else np.zeros((0, 3))
    pts = _clear_of(pts, base_xyz)
    start = len(base_syms)
    like = mol if mol is not None else Molecule(["H"], [[0.0, 0.0, 0.0]])
    out = _fresh(base_syms + syms, np.vstack([base_xyz, pts]), like)
    out, hs = add_hydrogens(out, [start])   # the open valence of the fragment's first atom
    return out, list(range(start, start + len(syms))) + hs


#: a new separate fragment keeps at least this distance (Å) from the existing atoms, so it is
#: neither bonded to them nor overlapping (its hydrogens still need ~1.1 Å around it)
FRAGMENT_CLEARANCE = 3.0


def _clear_of(pts: np.ndarray, others: np.ndarray, clearance: float = FRAGMENT_CLEARANCE
              ) -> np.ndarray:
    """Shift ``pts`` rigidly away from the centre of ``others`` until it is ``clearance`` away."""
    if len(others) == 0:
        return pts

    def gap(p):
        return float(np.min(np.linalg.norm(p[:, None, :] - others[None, :, :], axis=2)))

    if gap(pts) >= clearance:
        return pts
    direction = pts[0] - others.mean(axis=0)
    norm = float(np.linalg.norm(direction))
    direction = direction / norm if norm > 1e-6 else np.array([1.0, 0.0, 0.0])
    shifted = pts
    for _ in range(400):
        shifted = shifted + 0.25 * direction
        if gap(shifted) >= clearance:
            break
    return shifted


def typical_length(sym_a: str, sym_b: str, order: float) -> float | None:
    """Typical bond length (Å) for the order, from Pyykkö's radii; None when unknown."""
    from orcanvas.core.bond_orders import _R

    a, b = normalize_symbol(sym_a), normalize_symbol(sym_b)
    if "H" in (a, b):
        other = b if a == "H" else a
        return XH_LENGTH.get(other) if order == 1 else None
    if order == 1:
        return covalent_radius(a) + covalent_radius(b)
    ra, rb = _R.get(a), _R.get(b)
    if ra is None or rb is None:
        return None
    if abs(order - 1.5) < 0.01:
        return 0.5 * (ra[0] + rb[0] + ra[1] + rb[1])
    k = 1 if order < 2.5 else 2
    return ra[k] + rb[k]


def _in_ring(nb: list[list[int]], i: int, j: int) -> bool:
    """Is bond i–j part of a ring (j reachable from i without it)?"""
    seen, queue = {i}, deque([i])
    while queue:
        a = queue.popleft()
        for b in nb[a]:
            if (a, b) in ((i, j), (j, i)) or b in seen:
                continue
            if b == j:
                return True
            seen.add(b)
            queue.append(b)
    return False


def set_bond_order(mol: Molecule, i: int, j: int, order: float, *, adjust_length: bool = True,
                   adjust_hydrogens: bool = True) -> tuple[Molecule, list[int]]:
    """Set the bond between atoms ``i`` and ``j`` to ``order`` (0 = no bond, 1, 1.5 aromatic,
    2, 3), like GaussView's Modify Bond.

    ``adjust_length``: an existing bond outside a ring is set to the typical length of the new
    order (the smaller side moves). ``adjust_hydrogens``: hydrogens on ``i`` and ``j`` are
    removed or added so both keep their usual valence. Returns the molecule and the new
    indices of ``i`` and ``j``.
    """
    if i == j or not (0 <= i < mol.natoms and 0 <= j < mol.natoms):
        raise EditError("bad_value")
    if order not in (0, 1, 1.5, 2, 3):
        raise EditError("bad_value")
    i, j = min(i, j), max(i, j)
    nb_before = _neighbors(mol)
    was_bonded = j in nb_before[i]
    out = mol.copy()
    out.bonds = None
    out.bond_overrides[(i, j)] = float(order)
    if order > 0 and adjust_length and was_bonded and not _in_ring(nb_before, i, j):
        target = typical_length(mol.symbols[i], mol.symbols[j], order)
        if target is not None and abs(target - mol.distance(i, j)) > 0.02:
            out = set_distance(out, i, j, target)
    if not adjust_hydrogens:
        return out, [i, j]
    # hydrogens: too many → remove (farthest first); too few → add
    bonds = out.copy().ensure_bonds()
    total = {i: 0.0, j: 0.0}
    hs: dict[int, list[int]] = {i: [], j: []}
    for a, b, o in bonds:
        if o < 1.0:
            continue
        for x, y in ((a, b), (b, a)):
            if x in total:
                total[x] += o
                if normalize_symbol(out.symbols[y]) == "H" and y not in (i, j):
                    hs[x].append(y)
    drop: list[int] = []
    short: list[int] = []
    for x in (i, j):
        val = VALENCE.get(normalize_symbol(out.symbols[x]))
        if val is None or normalize_symbol(out.symbols[x]) == "H":
            continue
        excess = int(round(total[x] - val))
        if excess > 0:
            far = sorted(hs[x], key=lambda h: -out.distance(x, h))
            drop += far[:excess]
        elif excess < 0:
            short.append(x)
    if drop:
        keep = [k for k in range(out.natoms) if k not in set(drop)]
        remap = {old: new for new, old in enumerate(keep)}
        out = delete_atoms(out, drop)
        i, j = remap[i], remap[j]
        short = [remap[x] for x in short]
    if short:
        out, _ = add_hydrogens(out, short)
    return out, [i, j]


class EditHistory:
    """Undo/redo stack of molecule snapshots."""

    def __init__(self, limit: int = 200) -> None:
        self._undo: list[Molecule] = []
        self._redo: list[Molecule] = []
        self._limit = limit

    def push(self, before: Molecule) -> None:
        self._undo.append(before.copy())
        del self._undo[:-self._limit]
        self._redo.clear()

    def undo(self, current: Molecule) -> Molecule | None:
        if not self._undo:
            return None
        self._redo.append(current.copy())
        return self._undo.pop()

    def redo(self, current: Molecule) -> Molecule | None:
        if not self._redo:
            return None
        self._undo.append(current.copy())
        return self._redo.pop()

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()


# ---------------------------------------------------------------------------- moving parts
def fragment_of(mol: Molecule, atom: int) -> list[int]:
    """The atoms connected to ``atom`` through full bonds (its molecule in a complex)."""
    if not 0 <= atom < mol.natoms:
        raise EditError("bad_atom", atom=atom)
    nb = _neighbors(mol)
    seen = {atom}
    stack = [atom]
    while stack:
        for j in nb[stack.pop()]:
            if j not in seen:
                seen.add(j)
                stack.append(j)
    return sorted(seen)


def _check_indices(mol: Molecule, indices: Sequence[int]) -> list[int]:
    idx = sorted({int(i) for i in indices})
    if not idx:
        raise EditError("nothing_selected")
    if idx[0] < 0 or idx[-1] >= mol.natoms:
        raise EditError("bad_atom", atom=idx[-1])
    return idx


def move_atoms(mol: Molecule, indices: Sequence[int], shift: Sequence[float]) -> Molecule:
    """``mol`` with the atoms ``indices`` shifted by ``shift`` (Å). Bonds are perceived again
    for the new geometry; bond orders the user set are kept."""
    idx = _check_indices(mol, indices)
    coords = np.asarray(mol.coords, float).copy()
    coords[idx] += np.asarray(shift, float).reshape(3)
    return _fresh(mol.symbols, coords, mol)


def rotation_matrix(axis: Sequence[float], angle_deg: float) -> np.ndarray:
    """Right-handed rotation by ``angle_deg`` about ``axis`` (Rodrigues)."""
    a = _unit(np.asarray(axis, float))
    t = np.radians(float(angle_deg))
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + np.sin(t) * k + (1 - np.cos(t)) * (k @ k)


def rotate_atoms(mol: Molecule, indices: Sequence[int], rotation: np.ndarray,
                 center: Sequence[float] | None = None) -> Molecule:
    """``mol`` with the atoms ``indices`` turned by the 3×3 ``rotation`` about ``center``
    (default: their centroid)."""
    idx = _check_indices(mol, indices)
    coords = np.asarray(mol.coords, float).copy()
    c = coords[idx].mean(axis=0) if center is None else np.asarray(center, float)
    coords[idx] = (coords[idx] - c) @ np.asarray(rotation, float).T + c
    return _fresh(mol.symbols, coords, mol)


def with_coordinates(mol: Molecule, coords: np.ndarray) -> Molecule:
    """``mol`` at new coordinates (same atoms); bonds perceived again, user bond orders kept."""
    arr = np.asarray(coords, float).reshape(-1, 3)
    if arr.shape[0] != mol.natoms:
        raise EditError("bad_value")
    return _fresh(mol.symbols, arr, mol)

