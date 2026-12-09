"""Parser for ORCA input (``.inp``) files."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from orcanvas.core.molecule import Molecule
from orcanvas.core.units import BOHR_TO_ANGSTROM
from orcanvas.io.textenc import open_text
from orcanvas.io.xyz import read_xyz

_PAL_KEYWORD_RE = re.compile(r"\bPAL(\d+)\b", re.IGNORECASE)
_MAXCORE_RE = re.compile(r"^%maxcore\s+(\d+)", re.IGNORECASE)
_NPROCS_RE = re.compile(r"\bnprocs\s+(\d+)", re.IGNORECASE)


@dataclass
class OrcaInputInfo:
    """Metadata parsed from an ORCA ``.inp`` file."""

    charge: int | None = None
    multiplicity: int | None = None
    keywords: list[str] = field(default_factory=list)
    nprocs: int | None = None
    maxcore: int | None = None
    coord_format: str = ""
    notes: list[str] = field(default_factory=list)


def _strip_comment(line: str) -> str:
    """Remove an ORCA ``#`` comment from a line."""
    pos = line.find("#")
    return line[:pos] if pos != -1 else line


def read_orca_input(path: str | Path) -> tuple[Molecule | None, OrcaInputInfo]:
    """Parse an ORCA ``.inp`` file into ``(Molecule | None, OrcaInputInfo)``.

    Supports:
    - ``* xyz <charge> <mult>`` inline Cartesian coordinates
    - ``* xyzfile <charge> <mult> <filename>`` (resolved relative to the input folder)
    - ``* MolFile`` / ``* SDFFile <charge> <mult> <filename>`` (ORCA 7; loads relative file or notes external)
    - ``* int`` / ``* gzmt`` / ``* zmat`` (returns ``None`` with an explanatory note)
    - ``%coords ... end`` block (Cartesian ``CTyp xyz``, Angstrom or Bohr)
    - ``!`` keyword lines, ``%pal nprocs``, ``! PALn``, and ``%maxcore``
    """
    p = Path(path)
    info = OrcaInputInfo()
    molecule: Molecule | None = None

    with open_text(p) as fh:
        raw_lines = fh.readlines()

    i = 0
    n = len(raw_lines)
    while i < n:
        line = _strip_comment(raw_lines[i]).strip()
        i += 1
        if not line:
            continue

        # Simple input keyword line
        if line.startswith("!"):
            info.keywords.append(line)
            if info.nprocs is None:
                m_pal = _PAL_KEYWORD_RE.search(line)
                if m_pal:
                    info.nprocs = int(m_pal.group(1))
            continue

        low = line.lower()

        # %maxcore
        m_mc = _MAXCORE_RE.match(line)
        if m_mc:
            info.maxcore = int(m_mc.group(1))
            continue

        # %pal block (single-line or multi-line)
        if low.startswith("%pal"):
            block_text = line
            if not re.search(r"\bend\b", low):
                while i < n:
                    sub = _strip_comment(raw_lines[i]).strip()
                    i += 1
                    block_text += " " + sub
                    if re.search(r"\bend\b", sub, re.IGNORECASE):
                        break
            m_np = _NPROCS_RE.search(block_text)
            if m_np:
                info.nprocs = int(m_np.group(1))
            continue

        # %coords block
        if low.startswith("%coords"):
            mol_from_block, i = _parse_percent_coords(raw_lines, i, info)
            if mol_from_block is not None:
                molecule = mol_from_block
            continue

        # Geometry block starting with *
        if line.startswith("*"):
            tokens = line.split()
            # Handle "*xyz 0 1" without space after *
            if tokens[0] == "*":
                if len(tokens) < 2:
                    continue
                ctype = tokens[1].lower()
                rest = tokens[2:]
            else:
                ctype = tokens[0][1:].lower()
                rest = tokens[1:]

            info.coord_format = ctype
            if len(rest) >= 2:
                try:
                    info.charge = int(rest[0])
                    info.multiplicity = int(rest[1])
                except ValueError:
                    pass

            if ctype == "xyz":
                symbols: list[str] = []
                coords: list[list[float]] = []
                while i < n:
                    sub = _strip_comment(raw_lines[i]).strip()
                    i += 1
                    if not sub:
                        continue
                    if sub.startswith("*"):
                        break
                    parts = sub.split()
                    if len(parts) >= 4:
                        symbols.append(parts[0])
                        coords.append([float(parts[1]), float(parts[2]), float(parts[3])])
                if symbols:
                    molecule = Molecule(
                        symbols=symbols,
                        coords=np.asarray(coords, dtype=np.float64),
                        charge=info.charge if info.charge is not None else 0,
                        multiplicity=info.multiplicity if info.multiplicity is not None else 1,
                    )

            elif ctype == "xyzfile":
                if len(rest) >= 3:
                    fname = " ".join(rest[2:]).strip().strip('"').strip("'")
                    xyz_path = Path(fname)
                    if not xyz_path.is_absolute():
                        xyz_path = p.parent / xyz_path
                    if xyz_path.is_file():
                        frames = read_xyz(xyz_path)
                        mol = frames[0].molecule.copy()
                        mol.charge = info.charge if info.charge is not None else 0
                        mol.multiplicity = info.multiplicity if info.multiplicity is not None else 1
                        molecule = mol
                    else:
                        info.notes.append(f"Referenced xyzfile not found: {xyz_path}")
                else:
                    info.notes.append("Malformed * xyzfile directive (missing filename).")

            elif ctype in ("molfile", "sdffile"):
                if len(rest) >= 3:
                    fname = " ".join(rest[2:]).strip().strip('"').strip("'")
                    ext_path = Path(fname)
                    if not ext_path.is_absolute():
                        ext_path = p.parent / ext_path
                    if ext_path.is_file():
                        from orcanvas.io.structure_formats import read_mol

                        try:
                            frames, _ = read_mol(ext_path)
                            mol = frames[0].molecule.copy()
                            mol.charge = info.charge if info.charge is not None else 0
                            mol.multiplicity = info.multiplicity if info.multiplicity is not None else 1
                            molecule = mol
                        except Exception as exc:  # noqa: BLE001 - reported via note, never raises
                            info.notes.append(f"Structure is in an external file (* {ctype} {fname}): {exc}")
                    else:
                        info.notes.append(f"Structure is in an external file (* {ctype}): {ext_path} not found.")
                else:
                    info.notes.append(f"Malformed * {ctype} directive (missing filename).")

            elif ctype in ("int", "gzmt", "zmat", "internal"):
                block: list[list[str]] = []
                while i < n:
                    sub = _strip_comment(raw_lines[i]).strip()
                    i += 1
                    if sub.startswith("*"):
                        break
                    if sub:
                        block.append(sub.split())
                try:
                    molecule = _internal_to_molecule(block, ctype)
                    molecule.charge = info.charge if info.charge is not None else 0
                    molecule.multiplicity = info.multiplicity if info.multiplicity is not None else 1
                    info.notes.append(f"Internal coordinates (* {ctype}) converted to Cartesian coordinates.")
                except (ValueError, IndexError) as exc:
                    info.notes.append(f"Could not convert internal coordinates (* {ctype}): {exc}")

    return molecule, info


