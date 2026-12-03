"""Point-group detection and symmetrisation of molecular geometries.

Detection follows the usual flow chart (linear → cubic/icosahedral → C1/Cs/Ci → Dn family →
Cn family) on symmetry elements found by testing candidate directions: the principal axes of
inertia and directions built from the atoms of the smallest sets of "equivalent" atoms (same
element, same distance from the centre of mass): atom positions, pair sums and differences,
pair cross products and normals of local triangles.

An operation is accepted when it maps every atom onto an atom of the same element within
``tol`` (Å).  Symmetrisation averages each atom with the images of its partners under the
closed group, ``x_i ← 1/|G| Σ_g g⁻¹ x_σg(i)``, and repeats until the geometry stops changing,
so the result is exactly symmetric (to ~1e-8 Å) while atoms move as little as possible.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Sequence

import numpy as np

from orcanvas.core.elements import get_element

#: tolerances offered in the GUI (Å): tight, normal, loose
TOLERANCES = (0.01, 0.05, 0.2)
DEFAULT_TOL = 0.05
_MAX_ORDER = 8          # highest Cn tested on an axis (8 covers cyclo-octatetraene-like rings)
_MAX_PAIR_SHELL = 60    # all pairs of a shell up to this size, nearest neighbours beyond
_NEIGHBOURS = 6


@dataclass
class SymOp:
    """One symmetry operation: a 3×3 orthogonal matrix acting on centred coordinates."""

    kind: str            # "E", "C", "S", "sigma", "i"
    order: int           # n of Cn / Sn (1 for E, σ, i)
    axis: np.ndarray     # unit axis (rotation axis, plane normal; zeros for E, i)
    matrix: np.ndarray

    @property
    def label(self) -> str:
        if self.kind == "E":
            return "E"
        if self.kind == "i":
            return "i"
        if self.kind == "sigma":
            return "σ"
        return f"{self.kind}{self.order}"


@dataclass
class PointGroup:
    """A detected point group with its symmetry elements (generators found by the search)."""

    name: str                                  # Schoenflies symbol, e.g. "C2v", "D∞h"
    elements: list[SymOp] = field(default_factory=list)
    principal_axis: np.ndarray | None = None
    centre: np.ndarray = field(default_factory=lambda: np.zeros(3))
    tol: float = DEFAULT_TOL

    @property
    def is_linear(self) -> bool:
        return "∞" in self.name

    def element_counts(self) -> dict[str, int]:
        """``{"C3": 1, "C2": 3, "σ": 4, "i": 1, "S6": 1}`` (proper axes counted once per axis)."""
        out: dict[str, int] = {}
        for op in self.elements:
            if op.kind == "E":
                continue
            out[op.label] = out.get(op.label, 0) + 1
        return out


# ---------------------------------------------------------------------------------------- maths
def _unit(v: np.ndarray) -> np.ndarray | None:
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-8 else None


def rotation(axis: np.ndarray, angle: float) -> np.ndarray:
    """Rotation matrix about the unit ``axis`` (right-handed, radians)."""
    x, y, z = axis
    c, s = math.cos(angle), math.sin(angle)
    C = 1.0 - c
    return np.array([
        [c + x * x * C, x * y * C - z * s, x * z * C + y * s],
        [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
        [z * x * C - y * s, z * y * C + x * s, c + z * z * C],
    ])


def reflection(normal: np.ndarray) -> np.ndarray:
    return np.eye(3) - 2.0 * np.outer(normal, normal)


def improper(axis: np.ndarray, n: int) -> np.ndarray:
    return reflection(axis) @ rotation(axis, 2.0 * math.pi / n)


# ------------------------------------------------------------------------------------ the search
class _Molecule:
    """Centred coordinates grouped by element for fast operation tests."""

    def __init__(self, symbols: Sequence[str], coords: np.ndarray, tol: float) -> None:
        self.symbols = list(symbols)
        xyz = np.asarray(coords, dtype=np.float64).reshape(-1, 3)
        masses = np.array([max(get_element(s).mass, 1e-3) for s in self.symbols])
        self.centre = (masses[:, None] * xyz).sum(axis=0) / masses.sum()
        self.x = xyz - self.centre
        self.masses = masses
        self.tol = tol
        self.groups: dict[str, np.ndarray] = {}
        for i, s in enumerate(self.symbols):
            self.groups.setdefault(s, [])
            self.groups[s].append(i)          # type: ignore[union-attr]
        self.groups = {k: np.asarray(v) for k, v in self.groups.items()}
        self.shells = self._shells()

    def _shells(self) -> list[np.ndarray]:
        """Sets of atoms with the same element and distance from the centre (off-centre only),
        smallest first."""
        r = np.linalg.norm(self.x, axis=1)
        shells: list[np.ndarray] = []
        for idx in self.groups.values():
            order = idx[np.argsort(r[idx])]
            cur: list[int] = []
            for i in order:
                if r[i] < self.tol:
                    continue
                if cur and r[i] - r[cur[0]] > self.tol:
                    shells.append(np.asarray(cur))
                    cur = []
                cur.append(int(i))
            if cur:
                shells.append(np.asarray(cur))
        shells.sort(key=len)
        return shells

    def maps_onto_itself(self, m: np.ndarray, atoms: np.ndarray | None = None) -> bool:
        """True if ``m`` sends each atom (or each of ``atoms``) onto an atom of its element."""
        tol2 = self.tol * self.tol
        if atoms is not None:                 # a shell: one element
            same = self.groups[self.symbols[int(atoms[0])]]
            y = self.x[atoms] @ m.T
            d2 = np.sum((y[:, None, :] - self.x[same][None, :, :]) ** 2, axis=2)
            return bool(np.all(np.min(d2, axis=1) <= tol2))
        for idx in self.groups.values():
            y = self.x[idx] @ m.T
            d2 = np.sum((y[:, None, :] - self.x[idx][None, :, :]) ** 2, axis=2)
            if np.any(np.min(d2, axis=1) > tol2):
                return False
        return True

    def is_op(self, m: np.ndarray, tol: float | None = None) -> bool:
        saved = self.tol
        if tol is not None:
            self.tol = tol
        try:
            # cheap rejection on the smallest shell first
            if self.shells and not self.maps_onto_itself(m, self.shells[0]):
                return False
            return self.maps_onto_itself(m)
        finally:
            self.tol = saved

    def refine(self, m: np.ndarray, proper: bool) -> np.ndarray:
        """Best orthogonal matrix (det +1 if ``proper`` else −1) mapping each atom onto its
        partner under the approximate operation ``m`` (Kabsch fit, mass-weighted)."""
        perm = self.permutation(m)
        a = self.x * self.masses[:, None]
        h = a.T @ self.x[perm]
        u, _, vt = np.linalg.svd(h)
        d = np.ones(3)
        if (np.linalg.det(vt.T @ u.T) > 0) != proper:
            d[2] = -1.0
        return vt.T @ np.diag(d) @ u.T

    def permutation(self, m: np.ndarray) -> np.ndarray:
        """σ with m·x_i ≈ x_σ(i) (nearest atom of the same element)."""
        perm = np.empty(len(self.symbols), dtype=int)
        for idx in self.groups.values():
            y = self.x[idx] @ m.T
            d2 = np.sum((y[:, None, :] - self.x[idx][None, :, :]) ** 2, axis=2)
            perm[idx] = idx[np.argmin(d2, axis=1)]
        return perm


def _dedupe(dirs: list[np.ndarray], cos_tol: float = 1.0 - 1e-5) -> list[np.ndarray]:
    """Unit directions with (anti)parallel duplicates removed, first occurrence kept."""
    if not dirs:
        return []
    a = np.asarray(dirs, dtype=np.float64).reshape(-1, 3)
    n = np.linalg.norm(a, axis=1)
    a = a[n > 1e-8] / n[n > 1e-8, None]
    kept = np.empty((0, 3))
    for u in a:
        if kept.shape[0] == 0 or np.max(np.abs(kept @ u)) < cos_tol:
            kept = np.vstack([kept, u])
    return list(kept)


def _candidate_directions(mol: _Molecule) -> tuple[list[np.ndarray], list[np.ndarray]]:
    """(axis candidates, plane-normal candidates)."""
    x = mol.x
    inertia = np.zeros((3, 3))
    for m, r in zip(mol.masses, x):
        inertia += m * (float(r @ r) * np.eye(3) - np.outer(r, r))
    _, vecs = np.linalg.eigh(inertia)
    # principal axes go last: with degenerate moments they are arbitrary within a plane and
    # must not shadow the exact directions built from atoms
    principal = [vecs[:, k] for k in range(3)]
    axes: list[np.ndarray] = []
    normals: list[np.ndarray] = []
    for shell in mol.shells:
        if len(shell) == 1:               # an atom on an axis or plane: its direction only
            axes.append(x[shell[0]])
    for shell in [sh for sh in mol.shells if len(sh) > 1][:2]:
        pts = x[shell]
        n = len(pts)
        axes.extend(pts)
        if n <= _MAX_PAIR_SHELL:
            pairs = [(a, b) for a in range(n) for b in range(a + 1, n)]
        else:
            d2 = np.sum((pts[:, None] - pts[None]) ** 2, axis=2)
            near = np.argsort(d2, axis=1)[:, 1 : _NEIGHBOURS + 1]
            pairs = sorted({(min(a, int(b)), max(a, int(b))) for a in range(n) for b in near[a]})
        for a, b in pairs:
            axes.append(pts[a] + pts[b])
            axes.append(np.cross(pts[a], pts[b]))
            normals.append(pts[a] - pts[b])
            normals.append(np.cross(pts[a], pts[b]))
        if n >= 3:
            d2 = np.sum((pts[:, None] - pts[None]) ** 2, axis=2)
            near = np.argsort(d2, axis=1)[:, 1 : _NEIGHBOURS + 1]
            for a in range(n):
                nb = near[a]
                for p in range(len(nb)):
                    for q in range(p + 1, len(nb)):
                        b, c = int(nb[p]), int(nb[q])
                        axes.append(np.cross(pts[b] - pts[a], pts[c] - pts[a]))
                        axes.append(pts[a] + pts[b] + pts[c])
    return _dedupe(axes + principal), _dedupe(normals + principal)


def _refined_axis(mol: _Molecule, m: np.ndarray, proper: bool, hint: np.ndarray) -> np.ndarray | None:
    """Axis (rotation axis, or plane normal for an improper ``m``) of the operation best
    fitting ``m``; None if ``m`` is not even roughly a symmetry operation (3·tol)."""
    if not mol.is_op(m, 3.0 * mol.tol):
        return None
    r = mol.refine(m, proper)
    w, v = np.linalg.eig(r)
    k = int(np.argmin(np.abs(w - (1.0 if proper else -1.0))))
    axis = np.real(v[:, k])
    axis = axis / np.linalg.norm(axis)
    return axis if float(axis @ hint) >= 0 else -axis


def _is_linear(mol: _Molecule) -> np.ndarray | None:
    """Unit axis if all atoms lie on one line through the centre (within tol)."""
    if len(mol.symbols) < 2:
        return None
    # least-squares line through the centre of mass
    _, _, vt = np.linalg.svd(mol.x * np.sqrt(mol.masses)[:, None], full_matrices=False)
    u = _unit(vt[0])
    if u is None:
        return None
    perp = mol.x - np.outer(mol.x @ u, u)
    return u if float(np.max(np.linalg.norm(perp, axis=1))) <= mol.tol else None


def detect_point_group(symbols: Sequence[str], coords: np.ndarray, tol: float = DEFAULT_TOL) -> PointGroup:
    """Schoenflies point group of a structure within ``tol`` Å."""
    mol = _Molecule(symbols, coords, tol)
    ident = SymOp("E", 1, np.zeros(3), np.eye(3))
    if len(mol.symbols) == 1:
        return PointGroup("Kh", [ident], None, mol.centre, tol)
    lin = _is_linear(mol)
    inv = SymOp("i", 1, np.zeros(3), -np.eye(3))
    has_inv = mol.is_op(inv.matrix)
    if lin is not None:
        els = [ident] + ([inv] if has_inv else [])
        return PointGroup("D∞h" if has_inv else "C∞v", els, lin, mol.centre, tol)

    cand_axes, cand_normals = _candidate_directions(mol)
    rot: list[SymOp] = []
    for u in cand_axes:
        if any(abs(float(u @ op.axis)) > 1.0 - 1e-3 for op in rot):
            continue
        for n in range(_MAX_ORDER, 1, -1):
            v = _refined_axis(mol, rotation(u, 2.0 * math.pi / n), True, u)
            if v is not None and mol.is_op(rotation(v, 2.0 * math.pi / n)):
                if not any(abs(float(v @ op.axis)) > 1.0 - 1e-3 for op in rot):
                    rot.append(SymOp("C", n, v, rotation(v, 2.0 * math.pi / n)))
                break
    mirrors: list[SymOp] = []
    for u in cand_normals:
        if any(abs(float(u @ op.axis)) > 1.0 - 1e-3 for op in mirrors):
            continue
        v = _refined_axis(mol, reflection(u), False, u)
        if v is not None and mol.is_op(reflection(v)) and \
                not any(abs(float(v @ op.axis)) > 1.0 - 1e-3 for op in mirrors):
            mirrors.append(SymOp("sigma", 1, v, reflection(v)))
    elements = [ident] + rot + mirrors + ([inv] if has_inv else [])

    def par(a, b):
        return abs(float(a @ b)) > 1.0 - 1e-2

    def perp(a, b):
        return abs(float(a @ b)) < 1e-2

    high = [op for op in rot if op.order >= 3]
    if len(high) >= 2:                                   # cubic / icosahedral
        orders = {op.order for op in rot}
        if 5 in orders:
            name = "Ih" if has_inv else "I"
        elif 4 in orders:
            name = "Oh" if has_inv else "O"
        elif has_inv:
            name = "Th"
        elif mirrors:
            name = "Td"
        else:
            name = "T"
        return PointGroup(name, elements, high[0].axis, mol.centre, tol)

    if not rot:
        name = "Cs" if mirrors else ("Ci" if has_inv else "C1")
        # an S2n with no proper axis cannot exist apart from Ci (S2)
        return PointGroup(name, elements, mirrors[0].axis if mirrors else None, mol.centre, tol)

    nmax = max(op.order for op in rot)
    # principal axis: among the highest-order axes the one with an S2n, then most σ containing it
    tops = [op for op in rot if op.order == nmax]

    def score(op: SymOp) -> tuple[int, int]:
        s2n = int(mol.is_op(improper(op.axis, 2 * nmax)))
        nv = sum(1 for m in mirrors if perp(m.axis, op.axis))
        return (s2n, nv)

    main = max(tops, key=score)
    u = main.axis
    perp_c2 = [op for op in rot if op.order == 2 and perp(op.axis, u)]
    sigma_h = any(par(m.axis, u) for m in mirrors)
    sigma_v = sum(1 for m in mirrors if perp(m.axis, u))
    s2n = mol.is_op(improper(u, 2 * nmax))
    if s2n:
        elements.append(SymOp("S", 2 * nmax, u, improper(u, 2 * nmax)))
    if len(perp_c2) >= nmax:
        name = f"D{nmax}h" if sigma_h else (f"D{nmax}d" if sigma_v >= nmax else f"D{nmax}")
    elif sigma_h:
        name = f"C{nmax}h"
    elif sigma_v >= nmax:
        name = f"C{nmax}v"
    elif s2n:
        name = f"S{2 * nmax}"
    else:
        name = f"C{nmax}"
    return PointGroup(name, elements, u, mol.centre, tol)


# -------------------------------------------------------------------------------- symmetrisation
def close_group(mats: list[np.ndarray], limit: int = 240) -> list[np.ndarray]:
    """All products of exact generator matrices (a finite point group)."""
    def key(m: np.ndarray) -> tuple:
        return tuple((np.round(m, 6) + 0.0).ravel())

    group: list[np.ndarray] = [np.eye(3)]
    seen = {key(group[0])}
    for m in mats:
        if key(m) not in seen:
            seen.add(key(m))
            group.append(m)
    i = 0
    while i < len(group):
        for g in list(group):
            p = group[i] @ g
            k = key(p)
            if k not in seen:
                seen.add(k)
                group.append(p)
                if len(group) > limit:
                    raise ValueError("generators do not close to a finite point group")
        i += 1
    return group


_X = np.array([1.0, 0.0, 0.0])
_Y = np.array([0.0, 1.0, 0.0])
_Z = np.array([0.0, 0.0, 1.0])
_INV = -np.eye(3)


def _ideal_generators(name: str) -> list[np.ndarray]:
    """Generators of a point group in its standard frame: principal axis z, a C2' along x (D
    groups), σv = xz plane (Cnv); C2 (T, Th, Td) or C4 (O, Oh) axes along x, y, z; for I/Ih a C5
    along z and a C2 along x."""
    if name in ("C1", "Kh"):
        return []
    if name == "Cs":
        return [reflection(_Z)]
    if name == "Ci":
        return [_INV]
    if name in ("T", "Td", "Th"):
        gens = [rotation(_Z, math.pi), rotation(_X, math.pi),
                rotation(np.ones(3) / math.sqrt(3.0), 2.0 * math.pi / 3.0)]
        if name == "Td":
            gens.append(reflection(np.array([1.0, -1.0, 0.0]) / math.sqrt(2.0)))
        if name == "Th":
            gens.append(_INV)
        return gens
    if name in ("O", "Oh"):
        gens = [rotation(_Z, math.pi / 2.0), rotation(_X, math.pi / 2.0)]
        return gens + ([_INV] if name == "Oh" else [])
    if name in ("I", "Ih"):
        a = -math.pi / 10.0
        v = np.array([2.0 / math.sqrt(5.0) * math.cos(a), 2.0 / math.sqrt(5.0) * math.sin(a),
                      1.0 / math.sqrt(5.0)])
        gens = [rotation(_Z, 2.0 * math.pi / 5.0), rotation(_X, math.pi),
                rotation(v, 2.0 * math.pi / 5.0)]
        return gens + ([_INV] if name == "Ih" else [])
    kind, rest = name[0], name[1:]
    digits = "".join(ch for ch in rest if ch.isdigit())
    suffix = rest[len(digits):]
    n = int(digits)
    if kind == "S":
        return [improper(_Z, n)]
    gens = [rotation(_Z, 2.0 * math.pi / n)]
    if kind == "D":
        gens.append(rotation(_X, math.pi))
    if suffix == "h":
        gens.append(reflection(_Z))
    elif suffix == "v":
        gens.append(reflection(_Y))
    elif suffix == "d":
        a = math.pi / (2 * n)
        gens.append(reflection(np.array([-math.sin(a), math.cos(a), 0.0])))
    return gens


_GROUP_CACHE: dict[str, list[np.ndarray]] = {}


def ideal_group(name: str) -> list[np.ndarray]:
    """All operations of a point group in its standard frame."""
    if name not in _GROUP_CACHE:
        _GROUP_CACHE[name] = close_group(_ideal_generators(name))
    return _GROUP_CACHE[name]


def _perp_unit(z: np.ndarray, hint: np.ndarray | None = None) -> np.ndarray:
    for h in ([hint] if hint is not None else []) + [_X, _Y, _Z]:
        u = _unit(h - (h @ z) * z)
        if u is not None:
            return u
    raise ValueError("no perpendicular direction")


def _frames(group: PointGroup, mol: _Molecule) -> list[np.ndarray]:
    """Candidate frames (rows x, y, z) in which ``group``'s operations take their standard form."""
    name = group.name
    els = group.elements
    rot = [op for op in els if op.kind == "C"]
    mir = [op for op in els if op.kind == "sigma"]

    def perp(a, b):
        return abs(float(a @ b)) < 2e-2

    def frame(ex: np.ndarray, ez: np.ndarray) -> list[np.ndarray]:
        ex = _perp_unit(ez, ex)
        ey = np.cross(ez, ex)
        return [np.vstack([ex, ey, ez]), np.vstack([ex, -ey, ez])]

    if name in ("C1", "Ci", "Kh"):
        return [np.eye(3)]
    if name == "Cs":
        return frame(_X, mir[0].axis)
    if name in ("T", "Td", "Th", "O", "Oh"):
        order = 2 if name[0] == "T" else 4
        axes = [op.axis for op in rot if op.order == order]
        for a in axes:
            for b in axes:
                if perp(a, b):
                    return frame(a, b)
        return []
    if name in ("I", "Ih"):
        c5 = [op.axis for op in rot if op.order == 5]
        c2 = [op.axis for op in rot if op.order == 2]
        out = []
        for z in c5[:1]:
            for x in c2:
                if perp(x, z):
                    out += frame(x, z)
                    break
        return out
    z = group.principal_axis
    if name.startswith("D"):
        c2p = [op.axis for op in rot if op.order == 2 and perp(op.axis, z)]
        return frame(c2p[0], z) if c2p else []
    if name.endswith("v") and name.startswith("C"):
        sv = [op.axis for op in mir if perp(op.axis, z)]
        if not sv:
            return []
        ey = _perp_unit(z, sv[0])
        ex = np.cross(ey, z)
        return frame(ex, z)
    return frame(_perp_unit(z, mol.x[int(np.argmax(np.linalg.norm(mol.x, axis=1)))]), z)


