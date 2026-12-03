"""Spectral line broadening and IR / UV-Vis curve builders.

Broadening convention
---------------------
:func:`broaden` uses **area-normalized** line shapes so that a single stick of
position :math:`x_0` and intensity :math:`I` integrates to :math:`I`:

- Lorentzian (FWHM :math:`w`, HWHM :math:`\\gamma = w / 2`):

  .. math::
      L(x; x_0, w) = \\frac{1}{\\pi} \\frac{\\gamma}{(x - x_0)^2 + \\gamma^2}

- Gaussian (FWHM :math:`w`, :math:`\\sigma = w / (2\\sqrt{2\\ln 2})`):

  .. math::
      G(x; x_0, w) = \\frac{1}{\\sigma\\sqrt{2\\pi}}
          \\exp\\!\\left(-\\frac{(x - x_0)^2}{2\\sigma^2}\\right)

UV-Vis molar absorptivity convention
------------------------------------
For an electronic transition with oscillator strength :math:`f`, the integrated
decadic molar extinction coefficient :math:`\\varepsilon(\\tilde{\\nu})`
(:math:`\\mathrm{L\\,mol^{-1}\\,cm^{-1}}`) over wavenumber
:math:`\\tilde{\\nu}` (:math:`\\mathrm{cm^{-1}}`) satisfies (CODATA 2018):

.. math::
    \\int_{-\\infty}^{\\infty} \\varepsilon(\\tilde{\\nu})\\,d\\tilde{\\nu}
    = \\frac{N_A e^2}{40\\,\\varepsilon_0 m_e c^2 \\ln 10}\\, f
    \\approx 2.3153512 \\times 10^{8}\\, f \\quad (\\mathrm{L\\,mol^{-1}\\,cm^{-2}}).

Broadening is always performed in wavenumber space (using ``fwhm_ev`` converted
to :math:`\\mathrm{cm^{-1}}`) and evaluated on either an ``"nm"`` or ``"eV"``
axis via :math:`\\tilde{\\nu} = 10^7 / \\lambda_{\\mathrm{nm}}` or
:math:`\\tilde{\\nu} = 8065.5439\\,E_{\\mathrm{eV}}`.
"""

from __future__ import annotations

import math
from typing import Literal, Sequence

import numpy as np

from orcanvas.core.units import EV_TO_CM1, FOSC_TO_INT_EPS_CM1, ev_to_nm, nm_to_cm1

LineShape = Literal["lorentzian", "gaussian"]

_FWHM_TO_SIGMA: float = 1.0 / (2.0 * math.sqrt(2.0 * math.log(2.0)))
_INV_SQRT_2PI: float = 1.0 / math.sqrt(2.0 * math.pi)
_CHUNK_SIZE: int = 256


def broaden(
    positions: Sequence[float] | np.ndarray,
    intensities: Sequence[float] | np.ndarray,
    x: Sequence[float] | np.ndarray,
    fwhm: float,
    shape: LineShape = "lorentzian",
) -> np.ndarray:
    """Convolve discrete spectral sticks with an area-normalized line shape.

    Sticks whose position or intensity is NaN/non-finite are ignored.
    """
    if fwhm <= 0.0:
        raise ValueError(f"fwhm must be positive, got {fwhm}")

    x_arr = np.asarray(x, dtype=np.float64)
    pos_arr = np.asarray(positions, dtype=np.float64).ravel()
    int_arr = np.asarray(intensities, dtype=np.float64).ravel()
    if pos_arr.shape != int_arr.shape:
        raise ValueError(
            f"positions and intensities must have the same length, got {pos_arr.shape} vs {int_arr.shape}"
        )

    valid = np.isfinite(pos_arr) & np.isfinite(int_arr)
    pos_arr = pos_arr[valid]
    int_arr = int_arr[valid]

    y = np.zeros_like(x_arr, dtype=np.float64)
    if pos_arr.size == 0 or x_arr.size == 0:
        return y

    kind = shape.strip().lower()
    if kind not in ("lorentzian", "gaussian"):
        raise ValueError(f"shape must be 'lorentzian' or 'gaussian', got {shape!r}")

    x_flat = x_arr.ravel()
    y_flat = np.zeros_like(x_flat, dtype=np.float64)

    if kind == "lorentzian":
        gamma = 0.5 * fwhm
        gamma2 = gamma * gamma
        pref = gamma / math.pi
        for start in range(0, pos_arr.size, _CHUNK_SIZE):
            p = pos_arr[start : start + _CHUNK_SIZE, None]
            w = int_arr[start : start + _CHUNK_SIZE, None]
            dx = x_flat[None, :] - p
            y_flat += np.sum(w * (pref / (dx * dx + gamma2)), axis=0)
    else:
        sigma = fwhm * _FWHM_TO_SIGMA
        inv_2sigma2 = 1.0 / (2.0 * sigma * sigma)
        pref = _INV_SQRT_2PI / sigma
        for start in range(0, pos_arr.size, _CHUNK_SIZE):
            p = pos_arr[start : start + _CHUNK_SIZE, None]
            w = int_arr[start : start + _CHUNK_SIZE, None]
            dx = x_flat[None, :] - p
            y_flat += np.sum(w * (pref * np.exp(-(dx * dx) * inv_2sigma2)), axis=0)

    return y_flat.reshape(x_arr.shape)