def _parse_percent_coords(
    raw_lines: list[str],
    start_idx: int,
    info: OrcaInputInfo,
) -> tuple[Molecule | None, int]:
    """Parse an ORCA ``%coords ... end`` block."""
    ctyp = "xyz"
    units = "angs"
    in_coords = False
    symbols: list[str] = []
    coords: list[list[float]] = []

    i = start_idx
    n = len(raw_lines)
    while i < n:
        line = _strip_comment(raw_lines[i]).strip()
        i += 1
        if not line:
            continue
        low = line.lower()

        if in_coords:
            if low == "end":
                in_coords = False
                continue
            parts = line.split()
            if len(parts) >= 4:
                symbols.append(parts[0])
                coords.append([float(parts[1]), float(parts[2]), float(parts[3])])
            continue

        if low == "end":
            break
        parts = line.split()
        key = parts[0].lower()
        if key == "ctyp" and len(parts) >= 2:
            ctyp = parts[1].lower()
        elif key == "charge" and len(parts) >= 2:
            info.charge = int(parts[1])
        elif key == "mult" and len(parts) >= 2:
            info.multiplicity = int(parts[1])
        elif key == "units" and len(parts) >= 2:
            units = parts[1].lower()
        elif key == "coords":
            in_coords = True

    info.coord_format = f"%coords({ctyp})"
    if ctyp != "xyz":
        info.notes.append(
            f"%coords block uses non-Cartesian format ({ctyp}); Cartesian coordinates not built."
        )
        return None, i

    if not symbols:
        return None, i

    arr = np.asarray(coords, dtype=np.float64)
    if units.startswith("bohr"):
        arr = arr * BOHR_TO_ANGSTROM

    mol = Molecule(
        symbols=symbols,
        coords=arr,
        charge=info.charge if info.charge is not None else 0,
        multiplicity=info.multiplicity if info.multiplicity is not None else 1,
    )
    return mol, i


def _internal_to_molecule(block: list[list[str]], ctype: str) -> Molecule:
    """ORCA ``* int`` (sym NA NB NC R A D, 0 = no reference) or ``* gzmt`` (Gaussian-like)."""
    from orcanvas.core.zmatrix import ZRow, zmatrix_to_cartesian

    if not block:
        raise ValueError("empty coordinate block")
    rows: list[ZRow] = []
    for k, t in enumerate(block):
        if any("{" in x for x in t):
            raise ValueError("parameters from %paras ({...}) are not supported")
        if ctype == "gzmt":
            row = ZRow(t[0])
            if k >= 1:
                row.bond_ref, row.r = int(t[1]) - 1, float(t[2])
            if k >= 2:
                row.angle_ref, row.angle = int(t[3]) - 1, float(t[4])
            if k >= 3:
                row.dihedral_ref, row.dihedral = int(t[5]) - 1, float(t[6])
        else:
            na, nb, nc = int(t[1]), int(t[2]), int(t[3])
            row = ZRow(t[0], na - 1 if na else None, float(t[4]), nb - 1 if nb else None, float(t[5]),
                       nc - 1 if nc else None, float(t[6]))
        rows.append(row)
    coords = zmatrix_to_cartesian(rows)
    keep = [k for k, r in enumerate(rows) if r.symbol.upper() not in ("DA", "X")]
    return Molecule(symbols=[rows[k].symbol for k in keep], coords=coords[keep])
