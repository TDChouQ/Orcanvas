"""Periodic structures: read and write the unit cell with the atoms (no periodic calculation).

ORCA is a molecular program; these formats are here so that crystal or slab models from VASP,
Materials Studio or a CIF database can be looked at, cut into clusters by hand, and passed on
with their cell intact.

* VASP ``POSCAR`` / ``CONTCAR`` / ``*.vasp`` (VASP 5 with the element line; Direct or Cartesian;
  selective dynamics read and dropped)
* CIF (cell, ``_atom_site_fract_*`` or ``_atom_site_Cartn_*``, symmetry operations applied);
  written in P1
* Gaussian input ``Tv`` lines (read in :mod:`orcanvas.io.structure_formats`, written here)
* extended XYZ ``Lattice="ax ay az bx by bz cx cy cz"`` in the comment line

The cell is :attr:`orcanvas.core.molecule.Molecule.cell`: a 3×3 array whose rows are the lattice
vectors a, b, c in Å.
"""

from __future__ import annotations

import math
import re
import shlex
from pathlib import Path

import numpy as np

from orcanvas.core.elements import BY_SYMBOL, get_element
from orcanvas.core.molecule import Frame, Molecule

Notes = list[tuple[str, dict]]


class PeriodicFormatError(ValueError):
    """The file is not a valid file of the expected format."""


# ---------------------------------------------------------------------- cell maths
def cell_from_parameters(a: float, b: float, c: float, alpha: float, beta: float, gamma: float) -> np.ndarray:
    """Lattice vectors (rows) from lengths (Å) and angles (degrees): a along x, b in the xy plane."""
    al, be, ga = (math.radians(x) for x in (alpha, beta, gamma))
    va = np.array([a, 0.0, 0.0])
    vb = np.array([b * math.cos(ga), b * math.sin(ga), 0.0])
    cx = c * math.cos(be)
    cy = c * (math.cos(al) - math.cos(be) * math.cos(ga)) / math.sin(ga)
    cz = math.sqrt(max(c * c - cx * cx - cy * cy, 0.0))
    return np.array([va, vb, [cx, cy, cz]])


def cell_parameters(cell: np.ndarray) -> tuple[float, float, float, float, float, float]:
    """(a, b, c, α, β, γ) of a cell (Å, degrees)."""
    a, b, c = (float(np.linalg.norm(v)) for v in cell)

    def ang(u, v):
        return math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(u, v)) / (np.linalg.norm(u) * np.linalg.norm(v))))))

    return a, b, c, ang(cell[1], cell[2]), ang(cell[0], cell[2]), ang(cell[0], cell[1])


def cell_volume(cell: np.ndarray) -> float:
    return abs(float(np.linalg.det(cell)))


def frac_to_cart(frac: np.ndarray, cell: np.ndarray) -> np.ndarray:
    return np.asarray(frac, float) @ np.asarray(cell, float)


def cart_to_frac(cart: np.ndarray, cell: np.ndarray) -> np.ndarray:
    return np.asarray(cart, float) @ np.linalg.inv(np.asarray(cell, float))


def _element(token: str) -> str:
    m = re.match(r"[A-Za-z]+", token)
    if not m:
        raise PeriodicFormatError(f"cannot read an element from {token!r}")
    letters = m.group(0)
    for cand in (letters[:2], letters[:1]):
        if cand.lower() in BY_SYMBOL:
            return BY_SYMBOL[cand.lower()].symbol
    return get_element(letters).symbol


def _text(path: Path) -> list[str]:
    from orcanvas.io.textenc import read_text

    return read_text(path).splitlines()


# ---------------------------------------------------------------------- VASP
def is_poscar_name(path: str | Path) -> bool:
    name = Path(path).name.upper()
    return name.startswith(("POSCAR", "CONTCAR")) or Path(path).suffix.lower() in (".vasp", ".poscar")