def build_ir_spectrum(
    frequencies: Sequence[float] | np.ndarray,
    ir_intensity: Sequence[float] | np.ndarray,
    x: np.ndarray | None = None,
    *,
    fwhm: float = 20.0,
    shape: LineShape = "lorentzian",
    scale: float = 1.0,
    xmin: float = 0.0,
    xmax: float = 4000.0,
    npoints: int = 4001,
) -> tuple[np.ndarray, np.ndarray]:
    """Build a broadened IR absorption curve from harmonic frequencies and intensities.

    Parameters
    ----------
    frequencies:
        Vibrational frequencies in ``cm^-1``. Non-positive (imaginary /
        translational / rotational) modes are excluded.
    ir_intensity:
        IR integrated intensities in ``km/mol`` (NaN values are skipped).
    x:
        Optional wavenumber grid in ``cm^-1``. If omitted, a uniform grid on
        ``[xmin, xmax]`` with ``npoints`` points is created.
    fwhm:
        Full width at half maximum in ``cm^-1``.
    shape:
        ``"lorentzian"`` (default) or ``"gaussian"``.
    scale:
        Multiplicative frequency scaling factor (default ``1.0``).

    Returns
    -------
    (x, y):
        Wavenumber grid (``cm^-1``) and area-normalized broadened intensity
        (in ``km/(mol * cm^-1)``; integrating ``y`` over ``x`` recovers the sum
        of stick intensities in ``km/mol``).
    """
    freq_arr = np.asarray(frequencies, dtype=np.float64).ravel()
    int_arr = np.asarray(ir_intensity, dtype=np.float64).ravel()
    if freq_arr.shape != int_arr.shape:
        raise ValueError("frequencies and ir_intensity must have the same length")

    grid = np.linspace(xmin, xmax, npoints) if x is None else np.asarray(x, dtype=np.float64)
    mask = np.isfinite(freq_arr) & np.isfinite(int_arr) & (freq_arr > 0.0)
    if not np.any(mask):
        return grid, np.zeros_like(grid, dtype=np.float64)

    scaled_freq = freq_arr[mask] * scale
    y = broaden(scaled_freq, int_arr[mask], grid, fwhm=fwhm, shape=shape)
    return grid, y


def build_uvvis_spectrum(
    energies_ev: Sequence[float] | np.ndarray,
    fosc: Sequence[float] | np.ndarray,
    x: np.ndarray | None = None,
    *,
    fwhm_ev: float = 0.4,
    shape: LineShape = "gaussian",
    axis: Literal["nm", "ev", "eV", "cm-1", "cm^-1"] = "nm",
    xmin: float | None = None,
    xmax: float | None = None,
    npoints: int = 2001,
) -> tuple[np.ndarray, np.ndarray]:
    """Build a UV-Vis molar absorptivity curve ``epsilon`` (L mol^-1 cm^-1).

    Broadening is performed in wavenumber space using the exact oscillator
    strength integral ``int eps(nu_tilde) d(nu_tilde) = 2.3153512e8 * f``,
    then evaluated on a wavelength (``"nm"``), energy (``"eV"``), or
    wavenumber (``"cm-1"``) axis.
    """
    e_arr = np.asarray(energies_ev, dtype=np.float64).ravel()
    f_arr = np.asarray(fosc, dtype=np.float64).ravel()
    if e_arr.shape != f_arr.shape:
        raise ValueError("energies_ev and fosc must have the same length")

    axis_norm = _axis_name(axis)
    mask = np.isfinite(e_arr) & np.isfinite(f_arr) & (e_arr > 0.0) & (f_arr >= 0.0)
    e_valid = e_arr[mask]
    f_valid = f_arr[mask]
    grid = _electronic_grid(e_valid, fwhm_ev, axis_norm, x, xmin, xmax, npoints)

    if e_valid.size == 0 or grid.size == 0:
        return grid, np.zeros_like(grid, dtype=np.float64)

    sticks_cm1 = e_valid * EV_TO_CM1
    areas_cm1 = f_valid * FOSC_TO_INT_EPS_CM1
    fwhm_cm1 = fwhm_ev * EV_TO_CM1
    grid_cm1 = _grid_cm1(grid, axis_norm)
    eps = broaden(sticks_cm1, areas_cm1, grid_cm1, fwhm=fwhm_cm1, shape=shape)
    return grid, eps


