"""Energies of several ORCA outputs side by side: electronic energy, thermal corrections,
relative energies (reaction energies, barriers), and the common "single point at a higher
level + thermal correction from the frequency run" combination (no Qt).
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np

from orcanvas.io.outputs import parse_steps

EH_TO = {"kcal/mol": 627.5094740631, "kJ/mol": 2625.4996394799, "eV": 27.211386245988, "Eh": 1.0}
#: quantities that can be compared; "g_comb" = E(el) of this file + G correction of its frequency run
QUANTITIES = ("e", "h", "g", "g_comb")
#: an imaginary frequency below this (cm-1, absolute) is counted
IMAG_THRESHOLD_CM1 = 10.0
#: structures of a single point and a frequency run are "the same" below this RMSD (Å)
SAME_GEOMETRY_RMSD = 0.01


@dataclass
class EnergyRow:
    path: Path
    method: str = ""
    natoms: int = 0
    charge: int | None = None
    multiplicity: int | None = None
    terminated: bool = False
    opt_status: str | None = None
    e: float | None = None            # final single-point energy (Eh)
    zpe: float | None = None
    h: float | None = None            # total enthalpy
    g: float | None = None            # final Gibbs free energy
    g_corr: float | None = None       # G - E(el)
    temperature_k: float | None = None
    n_imag: int | None = None         # None: no frequency calculation
    lowest_freq: float | None = None
    error: str = ""
    #: the parts of ``method``: without the solvation, and the solvation alone ("CPCM(water)", "")
    level: str = ""
    solvation: str = ""
    program: str = ""                 # "ORCA 6.1.1"
    job_types: tuple[str, ...] = ()
    pressure_atm: float | None = None
    s2: float | None = None
    #: frequency run whose G correction this row borrows (for g_comb), if any
    thermo_from: Path | None = None
    thermo_g_corr: float | None = None
    #: ... and its row: another file's, or another calculation of this file
    thermo_row: "EnergyRow | None" = field(default=None, repr=False)
    #: an output with several calculations ($new_job, %compound): which one this row is (the last),
    #: how many there are, and the rows of the others (their frequencies can be borrowed)
    step: int = 1
    n_steps: int = 1
    steps: "list[EnergyRow]" = field(default_factory=list, repr=False)
    geometry: np.ndarray | None = None
    symbols: tuple[str, ...] = ()
    #: what a thermochemistry recalculation needs (frequency runs only)
    freqs: np.ndarray | None = None
    #: amu per atom as ORCA used them (isotopes); None: standard masses
    masses: np.ndarray | None = None
    symmetry_number: int | None = None
    thermo_e_el: float | None = None
    #: ORCA's own (zpe, h, g, g_corr, temperature_k), kept while recomputed values are shown
    orca_thermo: tuple | None = None
    #: True while zpe/h/g/g_corr come from :func:`apply_thermo` rather than the output
    recomputed: bool = False

    @property
    def label(self) -> str:
        """File name, with "[2/2]" when the row is one of several calculations of the file."""
        return self.path.name + (f" [{self.step}/{self.n_steps}]" if self.n_steps > 1 else "")

    @property
    def thermo_label(self) -> str:
        """Where a borrowed G correction comes from: file, calculation and method."""
        t = self.thermo_row
        if t is None:
            return self.thermo_from.name if self.thermo_from is not None else ""
        return t.label + (f", {t.method}" if t.method else "")

    @property
    def g_comb(self) -> float | None:
        """E(el) + G correction: this file's own correction, else the paired frequency run's."""
        if self.e is None:
            return None
        if self.g_corr is not None:
            return self.e + self.g_corr
        if self.thermo_g_corr is not None:
            return self.e + self.thermo_g_corr
        return None

    def value(self, quantity: str) -> float | None:
        return self.g_comb if quantity == "g_comb" else getattr(self, quantity)


def _method(input_text: str) -> tuple[str, str]:
    """(method and basis, solvation) of an ORCA input; empty when it cannot be read."""
    if not input_text:
        return "", ""
    try:
        from orcanvas.inputgen.from_input import spec_from_input_text

        s = spec_from_input_text(input_text).spec
    except Exception:  # noqa: BLE001 - only a label
        return "", ""
    parts = [s.method]
    from orcanvas.inputgen.catalog import METHOD_BY_KEYWORD

    info = METHOD_BY_KEYWORD.get(s.method.upper())
    if s.basis and not (info and info.composite):
        parts.append(s.basis)
    return " ".join(p for p in parts if p), f"{s.solvation}({s.solvent})" if s.solvation != "none" else ""


#: words of a Gaussian route section that do not change the level of theory
_GAUSSIAN_JOB_RE = re.compile(r"^(#[npt]?$|opt|freq|sp$|geom|guess|pop|nosymm|symmetry|iop|test$|gfinput|scf=)",
                              re.IGNORECASE)


def _gaussian_method(route: str) -> tuple[str, str]:
    words = [w for w in route.split() if not _GAUSSIAN_JOB_RE.match(w)]
    return (" ".join(w for w in words if not w.lower().startswith("scrf")),
            " ".join(w for w in words if w.lower().startswith("scrf")))


def read_row(path: str | Path) -> EnergyRow:
    """One output → one row; a file that cannot be read gives a row with ``error`` set.

    An output with several calculations gives the row of its last one, with everything in it from
    that calculation; the others are in ``row.steps``."""
    p = Path(path)
    try:
        results = parse_steps(p)
    except Exception as exc:  # noqa: BLE001
        return EnergyRow(p, error=str(exc))
    rows = [_row(p, r) for r in results]
    rows[-1].steps = rows[:-1]
    return rows[-1]


def _row(p: Path, r) -> EnergyRow:
    row = EnergyRow(p, step=r.step, n_steps=max(1, len(r.steps)))
    route = " ".join(r.keywords).lstrip("# ")
    row.level, row.solvation = _method(r.input_text) if r.program == "ORCA" else _gaussian_method(route)
    row.method = " ".join(x for x in (row.level, row.solvation) if x) if r.program == "ORCA" else route
    row.program = f"{r.program} {r.version or ''}".strip()
    row.job_types, row.pressure_atm, row.s2 = tuple(r.job_types), r.pressure_atm, r.s2
    row.charge, row.multiplicity = r.charge, r.multiplicity
    row.terminated = r.terminated_normally
    row.opt_status = r.opt_status
    row.e = r.final_energy
    row.zpe, row.h, row.g, row.g_corr = r.zpe, r.enthalpy, r.gibbs_energy, r.gibbs_correction
    row.temperature_k = r.temperature_k
    if r.vibrations is not None and len(r.vibrations.frequencies):
        f = np.asarray(r.vibrations.frequencies, float)
        row.freqs = f
        row.symmetry_number = r.symmetry_number
        row.thermo_e_el = r.thermo_terms.get("e_el", r.final_energy) if r.thermo_terms else r.final_energy
        if r.vibrations.masses is not None:
            row.masses = np.asarray(r.vibrations.masses, float)
        real = f[np.abs(f) >= 1e-6]
        row.n_imag = int(np.count_nonzero(f < -IMAG_THRESHOLD_CM1))
        row.lowest_freq = float(real.min()) if real.size else None
    if r.geometries:
        g = r.geometries[-1]
        row.natoms, row.geometry, row.symbols = g.natoms, np.asarray(g.coords, float), tuple(g.symbols)
    if r.errors:
        row.error = r.errors[0].code
    return row


def _rmsd(a: np.ndarray, b: np.ndarray) -> float:
    """RMSD after removing translation and rotation (Kabsch)."""
    a = a - a.mean(axis=0)
    b = b - b.mean(axis=0)
    u, _s, vt = np.linalg.svd(a.T @ b)
    d = np.sign(np.linalg.det(u @ vt))
    r = u @ np.diag([1.0, 1.0, d]) @ vt
    return float(np.sqrt(np.mean(np.sum((a @ r - b) ** 2, axis=1))))


def pair_thermo(rows: Sequence[EnergyRow]) -> None:
    """For each row without its own G correction, find a frequency run with the same atoms in
    the same order and the same structure (RMSD < 0.01 Å) — preferably in the same folder — and
    borrow its G correction (the usual "high-level single point + low-level frequencies").
    Charge and multiplicity must be the same too.  Another calculation of the same file comes
    first: ``$new_job`` and ``%compound`` run optimisation, frequencies and single point in one."""
    freq_rows = [f for r in rows for f in (r, *r.steps) if f.g_corr is not None and f.geometry is not None]
    for r in rows:
        r.thermo_from, r.thermo_g_corr, r.thermo_row = None, None, None
        if r.g_corr is not None or r.e is None or r.geometry is None:
            continue
        best = None
        for f in freq_rows:
            if f is r or f.symbols != r.symbols or f.charge != r.charge or f.multiplicity != r.multiplicity:
                continue
            d = _rmsd(r.geometry, f.geometry)
            if d < SAME_GEOMETRY_RMSD:
                # same file first, then same folder, then closest
                key = (f.path != r.path, f.path.parent != r.path.parent, d)
                if best is None or key < best[0]:
                    best = (key, f)
        if best is not None:
            r.thermo_from, r.thermo_g_corr, r.thermo_row = best[1].path, best[1].g_corr, best[1]


def apply_thermo(rows: Sequence[EnergyRow], options=None) -> int:
    """Recompute ZPE, H, G and the G correction of every frequency run under ``options``
    (:class:`orcanvas.analysis.thermo.ThermoOptions`), or go back to ORCA's own values with None;
    then pair single points with frequency runs again.  Returns how many rows were recomputed."""
    from orcanvas.analysis import thermo

    n = 0
    for r in [f for row in rows for f in (row, *row.steps)]:
        if r.orca_thermo is None:
            r.orca_thermo = (r.zpe, r.h, r.g, r.g_corr, r.temperature_k)
        r.zpe, r.h, r.g, r.g_corr, r.temperature_k = r.orca_thermo
        r.recomputed = False
        if options is None or r.freqs is None or r.geometry is None or r.thermo_e_el is None:
            continue
        res = thermo.compute(r.freqs, r.symbols, r.geometry, e_el=r.thermo_e_el, multiplicity=r.multiplicity or 1,
                             symmetry_number=r.symmetry_number, options=options, masses=r.masses)
        r.zpe, r.h, r.g, r.g_corr, r.temperature_k = res.zpe, res.h, res.g, res.g_corr, res.temperature
        r.recomputed = True
        n += 1
    pair_thermo(rows)
    return n


def read_rows(paths: Iterable[str | Path]) -> list[EnergyRow]:
    rows = [read_row(p) for p in paths]
    pair_thermo(rows)
    return rows


def relative(rows: Sequence[EnergyRow], quantity: str, reference: Sequence[int], unit: str = "kcal/mol"
             ) -> list[float | None]:
    """Each row's ``quantity`` minus the sum over the ``reference`` rows (e.g. A + B), in
    ``unit``. None where a value is missing."""
    if quantity not in QUANTITIES or unit not in EH_TO:
        raise ValueError(f"unknown quantity or unit: {quantity}, {unit}")
    refs = [rows[i].value(quantity) for i in reference]
    if not reference or any(v is None for v in refs):
        return [None] * len(rows)
    base = float(sum(refs))
    k = EH_TO[unit]
    return [None if r.value(quantity) is None else (r.value(quantity) - base) * k for r in rows]


def _formula(counts: dict[str, int]) -> str:
    """Hill order: C, H, then the rest alphabetically (``{"O": 1, "H": 2}`` → ``H2O``)."""
    keys = sorted(counts, key=lambda s: (s != "C", s != "H" if "C" in counts else False, s))
    return "".join(f"{k}{counts[k] if counts[k] != 1 else ''}" for k in keys if counts[k])


def atom_balance(rows: Sequence[EnergyRow], reference: Sequence[int]) -> list[str | None]:
    """For each row, what its atoms differ by from the reference rows together (REVIEW_FABLE_4 S3):
    ``None`` when they match or it cannot be told, else e.g. ``"+H2O"``, ``"−HCl"`` or ``"+H −Cl"``."""
    from collections import Counter

    out: list[str | None] = [None] * len(rows)
    if not reference or any(not rows[i].symbols for i in reference):
        return out
    ref: Counter = Counter()
    for i in reference:
        ref.update(s.capitalize() for s in rows[i].symbols)
    for k, r in enumerate(rows):
        if k in reference or not r.symbols:
            continue
        mine = Counter(s.capitalize() for s in r.symbols)
        more, less = dict(mine - ref), dict(ref - mine)
        if more or less:
            out[k] = " ".join(x for x in (f"+{_formula(more)}" if more else "",
                                          f"−{_formula(less)}" if less else "") if x)
    return out


def thermo_temperatures(rows: Sequence[EnergyRow], quantity: str) -> list[float]:
    """The different temperatures (K) of the thermochemistry behind ``quantity`` in the table;
    more than one means the H / G values are not comparable (REVIEW_FABLE_4 S3)."""
    if quantity == "e":
        return []
    temps = set()
    for r in rows:
        if r.value(quantity) is None:
            continue
        src = r if r.g_corr is not None else r.thermo_row
        if src is not None and src.temperature_k is not None:
            temps.add(round(float(src.temperature_k), 2))
    return sorted(temps) if len(temps) > 1 else []


def write_csv(path: str | Path, rows: Sequence[EnergyRow], quantity: str, reference: Sequence[int],
              unit: str = "kcal/mol", thermo_note: str = "") -> None:
    rel = relative(rows, quantity, reference, unit)
    with Path(path).open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["file", "folder", "method", "charge", "multiplicity", "terminated", "n_imag", "lowest_freq_cm1",
                    "E_el_Eh", "ZPE_Eh", "H_Eh", "G_Eh", "G_corr_Eh", "G_comb_Eh", "G_corr_from", "T_K",
                    f"d{quantity}_{unit.replace('/', '_per_')}", "reference", "thermo",
                    "calculation", "G_corr_calculation", "G_corr_method"])
        for i, (r, d) in enumerate(zip(rows, rel)):
            def f(v, fmt="{:.8f}"):
                return "" if v is None else fmt.format(v)
            w.writerow([r.path.name, str(r.path.parent), r.method, f(r.charge, "{}"), f(r.multiplicity, "{}"),
                        r.terminated, f(r.n_imag, "{}"), f(r.lowest_freq, "{:.2f}"), f(r.e), f(r.zpe), f(r.h),
                        f(r.g), f(r.g_corr), f(r.g_comb), r.thermo_from.name if r.thermo_from else "",
                        f(r.temperature_k, "{:.2f}"), f(d, "{:.3f}"), "yes" if i in reference else "",
                        thermo_note if r.recomputed else ("ORCA" if r.g_corr is not None else ""),
                        f"{r.step} of {r.n_steps}" if r.n_steps > 1 else "",
                        f"{r.thermo_row.step} of {r.thermo_row.n_steps}"
                        if r.thermo_row is not None and r.thermo_row.n_steps > 1 else "",
                        r.thermo_row.method if r.thermo_row is not None else ""])
