"""Thermochemistry from frequencies, recomputed at any temperature and pressure.

The default options reproduce ORCA 6.1's own THERMOCHEMISTRY section (ideal gas, rigid rotor,
harmonic oscillator; vibrational entropy by Grimme's quasi-RRHO with a 100 cm⁻¹ reference
frequency, Chem. Eur. J. 2012, 18, 9955).  On top of that:

* any temperature and pressure, a frequency scaling factor;
* Head-Gordon's quasi-RRHO for the vibrational energy (Li et al., J. Phys. Chem. C 2015, 119,
  1840), or raising low frequencies to a floor (Truhlar's approach, Ribeiro et al., J. Phys.
  Chem. B 2011, 115, 14556);
* a standard-state change from 1 atm to a concentration (1 mol/L: +RT ln(c R T / p°)).

Imaginary frequencies are left out, as ORCA does.  Energies are in Eh.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Sequence

import numpy as np

from orcanvas.core.elements import get_element


def atomic_mass(symbol: str) -> float:
    return float(get_element(symbol).mass)

# CODATA 2018
H = 6.62607015e-34          # J s
C_CM = 2.99792458e10        # cm/s
KB = 1.380649e-23           # J/K
NA = 6.02214076e23
AMU = 1.66053906660e-27     # kg
EH_J = 4.3597447222071e-18  # J per Eh
ATM = 101325.0              # Pa
R_EH = KB / EH_J            # Boltzmann constant in Eh/K
BAV = 1.0e-44               # kg m², Grimme's average moment of inertia for the free rotor


@dataclass
class ThermoOptions:
    temperature: float = 298.15         # K
    pressure: float = 1.0               # atm
    scale: float = 1.0                  # frequency scaling factor (applied to every mode)
    qrrho_entropy: bool = True          # Grimme's quasi-RRHO for S(vib) (ORCA's default)
    qrrho_enthalpy: bool = False        # Head-Gordon's quasi-RRHO for E(vib)
    omega0: float = 100.0               # cm⁻¹, reference frequency of both
    alpha: float = 4.0                  # damping exponent of both
    raise_low: float | None = None      # cm⁻¹: modes below are raised to it (Truhlar); None: off
    concentration: float | None = None  # mol/L for the standard state; None: 1 atm gas
    symmetry_number: int | None = None  # None: from the output (or 1)


@dataclass
class ThermoResult:
    temperature: float
    pressure: float
    e_el: float
    zpe: float
    e_vib: float
    e_rot: float
    e_trans: float
    kt: float
    ts_el: float
    ts_vib: float
    ts_rot: float
    ts_trans: float
    conc_correction: float = 0.0        # G change for the standard state (Eh)
    modes: list[tuple[float, float, float]] = field(default_factory=list)   # (ν used, E(vib), T·S(vib))
    n_imaginary: int = 0
    symmetry_number: int = 1
    linear: bool = False
    #: amu, the masses used (isotopes included)
    total_mass: float = 0.0
    #: modes between 0 and 1 cm⁻¹ that were counted as vibrations (suspicious)
    n_tiny: int = 0

    @property
    def u(self) -> float:
        return self.e_el + self.zpe + self.e_vib + self.e_rot + self.e_trans

    @property
    def h(self) -> float:
        return self.u + self.kt

    @property
    def ts(self) -> float:
        return self.ts_el + self.ts_vib + self.ts_rot + self.ts_trans

    @property
    def g(self) -> float:
        return self.h - self.ts + self.conc_correction

    @property
    def g_corr(self) -> float:
        """G − E(el): what is added to an electronic energy from another calculation."""
        return self.g - self.e_el

    @property
    def h_corr(self) -> float:
        return self.h - self.e_el


def masses_for(symbols: Sequence[str], masses: Sequence[float] | None = None) -> np.ndarray:
    """The masses to use (amu): ``masses`` when given for every atom (isotopes), else the elements'."""
    if masses is not None and len(masses) == len(symbols):
        return np.asarray(masses, dtype=float)
    return np.array([atomic_mass(s) for s in symbols], dtype=float)


