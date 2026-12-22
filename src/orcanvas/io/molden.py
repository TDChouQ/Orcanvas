"""Molden files (``.molden``, ``.molden.input``): geometry, basis set and molecular orbitals.

Written by ORCA (``orca_2mkl job -molden``), Molpro, Psi4, PySCF, xtb, CP2K, Multiwfn … The format
leaves room for interpretation, and programs differ in two points that decide whether an orbital
looks right:

* the contraction coefficients should refer to normalised primitives, but ORCA writes them with the
  normalisation already multiplied in;
* ORCA's f(±3), g(±3) and g(±4) functions have the opposite sign (and h, i likewise).

The reader therefore tries the readings that occur in practice and keeps the one in which the
occupied orbitals are normalised (their norm is computed analytically). For a molecule too big for that
check, what the program is known to do is used.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from orcanvas.core.elements import get_element, normalize_symbol
from orcanvas.core.gto import BasisError, Shell, Wavefunction, cartesian_function, radial_norm, solid_harmonic
from orcanvas.core.molecule import Molecule
from orcanvas.core.units import BOHR_TO_ANGSTROM
from orcanvas.io.orca_types import OrbitalSet, Vibrations

_LETTERS = {"s": 0, "p": 1, "d": 2, "f": 3, "g": 4, "h": 5, "i": 6}

#: order of the Cartesian functions in Molden files
CARTESIAN_ORDER: dict[int, list[tuple[int, int, int]]] = {
    0: [(0, 0, 0)],
    1: [(1, 0, 0), (0, 1, 0), (0, 0, 1)],
    2: [(2, 0, 0), (0, 2, 0), (0, 0, 2), (1, 1, 0), (1, 0, 1), (0, 1, 1)],
    3: [(3, 0, 0), (0, 3, 0), (0, 0, 3), (1, 2, 0), (2, 1, 0), (2, 0, 1), (1, 0, 2), (0, 1, 2), (0, 2, 1),
        (1, 1, 1)],
    4: [(4, 0, 0), (0, 4, 0), (0, 0, 4), (3, 1, 0), (3, 0, 1), (1, 3, 0), (0, 3, 1), (1, 0, 3), (0, 1, 3),
        (2, 2, 0), (2, 0, 2), (0, 2, 2), (2, 1, 1), (1, 2, 1), (1, 1, 2)],
}

#: largest deviation of an occupied orbital from norm 1 that still counts as a correct reading
NORM_TOL = 1e-3


class MoldenError(ValueError):
    """The file is not a readable Molden file."""


@dataclass
class MoldenData:
    molecule: Molecule
    wavefunction: Wavefunction | None = None
    orbitals: OrbitalSet | None = None
    vibrations: Vibrations | None = None
    #: symmetry label of each alpha orbital, in the order of ``orbitals``
    symmetries: list[str] = field(default_factory=list)
    #: reading that made the orbitals normalised ("standard", "normalised_primitives", ...)
    convention: str = ""
    #: False when no reading gives normalised orbitals (pictures may be wrong)
    norm_ok: bool | None = None


def _num(tok: str) -> float:
    return float(tok.replace("D", "E").replace("d", "e"))


def _sections(lines: list[str]) -> list[tuple[str, str, list[str]]]:
    """[(name, rest of the header line, body lines)]"""
    out: list[tuple[str, str, list[str]]] = []
    for ln in lines:
        m = re.match(r"\s*\[([^\]]+)\](.*)$", ln)
        if m:
            out.append((m.group(1).strip().upper(), m.group(2).strip(), []))
        elif out:
            out[-1][2].append(ln)
    return out


def _functions(l: int, spherical: bool, flip: bool) -> list[dict]:
    if l == 0:
        return [solid_harmonic(0, 0)]
    if l == 1:                                          # x, y, z in both flavours
        return [solid_harmonic(1, 1), solid_harmonic(1, -1), solid_harmonic(1, 0)]
    if not spherical:
        if l not in CARTESIAN_ORDER:
            raise MoldenError(f"Cartesian functions with l = {l} are not defined in the Molden format")
        # Cartesian functions share the normalisation of x^l (as Molden itself assumes)
        return [cartesian_function(p) for p in CARTESIAN_ORDER[l]]
    out = [solid_harmonic(l, 0)]
    for m in range(1, l + 1):
        sign = -1.0 if flip and m in (3, 4) else 1.0
        for mm in (m, -m):
            out.append({k: sign * v for k, v in solid_harmonic(l, mm).items()})
    return out


def _parse_atoms(rest: str, body: list[str]) -> tuple[list[str], np.ndarray]:
    unit = 1.0 if "ANG" in rest.upper() else BOHR_TO_ANGSTROM
    symbols, coords = [], []
    for ln in body:
        t = ln.split()
        if len(t) < 6:
            continue
        z = int(_num(t[2]))
        try:
            symbols.append(get_element(z).symbol if z > 0 else "X")
        except (KeyError, ValueError):
            symbols.append(normalize_symbol(re.sub(r"[^A-Za-z]", "", t[0]) or "X"))
        coords.append([_num(x) * unit for x in t[3:6]])
    if not symbols:
        raise MoldenError("no atoms in the [Atoms] section")
    return symbols, np.array(coords)


def _parse_gto(body: list[str]) -> list[tuple[int, int, np.ndarray, np.ndarray]]:
    """[(atom, l, exponents, coefficients)]; ``sp`` shells are split."""
    shells = []
    atom = -1
    i = 0
    while i < len(body):
        t = body[i].split()
        i += 1
        if not t:
            continue
        kind = t[0].lower()
        if kind.isdigit():
            atom = int(t[0]) - 1
            continue
        if kind not in _LETTERS and kind != "sp":
            raise MoldenError(f"unknown shell type {t[0]!r} in the [GTO] section")
        n = int(t[1])
        scale = _num(t[2]) if len(t) > 2 else 1.0
        rows = [[_num(x) for x in body[i + k].split()] for k in range(n)]
        i += n
        exps = np.array([r[0] for r in rows]) * (scale * scale if scale > 0 else 1.0)
        if kind == "sp":
            shells.append((atom, 0, exps, np.array([r[1] for r in rows])))
            shells.append((atom, 1, exps, np.array([r[2] for r in rows])))
        else:
            shells.append((atom, _LETTERS[kind], exps, np.array([r[1] for r in rows])))
    return shells


def _parse_mo(body: list[str], nbasis: int):
    """Orbitals in file order: (symmetry, energy, spin, occupation, coefficients)."""
    out = []
    cur: dict | None = None
    idx: list[int] = []
    val: list[float] = []

    def close():
        if cur is None:
            return
        c = np.zeros(nbasis)
        if idx:
            ii = np.array(idx) - 1
            if ii.min() < 0 or ii.max() >= nbasis:
                raise MoldenError(f"coefficient {ii.max() + 1} of an orbital, but {nbasis} basis functions")
            c[ii] = val
        out.append((cur.get("SYM", ""), _num(cur.get("ENE", "0")), cur.get("SPIN", "alpha").lower(),
                    _num(cur.get("OCCUP", "0")), c))

    for ln in body:
        if "=" in ln:
            if idx or cur is None:
                close()
                cur, idx, val = {}, [], []
            key, _, v = ln.partition("=")
            cur[key.strip().upper()] = v.strip()
        else:
            t = ln.split()
            if len(t) >= 2 and cur is not None:
                idx.append(int(t[0]))
                val.append(_num(t[1]))
    close()
    return out


def _orbital_sets(mos):
    """(alpha, beta) as (coefficients, occupations, energies), each sorted by energy (stable)."""
    sets = []
    for name in ("alpha", "beta"):
        rows = [m for m in mos if (m[2].startswith("b")) == (name == "beta")]
        if not rows:
            sets.append(None)
            continue
        e = np.array([m[1] for m in rows])
        occ = np.array([m[3] for m in rows])
        order = np.arange(len(rows))
        # natural orbitals come without energies: their order in the file is kept
        if np.ptp(e) > 0:
            order = np.argsort(e, kind="stable")
        sets.append((np.array([rows[k][4] for k in order]), occ[order], e[order], [rows[k][0] for k in order]))
    return sets


def _parse_vibrations(by_name: dict, natoms: int) -> Vibrations | None:
    if "FREQ" not in by_name or "FR-NORM-COORD" not in by_name:
        return None
    freqs = [_num(ln.split()[0]) for ln in by_name["FREQ"][1] if ln.split()]
    rows = [[_num(x) for x in ln.split()[:3]] for ln in by_name["FR-NORM-COORD"][1]
            if len(ln.split()) == 3 and not ln.lower().lstrip().startswith("vib")]
    if not freqs or len(rows) != len(freqs) * natoms:
        return None
    ir = None
    if "INT" in by_name:
        vals = [_num(ln.split()[0]) for ln in by_name["INT"][1] if ln.split()]
        ir = vals if len(vals) == len(freqs) else None
    return Vibrations.from_real_modes(freqs, np.array(rows).reshape(len(freqs), natoms, 3), ir)


def is_molden(text: str) -> bool:
    return re.search(r"^\s*\[\s*molden format\s*\]", text[:4000], re.I | re.M) is not None


def read_molden(path: str | Path) -> MoldenData:
    from orcanvas.io.structure_formats import _read_lines

    p = Path(path)
    lines = _read_lines(p)
    if not is_molden("\n".join(lines[:60])):
        raise MoldenError(f"{p.name}: no [Molden Format] line")
    sections = _sections(lines)
    names = {n for n, _, _ in sections}
    by_name = {n: (rest, body) for n, rest, body in sections}
    if "ATOMS" in by_name:
        symbols, coords = _parse_atoms(*by_name["ATOMS"])
    elif "FR-COORD" in by_name:                         # vibrations only (Bohr, "symbol x y z")
        rows = [ln.split() for ln in by_name["FR-COORD"][1] if len(ln.split()) >= 4]
        symbols = [normalize_symbol(re.sub(r"[^A-Za-z]", "", r[0])) for r in rows]
        coords = np.array([[_num(x) for x in r[1:4]] for r in rows]) * BOHR_TO_ANGSTROM
    else:
        raise MoldenError(f"{p.name}: no [Atoms] section")
    mol = Molecule(symbols, coords)
    data = MoldenData(mol, vibrations=_parse_vibrations(by_name, mol.natoms))
    if "GTO" not in by_name or "MO" not in by_name:
        return data

    try:
        raw = _parse_gto(by_name["GTO"][1])
    except (IndexError, ValueError) as exc:
        raise MoldenError(f"{p.name}: bad [GTO] section ({exc})") from exc
    sph = {l: False for l in range(7)}
    sph[5] = sph[6] = True                              # no Cartesian order is defined for h and i
    if names & {"5D", "5D7F"}:
        sph[2] = sph[3] = True
    if "5D10F" in names:
        sph[2] = True
    if "7F" in names:
        sph[3] = True
    if "9G" in names:
        sph[4] = True

    head = "\n".join(lines[:40]).lower()
    from_orca = "orca" in head

    def build(primitives_included: bool, flip: bool) -> list[Shell]:
        shells = []
        for atom, l, exps, coefs in raw:
            if not 0 <= atom < mol.natoms:
                raise MoldenError(f"{p.name}: basis functions on atom {atom + 1}, which is not in the file")
            c = coefs
            if primitives_included:
                # coefficients of bare x^l exp(-a r^2); back to normalised primitives
                ang = solid_harmonic(l, 0)
                ref = next(iter(cartesian_function((l, 0, 0)).values())) if l else next(iter(ang.values()))
                c = coefs / (radial_norm(l, exps) * ref)
            sh = Shell(atom, l, exps, c, _functions(l, sph[l], flip))
            s = sh.self_overlap()
            if s > 0 and abs(s - 1.0) > 1e-12 and (primitives_included or abs(s - 1.0) < 0.1):
                sh.coefs = sh.coefs / np.sqrt(s)
            shells.append(sh)
        return shells

    try:
        first = build(from_orca, from_orca)
        nbasis = sum(s.size for s in first)
        mos = _parse_mo(by_name["MO"][1], nbasis)
    except BasisError as exc:
        raise MoldenError(f"{p.name}: {exc}") from exc
    except ValueError as exc:
        raise MoldenError(f"{p.name}: bad [MO] section ({exc})") from exc
    if not mos:
        return data
    alpha, beta = _orbital_sets(mos)
    if alpha is None:
        alpha, beta = beta, None

    def wave(shells):
        return Wavefunction(mol, shells, alpha[0], alpha[1], beta[0] if beta else None, beta[1] if beta else None,
                            source=p.name)

    wf = wave(first)
    label = "orca" if from_orca else "standard"
    err = wf.norm_error()
    if err is not None and err > NORM_TOL:
        for prim, flip, name in ((False, False, "standard"), (True, True, "orca"), (True, False, "bare_primitives"),
                                 (False, True, "orca_signs")):
            other = wave(build(prim, flip))
            e2 = other.norm_error()
            if e2 is not None and e2 < err:
                wf, err, label = other, e2, name
    data.wavefunction = wf
    data.convention = label
    data.norm_ok = None if err is None else err <= NORM_TOL
    data.symmetries = alpha[3]
    data.orbitals = OrbitalSet(first_number=0 if from_orca else 1,
                               occ_alpha=alpha[1], energy_alpha=alpha[2],
                               occ_beta=beta[1] if beta else None, energy_beta=beta[2] if beta else None)
    return data