def read_poscar(path: str | Path) -> tuple[list[Frame], Notes]:
    p = Path(path)
    lines = _text(p)
    if len(lines) < 8:
        raise PeriodicFormatError(f"{p.name}: too short for a POSCAR")
    title = lines[0].strip()
    try:
        scale = [float(x) for x in lines[1].split()]
        lat = np.array([[float(x) for x in lines[k].split()[:3]] for k in (2, 3, 4)])
    except (ValueError, IndexError) as exc:
        raise PeriodicFormatError(f"{p.name}: bad scale or lattice lines") from exc
    # the factor applied to the lattice is applied to Cartesian positions too (VASP's rule)
    if len(scale) == 1 and scale[0] < 0:            # negative: the cell volume
        factor = np.full(3, (-scale[0] / cell_volume(lat)) ** (1.0 / 3.0))
    elif len(scale) == 3:
        factor = np.array(scale)
    else:
        factor = np.full(3, scale[0])
    lat *= factor
    i = 5
    toks = lines[i].split()
    notes: Notes = []
    if toks and not toks[0].lstrip("-").isdigit():  # VASP 5: element names
        species = [_element(t.split("/")[0].split("_")[0]) for t in toks]
        i += 1
    else:                                           # VASP 4: names from the title line, if any
        species = []
    try:
        counts = [int(x) for x in lines[i].split()]
    except ValueError as exc:
        raise PeriodicFormatError(f"{p.name}: bad atom counts line {lines[i]!r}") from exc
    i += 1
    if not species:
        names = title.split()[:len(counts)]
        # only whole element symbols ("Li O"), not words that start like one ("relaxed")
        if len(names) == len(counts) and all(re.fullmatch(r"[A-Z][a-z]?", n) and n.lower() in BY_SYMBOL
                                             for n in names):
            species = [BY_SYMBOL[n.lower()].symbol for n in names]
        if not species:
            raise PeriodicFormatError(f"{p.name}: no element names (VASP 4 file without them in the title)")
    if len(species) != len(counts):
        raise PeriodicFormatError(f"{p.name}: {len(species)} element names but {len(counts)} counts")
    if lines[i].strip()[:1] in ("S", "s"):
        notes.append(("poscar_selective", {"file": p.name}))
        i += 1
    mode = lines[i].strip()[:1].lower()
    i += 1
    n = sum(counts)
    rows = []
    for k in range(n):
        try:
            rows.append([float(x) for x in lines[i + k].split()[:3]])
        except (ValueError, IndexError) as exc:
            raise PeriodicFormatError(f"{p.name}: coordinate line {k + 1} unreadable") from exc
    xyz = np.array(rows)
    if mode in ("c", "k"):                          # Cartesian (scaled like the lattice)
        cart = xyz * factor                          # REVIEW_FABLE_4 S7: also for a volume
    else:
        cart = frac_to_cart(xyz, lat)
    symbols = [sp for sp, c in zip(species, counts) for _ in range(c)]
    mol = Molecule(symbols, cart, cell=lat)
    notes.append(("periodic_loaded", {"file": p.name, **_cell_note(lat)}))
    return [Frame(molecule=mol, comment=title)], notes


def write_poscar(path: str | Path, mol: Molecule, *, title: str = "Written by Orcanvas") -> None:
    cell = _cell_or_box(mol)
    order: list[str] = []
    for s in mol.symbols:
        if s not in order:
            order.append(s)
    idx = [i for sp in order for i, s in enumerate(mol.symbols) if s == sp]
    frac = cart_to_frac(mol.coords[idx], cell)
    out = [title or "Orcanvas", "   1.0"]
    out += [f"  {v[0]:16.10f} {v[1]:16.10f} {v[2]:16.10f}" for v in cell]
    out.append("  " + "  ".join(f"{s:>4s}" for s in order))
    out.append("  " + "  ".join(f"{mol.symbols.count(s):4d}" for s in order))
    out.append("Direct")
    out += [f"  {f[0]:16.10f} {f[1]:16.10f} {f[2]:16.10f}" for f in frac]
    Path(path).write_text("\n".join(out) + "\n", encoding="utf-8")


def _cell_or_box(mol: Molecule) -> np.ndarray:
    """The molecule's cell, or a box 10 Å larger than it (for a molecule written as POSCAR)."""
    if mol.cell is not None:
        return np.asarray(mol.cell, float)
    span = np.ptp(mol.coords, axis=0) if mol.natoms else np.zeros(3)
    return np.diag(span + 10.0)