def has_isotopes(symbols: Sequence[str], masses: Sequence[float], tol: float = 0.01) -> bool:
    """Whether any mass differs from the element's standard mass by more than ``tol`` amu."""
    return any(abs(float(m) - atomic_mass(s)) > tol for s, m in zip(symbols, masses))


def rotational_constants(symbols: Sequence[str], coords: np.ndarray,
                         masses: Sequence[float] | None = None) -> tuple[np.ndarray, bool]:
    """Rotational constants (cm⁻¹, ascending moments: A ≥ B ≥ C) and whether the molecule is linear."""
    m = masses_for(symbols, masses)
    x = np.asarray(coords, dtype=float)
    if len(m) == 1:
        return np.zeros(3), False
    com = (m[:, None] * x).sum(0) / m.sum()
    r = x - com
    inertia = np.zeros((3, 3))
    for mi, ri in zip(m, r):
        inertia += mi * (np.dot(ri, ri) * np.eye(3) - np.outer(ri, ri))
    moments = np.sort(np.linalg.eigvalsh(inertia))             # amu Å²
    linear = moments[0] < 1e-3 * max(moments[2], 1e-12)
    si = moments * AMU * 1e-20                                 # kg m²
    with np.errstate(divide="ignore"):
        b = np.where(si > 1e-50, H / (8 * math.pi ** 2 * C_CM * np.maximum(si, 1e-60)), 0.0)
    return b, bool(linear)


def _vib_terms(nu: float, t: float, opt: ThermoOptions) -> tuple[float, float, float]:
    """(zero-point, thermal E(vib), T·S(vib)) of one mode in Eh; ``nu`` in cm⁻¹."""
    e_quant = H * C_CM * nu / EH_J                             # hν in Eh
    zpe = 0.5 * e_quant
    x = H * C_CM * nu / (KB * t)
    e_th = e_quant / math.expm1(x) if x < 700 else 0.0
    s_harm = R_EH * (x / math.expm1(x) - math.log(-math.expm1(-x))) if x < 700 else 0.0
    w = 1.0 / (1.0 + (opt.omega0 / nu) ** opt.alpha)
    if opt.qrrho_entropy:
        mu = H / (8 * math.pi ** 2 * nu * C_CM)                # free-rotor moment of inertia, kg m²
        mu_eff = mu * BAV / (mu + BAV)
        s_free = R_EH * (0.5 + math.log(math.sqrt(8 * math.pi ** 3 * mu_eff * KB * t) / H))
        s = w * s_harm + (1 - w) * s_free
    else:
        s = s_harm
    if opt.qrrho_enthalpy:                                     # Head-Gordon: blend with ½kT (free rotor)
        e_th_total = w * (zpe + e_th) + (1 - w) * 0.5 * R_EH * t
        e_th = e_th_total - zpe
    return zpe, e_th, t * s