def _axis_name(axis: str) -> str:
    axis_norm = axis.strip().lower()
    if axis_norm in ("cm-1", "cm^-1", "cm**-1"):
        axis_norm = "cm-1"
    if axis_norm not in ("nm", "ev", "cm-1"):
        raise ValueError(f"axis must be 'nm', 'eV', or 'cm-1', got {axis!r}")
    return axis_norm


def _grid_cm1(grid: np.ndarray, axis_norm: str) -> np.ndarray:
    if axis_norm == "nm":
        if np.any(grid <= 0.0):
            raise ValueError("Wavelength grid (nm) must contain strictly positive values")
        return nm_to_cm1(grid)
    if axis_norm == "ev":
        return grid * EV_TO_CM1
    return grid


def _electronic_grid(e_valid: np.ndarray, fwhm_ev: float, axis_norm: str, x, xmin, xmax,
                     npoints: int) -> np.ndarray:
    """Default plotting grid for an electronic spectrum (UV-Vis, ECD) on the chosen axis."""
    if x is not None:
        return np.asarray(x, dtype=np.float64)
    if axis_norm == "nm":
        if e_valid.size > 0:
            lams = ev_to_nm(e_valid)
            lo = max(50.0, float(np.min(lams)) - 80.0) if xmin is None else xmin
            hi = float(np.max(lams)) + 120.0 if xmax is None else xmax
        else:
            lo = 150.0 if xmin is None else xmin
            hi = 800.0 if xmax is None else xmax
    elif axis_norm == "ev":
        if e_valid.size > 0:
            lo = max(0.1, float(np.min(e_valid)) - 3.0 * fwhm_ev) if xmin is None else xmin
            hi = float(np.max(e_valid)) + 3.0 * fwhm_ev if xmax is None else xmax
        else:
            lo = 0.5 if xmin is None else xmin
            hi = 10.0 if xmax is None else xmax
    else:
        fwhm_cm1 = fwhm_ev * EV_TO_CM1
        if e_valid.size > 0:
            cm1_vals = e_valid * EV_TO_CM1
            lo = max(1000.0, float(np.min(cm1_vals)) - 3.0 * fwhm_cm1) if xmin is None else xmin
            hi = float(np.max(cm1_vals)) + 3.0 * fwhm_cm1 if xmax is None else xmax
        else:
            lo = 10000.0 if xmin is None else xmin
            hi = 80000.0 if xmax is None else xmax
    return np.linspace(lo, hi, npoints)


#: Δε = ν̃ · Σ R_i g(ν̃ − ν̃_i) / ROT_STRENGTH_TO_DEPS with R in esu² cm² (= cgs), the usual
#: conversion (e.g. Stephens / Harada) between rotatory strength and the CD band area:
#: ∫ Δε/ν̃ dν̃ = R / 2.296×10⁻³⁹.
ROT_STRENGTH_TO_DEPS: float = 2.296e-39


