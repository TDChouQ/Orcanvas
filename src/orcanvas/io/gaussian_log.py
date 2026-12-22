"""Gaussian output files (``.log``, ``.out``), Gaussian 09 and 16.

Read into the same :class:`~orcanvas.io.orca_types.OrcaResult` as an ORCA output: structures and
energies of every step, convergence of an optimisation, relaxed scans, IRC, vibrations, thermochemistry,
orbital energies, charges, dipole, excited states, NMR and the reason of a failure.

Several calculations in one file (``opt freq``, ``--Link1--``): structures are collected over all of
them, everything else is the last one's.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from orcanvas.core.elements import get_element
from orcanvas.core.molecule import Molecule
from orcanvas.io.nbo import attach, has_nbo
from orcanvas.io.orca_types import (
    ErrorInfo,
    ExcitedState,
    NmrShielding,
    OptCycle,
    OrbitalSet,
    OrcaResult,
    ScanParameter,
    Vibrations,
)

DEBYE_PER_AU = 2.541746
_F = r"[-+]?\d*\.\d+(?:[DEde][-+]?\d+)?"
_SCF = re.compile(rf"SCF Done:\s+E\((\S+?)\)\s*=\s*({_F})")
_CONV = {
    "Maximum Force": "max_gradient", "RMS     Force": "rms_gradient",
    "Maximum Displacement": "max_step", "RMS     Displacement": "rms_step",
}
#: text of a failure → error code for the GUI
_FAILURES = (
    ("Convergence failure -- run terminated", "scf_not_converged"),
    ("Number of steps exceeded", "opt_not_converged"),
    ("Optimization stopped", "opt_not_converged"),
    ("QPErr", "input_error"),
    ("The combination of multiplicity", "input_error"),
    ("Atomic number out of range", "input_error"),
    ("Out-of-memory error", "gaussian_error"),
    ("galloc:  could not allocate memory", "gaussian_error"),
    ("Erroneous write", "gaussian_error"),
    ("No space left on device", "gaussian_error"),
    ("Small interatomic distances encountered", "gaussian_error"),
    ("Linear angle in", "gaussian_error"),
    ("FormBX had a problem", "gaussian_error"),
    ("Error in internal coordinate system", "gaussian_error"),
)


def _num(tok: str) -> float:
    return float(tok.replace("D", "E").replace("d", "e"))


def is_gaussian_output(head: str) -> bool:
    return "Entering Gaussian System" in head or "Gaussian, Inc." in head or \
        re.search(r"^ Gaussian \d\d:\s", head, re.M) is not None


def _orientation(lines: list[str], i: int) -> tuple[np.ndarray, np.ndarray, int]:
    """(atomic numbers, coordinates, next line) of the table whose title is line ``i``; dummy atoms
    (−1) and the translation vectors of periodic calculations (−2) are left out."""
    k = i + 5
    z, xyz = [], []
    while k < len(lines):
        t = lines[k].split()
        if len(t) != 6:
            break
        if int(t[1]) >= 0:
            z.append(int(t[1]))
            xyz.append([float(x) for x in t[3:6]])
        k += 1
    return np.array(z, dtype=int), np.array(xyz, dtype=float).reshape(-1, 3), k


def _columns(line: str) -> list[float]:
    """Numbers after ``--``; fields that ran together ("-19.13-10.2") are taken apart."""
    return [float("nan") if "*" in x else float(x)
            for x in re.findall(r"-?\d+\.\d+|\*{3,}", line.partition("--")[2])]


def _atom_values(lines: list[str], i: int) -> tuple[list[list[float]], int]:
    """Rows "  1  C   -0.12  0.05 ..." starting at line ``i``."""
    rows = []
    while i < len(lines):
        t = lines[i].split()
        if len(t) < 3 or not t[0].isdigit() or not re.match(r"[A-Z][a-z]?$", t[1]):
            break
        rows.append([_num(x) for x in t[2:]])
        i += 1
    return rows, i


def _route(lines: list[str], i: int) -> tuple[str, int]:
    """The route section that starts at line ``i`` (cut at column 71 without regard to words)."""
    text = ""
    while i < len(lines) and not lines[i].lstrip().startswith("----"):
        text += lines[i][1:].rstrip("\n")
        i += 1
    return " ".join(text.split()), i


class _Modes:
    def __init__(self) -> None:
        self.freq: list[float] = []
        self.data: dict[str, list[float]] = {}
        self.disp: list[np.ndarray] = []

    _ROWS = {"IR Inten": "ir", "Raman Activ": "raman", "Depolar (P)": "depol", "Rot. str.": "vcd"}

    def read_block(self, lines: list[str], i: int, natoms: int) -> int:
        """One group of up to three modes; ``i`` is its " Frequencies -- " line."""
        f = _columns(lines[i])
        self.freq += f
        i += 1
        while i < len(lines) and not lines[i].split()[:2] == ["Atom", "AN"]:
            if not lines[i].strip():
                return i
            name = lines[i].partition("--")[0].strip()
            for key, attr in self._ROWS.items():
                if name.startswith(key) and "--" in lines[i]:
                    self.data.setdefault(attr, []).extend(_columns(lines[i])[:len(f)])
            i += 1
        i += 1                                           # "  Atom  AN      X      Y      Z ..."
        block = np.zeros((len(f), natoms, 3))
        for _ in range(natoms):
            t = lines[i].split() if i < len(lines) else []
            if len(t) < 2 + 3 * len(f) or not t[0].isdigit() or int(t[0]) > natoms:
                break
            a = int(t[0]) - 1
            block[:, a, :] = np.array([float(x) for x in t[2:2 + 3 * len(f)]]).reshape(len(f), 3)
            i += 1
        self.disp.extend(block)
        return i

    def result(self, masses) -> Vibrations | None:
        n = len(self.freq)
        if not n or len(self.disp) != n:
            return None

        def col(name):
            v = self.data.get(name)
            return v if v is not None and len(v) == n else None

        return Vibrations.from_real_modes(self.freq, np.array(self.disp), col("ir"), raman_activity=col("raman"),
                                          raman_depolarization=col("depol"), vcd=col("vcd"), masses=masses)


def _value(coords: np.ndarray, atoms: tuple[int, ...]) -> float:
    """Distance (Å), angle or dihedral (degrees) of 2, 3 or 4 atoms."""
    p = coords[list(atoms)]
    if len(atoms) == 2:
        return float(np.linalg.norm(p[0] - p[1]))
    if len(atoms) == 3:
        u, v = p[0] - p[1], p[2] - p[1]
        return float(np.degrees(np.arccos(np.clip(u @ v / np.linalg.norm(u) / np.linalg.norm(v), -1, 1))))
    b0, b1, b2 = p[0] - p[1], p[2] - p[1], p[3] - p[2]
    b1 = b1 / np.linalg.norm(b1)
    v, w = b0 - (b0 @ b1) * b1, b2 - (b2 @ b1) * b1
    return float(np.degrees(np.arctan2(np.cross(b1, v) @ w, v @ w)))


_SCAN_KIND = {2: "bond", 3: "angle", 4: "dihedral"}


def parse_gaussian_log(path: str | Path) -> OrcaResult:
    from orcanvas.io.textenc import read_text

    return parse_gaussian_text(read_text(Path(path)))


def parse_gaussian_text(text: str) -> OrcaResult:  # noqa: C901 - one pass over the file
    lines = text.splitlines()
    res = OrcaResult(program="Gaussian")
    standard: list[tuple[np.ndarray, np.ndarray]] = []
    inputs: list[tuple[np.ndarray, np.ndarray]] = []
    #: one entry per structure: [index in inputs, index in standard, energy]
    steps: list[list] = []
    routes: list[str] = []
    orb: dict[str, list[float]] = {}
    modes: _Modes | None = None
    masses: list[float] = []
    scan_defs: list[tuple[tuple[int, ...], int, float]] = []
    points: list[int] = []                              # steps at which an optimisation (scan point) ended
    seconds, have_time = 0.0, False
    irc_open, direction = False, 1
    table: list[list[float]] = []                       # rigid scan: number, variables ..., energies ...
    names: list[str] = []
    scan_point: int | None = None
    last_failure: ErrorInfo | None = None
    n = 0
    i = 0

    def step() -> list:
        if not steps:
            steps.append([None, None, None])
        return steps[-1]

    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s:
            i += 1
            continue

        if s in ("Input orientation:", "Z-Matrix orientation:"):
            z, xyz, i = _orientation(lines, i)
            if len(z):
                n = len(z)
                inputs.append((z, xyz))
                steps.append([len(inputs) - 1, None, None])
            continue
        if s == "Standard orientation:":
            z, xyz, i = _orientation(lines, i)
            if len(z):
                n = len(z)
                standard.append((z, xyz))
                # the same structure as the input orientation just before it, else a new one
                if steps and steps[-1][1] is None and steps[-1][2] is None:
                    steps[-1][1] = len(standard) - 1
                else:
                    steps.append([None, len(standard) - 1, None])
            continue

        if s.startswith("SCF Done:"):
            m = _SCF.search(ln)
            if m:
                step()[2] = float(m.group(2))
        elif "EUMP2 =" in ln:
            step()[2] = _num(ln.split("EUMP2 =")[1].split()[0])
        elif s.startswith("CCSD(T)="):
            step()[2] = _num(s.split("=")[1].split()[0])
        elif s.startswith("DE(Corr)=") and "E(CORR)=" in s:
            step()[2] = _num(s.split("E(CORR)=")[1].split()[0])
        elif s.startswith("ONIOM: extrapolated energy ="):
            step()[2] = _num(s.split("=")[1].split()[0])
        elif s.startswith("ITN=") and " E=" in s:       # CASSCF, GVB
            m = re.search(rf" E=\s*({_F})", s)
            if m:
                step()[2] = _num(m.group(1))
        elif s.startswith("Energy=") and "NIter=" in s:  # molecular mechanics
            step()[2] = _num(s.split("=")[1].split()[0])
        elif s.startswith("Total Energy, E(TD-HF/TD-DFT)") and routes and re.search(r"\bopt|\bfreq", routes[-1], re.I):
            step()[2] = _num(s.split("=")[1])
        elif s.startswith("S**2 before annihilation"):
            m = re.search(rf"before annihilation\s+({_F})", s)
            if m:
                res.s2 = float(m.group(1))

        elif s.startswith("#") and i and lines[i - 1].lstrip().startswith("----"):
            text_, i = _route(lines, i)
            routes.append(text_)
            continue
        elif s.startswith("Charge =") and "Multiplicity" in s:
            m = re.search(r"Charge\s*=\s*(-?\d+)\s+Multiplicity\s*=\s*(\d+)", s)
            if m:
                res.charge, res.multiplicity = int(m.group(1)), int(m.group(2))
        elif s.startswith("Gaussian ") and "Rev" in s and res.version is None:
            m = re.match(r"Gaussian (\d\d):\s+\S*Rev([A-Z])\.?(\d+)", s)
            if m:
                res.version = f"{m.group(1)} Rev. {m.group(2)}.{m.group(3)}"
        elif s.startswith("Full point group"):
            res.point_group = s.split()[3]

        elif s.startswith(("Alpha  occ. eigenvalues", "Alpha virt. eigenvalues", "Beta  occ. eigenvalues",
                           "Beta virt. eigenvalues")):
            key = ("a" if s.startswith("Alpha") else "b") + ("o" if " occ." in s else "v")
            if key == "ao" and (i == 0 or "eigenvalues" not in lines[i - 1]):
                orb = {}
            orb.setdefault(key, []).extend(_columns(ln))

        elif re.match(r"Mulliken (atomic )?charges( and spin densities)?:", s):
            rows, i = _atom_values(lines, i + 2)
            if len(rows) == n and n:
                a = np.array([r[:2] + [np.nan] * (2 - len(r[:2])) for r in rows])
                res.mulliken_charges = a[:, 0]
                res.mulliken_spins = a[:, 1] if "spin" in s else None
            continue
        elif s.startswith("ESP charges:"):
            rows, i = _atom_values(lines, i + 2)
            if len(rows) == n and n:
                res.esp_charges = np.array([r[0] for r in rows])
            continue
        elif s.startswith("Hirshfeld charges, spin densities"):
            rows, i = _atom_values(lines, i + 2)
            if len(rows) == n and n:
                res.hirshfeld_charges = np.array([r[0] for r in rows])
                spins = np.array([r[1] for r in rows])
                res.hirshfeld_spins = spins if np.any(np.abs(spins) > 1e-6) else None
            continue
        elif s.startswith("Dipole moment (field-independent basis, Debye):") and i + 1 < len(lines):
            v = re.findall(rf"=\s*({_F})", lines[i + 1])
            if len(v) >= 3:
                mu = np.array([float(x) for x in v[:3]])
                res.dipole_vector_au = mu / DEBYE_PER_AU
                res.dipole_debye = float(np.linalg.norm(mu))

        elif s.startswith("Item") and "Threshold" in s and "Converged?" in s:
            cyc = OptCycle()
            for k in range(i + 1, min(i + 5, len(lines))):
                for name, attr in _CONV.items():
                    if lines[k].strip().startswith(name):
                        t = lines[k][len(name) + 1:].split()
                        try:
                            setattr(cyc, attr, float(t[0]))
                            cyc.criteria[attr] = (float(t[1]), t[2] == "YES")
                        except (IndexError, ValueError):
                            pass
            e = [x[2] for x in steps if x[2] is not None]
            if len(e) > 1:
                cyc.energy_change = e[-1] - e[-2]
            res.opt_cycles.append(cyc)
            i += 5
            continue
        elif s.startswith("Step number") and "on scan point" in s:
            scan_point = int(re.search(r"on scan point\s+(\d+)", s).group(1))
        elif s.startswith("Optimization completed"):
            res.opt_status = "converged"
            if scan_point is None or scan_point == len(points) + 1:     # not the check after a freq job
                points.append(len(steps) - 1)
        elif s.startswith("Optimization stopped"):
            res.opt_status = "not_converged"
        elif s.startswith("The following ModRedundant input section has been read:"):
            i += 1
            while i < len(lines) and lines[i].strip():
                t = lines[i].split()
                nums = [k for k in t[1:] if re.fullmatch(r"\d+", k)]
                if "S" in t[1:]:
                    at = t.index("S", 1)
                    atoms = tuple(int(k) - 1 for k in t[1:at] if k.isdigit())
                    if len(atoms) in _SCAN_KIND and at + 2 < len(t) + 0 and nums:
                        scan_defs.append((atoms, int(t[at + 1]), _num(t[at + 2])))
                i += 1
            continue

        elif re.match(r"! \S+\s+[RAD]\([\d,]+\)\s+-?[\d.]+\s+Scan\s+!", s):
            atoms = tuple(int(k) - 1 for k in re.findall(r"\d+", s.split()[2]))
            if atoms not in [d[0] for d in scan_defs]:
                scan_defs.append((atoms, 0, 0.0))        # number of steps not known (GIC input)
        elif s.startswith("Summary of the potential surface scan:"):
            names, table = lines[i + 1].split()[1:], []
            i += 3
            while i < len(lines) and re.fullmatch(rf"\s*\d+(\s+{_F})+\s*", lines[i]):
                table.append([float(x) for x in lines[i].split()])
                i += 1
            continue

        elif s.startswith("Frequencies -- "):
            if modes is None or (modes.freq and i > 2 and _first_group(lines, i)):
                modes = _Modes()
                res.n_vibration_blocks += 1
            i = modes.read_block(lines, i, n)
            continue
        elif s.startswith("Temperature ") and "Kelvin." in s and re.match(rf"Temperature\s+{_F}\s", s):
            t = s.split()
            res.temperature_k = float(t[1])
            if "Pressure" in t:
                res.pressure_atm = float(t[t.index("Pressure") + 1])
            masses = []
        elif re.match(r"Atom\s+\d+ has atomic number", s):
            masses.append(float(s.split()[-1]))
        elif s.startswith("Rotational symmetry number"):
            res.symmetry_number = int(float(s.split()[-1].rstrip(".")))
        elif s.startswith("Zero-point correction="):
            res.zpe = float(s.split("=")[1].split()[0])
        elif s.startswith("Sum of electronic and thermal Enthalpies="):
            res.enthalpy = float(s.split("=")[1])
        elif s.startswith("Thermal correction to Gibbs Free Energy="):
            res.gibbs_correction = float(s.split("=")[1])
        elif s.startswith("Sum of electronic and thermal Free Energies="):
            res.gibbs_energy = float(s.split("=")[1])

        elif s.startswith("Excited State ") and " eV " in s:
            m = re.match(r"Excited State\s+(\d+):\s+(\S+)\s+(-?[\d.]+) eV\s+(-?[\d.]+) nm\s+f=\s*([\d.]+)", s)
            if m:
                if m.group(1) == "1":
                    res.excited_states = []
                label = m.group(2)
                mult = {"Singlet": 1, "Doublet": 2, "Triplet": 3, "Quartet": 4, "Quintet": 5}.get(label.split("-")[0])
                res.excited_states.append(ExcitedState(energy_ev=float(m.group(3)), wavelength_nm=float(m.group(4)),
                                                       fosc=float(m.group(5)), label=label, multiplicity=mult))
        elif "Rotatory Strengths (R) in cgs" in s and i + 1 < len(lines):
            length = "R(length)" in lines[i + 1]
            velocity = "R(velocity)" in lines[i + 1]
            k = i + 2
            while k < len(lines) and lines[k].split() and lines[k].split()[0].isdigit():
                t = lines[k].split()
                a = int(t[0]) - 1
                if a < len(res.excited_states) and len(t) >= 5:
                    if length:
                        res.excited_states[a].rotatory_strength = _num(t[4])
                    elif velocity:
                        res.excited_states[a].rotatory_velocity = _num(t[4])
                k += 1

        elif "Isotropic =" in s and "Anisotropy =" in s:
            m = re.match(rf"(\d+)\s+([A-Z][a-z]?)\s+Isotropic =\s*({_F})\s+Anisotropy =\s*({_F})", s)
            if m:
                if m.group(1) == "1":
                    res.nmr_shieldings = []
                res.nmr_shieldings.append(NmrShielding(int(m.group(1)) - 1, m.group(2), float(m.group(3)),
                                                       float(m.group(4))))
        elif s.startswith("Total nuclear spin-spin coupling J (Hz):"):
            j, i = _lower_triangle(lines, i + 1, n)
            res.nmr_couplings = {(b, a): j[a, b] for a in range(n) for b in range(a) if np.isfinite(j[a, b])}
            continue

        elif s.startswith("Point Number:") and "Path Number:" in s:
            t = s.split()
            irc_open = True
            if t[2] == "0":
                res.irc_points = []                      # another IRC in the same file
            res.irc_points.append([int(t[2]), direction, 0.0, len(steps) - 1])
        elif s.startswith("Point Number") and s.endswith("path direction."):
            direction = 2 if "REVERSE" in s else 1
        elif s.startswith("NET REACTION COORDINATE UP TO THIS POINT =") and irc_open:
            res.irc_points[-1][2] = float(s.split("=")[1])

        elif s.startswith("Elapsed time:"):
            t = [float(x) for x in re.findall(r"[\d.]+", s)[:4]]
            if len(t) == 4:
                seconds += t[0] * 86400 + t[1] * 3600 + t[2] * 60 + t[3]
                have_time = True
        elif s.startswith("Normal termination of Gaussian"):
            res.terminated_normally = True
            last_failure = None
        elif s.startswith("Entering Link 1") or s.startswith("Initial command:"):
            res.terminated_normally = False
            if s.startswith("Entering Link 1"):
                res.n_jobs += 1
        elif s.startswith("Error termination"):
            res.terminated_normally = False
            if last_failure is None:
                last_failure = ErrorInfo("gaussian_error", s)
        else:
            for needle, code in _FAILURES:
                if needle in s:
                    if last_failure is None or last_failure.code == "gaussian_error":
                        last_failure = ErrorInfo(code, s.strip("* "))
                    break
        i += 1

    res.n_jobs = max(1, res.n_jobs - 1)
    if last_failure is not None and not res.terminated_normally:
        res.errors.append(last_failure)
    if have_time:
        res.run_time_s = seconds
    res.keywords = list(dict.fromkeys(routes[:1])) or []
    res.input_text = ""
    _finish(res, steps, inputs, standard, routes, orb, modes, masses, scan_defs, points, _archive(lines))
    if table and not res.scan_parameters:
        _rigid_scan(res, names, np.array(table))
    if any(has_nbo(ln) for ln in lines):
        attach(res, lines)
    return res


def _first_group(lines: list[str], i: int) -> bool:
    """True when the " Frequencies -- " line ``i`` starts a new list (its modes are 1, 2, 3)."""
    for k in range(i - 1, max(0, i - 4), -1):
        t = lines[k].split()
        if t and all(x.isdigit() for x in t):
            return t[0] == "1"
    return False


def _lower_triangle(lines: list[str], i: int, n: int) -> tuple[np.ndarray, int]:
    out = np.full((n, n), np.nan)
    cols: list[int] = []
    while i < len(lines):
        t = lines[i].split()
        if t and all(x.isdigit() for x in t):
            cols = [int(x) - 1 for x in t]
        elif len(t) >= 2 and t[0].isdigit() and cols and re.fullmatch(_F, t[1]):
            r = int(t[0]) - 1
            for c, v in zip(cols, t[1:]):
                if r < n and c < n:
                    out[r, c] = _num(v)
        else:
            break
        i += 1
    return out, i


#: energies of the archive entry, the most accurate method first
_LEVELS = ("CCSD(T)", "QCISD(T)", "BD(T)", "CCSD", "QCISD", "BD", "CCD", "MP5", "MP4SDTQ", "MP4SDQ", "MP4DQ", "MP3", "CISD",
           "CID", "MP2", "HF")


def _archive(lines: list[str]) -> dict[str, float]:
    """Energies in the archive entry at the end ("1\\1\\GINC-..."); lists (scans) are left out."""
    end = len(lines)
    for i in range(len(lines) - 1, max(-1, len(lines) - 20000), -1):
        t = lines[i]
        if re.match(r"\s1[\\|]1[\\|]", t):
            text = ""
            for ln in lines[i:end]:
                text += ln[1:].rstrip("\r\n")
                if ln.rstrip().endswith("@"):
                    break
            out = {}
            for item in re.split(r"[\\|]", text):
                key, eq, value = item.partition("=")
                if eq and key in _LEVELS and re.fullmatch(_F, value.strip()):
                    out[key] = _num(value)
            return out
    return {}


#: columns of the table of a rigid scan that are energies, not variables
_SCAN_ENERGIES = re.compile(r"SCF|MP\d.*|CC.*|CI.*|QCI.*|BD.*|TD.*|CAS.*|E.*", re.I)


def _rigid_scan(res: OrcaResult, names: list[str], table: np.ndarray) -> None:
    n_var = next((k for k, x in enumerate(names) if _SCAN_ENERGIES.fullmatch(x)), len(names))
    if len(table) != len(res.geometries) or len(table) < 2 or not n_var:
        return
    energies = np.array([np.nan if e is None else e for e in res.energies], dtype=float)
    for k in range(n_var):
        v = table[:, k + 1]
        if np.ptp(v) > 0:
            res.scan_parameters.append(ScanParameter(names[k], (), float(v[0]), float(v[-1]), len(np.unique(v)),
                                                     values=v, energies=energies))
    if res.scan_parameters:
        res.scan_parameter = res.scan_parameters[0]
        res.scan_steps = list(range(len(table)))


def _rotation(standard, inputs, steps) -> np.ndarray | None:
    """Rotation from the standard to the input orientation of the last structure printed in both."""
    for a, b, _e in reversed(steps):
        if a is None or b is None:
            continue
        x, y = standard[b][1], inputs[a][1]
        u, _s, vt = np.linalg.svd((x - x.mean(axis=0)).T @ (y - y.mean(axis=0)))
        d = np.sign(np.linalg.det(vt.T @ u.T)) or 1.0
        return vt.T @ np.diag([1.0, 1.0, d]) @ u.T
    return None


def _finish(res: OrcaResult, steps, inputs, standard, routes, orb, modes, masses, scan_defs, points, archive) -> None:
    route = " ".join(routes).lower()
    kinds = [k for k, pat in (("OPT", r"\bf?opt\b|\bopt="), ("FREQ", r"\bfreq"), ("IRC", r"\birc"), ("NMR", r"\bnmr"),
                              ("TD", r"\btd\b|\btda\b")) if re.search(pat, route)]
    res.job_types = sorted(kinds)
    if re.search(r"\btda\b", route):
        res.tddft_tda = True
    elif re.search(r"\btd\b", route):
        res.tddft_tda = False

    # one orientation for the whole file: a structure must not jump between two of them
    placed = [st[0] is not None or st[1] is not None for st in steps]
    renumber = np.maximum(np.cumsum(placed) - 1, 0).astype(int)
    steps = [st for st, ok in zip(steps, placed) if ok]
    use_std = bool(standard) and all(st[1] is not None for st in steps) and not res.irc_points
    seen = []
    for st in steps:
        z, xyz = standard[st[1]] if use_std else inputs[st[0]] if st[0] is not None else standard[st[1]]
        seen.append((z, xyz, st[2]))
    charge = res.charge if res.charge is not None else 0
    mult = res.multiplicity if res.multiplicity is not None else 1
    index = []                                          # step → index of its geometry
    for z, xyz, energy in seen:
        same = res.geometries and len(res.geometries[-1].symbols) == len(z) \
            and np.allclose(res.geometries[-1].coords, xyz, atol=1e-6)
        if same:                                        # printed again (freq after opt, properties)
            if energy is not None:
                res.energies[-1] = energy
        else:
            mol = Molecule([get_element(int(k)).symbol if k > 0 else "X" for k in z], xyz, charge=charge,
                           multiplicity=mult)
            res.geometries.append(mol)
            res.energies.append(energy)
        index.append(len(res.geometries) - 1)
    points = [int(renumber[k]) for k in points if k >= 0]
    res.irc_points = [q[:3] + [index[renumber[q[3]]]] for q in res.irc_points if index and q[3] >= 0]
    known = [e for _z, _x, e in seen if e is not None]
    res.final_energy = known[-1] if known else None
    if archive and "TD" not in kinds:
        # with numerical derivatives the last energies printed belong to displaced structures
        best = next((archive[k] for k in _LEVELS if k in archive), None)
        single = archive.get("HF")
        if best is not None and (res.final_energy is None or abs(res.final_energy - best) > 1e-6):
            # a level the parser does not follow step by step (CBS, MP4 ...) or a displaced structure
            res.final_energy = best
            if res.energies and (len(res.energies) == 1 or res.energies[-1] is None):
                res.energies[-1] = best
        elif single is not None and res.final_energy is None:
            res.final_energy = single
    turn = None
    if standard and not use_std:                        # frames in the input orientation: turn the vectors there
        turn = _rotation(standard, inputs, steps)
        if res.dipole_vector_au is not None:
            res.dipole_vector_au = turn @ res.dipole_vector_au if turn is not None else None

    if "ao" in orb:
        ea = np.array(orb["ao"] + orb.get("av", []))
        na = len(orb["ao"])
        if "bo" in orb or "bv" in orb:
            eb = np.array(orb.get("bo", []) + orb.get("bv", []))
            res.orbitals = OrbitalSet((np.arange(len(ea)) < na).astype(float), ea,
                                      (np.arange(len(eb)) < len(orb.get("bo", []))).astype(float), eb, first_number=1)
        else:
            res.orbitals = OrbitalSet(2.0 * (np.arange(len(ea)) < na), ea, first_number=1)

    n = res.geometries[-1].natoms if res.geometries else 0
    if modes is not None:
        ok = len(masses) == n
        res.vibrations = modes.result(np.array(masses) if ok else None)
        if res.vibrations is not None and res.vibrations.modes.shape[1] != n:
            res.vibrations = None                       # of an earlier calculation on another molecule
        if res.vibrations is not None and turn is not None:
            res.vibrations.modes = res.vibrations.modes @ turn.T
        res.masses = list(masses) if ok else None
    if res.enthalpy is not None and res.gibbs_energy is not None:
        res.entropy_correction = res.gibbs_energy - res.enthalpy
    if res.temperature_k is not None:
        res.thermo_temperatures = [res.temperature_k]
    if res.enthalpy is not None and res.gibbs_energy is not None and res.gibbs_correction is not None:
        res.thermo_terms = {"e_el": res.gibbs_energy - res.gibbs_correction, "qrrho": 0.0}

    if "OPT" in kinds and res.opt_status is None:
        res.opt_status = "incomplete"
    if res.opt_status == "converged" and any(e.code == "opt_not_converged" for e in res.errors):
        res.opt_status = "not_converged"
    res.opt_converged = None if res.opt_status is None else res.opt_status == "converged"

    if scan_defs and len(points) > 1:
        at = [index[min(k, len(index) - 1)] for k in points]
        energies = np.array([res.energies[k] if res.energies[k] is not None else np.nan for k in at], dtype=float)
        for atoms, count, size in scan_defs:
            v = np.array([_value(res.geometries[k].coords, atoms) for k in at])
            if len(atoms) == 4:
                v = np.degrees(np.unwrap(np.radians(v)))
            known = count > 0
            res.scan_parameters.append(ScanParameter(
                _SCAN_KIND[len(atoms)], atoms, float(v[0]), float(v[0] + count * size) if known else float(v[-1]),
                count + 1 if known else len(np.unique(np.round(v, 2))), values=v, energies=energies))
        res.scan_parameter = res.scan_parameters[0]
        res.scan_steps = at
