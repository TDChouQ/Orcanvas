"""Parser for ORCA ``.hess`` Hessian and vibrational analysis files."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import numpy as np

from orcanvas.core.units import BOHR_TO_ANGSTROM
from orcanvas.io.textenc import open_text


@dataclass
class HessData:
    """Parsed contents of an ORCA ``.hess`` file.

    Coordinates are converted from Bohr (as stored in ``$atoms``) to Angstrom.
    Note that ORCA writes ``$atoms`` in the center-of-mass frame.
    """

    symbols: list[str]
    coords: np.ndarray  # (N, 3) in Angstrom
    masses: np.ndarray  # (N,) in amu
    frequencies: np.ndarray  # (3N,) in cm^-1
    modes: np.ndarray  # (3N, N, 3)
    ir_intensity: np.ndarray  # (3N,) in km/mol, NaN where missing
    hessian: np.ndarray | None = None  # (3N, 3N) in Eh/Bohr^2


def _next_data_line(it: Iterator[str]) -> str | None:
    """Return the next non-blank, non-comment stripped line, or None at EOF."""
    for raw in it:
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        return s
    return None


def _parse_blocked_matrix(it: Iterator[str], nrows: int, ncols: int) -> np.ndarray:
    """Parse an ORCA column-blocked matrix of shape ``(nrows, ncols)``."""
    mat = np.zeros((nrows, ncols), dtype=np.float64)
    cols_read = 0
    while cols_read < ncols:
        header = _next_data_line(it)
        if header is None:
            break
        col_indices = [int(tok) for tok in header.split()]
        nblock = len(col_indices)
        for _ in range(nrows):
            row_line = _next_data_line(it)
            if row_line is None:
                return mat
            parts = row_line.split()
            row_idx = int(parts[0])
            vals = [float(x) for x in parts[1 : 1 + nblock]]
            for c_idx, val in zip(col_indices, vals):
                if 0 <= row_idx < nrows and 0 <= c_idx < ncols:
                    mat[row_idx, c_idx] = val
        cols_read += nblock
    return mat


def parse_hess(path: str | Path) -> HessData:
    """Parse an ORCA ``.hess`` file into :class:`HessData`."""
    p = Path(path)
    symbols: list[str] = []
    coords_bohr: np.ndarray | None = None
    masses: np.ndarray | None = None
    frequencies: np.ndarray | None = None
    modes_raw: np.ndarray | None = None
    hessian: np.ndarray | None = None
    ir_intensity: np.ndarray | None = None

    with open_text(p) as fh:
        it = iter(fh)
        for raw in it:
            tag = raw.strip()
            if not tag or tag.startswith("#"):
                continue

            if tag == "$hessian":
                dim_line = _next_data_line(it)
                if dim_line is not None:
                    dim = int(dim_line.split()[0])
                    hessian = _parse_blocked_matrix(it, dim, dim)

            elif tag == "$vibrational_frequencies":
                n_line = _next_data_line(it)
                if n_line is not None:
                    nfreq = int(n_line.split()[0])
                    freqs = np.zeros(nfreq, dtype=np.float64)
                    for _ in range(nfreq):
                        line = _next_data_line(it)
                        if line is None:
                            break
                        parts = line.split()
                        freqs[int(parts[0])] = float(parts[1])
                    frequencies = freqs

            elif tag == "$normal_modes":
                dim_line = _next_data_line(it)
                if dim_line is not None:
                    parts = dim_line.split()
                    nrows = int(parts[0])
                    ncols = int(parts[1]) if len(parts) > 1 else nrows
                    modes_raw = _parse_blocked_matrix(it, nrows, ncols)

            elif tag == "$atoms":
                n_line = _next_data_line(it)
                if n_line is not None:
                    natoms = int(n_line.split()[0])
                    symbols = []
                    masses = np.zeros(natoms, dtype=np.float64)
                    coords_bohr = np.zeros((natoms, 3), dtype=np.float64)
                    for i in range(natoms):
                        line = _next_data_line(it)
                        if line is None:
                            break
                        parts = line.split()
                        symbols.append(parts[0])
                        masses[i] = float(parts[1])
                        coords_bohr[i, 0] = float(parts[2])
                        coords_bohr[i, 1] = float(parts[3])
                        coords_bohr[i, 2] = float(parts[4])

            elif tag == "$ir_spectrum":
                n_line = _next_data_line(it)
                if n_line is not None:
                    nir = int(n_line.split()[0])
                    ir = np.full(nir, np.nan, dtype=np.float64)
                    for i in range(nir):
                        line = _next_data_line(it)
                        if line is None:
                            break
                        parts = line.split()
                        # Columns: wavenumber  eps  Int(km/mol)  TX  TY  TZ
                        if len(parts) >= 3:
                            ir[i] = float(parts[2])
                        elif len(parts) == 2:
                            ir[i] = float(parts[1])
                    ir_intensity = ir

            elif tag == "$end":
                break

    if coords_bohr is None or masses is None or not symbols:
        raise ValueError(f"Missing $atoms section in {p.name}")

    natoms = len(symbols)
    nmodes = 3 * natoms
    coords_ang = coords_bohr * BOHR_TO_ANGSTROM

    if frequencies is None:
        frequencies = np.zeros(nmodes, dtype=np.float64)
    if modes_raw is None:
        modes = np.zeros((nmodes, natoms, 3), dtype=np.float64)
    else:
        # Columns are modes, rows are Cartesian components (atom0 x,y,z, atom1 x,y,z, ...)
        modes = modes_raw.T.reshape(modes_raw.shape[1], natoms, 3)
    if ir_intensity is None:
        ir_intensity = np.full(len(frequencies), np.nan, dtype=np.float64)

    return HessData(
        symbols=symbols,
        coords=coords_ang,
        masses=masses,
        frequencies=frequencies,
        modes=modes,
        ir_intensity=ir_intensity,
        hessian=hessian,
    )
