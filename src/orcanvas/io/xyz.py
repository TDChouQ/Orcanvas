"""Readers and writers for XYZ, ORCA _trj.xyz, and ORCA .allxyz files."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Sequence

import numpy as np

from orcanvas.core.molecule import Frame, Molecule
from orcanvas.io.textenc import open_text

_ENERGY_RE = re.compile(
    r"(?:^|\s)(?:Energy|E)\s*[:=]?\s*([+-]?\d+(?:\.\d+)?(?:[eEdD][+-]?\d+)?)",
    re.IGNORECASE,
)


def _extract_energy(comment: str) -> float | None:
    """Extract a floating-point energy value from an XYZ comment line."""
    m = _ENERGY_RE.search(comment)
    if not m:
        return None
    try:
        return float(m.group(1).replace("D", "E").replace("d", "e"))
    except ValueError:
        return None


def read_xyz(path: str | Path, *, strict: bool = False) -> list[Frame]:
    """Read single-frame or multi-frame XYZ, ORCA ``_trj.xyz``, or ``.allxyz``.

    Handles blank trailing/intermediate lines, tab delimiters, and ORCA
    ``.allxyz`` frame separator lines (``>``).

    With ``strict=False`` (default) an incomplete *last* frame — typical of a file that
    is still being written — is dropped; use :func:`read_xyz_ex` to learn whether that
    happened. With ``strict=True`` it raises ``ValueError``.
    """
    return read_xyz_ex(path, strict=strict)[0]


def read_xyz_ex(path: str | Path, *, strict: bool = False) -> tuple[list[Frame], bool]:
    """Like :func:`read_xyz` but also returns ``truncated`` (an incomplete last frame was dropped)."""
    p = Path(path)
    frames: list[Frame] = []
    truncated = False

    with open_text(p) as fh:
        lines = fh.readlines()

    idx = 0
    total = len(lines)
    while idx < total:
        raw = lines[idx].strip()
        if not raw or raw == ">":
            idx += 1
            continue

        try:
            natoms = int(raw)
        except ValueError as exc:
            raise ValueError(
                f"Expected atom count on line {idx + 1} of {p.name}, got {raw!r}"
            ) from exc

        if natoms < 0:
            raise ValueError(f"Negative atom count {natoms} on line {idx + 1} of {p.name}")

        if idx + 1 >= total:
            if strict or not frames:
                raise ValueError(f"Truncated XYZ header at line {idx + 1} of {p.name}")
            truncated = True
            break

        comment = lines[idx + 1].rstrip("\r\n")
        idx += 2

        short = idx + natoms > total or any(
            len(lines[idx + a].split()) < 4 for a in range(min(natoms, total - idx))
        )
        at_end = idx + natoms >= total or not any(l.strip() for l in lines[idx + natoms:])
        if short:
            if not strict and frames and at_end:
                truncated = True
                break
            raise ValueError(
                f"Truncated XYZ frame in {p.name}: expected {natoms} atoms, "
                f"only {total - idx} lines remaining"
            )

        symbols: list[str] = []
        coords = np.empty((natoms, 3), dtype=np.float64)
        for a in range(natoms):
            parts = lines[idx + a].split()
            if len(parts) < 4:
                raise ValueError(
                    f"Malformed XYZ atom line {idx + a + 1} in {p.name}: {lines[idx + a]!r}"
                )
            symbols.append(parts[0])
            coords[a, 0] = float(parts[1].replace("D", "E").replace("d", "e"))
            coords[a, 1] = float(parts[2].replace("D", "E").replace("d", "e"))
            coords[a, 2] = float(parts[3].replace("D", "E").replace("d", "e"))

        idx += natoms
        energy = _extract_energy(comment)
        frames.append(Frame(molecule=Molecule(symbols=symbols, coords=coords), energy=energy, comment=comment))

    if not frames:
        raise ValueError(f"No XYZ frames found in {p.name}")
    return frames, truncated


def write_xyz(
    path: str | Path,
    frames: Sequence[Frame | Molecule],
    *,
    allxyz: bool = False,
) -> None:
    """Write one or more :class:`Frame` or :class:`Molecule` objects to an XYZ file."""
    p = Path(path)
    chunks: list[str] = []
    for item in frames:
        if isinstance(item, Frame):
            comment = item.comment
            if not comment and item.energy is not None:
                comment = f"E {item.energy:.12f}"
            mol = item.molecule
        else:
            comment = ""
            mol = item
        if mol.cell is not None and "lattice=" not in comment.lower():
            from orcanvas.io.periodic import lattice_comment

            comment = (lattice_comment(mol.cell) + " " + comment.replace("\n", " ")).strip()
        chunks.append(mol.to_xyz_string(comment=comment))

    sep = ">\n" if allxyz else ""
    p.write_text(sep.join(chunks), encoding="utf-8")
