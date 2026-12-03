"""Readers and writers for common structure formats other than XYZ.

Readers return ``(frames, notes)`` where ``notes`` are ``(code, params)`` pairs for the
document. Supported: Gaussian input (``.gjf``/``.com``, Cartesian or Z-matrix with
variables), MDL Molfile / SD file (V2000 and V3000), Tripos ``.mol2`` and PDB.
Writers: Molfile V2000, PDB, Gaussian input.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Sequence

import numpy as np

from orcanvas.core.elements import BY_SYMBOL, get_element
from orcanvas.core.molecule import Frame, Molecule
from orcanvas.core.zmatrix import ZMatrixError, ZRow, zmatrix_to_cartesian

Notes = list[tuple[str, dict]]


class StructureFormatError(ValueError):
    """The file is not a valid file of the expected format."""


def _read_lines(path: Path) -> list[str]:
    from orcanvas.io.textenc import encoding_of_bytes

    data = path.read_bytes()
    enc = encoding_of_bytes(data[:4096])
    if enc.startswith("utf-16"):                 # saved by Windows PowerShell (REVIEW_FABLE_4 S18)
        return data.decode(enc, errors="replace").lstrip("\ufeff").splitlines()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    return text.splitlines()


def _float(tok: str) -> float:
    return float(tok.replace("D", "E").replace("d", "e"))


def _is_float(tok: str) -> bool:
    try:
        _float(tok)
        return True
    except ValueError:
        return False


def _symbol(token: str) -> str:
    """Element symbol from a label like ``C1``, ``C(Fragment=1)``, ``C-CA--0.1``, ``6``."""
    tok = token.split("(")[0]
    if tok.isdigit():
        return get_element(int(tok)).symbol
    m = re.match(r"[A-Za-z]+", tok)
    if not m:
        raise StructureFormatError(f"cannot read an element from {token!r}")
    letters = m.group(0)
    for cand in (letters[:2], letters[:1]):
        if cand.lower() in BY_SYMBOL:
            return BY_SYMBOL[cand.lower()].symbol
    return get_element(letters).symbol  # dummy (X, Bq, ...) keeps its own label


def _is_dummy(sym: str) -> bool:
    return get_element(sym).number == 0


def _flat(coords: np.ndarray) -> bool:
    return len(coords) > 2 and float(np.ptp(coords[:, 2])) < 1e-4 and float(np.ptp(coords[:, :2])) > 0


# --------------------------------------------------------------------------- Gaussian input
def read_gjf(path: str | Path) -> tuple[list[Frame], Notes]:
    """Gaussian input: link-0 lines, route, title, charge/multiplicity, geometry, variables."""
    p = Path(path)
    lines = [ln.split("!")[0].rstrip() for ln in _read_lines(p)]
    i, n = 0, len(lines)
    while i < n and (not lines[i].strip() or lines[i].lstrip().startswith("%")):
        i += 1
    if i >= n or not lines[i].lstrip().startswith("#"):
        raise StructureFormatError(f"{p.name}: no route line (starting with #) found")
    route = []
    while i < n and lines[i].strip():
        route.append(lines[i].strip())
        i += 1
    route_text = " ".join(route).lower()
    i += 1
    if "allcheck" in route_text or re.search(r"geom\s*=\s*\(?\s*(check|allcheck)", route_text):
        raise StructureFormatError(f"{p.name}: the geometry is read from a checkpoint file (Geom=Check)")
    title = []
    while i < n and lines[i].strip():
        title.append(lines[i].strip())
        i += 1
    i += 1
    while i < n and not lines[i].strip():
        i += 1
    if i >= n:
        raise StructureFormatError(f"{p.name}: missing charge/multiplicity line")
    cm = lines[i].replace(",", " ").split()
    try:
        charge, mult = int(cm[0]), int(cm[1])
    except (IndexError, ValueError) as exc:
        raise StructureFormatError(f"{p.name}: bad charge/multiplicity line {lines[i]!r}") from exc
    i += 1
    geom: list[list[str]] = []
    while i < n and lines[i].strip():
        geom.append(lines[i].replace(",", " ").split())
        i += 1
    tv = [t for t in geom if t and t[0].lower() == "tv"]          # periodic: translation vectors
    geom = [t for t in geom if not (t and t[0].lower() == "tv")]
    if not geom:
        raise StructureFormatError(f"{p.name}: no atoms after the charge/multiplicity line")
    # variables / constants (Z-matrix only)
    variables: dict[str, float] = {}
    i += 1
    while i < n:
        s = lines[i].strip()
        i += 1
        if not s:
            if variables:
                if i < n and lines[i].strip().lower().startswith(("constants", "variables")):
                    continue
                break
            continue
        if s.lower().rstrip(":") in ("variables", "constants"):
            continue
        toks = s.replace("=", " ").replace(",", " ").split()
        if len(toks) >= 2 and _is_float(toks[1]) and not _is_float(toks[0]):
            variables[toks[0]] = _float(toks[1])
        else:
            break

    def is_cart(t: list[str]) -> bool:
        if len(t) == 4 and all(_is_float(x) for x in t[1:4]):
            return True
        return len(t) >= 5 and t[1] in ("0", "-1", "-2", "-3") and all(_is_float(x) for x in t[2:5])

    symbols = [_symbol(t[0]) for t in geom]
    notes: Notes = []
    if all(is_cart(t) for t in geom):
        coords = np.array([[_float(x) for x in (t[1:4] if len(t) == 4 else t[2:5])] for t in geom])
    else:
        labels: dict[str, int] = {}
        for k, t in enumerate(geom):
            labels.setdefault(t[0].split("(")[0].lower(), k)

        def ref(tok: str, k: int) -> int:
            if tok.isdigit():
                return int(tok) - 1
            idx = labels.get(tok.lower())
            if idx is None:
                raise StructureFormatError(f"{p.name}: atom {k + 1} refers to unknown atom {tok!r}")
            return idx

        def val(tok: str, k: int) -> float:
            sign = -1.0 if tok.startswith("-") and not _is_float(tok) else 1.0
            name = tok[1:] if sign < 0 or tok.startswith("+") else tok
            if _is_float(tok):
                return _float(tok)
            if name in variables:
                return sign * variables[name]
            raise StructureFormatError(f"{p.name}: atom {k + 1}: variable {name!r} is not defined")

        rows: list[ZRow] = []
        for k, t in enumerate(geom):
            if is_cart(t) and k > 0:
                raise StructureFormatError(
                    f"{p.name}: mixed Cartesian and Z-matrix lines are not supported (atom {k + 1})")
            need = {0: 1, 1: 3, 2: 5}.get(k, 7)
            if len(t) < need:
                raise StructureFormatError(f"{p.name}: Z-matrix line {k + 1} is incomplete: {' '.join(t)}")
            if len(t) >= 8 and t[7] not in ("0",):
                raise StructureFormatError(
                    f"{p.name}: Z-matrix line {k + 1} uses two bond angles; this form is not supported")
            row = ZRow(symbols[k])
            if k >= 1:
                row.bond_ref, row.r = ref(t[1], k), val(t[2], k)
            if k >= 2:
                row.angle_ref, row.angle = ref(t[3], k), val(t[4], k)
            if k >= 3:
                row.dihedral_ref, row.dihedral = ref(t[5], k), val(t[6], k)
            rows.append(row)
        try:
            coords = zmatrix_to_cartesian(rows)
        except ZMatrixError as exc:
            raise StructureFormatError(f"{p.name}: {exc}") from exc
        notes.append(("zmatrix_converted", {"file": p.name}))
    keep = [k for k, s in enumerate(symbols) if not _is_dummy(s)]
    cell = None
    if tv:
        if len(tv) != 3:
            notes.append(("gjf_tv_partial", {"file": p.name, "n": len(tv)}))
        else:
            try:
                cell = np.array([[_float(x) for x in t[1:4]] for t in tv])
            except (ValueError, IndexError) as exc:
                raise StructureFormatError(f"{p.name}: bad Tv line") from exc
            from orcanvas.io.periodic import _cell_note

            notes.append(("periodic_loaded", {"file": p.name, **_cell_note(cell)}))
    mol = Molecule([symbols[k] for k in keep], coords[keep], charge=charge, multiplicity=mult, cell=cell)
    return [Frame(molecule=mol, comment=" ".join(title))], notes


# --------------------------------------------------------------------------- Molfile / SDF
def _mol_record(lines: list[str], name: str) -> tuple[Molecule, str]:
    if len(lines) < 4:
        raise StructureFormatError(f"{name}: Molfile record is too short")
    title = lines[0].strip()
    counts = lines[3]
    if "V3000" in counts:
        return _mol_v3000(lines, name), title
    try:
        na, nb = int(counts[0:3]), int(counts[3:6])
    except ValueError:
        parts = counts.split()
        try:
            na, nb = int(parts[0]), int(parts[1])
        except (IndexError, ValueError) as exc:
            raise StructureFormatError(f"{name}: bad Molfile counts line {counts!r}") from exc
    if len(lines) < 4 + na + nb:
        raise StructureFormatError(f"{name}: Molfile record ends early")
    symbols, coords = [], []
    for ln in lines[4:4 + na]:
        try:
            x, y, z, sym = float(ln[0:10]), float(ln[10:20]), float(ln[20:30]), ln[31:34].strip()
        except ValueError:
            t = ln.split()
            x, y, z, sym = float(t[0]), float(t[1]), float(t[2]), t[3]
        symbols.append(_symbol(sym))
        coords.append((x, y, z))
    bonds = []
    for ln in lines[4 + na:4 + na + nb]:
        try:
            a, b, t = int(ln[0:3]), int(ln[3:6]), int(ln[6:9])
        except ValueError:
            a, b, t = (int(v) for v in ln.split()[:3])
        bonds.append((min(a, b) - 1, max(a, b) - 1, 1.5 if t == 4 else float(t if t in (1, 2, 3) else 1)))
    charge = 0
    for ln in lines[4 + na + nb:]:
        if ln.startswith("M  CHG"):
            t = ln.split()
            charge += sum(int(t[4 + 2 * k]) for k in range(int(t[2])))
        if ln.startswith("M  END"):
            break
    return Molecule(symbols, np.array(coords, dtype=float).reshape(-1, 3), charge=charge, bonds=bonds), title


def _mol_v3000(lines: list[str], name: str) -> Molecule:
    symbols, coords, bonds, charge = [], [], [], 0
    section = None
    for ln in lines:
        if not ln.startswith("M  V30"):
            continue
        body = ln[6:].strip()
        up = body.upper()
        if up.startswith("BEGIN "):
            section = up.split()[1]
            continue
        if up.startswith("END "):
            section = None
            continue
        t = body.split()
        if section == "ATOM" and len(t) >= 5:
            symbols.append(_symbol(t[1]))
            coords.append((float(t[2]), float(t[3]), float(t[4])))
            for extra in t[6:]:
                if extra.upper().startswith("CHG="):
                    charge += int(extra[4:])
        elif section == "BOND" and len(t) >= 4:
            ty, a, b = int(t[1]), int(t[2]), int(t[3])
            bonds.append((min(a, b) - 1, max(a, b) - 1, 1.5 if ty == 4 else float(ty if ty in (1, 2, 3) else 1)))
    if not symbols:
        raise StructureFormatError(f"{name}: no atoms in the V3000 record")
    return Molecule(symbols, np.array(coords, dtype=float), charge=charge, bonds=bonds)


def read_mol(path: str | Path) -> tuple[list[Frame], Notes]:
    """Molfile (``.mol``) or SD file (``.sdf``; every record becomes a frame)."""
    p = Path(path)
    lines = _read_lines(p)
    records, cur = [], []
    for ln in lines:
        if ln.strip() == "$$$$":
            if any(x.strip() for x in cur):
                records.append(cur)
            cur = []
        else:
            cur.append(ln)
    if any(x.strip() for x in cur):
        records.append(cur)
    frames = []
    for rec in records:
        mol, title = _mol_record(rec, p.name)
        frames.append(Frame(molecule=mol, comment=title))
    if not frames:
        raise StructureFormatError(f"{p.name}: no structure found")
    notes: Notes = []
    if _flat(frames[0].molecule.coords):
        notes.append(("structure_2d", {"file": p.name}))
    return frames, notes


# --------------------------------------------------------------------------- mol2
_MOL2_ORDER = {"1": 1.0, "2": 2.0, "3": 3.0, "ar": 1.5, "am": 1.0}


def read_mol2(path: str | Path) -> tuple[list[Frame], Notes]:
    p = Path(path)
    frames: list[Frame] = []
    section, title, atoms, bonds, ids = None, "", [], [], {}

    def flush() -> None:
        if atoms:
            syms = [a[0] for a in atoms]
            frames.append(Frame(
                molecule=Molecule(syms, np.array([a[1] for a in atoms], dtype=float), bonds=list(bonds) or None),
                comment=title))

    after_molecule = 0
    for ln in _read_lines(p):
        s = ln.strip()
        if s.upper().startswith("@<TRIPOS>"):
            section = s[9:].upper()
            if section == "MOLECULE":
                flush()
                atoms, bonds, ids, title, after_molecule = [], [], {}, "", 0
            continue
        if not s or s.startswith("#"):
            continue
        t = s.split()
        if section == "MOLECULE":
            if after_molecule == 0:
                title = s
            after_molecule += 1
        elif section == "ATOM" and len(t) >= 6:
            ids[t[0]] = len(atoms)
            atoms.append((_symbol(t[5].split(".")[0]) if t[5] not in ("Du", "LP") else "X",
                          (float(t[2]), float(t[3]), float(t[4]))))
        elif section == "BOND" and len(t) >= 4 and t[1] in ids and t[2] in ids:
            a, b = ids[t[1]], ids[t[2]]
            bonds.append((min(a, b), max(a, b), _MOL2_ORDER.get(t[3].lower(), 1.0)))
    flush()
    if not frames:
        raise StructureFormatError(f"{p.name}: no @<TRIPOS>ATOM records found")
    return frames, []


# --------------------------------------------------------------------------- PDB
def _pdb_element(line: str) -> str:
    el = line[76:78].strip() if len(line) >= 77 else ""
    if el and el.isalpha():
        return _symbol(el)
    name = line[12:16]
    if name[:1] == " " or name[:1].isdigit():
        letters = "".join(ch for ch in name if ch.isalpha())
        return _symbol(letters[:1] or "X")
    two = name[:2].strip()
    stripped = name.strip()
    # names starting in column 13 are two-letter elements in HETATM records, except
    # four-character hydrogen names such as HG21
    if two.lower() in BY_SYMBOL and line.startswith("HETATM") and not (
            stripped[:1].upper() == "H" and len(stripped) == 4):
        return BY_SYMBOL[two.lower()].symbol
    return _symbol(name.strip()[:1])


def read_pdb(path: str | Path) -> tuple[list[Frame], Notes]:
    """PDB ATOM/HETATM records; each MODEL becomes a frame."""
    p = Path(path)
    frames: list[Frame] = []
    syms: list[str] = []
    xyz: list[tuple[float, float, float]] = []
    title = ""

    def flush() -> None:
        if syms:
            frames.append(Frame(molecule=Molecule(list(syms), np.array(xyz, dtype=float)), comment=title))
        syms.clear()
        xyz.clear()

    for ln in _read_lines(p):
        rec = ln[:6].strip().upper()
        if rec in ("ATOM", "HETATM"):
            try:
                x, y, z = float(ln[30:38]), float(ln[38:46]), float(ln[46:54])
            except ValueError as exc:
                raise StructureFormatError(f"{p.name}: bad coordinates in {ln.strip()!r}") from exc
            syms.append(_pdb_element(ln))
            xyz.append((x, y, z))
        elif rec == "ENDMDL":
            flush()
        elif rec in ("TITLE", "COMPND") and not title:
            title = ln[10:].strip()
    flush()
    if not frames:
        raise StructureFormatError(f"{p.name}: no ATOM/HETATM records found")
    return frames, []


# --------------------------------------------------------------------------- writers
def _bonds_for_write(mol: Molecule) -> list[tuple[int, int, float]]:
    bonds = list(mol.bonds) if mol.bonds is not None else mol.copy().ensure_bonds()
    return [b for b in bonds if b[2] >= 1.0]  # partial bonds are a display aid only


def mol_block(mol: Molecule, title: str = "") -> str:
    bonds = _bonds_for_write(mol)
    if mol.natoms > 999 or len(bonds) > 999:
        raise ValueError("Molfile V2000 holds at most 999 atoms and 999 bonds")
    out = [title[:80], "  Orcanvas          3D", "",
           f"{mol.natoms:3d}{len(bonds):3d}  0  0  0  0  0  0  0  0999 V2000"]
    for s, (x, y, z) in zip(mol.symbols, mol.coords):
        out.append(f"{x:10.4f}{y:10.4f}{z:10.4f} {s:<3s} 0  0  0  0  0  0  0  0  0  0  0  0")
    for a, b, o in bonds:
        t = 4 if abs(o - 1.5) < 0.01 else max(1, min(3, int(round(o))))
        out.append(f"{a + 1:3d}{b + 1:3d}{t:3d}  0")
    if mol.charge:
        # put the net charge on the first atom so the total survives a round trip
        out.append(f"M  CHG  1 {1:3d} {mol.charge:3d}")
    out.append("M  END")
    return "\n".join(out) + "\n"


def write_mol(path: str | Path, frames: Sequence[Frame | Molecule]) -> None:
    """One structure → ``.mol``; several → SD file records separated by ``$$$$``."""
    items = [(f.molecule, f.comment) if isinstance(f, Frame) else (f, "") for f in frames]
    p = Path(path)
    if len(items) == 1 and p.suffix.lower() == ".mol":
        p.write_text(mol_block(*items[0]), encoding="utf-8")
        return
    p.write_text("".join(mol_block(m, t) + "$$$$\n" for m, t in items), encoding="utf-8")


def write_pdb(path: str | Path, frames: Sequence[Frame | Molecule]) -> None:
    mols = [f.molecule if isinstance(f, Frame) else f for f in frames]
    out = ["REMARK   1 written by Orcanvas"]
    for k, mol in enumerate(mols):
        if len(mols) > 1:
            out.append(f"MODEL     {k + 1:4d}")
        counts: dict[str, int] = {}
        for i, (s, (x, y, z)) in enumerate(zip(mol.symbols, mol.coords)):
            counts[s] = counts.get(s, 0) + 1
            name = f"{s}{counts[s]}"[:4]
            name = f" {name:<3s}" if len(s) == 1 and len(name) < 4 else f"{name:<4s}"
            out.append(f"HETATM{(i + 1) % 100000:5d} {name} MOL A   1    "
                       f"{x:8.3f}{y:8.3f}{z:8.3f}  1.00  0.00          {s.upper():>2s}")
        if len(mols) > 1:
            out.append("ENDMDL")
    out.append("END")
    Path(path).write_text("\n".join(out) + "\n", encoding="utf-8")


def write_gjf(path: str | Path, mol: Molecule, *, route: str = "# opt freq b3lyp/6-31g(d) empiricaldispersion=gd3bj",
              title: str = "Written by Orcanvas") -> None:
    lines = [f"%chk={Path(path).stem}.chk", route, "", title or "Orcanvas", "",
             f"{mol.charge} {mol.multiplicity}"]
    lines += [f" {s:<2s} {x:16.8f} {y:16.8f} {z:16.8f}" for s, (x, y, z) in zip(mol.symbols, mol.coords)]
    if mol.cell is not None:
        from orcanvas.io.periodic import gjf_tv_lines

        lines += gjf_tv_lines(mol.cell)
    Path(path).write_text("\n".join(lines) + "\n\n", encoding="utf-8")


def is_periodic_target(path: str | Path) -> bool:
    """Whether writing to ``path`` needs a cell (CIF, POSCAR / CONTCAR / .vasp)."""
    p = Path(path)
    return p.suffix.lower() in (".cif", ".vasp", ".poscar") or p.name.upper().startswith(("POSCAR", "CONTCAR"))


def write_structure(path: str | Path, frames: Sequence[Frame | Molecule]) -> None:
    """Write by extension: ``.xyz`` (extended XYZ ``Lattice=`` with a cell), ``.mol``, ``.sdf``,
    ``.pdb``, ``.gjf``/``.com`` (``Tv`` lines with a cell), ``.cif``, ``.vasp`` / ``POSCAR``."""
    from orcanvas.io.xyz import write_xyz

    p = Path(path)
    ext = p.suffix.lower()
    if ext in (".xyz", "") and not p.name.upper().startswith(("POSCAR", "CONTCAR")):
        write_xyz(p if ext else p.with_suffix(".xyz"), frames)
    elif ext in (".mol", ".sdf", ".sd"):
        write_mol(p, frames)
    elif ext in (".pdb", ".ent"):
        write_pdb(p, frames)
    elif ext in (".gjf", ".com"):
        first = frames[0]
        write_gjf(p, first.molecule if isinstance(first, Frame) else first)
    elif ext == ".cif" or ext in (".vasp", ".poscar") or p.name.upper().startswith(("POSCAR", "CONTCAR")):
        from orcanvas.io.periodic import write_cif, write_poscar

        last = frames[-1]
        mol = last.molecule if isinstance(last, Frame) else last
        (write_cif if ext == ".cif" else write_poscar)(p, mol, title=p.stem)
    else:
        raise ValueError(f"cannot write structures with extension {ext}")
