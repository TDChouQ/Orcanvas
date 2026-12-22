"""Gaussian formatted checkpoint files (``.fchk``, ``.fch``): geometry, basis set, orbitals, charges.

The coefficients refer to normalised primitives; pure functions run 0, +1, −1, +2, −2 …, Cartesian
ones in the order of :data:`CARTESIAN_ORDER`, each normalised by itself.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from orcanvas.core.elements import get_element
from orcanvas.core.gto import BasisError, Shell, Wavefunction, cartesian_function, solid_harmonic
from orcanvas.core.molecule import Molecule
from orcanvas.core.units import BOHR_TO_ANGSTROM
from orcanvas.io.molden import CARTESIAN_ORDER as _MOLDEN_ORDER
from orcanvas.io.orca_types import OrbitalSet, OrcaResult, Vibrations


def _high_l_order(l: int) -> list[tuple[int, int, int]]:
    """zzzz, yzzz, yyzz … xxxx: how Gaussian lists Cartesian g functions and higher."""
    return [(i, j, l - i - j) for i in range(l + 1) for j in range(l - i + 1)]


CARTESIAN_ORDER = {l: _MOLDEN_ORDER[l] for l in range(4)} | {l: _high_l_order(l) for l in (4, 5, 6)}


class FchkError(ValueError):
    """The file is not a readable formatted checkpoint file."""


_HEAD = re.compile(r"^(.{40})   ([IRCHL])   (N=)?\s*(\S.*)?$")


def read_records(path: str | Path) -> tuple[list[str], dict[str, object]]:
    """(first two lines, {name: number, text or array})"""
    lines = Path(path).read_text(encoding="latin-1").splitlines()
    out: dict[str, object] = {}
    i = 2
    while i < len(lines):
        m = _HEAD.match(lines[i])
        i += 1
        if not m:
            continue
        name, kind, many, value = m.group(1).strip(), m.group(2), m.group(3), (m.group(4) or "").strip()
        if not many:
            try:
                out[name] = int(value) if kind == "I" else float(value.replace("D", "E")) if kind == "R" else value
            except ValueError as exc:
                raise FchkError(f"{Path(path).name}: bad value of {name!r}") from exc
            continue
        n = int(value)
        per_line = {"I": 6, "R": 5, "C": 5, "H": 9, "L": 72}[kind]
        rows = -(-n // per_line)
        body = lines[i:i + rows]
        i += rows
        if kind in "IR":
            try:
                a = np.array(" ".join(body).split(), dtype=np.int64 if kind == "I" else np.float64)
            except ValueError as exc:
                raise FchkError(f"{Path(path).name}: bad numbers in {name!r}") from exc
            if len(a) != n:
                raise FchkError(f"{Path(path).name}: {name!r} is incomplete (file truncated?)")
            out[name] = a
        else:
            width = {"C": 12, "H": 9, "L": 1}[kind]
            out[name] = "".join(ln.ljust(per_line * width) for ln in body).rstrip()
    return lines[:2], out


def _shells(rec: dict, natoms: int) -> list[Shell]:
    types, nprim = rec["Shell types"], rec["Number of primitives per shell"]
    atoms = rec["Shell to atom map"]
    exps, coefs = rec["Primitive exponents"], rec["Contraction coefficients"]
    sp = rec.get("P(S=P) Contraction coefficients")
    out = []
    at = 0
    for t, n, atom in zip(types.tolist(), nprim.tolist(), atoms.tolist()):
        e, c = exps[at:at + n], coefs[at:at + n]
        if not 1 <= atom <= natoms:
            raise BasisError(f"basis functions on atom {atom}, which is not in the file")
        p_funcs = [solid_harmonic(1, 1), solid_harmonic(1, -1), solid_harmonic(1, 0)]
        if t == -1:
            out.append(Shell(atom - 1, 0, e, c, [solid_harmonic(0, 0)]))
            out.append(Shell(atom - 1, 1, e, sp[at:at + n], p_funcs))
        elif t in (0, 1):
            out.append(Shell(atom - 1, t, e, c, p_funcs if t else [solid_harmonic(0, 0)]))
        else:
            l = abs(t)
            if t < 0:
                funcs = [solid_harmonic(l, 0)] + [solid_harmonic(l, s * m) for m in range(1, l + 1) for s in (1, -1)]
            elif l in CARTESIAN_ORDER:
                funcs = [cartesian_function(p) for p in CARTESIAN_ORDER[l]]
            else:
                raise BasisError(f"angular momentum l = {l} is not supported")
            out.append(Shell(atom - 1, l, e, c, funcs))
        at += n
    return out


def _vibrations(rec: dict, natoms: int) -> Vibrations | None:
    n = rec.get("Number of Normal Modes")
    e2, modes = rec.get("Vib-E2"), rec.get("Vib-Modes")
    if not n or e2 is None or modes is None or len(modes) != 3 * natoms * n or len(e2) < 4 * n:
        return None
    ir = e2[3 * n:4 * n]
    raman = e2[4 * n:5 * n] if len(e2) >= 5 * n else None
    if raman is not None and not np.any(raman):
        raman = None
    return Vibrations.from_real_modes(e2[:n], modes.reshape(n, natoms, 3), ir, raman_activity=raman,
                                      masses=rec.get("Vib-AtMass"))


def read_fchk(path: str | Path) -> tuple[Molecule, OrcaResult, Wavefunction | None, str]:
    """(molecule, result, wave function or None, why there is no wave function)"""
    p = Path(path)
    head, rec = read_records(p)
    if len(head) < 2 or "Atomic numbers" not in rec or "Current cartesian coordinates" not in rec:
        raise FchkError(f"{p.name}: not a formatted checkpoint file")
    z = rec["Atomic numbers"]
    xyz = rec["Current cartesian coordinates"].reshape(-1, 3) * BOHR_TO_ANGSTROM
    mol = Molecule([get_element(int(k)).symbol if k > 0 else "X" for k in z], xyz,
                   charge=int(rec.get("Charge", 0)), multiplicity=int(rec.get("Multiplicity", 1)))
    n = mol.natoms
    kind, method, basis = head[1][:10].strip(), head[1][10:40].strip(), head[1][40:].strip()
    res = OrcaResult(program="Gaussian", states_end=False, terminated_normally=True, charge=mol.charge,
                     multiplicity=mol.multiplicity, geometries=[mol])
    m = re.match(r"\S*?G(\d\d)Rev([A-Z])\.?(\d+)", str(rec.get("Gaussian Version", "")))
    if m:
        res.version = f"{m.group(1)} Rev. {m.group(2)}.{m.group(3)}"
    route = str(rec.get("Route", "")).strip()
    res.keywords = [route] if route else [" ".join(x for x in (kind, f"{method}/{basis}" if basis else method) if x)]
    scf = rec.get("SCF Energy")
    energy = rec.get("Total Energy", scf)
    if kind == "SP" and scf is not None and energy > scf + 1e-6:
        energy = scf                                    # excited states: the total energy is that of a root
    res.final_energy = float(energy) if energy is not None else None
    res.energies = [res.final_energy]
    for key, attr in (("Mulliken Charges", "mulliken_charges"), ("ESP Charges", "esp_charges"),
                      ("NPA Charges", "natural_charges"), ("Hirshfeld Charges", "hirshfeld_charges")):
        q = rec.get(key)
        if isinstance(q, np.ndarray) and len(q) == n:
            setattr(res, attr, q)
    mu = rec.get("Dipole Moment")
    if isinstance(mu, np.ndarray) and len(mu) == 3:
        res.dipole_vector_au = mu
        res.dipole_debye = float(np.linalg.norm(mu)) * 2.541746
    res.vibrations = _vibrations(rec, n)

    ea = rec.get("Alpha Orbital Energies")
    if ea is None:
        return mol, res, None, "no orbitals"
    eb = rec.get("Beta Orbital Energies")
    na, nb = int(rec.get("Number of alpha electrons", 0)), int(rec.get("Number of beta electrons", 0))
    occ_a = (np.arange(len(ea)) < na).astype(float)
    occ_b = None
    if eb is not None:
        occ_b = (np.arange(len(eb)) < nb).astype(float)
    else:
        occ_a = occ_a + (np.arange(len(ea)) < nb)
    res.orbitals = OrbitalSet(occ_a, ea, occ_b, eb, first_number=1)
    try:
        shells = _shells(rec, n)
        nbasis = sum(s.size for s in shells)
        ca = rec["Alpha MO coefficients"].reshape(len(ea), nbasis)
        cb = rec["Beta MO coefficients"].reshape(len(eb), nbasis) if eb is not None else None
        wf = Wavefunction(mol, shells, ca, occ_a, cb, occ_b, source=p.name)
    except (KeyError, ValueError, TypeError) as exc:      # BasisError is a ValueError
        return mol, res, None, str(exc)
    return mol, res, wf, ""
