"""Gaussian cube files (as written by ORCA's orca_plot, Multiwfn, Gaussian cubegen, ...).

Layout: two comment lines; ``natoms origin[3]`` (``natoms < 0`` means an orbital cube
with an extra line listing the orbitals); three lines ``n axis[3]`` (``n > 0``: Bohr,
``n < 0``: Angstrom); one line per atom ``Z charge x y z``; then the values with the
first axis slowest and, for several orbitals, the orbital index fastest.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from orcanvas.core.elements import get_element
from orcanvas.core.molecule import Molecule
from orcanvas.core.units import BOHR_TO_ANGSTROM


class CubeFormatError(ValueError):
    """The file is not a readable cube file."""


@dataclass
class CubeData:
    """Volumetric data on a (possibly skewed) regular grid; lengths in Angstrom."""

    origin: np.ndarray
    #: step vectors, one row per grid axis (Angstrom)
    axes: np.ndarray
    #: one array of shape ``shape`` per data set (orbital)
    volumes: list[np.ndarray]
    molecule: Molecule
    title: str = ""
    comment: str = ""
    #: orbital numbers from the header of an orbital cube (as the writing program numbers them)
    orbital_ids: list[int] = field(default_factory=list)

    @property
    def shape(self) -> tuple[int, int, int]:
        return tuple(self.volumes[0].shape)  # type: ignore[return-value]

    @property
    def is_signed(self) -> bool:
        """True when the first data set has clearly positive and negative values (orbital-like)."""
        v = self.volumes[0]
        lo, hi = float(v.min()), float(v.max())
        return lo < -0.05 * max(abs(hi), 1e-30) and hi > 0.0

    @property
    def kind(self) -> str:
        """``orbital``, ``spin`` (spin density), ``density`` or ``other``, from the header text."""
        text = f"{self.title} {self.comment}".lower()
        if self.orbital_ids or "orbital" in text:
            return "orbital"
        if "spin" in text:
            return "spin"
        if "density" in text:
            return "density"
        return "other"

    def suggested_isovalue(self, index: int = 0) -> float:
        """A starting isovalue: 0.05 for orbitals, 0.005 for spin and 0.002 for electron
        densities (never above a fraction of the largest value)."""
        v = self.volumes[index]
        top = float(np.abs(v).max())
        if top <= 0.0:
            return 0.0
        kind = self.kind
        if kind == "spin":
            return float(min(0.005, 0.3 * top))
        if kind == "density":
            return float(min(0.002, 0.1 * top))
        if kind == "orbital" or self.is_signed:
            return float(min(0.05, 0.3 * top))
        return float(min(0.002, 0.1 * top)) if top > 0.05 else 0.1 * top


_FORTRAN_EXP = re.compile(r"(?<=\d)([+-]\d{2,3})(?=\s|$)")


def _values(text: str, count: int, name: str) -> np.ndarray:
    try:
        arr = np.array(text.split(), dtype=np.float64)
    except ValueError:
        # Fortran output like 0.12345-100 (exponent without the E)
        arr = np.array(_FORTRAN_EXP.sub(r"E\1", text).split(), dtype=np.float64)
    if arr.size < count:
        raise CubeFormatError(f"{name}: expected {count} values, found {arr.size} (file truncated?)")
    return arr[:count]


def _cube_encoding(p: Path) -> str:
    """latin-1 (cube titles may hold any byte), or UTF-16 when PowerShell wrote the file."""
    from orcanvas.io.textenc import encoding_of

    enc = encoding_of(p)
    return enc if enc.startswith("utf-16") else "latin-1"


def read_cube(path: str | Path) -> CubeData:
    p = Path(path)
    with p.open("r", encoding=_cube_encoding(p)) as fh:
        title = fh.readline().strip()
        comment = fh.readline().strip()
        header = [fh.readline() for _ in range(4)]
        try:
            t = header[0].split()
            natoms_raw = int(t[0])
            origin = np.array([float(x) for x in t[1:4]])
            n, axes = [], []
            for ln in header[1:]:
                tt = ln.split()
                n.append(int(tt[0]))
                axes.append([float(x) for x in tt[1:4]])
        except (IndexError, ValueError) as exc:
            raise CubeFormatError(f"{p.name}: bad cube header") from exc
        natoms = abs(natoms_raw)
        if natoms == 0 or any(k == 0 for k in n):
            raise CubeFormatError(f"{p.name}: no atoms or empty grid in the header")
        to_ang = BOHR_TO_ANGSTROM if n[0] > 0 else 1.0
        shape = tuple(abs(k) for k in n)
        symbols, coords = [], []
        for _ in range(natoms):
            tt = fh.readline().split()
            if len(tt) < 5:
                raise CubeFormatError(f"{p.name}: incomplete atom lines")
            z = int(float(tt[0]))
            symbols.append(get_element(z).symbol if z > 0 else "X")
            coords.append([float(x) for x in tt[2:5]])
        orbital_ids: list[int] = []
        rest = fh.read()
    nval = 1
    if natoms_raw < 0:
        # orbital list: "NMO id1 id2 ..." possibly over several lines
        toks = rest.split(None, 1)
        if not toks:
            raise CubeFormatError(f"{p.name}: missing orbital list")
        nval = int(toks[0])
        body = toks[1] if len(toks) > 1 else ""
        ids = body.split(None, nval)
        orbital_ids = [int(x) for x in ids[:nval]]
        rest = ids[nval] if len(ids) > nval else ""
    total = shape[0] * shape[1] * shape[2] * nval
    data = _values(rest, total, p.name).reshape(*shape, nval)
    mol = Molecule(symbols, np.array(coords) * to_ang)
    return CubeData(
        origin=origin * to_ang, axes=np.array(axes) * to_ang,
        volumes=[np.ascontiguousarray(data[..., k]) for k in range(nval)],
        molecule=mol, title=title, comment=comment, orbital_ids=orbital_ids,
    )


def read_cube_header_shape(path: str | Path) -> tuple[int, int, int] | None:
    """Grid shape from the header only (to decide whether a cached cube can be reused)."""
    try:
        with Path(path).open("r", encoding=_cube_encoding(Path(path))) as fh:
            lines = [fh.readline() for _ in range(6)]
        return tuple(abs(int(ln.split()[0])) for ln in lines[3:6])  # type: ignore[return-value]
    except (OSError, ValueError, IndexError):
        return None


def write_cube(path: str | Path, cube: CubeData, index: int | None = None) -> None:
    """Write ``cube`` (all data sets, or only ``index``) in Bohr, 6 values per line."""
    from orcanvas.core.elements import atomic_number

    sets = list(range(len(cube.volumes))) if index is None else [index]
    b = 1.0 / BOHR_TO_ANGSTROM
    mol = cube.molecule
    orbital = len(sets) > 1 or bool(cube.orbital_ids)
    lines = [cube.title or "Cube written by Orcanvas", cube.comment or ""]
    na = -mol.natoms if orbital else mol.natoms
    o = cube.origin * b
    lines.append(f"{na:5d} {o[0]:12.6f} {o[1]:12.6f} {o[2]:12.6f}")
    for k in range(3):
        a = cube.axes[k] * b
        lines.append(f"{cube.shape[k]:5d} {a[0]:12.6f} {a[1]:12.6f} {a[2]:12.6f}")
    for s, (x, y, z) in zip(mol.symbols, mol.coords * b):
        zz = atomic_number(s)
        lines.append(f"{zz:5d} {float(zz):12.6f} {x:12.6f} {y:12.6f} {z:12.6f}")
    if orbital:
        ids = [cube.orbital_ids[k] if k < len(cube.orbital_ids) else k + 1 for k in sets]
        lines.append(" ".join(str(x) for x in [len(sets), *ids]))
    data = np.stack([cube.volumes[k] for k in sets], axis=-1).reshape(-1)
    body = []
    per_line = 6
    for i in range(0, data.size, per_line):
        body.append(" ".join(f"{v:13.5E}" for v in data[i:i + per_line]))
    Path(path).write_text("\n".join(lines) + "\n" + "\n".join(body) + "\n", encoding="ascii")