def build_ecd_spectrum(
    energies_ev: Sequence[float] | np.ndarray,
    rotatory_strength: Sequence[float] | np.ndarray,
    x: np.ndarray | None = None,
    *,
    fwhm_ev: float = 0.4,
    shape: LineShape = "gaussian",
    axis: Literal["nm", "ev", "eV", "cm-1", "cm^-1"] = "nm",
    xmin: float | None = None,
    xmax: float | None = None,
    npoints: int = 2001,
) -> tuple[np.ndarray, np.ndarray]:
    """ECD curve Δε (L mol⁻¹ cm⁻¹) from excitation energies and rotatory strengths in
    10⁻⁴⁰ cgs (ORCA's ``R`` column).  Signed: positive and negative Cotton effects."""
    e_arr = np.asarray(energies_ev, dtype=np.float64).ravel()
    r_arr = np.asarray(rotatory_strength, dtype=np.float64).ravel()
    if e_arr.shape != r_arr.shape:
        raise ValueError("energies_ev and rotatory_strength must have the same length")
    axis_norm = _axis_name(axis)
    mask = np.isfinite(e_arr) & np.isfinite(r_arr) & (e_arr > 0.0)
    e_valid, r_valid = e_arr[mask], r_arr[mask]
    grid = _electronic_grid(e_valid, fwhm_ev, axis_norm, x, xmin, xmax, npoints)
    if e_valid.size == 0 or grid.size == 0:
        return grid, np.zeros_like(grid, dtype=np.float64)
    nu = e_valid * EV_TO_CM1
    weights = nu * r_valid * 1e-40 / ROT_STRENGTH_TO_DEPS
    grid_cm1 = _grid_cm1(grid, axis_norm)
    return grid, broaden(nu, weights, grid_cm1, fwhm=fwhm_ev * EV_TO_CM1, shape=shape)


def build_vcd_spectrum(
    frequencies: Sequence[float] | np.ndarray,
    rotatory_strength: Sequence[float] | np.ndarray,
    x: np.ndarray | None = None,
    *,
    fwhm: float = 10.0,
    shape: LineShape = "lorentzian",
    scale: float = 1.0,
    xmin: float = 0.0,
    xmax: float = 4000.0,
    npoints: int = 4001,
) -> tuple[np.ndarray, np.ndarray]:
    """VCD curve Δε (L mol⁻¹ cm⁻¹) from harmonic frequencies (cm⁻¹) and rotatory strengths in
    10⁻⁴⁴ esu² cm² (ORCA's ``VCD-Intensity`` column)."""
    f_arr = np.asarray(frequencies, dtype=np.float64).ravel()
    r_arr = np.asarray(rotatory_strength, dtype=np.float64).ravel()
    if f_arr.shape != r_arr.shape:
        raise ValueError("frequencies and rotatory_strength must have the same length")
    grid = np.linspace(xmin, xmax, npoints) if x is None else np.asarray(x, dtype=np.float64)
    mask = np.isfinite(f_arr) & np.isfinite(r_arr) & (f_arr > 0.0)
    if not np.any(mask):
        return grid, np.zeros_like(grid, dtype=np.float64)
    nu = f_arr[mask] * scale
    weights = nu * r_arr[mask] * 1e-44 / ROT_STRENGTH_TO_DEPS
    return grid, broaden(nu, weights, grid, fwhm=fwhm, shape=shape)


#: hc/k in cm·K
_HC_OVER_K: float = 1.438776877


def raman_intensities(
    frequencies: Sequence[float] | np.ndarray,
    activity: Sequence[float] | np.ndarray,
    *,
    laser_nm: float = 532.0,
    temperature: float = 298.15,
) -> np.ndarray:
    """Relative Raman scattering intensities from activities S_i (Å⁴/amu):

    I_i ∝ (ν̃₀ − ν̃_i)⁴ S_i / (ν̃_i [1 − exp(−hcν̃_i/kT)])

    scaled so that the strongest line keeps the largest activity's value (so the curve stays on
    a comparable scale when the user switches between activity and intensity)."""
    f = np.asarray(frequencies, dtype=np.float64).ravel()
    s = np.asarray(activity, dtype=np.float64).ravel()
    out = np.full_like(f, np.nan)
    nu0 = 1e7 / laser_nm
    ok = np.isfinite(f) & np.isfinite(s) & (f > 0.0) & (f < nu0)
    if not np.any(ok):
        return out
    boltz = 1.0 - np.exp(-_HC_OVER_K * f[ok] / max(temperature, 1e-3))
    raw = (nu0 - f[ok]) ** 4 * s[ok] / (f[ok] * boltz)
    top = float(np.max(np.abs(raw)))
    if top > 0:
        raw *= float(np.max(np.abs(s[ok]))) / top
    out[ok] = raw
    return out