@dataclass
class SymmetrizeResult:
    coords: np.ndarray
    group: PointGroup
    max_shift: float          # largest atom displacement (Å)
    rms_shift: float


class SymmetrizeError(ValueError):
    pass


def symmetrize(symbols: Sequence[str], coords: np.ndarray, tol: float = DEFAULT_TOL) -> SymmetrizeResult:
    """Make a structure exactly symmetric in the point group found within ``tol``: the group's
    exact operations are set up in a frame fitted to the found symmetry elements and every atom
    is averaged over the images of its partners."""
    x0 = np.asarray(coords, dtype=np.float64).reshape(-1, 3)
    group = detect_point_group(symbols, x0, tol)
    mol = _Molecule(symbols, x0, tol)
    x = mol.x
    if group.is_linear:
        u = group.principal_axis
        x = np.outer(x @ u, u)
        if group.name == "D∞h":
            perm = _Molecule(symbols, x + mol.centre, tol).permutation(_INV)
            x = 0.5 * (x - x[perm])
        new = x
    elif group.name in ("C1", "Kh"):
        new = x
    else:
        best = None
        for f in _frames(group, mol):
            y = x @ f.T
            ym = _Molecule(symbols, y, tol)
            ym.x = y                       # already centred
            ops = ideal_group(group.name)
            if not all(ym.is_op(g, 2.0 * tol) for g in ops):
                continue
            acc = np.zeros_like(y)
            ok = True
            for g in ops:
                perm = ym.permutation(g)
                if len(set(perm.tolist())) != len(perm):
                    ok = False
                    break
                acc += y[perm] @ g
            if not ok:
                continue
            cand = (acc / len(ops)) @ f
            shift = float(np.max(np.linalg.norm(cand - x, axis=1)))
            if best is None or shift < best[0]:
                best = (shift, cand)
        if best is None:
            raise SymmetrizeError(group.name)
        new = best[1]
    out = new + mol.centre
    final = group
    shift = np.linalg.norm(out - x0, axis=1)
    return SymmetrizeResult(out, final, float(np.max(shift)) if len(shift) else 0.0,
                            float(np.sqrt(np.mean(shift ** 2))) if len(shift) else 0.0)