def _cell_note(cell: np.ndarray) -> dict:
    a, b, c, al, be, ga = cell_parameters(cell)
    return {"a": f"{a:.3f}", "b": f"{b:.3f}", "c": f"{c:.3f}", "alpha": f"{al:.2f}", "beta": f"{be:.2f}",
            "gamma": f"{ga:.2f}"}


# ---------------------------------------------------------------------- CIF
def _cif_number(tok: str) -> float:
    """CIF numbers may carry an uncertainty in brackets: 5.4307(2)."""
    return float(re.sub(r"\(\d+\)$", "", tok))


def _cif_tokens(line: str) -> list[str]:
    try:
        return shlex.split(line, posix=True)
    except ValueError:
        return line.split()


def _symop(expr: str):
    """'x, y+1/2, -z' → (3×3 rotation, translation)."""
    parts = [p.strip().lower().replace(" ", "") for p in expr.strip().strip("'\"").split(",")]
    if len(parts) != 3:
        raise PeriodicFormatError(f"bad symmetry operation {expr!r}")
    rot = np.zeros((3, 3))
    tr = np.zeros(3)
    for r, part in enumerate(parts):
        for sign, term in re.findall(r"([+-]?)([^+-]+)", part):
            s = -1.0 if sign == "-" else 1.0
            if term in ("x", "y", "z"):
                rot[r, "xyz".index(term)] += s
            else:
                m = re.fullmatch(r"(\d+)/(\d+)", term)
                tr[r] += s * (int(m.group(1)) / int(m.group(2)) if m else float(term))
    return rot, tr


def read_cif(path: str | Path) -> tuple[list[Frame], Notes]:
    p = Path(path)
    lines = [ln for ln in _text(p) if not ln.lstrip().startswith("#")]
    values: dict[str, str] = {}
    loops: list[tuple[list[str], list[list[str]]]] = []
    i = 0
    seen_data = False
    while i < len(lines):
        s = lines[i].strip()
        if s.lower().startswith("data_"):
            if seen_data:
                break                               # first data block only
            seen_data = True
            i += 1
            continue
        if s.lower() == "loop_":
            i += 1
            heads: list[str] = []
            while i < len(lines) and lines[i].strip().startswith("_"):
                heads.append(lines[i].strip().split()[0].lower())
                i += 1
            rows: list[list[str]] = []
            buf: list[str] = []
            while i < len(lines):
                t = lines[i].strip()
                if not t or t.startswith("_") or t.lower() == "loop_" or t.lower().startswith("data_"):
                    if not t:
                        i += 1
                        continue
                    break
                if t.startswith(";"):                # multi-line text value: skip it
                    i += 1
                    while i < len(lines) and not lines[i].startswith(";"):
                        i += 1
                    i += 1
                    buf.append("?")
                else:
                    buf += _cif_tokens(t)
                    i += 1
                while len(buf) >= len(heads) and heads:
                    rows.append(buf[:len(heads)])
                    buf = buf[len(heads):]
            loops.append((heads, rows))
            continue
        if s.startswith("_"):
            toks = _cif_tokens(s)
            if len(toks) >= 2:
                values[toks[0].lower()] = toks[1]
            i += 1
            continue
        i += 1
    try:
        cell = cell_from_parameters(*(_cif_number(values[f"_cell_{k}"]) for k in (
            "length_a", "length_b", "length_c", "angle_alpha", "angle_beta", "angle_gamma")))
    except KeyError as exc:
        raise PeriodicFormatError(f"{p.name}: the cell is not given ({exc.args[0]})") from exc
    ops = [(np.eye(3), np.zeros(3))]
    atoms = None
    for heads, rows in loops:
        h = {name: k for k, name in enumerate(heads)}
        key = next((k for k in ("_symmetry_equiv_pos_as_xyz", "_space_group_symop_operation_xyz") if k in h), None)
        if key is not None and rows:
            ops = [_symop(r[h[key]]) for r in rows]
        if "_atom_site_fract_x" in h or "_atom_site_cartn_x" in h:
            atoms = (h, rows)
    if atoms is None:
        raise PeriodicFormatError(f"{p.name}: no _atom_site loop")
    h, rows = atoms
    frac_mode = "_atom_site_fract_x" in h
    sym_col = h.get("_atom_site_type_symbol", h.get("_atom_site_label"))
    if sym_col is None:
        raise PeriodicFormatError(f"{p.name}: atoms without type symbol or label")
    base = []
    skipped, partial = 0, 0
    occ_col = h.get("_atom_site_occupancy")
    for r in rows:
        el = _element(r[sym_col])
        try:
            if frac_mode:
                f = np.array([_cif_number(r[h[f"_atom_site_fract_{c}"]]) for c in "xyz"])
            else:
                f = cart_to_frac(np.array([_cif_number(r[h[f"_atom_site_cartn_{c}"]]) for c in "xyz"]), cell)
        except ValueError:                       # "?" or "." : position not known (REVIEW_FABLE_4 S8)
            skipped += 1
            continue
        if occ_col is not None:
            try:
                if _cif_number(r[occ_col]) < 0.999:
                    partial += 1
            except ValueError:
                pass
        base.append((el, f))
    if not base:
        raise PeriodicFormatError(f"{p.name}: no atom with a known position")
    symbols, fracs = [], []
    for el, f in base:
        for rot, tr in ops:
            g = (rot @ f + tr) % 1.0
            if any(s == el and _same_site(g, q) for s, q in zip(symbols, fracs)):
                continue
            symbols.append(el)
            fracs.append(g)
    notes: Notes = [("periodic_loaded", {"file": p.name, **_cell_note(cell)})]
    if len(ops) > 1:
        notes.append(("cif_symmetry", {"n": len(ops), "atoms": len(symbols), "unique": len(base)}))
    if skipped:
        notes.append(("cif_no_position", {"n": skipped}))
    if partial:
        notes.append(("cif_disorder", {"n": partial}))
    mol = Molecule(symbols, frac_to_cart(np.array(fracs), cell), cell=cell)
    return [Frame(molecule=mol, comment=values.get("_chemical_formula_sum", p.stem))], notes