def compute(frequencies: Sequence[float], symbols: Sequence[str], coords: np.ndarray, *, e_el: float,
            multiplicity: int = 1, symmetry_number: int | None = None,
            options: ThermoOptions | None = None, masses: Sequence[float] | None = None) -> ThermoResult:
    """Thermochemistry of one structure (frequencies in cm⁻¹ without the 6 / 5 zero modes).
    ``masses`` (amu, one per atom) override the elements' standard masses, e.g. for isotopes."""
    opt = options or ThermoOptions()
    t, p = float(opt.temperature), float(opt.pressure)
    sigma = int(opt.symmetry_number or symmetry_number or 1)
    freqs = np.asarray(frequencies, dtype=float) * opt.scale
    n_imag = int((freqs < 0).sum())
    real = [float(f) for f in freqs if f > 1e-3]
    # a "real" mode below 1 cm⁻¹ is a leftover rotation or translation, or a flat surface:
    # its entropy is huge either way (REVIEW_FABLE_4 S22)
    n_tiny = sum(1 for f in real if f < 1.0)
    if opt.raise_low:
        real = [max(f, opt.raise_low) for f in real]
    zpe = e_vib = ts_vib = 0.0
    modes = []
    for nu in real:
        z, e, ts = _vib_terms(nu, t, opt)
        zpe += z
        e_vib += e
        ts_vib += ts
        modes.append((nu, e, ts))
    kt = R_EH * t
    natoms = len(symbols)
    m_atoms = masses_for(symbols, masses)
    b, linear = rotational_constants(symbols, coords, m_atoms)
    if natoms == 1:
        e_rot, ts_rot = 0.0, 0.0
    elif linear:
        e_rot = kt
        theta = H * C_CM * b[2] / KB                           # the non-zero constant
        ts_rot = t * R_EH * (math.log(t / (sigma * theta)) + 1.0)
    else:
        e_rot = 1.5 * kt
        theta = H * C_CM * b / KB
        q_rot = math.sqrt(math.pi) / sigma * math.sqrt(t ** 3 / (theta[0] * theta[1] * theta[2]))
        ts_rot = t * R_EH * (math.log(q_rot) + 1.5)
    e_trans = 1.5 * kt
    mass = float(m_atoms.sum()) * AMU
    q_trans = (2 * math.pi * mass * KB * t / H ** 2) ** 1.5 * KB * t / (p * ATM)
    ts_trans = t * R_EH * (math.log(q_trans) + 2.5)
    ts_el = t * R_EH * math.log(max(1, int(multiplicity)))
    conc = 0.0
    if opt.concentration:
        # from 1 atm (p/RT) to c mol/L: ΔG = RT ln(c / (p°/RT)) with c in mol/m³
        c_gas = p * ATM / (KB * NA * t)                          # mol/m³ of the ideal gas
        conc = kt * math.log(opt.concentration * 1000.0 / c_gas)
    return ThermoResult(temperature=t, pressure=p, e_el=float(e_el), zpe=zpe, e_vib=e_vib, e_rot=e_rot,
                        e_trans=e_trans, kt=kt, ts_el=ts_el, ts_vib=ts_vib, ts_rot=ts_rot, ts_trans=ts_trans,
                        conc_correction=conc, modes=modes, n_imaginary=n_imag, symmetry_number=sigma,
                        linear=linear, total_mass=float(m_atoms.sum()), n_tiny=n_tiny)


def temperature_scan(frequencies, symbols, coords, *, e_el: float, multiplicity: int = 1,
                     symmetry_number: int | None = None, options: ThermoOptions | None = None,
                     temperatures: Sequence[float] = (), masses: Sequence[float] | None = None) -> list[ThermoResult]:
    base = options or ThermoOptions()
    out = []
    for t in temperatures:
        o = ThermoOptions(**{**base.__dict__, "temperature": float(t)})
        out.append(compute(frequencies, symbols, coords, e_el=e_el, multiplicity=multiplicity,
                           symmetry_number=symmetry_number, options=o, masses=masses))
    return out


TERMS = ("zpe", "e_vib", "e_rot", "e_trans", "kt", "ts_el", "ts_vib", "ts_rot", "ts_trans")


def from_result(result, options: ThermoOptions | None = None) -> ThermoResult | None:
    """Recompute the thermochemistry of a parsed ORCA output (None without frequencies).

    The geometry is the last one in the output, E(el) the one the THERMOCHEMISTRY section used
    (else the final single-point energy), and the symmetry number ORCA's unless the options set it.
    """
    vib = getattr(result, "vibrations", None)
    if vib is None or vib.frequencies is None or not len(result.geometries):
        return None
    mol = result.geometries[-1]
    e_el = result.thermo_terms.get("e_el") if result.thermo_terms else None
    if e_el is None:
        e_el = result.final_energy
    if e_el is None:
        return None
    mult = result.multiplicity or getattr(mol, "multiplicity", None) or 1
    return compute(vib.frequencies, mol.symbols, mol.coords, e_el=e_el, multiplicity=mult,
                   symmetry_number=result.symmetry_number, options=options,
                   masses=getattr(vib, "masses", None) if getattr(vib, "masses", None) is not None else result.masses)


def orca_terms(result) -> dict[str, float]:
    """ORCA's own printed terms in the same names as :class:`ThermoResult` (for comparison)."""
    t = dict(result.thermo_terms or {})
    if result.zpe is not None:
        t["zpe"] = result.zpe
    return {k: t[k] for k in TERMS + ("e_el",) if k in t}
