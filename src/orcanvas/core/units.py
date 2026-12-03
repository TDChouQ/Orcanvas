"""CODATA 2018 physical constants and unit conversion helpers.

Internal units across Orcanvas are Angstrom (distance) and Hartree (energy).
"""

from __future__ import annotations

import math
from typing import TypeVar

import numpy as np

T = TypeVar("T", float, np.ndarray)

# CODATA 2018 recommended values
BOHR_TO_ANGSTROM: float = 0.529177210903
ANGSTROM_TO_BOHR: float = 1.0 / BOHR_TO_ANGSTROM

HARTREE_TO_EV: float = 27.211386245988
EV_TO_HARTREE: float = 1.0 / HARTREE_TO_EV

HARTREE_TO_KJ_MOL: float = 2625.4996394798254
KJ_MOL_TO_HARTREE: float = 1.0 / HARTREE_TO_KJ_MOL

HARTREE_TO_KCAL_MOL: float = HARTREE_TO_KJ_MOL / 4.184
KCAL_MOL_TO_HARTREE: float = 1.0 / HARTREE_TO_KCAL_MOL

HARTREE_TO_CM1: float = 219474.63136320
CM1_TO_HARTREE: float = 1.0 / HARTREE_TO_CM1

# Exact from 2019 SI redefinition (CODATA 2018):
# h = 6.62607015e-34 J*s, c = 299792458 m/s, e = 1.602176634e-19 C
_H_SI: float = 6.62607015e-34
_C_SI: float = 299792458.0
_E_SI: float = 1.602176634e-19
HC_EV_NM: float = (_H_SI * _C_SI / _E_SI) * 1e9  # 1239.8419843320026 eV*nm
EV_TO_CM1: float = 1e7 / HC_EV_NM  # 8065.54393734921 cm^-1 / eV
CM1_TO_EV: float = 1.0 / EV_TO_CM1

# Integrated molar absorptivity per unit oscillator strength:
# K = N_A * e^2 / (40 * eps0 * m_e * c^2 * ln(10))  [L mol^-1 cm^-2]
_NA_SI: float = 6.02214076e23
_EPS0_SI: float = 8.8541878128e-12
_ME_SI: float = 9.1093837015e-31
FOSC_TO_INT_EPS_CM1: float = (
    (_E_SI**2 / (4.0 * _EPS0_SI * _ME_SI * _C_SI**2))
    * (_NA_SI / (10.0 * math.log(10.0)))
)  # 2.3153512155272e8 L mol^-1 cm^-2


def bohr_to_angstrom(value: T) -> T:
    """Convert distance from Bohr (a0) to Angstrom."""
    return value * BOHR_TO_ANGSTROM


def angstrom_to_bohr(value: T) -> T:
    """Convert distance from Angstrom to Bohr (a0)."""
    return value * ANGSTROM_TO_BOHR


def hartree_to_ev(value: T) -> T:
    """Convert energy from Hartree (Eh) to electronvolts (eV)."""
    return value * HARTREE_TO_EV


def ev_to_hartree(value: T) -> T:
    """Convert energy from electronvolts (eV) to Hartree (Eh)."""
    return value * EV_TO_HARTREE


def hartree_to_kcal_mol(value: T) -> T:
    """Convert energy from Hartree (Eh) to kcal/mol."""
    return value * HARTREE_TO_KCAL_MOL


def kcal_mol_to_hartree(value: T) -> T:
    """Convert energy from kcal/mol to Hartree (Eh)."""
    return value * KCAL_MOL_TO_HARTREE


def hartree_to_kj_mol(value: T) -> T:
    """Convert energy from Hartree (Eh) to kJ/mol."""
    return value * HARTREE_TO_KJ_MOL


def kj_mol_to_hartree(value: T) -> T:
    """Convert energy from kJ/mol to Hartree (Eh)."""
    return value * KJ_MOL_TO_HARTREE


def hartree_to_cm1(value: T) -> T:
    """Convert energy from Hartree (Eh) to wavenumbers (cm^-1)."""
    return value * HARTREE_TO_CM1


def cm1_to_hartree(value: T) -> T:
    """Convert energy from wavenumbers (cm^-1) to Hartree (Eh)."""
    return value * CM1_TO_HARTREE


def ev_to_nm(value: T) -> T:
    """Convert photon energy in eV to wavelength in nm."""
    return HC_EV_NM / value


def nm_to_ev(value: T) -> T:
    """Convert wavelength in nm to photon energy in eV."""
    return HC_EV_NM / value


def ev_to_cm1(value: T) -> T:
    """Convert photon energy in eV to wavenumber in cm^-1."""
    return value * EV_TO_CM1


def cm1_to_ev(value: T) -> T:
    """Convert wavenumber in cm^-1 to photon energy in eV."""
    return value * CM1_TO_EV


def nm_to_cm1(value: T) -> T:
    """Convert wavelength in nm to wavenumber in cm^-1."""
    return 1e7 / value


def cm1_to_nm(value: T) -> T:
    """Convert wavenumber in cm^-1 to wavelength in nm."""
    return 1e7 / value


_ENERGY_TO_HARTREE: dict[str, float] = {
    "eh": 1.0,
    "hartree": 1.0,
    "au": 1.0,
    "ev": EV_TO_HARTREE,
    "kcal/mol": KCAL_MOL_TO_HARTREE,
    "kcal_mol": KCAL_MOL_TO_HARTREE,
    "kj/mol": KJ_MOL_TO_HARTREE,
    "kj_mol": KJ_MOL_TO_HARTREE,
    "cm-1": CM1_TO_HARTREE,
    "cm^-1": CM1_TO_HARTREE,
    "cm**-1": CM1_TO_HARTREE,
}


def convert_energy(value: T, from_unit: str, to_unit: str) -> T:
    """Convert energy between Eh, eV, kcal/mol, kJ/mol, and cm^-1."""
    src = from_unit.strip().lower()
    dst = to_unit.strip().lower()
    if src not in _ENERGY_TO_HARTREE:
        raise ValueError(f"Unsupported energy unit: {from_unit!r}")
    if dst not in _ENERGY_TO_HARTREE:
        raise ValueError(f"Unsupported energy unit: {to_unit!r}")
    if src == dst:
        return value
    return value * (_ENERGY_TO_HARTREE[src] / _ENERGY_TO_HARTREE[dst])