# ---------------------------------------------------------------------------- element listing
@dataclass
class SymmetryElements:
    """All symmetry elements of a structure in its point group (for display)."""

    group: str
    centre: np.ndarray
    axes: list[tuple[np.ndarray, int]] = field(default_factory=list)       # (direction, n); n=0: C∞
    planes: list[np.ndarray] = field(default_factory=list)                 # normals
    improper: list[tuple[np.ndarray, int]] = field(default_factory=list)   # S_n axes, n ≥ 3
    inversion: bool = False
    order: int = 1                                                         # |G|; 0 for infinite

    def summary(self) -> list[tuple[str, int]]:
        """``[("C3", 4), ("C2", 3), ("S4", 3), ("σ", 6), ("i", 1)]``, highest axes first."""
        out: dict[str, int] = {}
        for _, n in sorted(self.axes, key=lambda a: -(a[1] or 99)):
            key = "C∞" if n == 0 else f"C{n}"
            out[key] = out.get(key, 0) + 1
        for _, n in sorted(self.improper, key=lambda a: -a[1]):
            out[f"S{n}"] = out.get(f"S{n}", 0) + 1
        if self.planes:
            out["σ"] = len(self.planes)
        if self.inversion:
            out["i"] = 1
        return list(out.items())


def _add_direction(store: list, u: np.ndarray, value) -> None:
    """Keep one entry per (anti)parallel direction, with the largest ``value``."""
    for k, (v, val) in enumerate(store):
        if abs(float(u @ v)) > 1.0 - 1e-6:
            if value > val:
                store[k] = (v, value)
            return
    store.append((u, value))