def _same_site(a: np.ndarray, b: np.ndarray, tol: float = 1e-3) -> bool:
    d = np.abs(a - b)
    d = np.minimum(d, 1.0 - d)
    return bool(np.all(d < tol))


def write_cif(path: str | Path, mol: Molecule, *, title: str = "orcanvas") -> None:
    cell = _cell_or_box(mol)
    a, b, c, al, be, ga = cell_parameters(cell)
    frac = cart_to_frac(mol.coords, cell)
    name = re.sub(r"\W+", "_", title or "orcanvas")
    out = [f"data_{name}", "_symmetry_space_group_name_H-M   'P 1'", "_symmetry_Int_Tables_number   1",
           f"_cell_length_a   {a:.6f}", f"_cell_length_b   {b:.6f}", f"_cell_length_c   {c:.6f}",
           f"_cell_angle_alpha   {al:.4f}", f"_cell_angle_beta   {be:.4f}", f"_cell_angle_gamma   {ga:.4f}",
           "loop_", "_symmetry_equiv_pos_as_xyz", "  'x, y, z'",
           "loop_", "_atom_site_label", "_atom_site_type_symbol", "_atom_site_fract_x", "_atom_site_fract_y",
           "_atom_site_fract_z"]
    counts: dict[str, int] = {}
    for s, f in zip(mol.symbols, frac):
        counts[s] = counts.get(s, 0) + 1
        out.append(f"  {s}{counts[s]}  {s}  {f[0]:.8f}  {f[1]:.8f}  {f[2]:.8f}")
    Path(path).write_text("\n".join(out) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------- extended XYZ / Gaussian
_LATTICE_RE = re.compile(r'Lattice\s*=\s*"([^"]+)"', re.I)


def lattice_from_comment(comment: str) -> np.ndarray | None:
    m = _LATTICE_RE.search(comment or "")
    if not m:
        return None
    try:
        v = [float(x) for x in m.group(1).split()]
    except ValueError:
        return None
    return np.array(v).reshape(3, 3) if len(v) == 9 else None


def lattice_comment(cell: np.ndarray) -> str:
    return 'Lattice="' + " ".join(f"{x:.8f}" for x in np.asarray(cell, float).ravel()) + '" pbc="T T T"'


def gjf_tv_lines(cell: np.ndarray) -> list[str]:
    return [f" Tv {v[0]:16.8f} {v[1]:16.8f} {v[2]:16.8f}" for v in np.asarray(cell, float)]