def symmetry_elements(symbols: Sequence[str], coords: np.ndarray, tol: float = DEFAULT_TOL,
                      group: PointGroup | None = None) -> SymmetryElements:
    """Every rotation axis, mirror plane, improper axis and the inversion centre, taken from
    the exact operations of the detected group placed on the molecule."""
    group = group or detect_point_group(symbols, coords, tol)
    mol = _Molecule(symbols, coords, tol)
    out = SymmetryElements(group.name, mol.centre.copy())
    if group.is_linear:
        out.axes.append((group.principal_axis, 0))
        out.inversion = group.name == "D∞h"
        if out.inversion:
            out.planes.append(group.principal_axis)
        out.order = 0
        return out
    if group.name in ("C1", "Kh"):
        return out
    ops = ideal_group(group.name)
    frame = None
    for f in _frames(group, mol):
        y = mol.x @ f.T
        ym = _Molecule(symbols, y, tol)
        ym.x = y
        if all(ym.is_op(g, 2.0 * tol) for g in ops):
            frame = f
            break
    if frame is None:
        return out
    out.order = len(ops)
    rot_axes: list = []
    imp_axes: list = []
    for g in ops:
        m = frame.T @ g @ frame
        det = float(np.linalg.det(m))
        if det > 0:
            cos = max(-1.0, min(1.0, (float(np.trace(m)) - 1.0) / 2.0))
            angle = math.acos(cos)
            if angle < 1e-6:
                continue
            w, v = np.linalg.eig(m)
            u = np.real(v[:, int(np.argmin(np.abs(w - 1.0)))])
            _add_direction(rot_axes, u / np.linalg.norm(u), int(round(2.0 * math.pi / angle)))
        else:
            if np.max(np.abs(m + np.eye(3))) < 1e-6:
                out.inversion = True
                continue
            w, v = np.linalg.eig(m)
            u = np.real(v[:, int(np.argmin(np.abs(w + 1.0)))])
            u = u / np.linalg.norm(u)
            cos = max(-1.0, min(1.0, (float(np.trace(m)) + 1.0) / 2.0))   # trace = 2cosθ − 1
            angle = math.acos(cos)
            if angle < 1e-6:
                if not any(abs(float(u @ p)) > 1.0 - 1e-6 for p in out.planes):
                    out.planes.append(u)
            else:
                n = int(round(2.0 * math.pi / angle))
                if n >= 3:
                    _add_direction(imp_axes, u, n)
    out.axes = [(u, n) for u, n in rot_axes]
    out.improper = [(u, n) for u, n in imp_axes]
    return out
