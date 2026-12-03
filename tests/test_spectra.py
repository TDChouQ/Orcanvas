"""Focused unit tests for orcanvas.core.spectra."""

from __future__ import annotations

import numpy as np
import pytest

from orcanvas.core.spectra import broaden, build_ir_spectrum, build_uvvis_spectrum
from orcanvas.core.units import FOSC_TO_INT_EPS_CM1, ev_to_nm, nm_to_cm1


@pytest.mark.parametrize("shape", ["lorentzian", "gaussian"])
def test_broaden_area_peak_and_fwhm(shape: str):
    x = np.linspace(0.0, 4000.0, 80001)
    x0 = 1600.0
    intensity = 55.3
    fwhm = 20.0

    y = broaden([x0], [intensity], x, fwhm=fwhm, shape=shape)

    # Peak position matches stick
    peak_x = x[int(np.argmax(y))]
    assert peak_x == pytest.approx(x0, abs=0.05)

    # Half-maximum occurs at x0 +/- fwhm/2
    peak_y = float(np.max(y))
    idx_half = int(np.argmin(np.abs(x - (x0 + 0.5 * fwhm))))
    assert y[idx_half] == pytest.approx(0.5 * peak_y, rel=1e-3)

    # Integral recovers stick intensity (Lorentzian has slow tails; allow ~1% truncation over +/-1600 cm^-1)
    area = float(np.trapezoid(y, x))
    rel_tol = 1e-2 if shape == "lorentzian" else 1e-5
    assert area == pytest.approx(intensity, rel=rel_tol)


def test_broaden_ignores_nan_and_empty():
    x = np.linspace(0.0, 100.0, 101)
    y = broaden([10.0, 50.0, float("nan")], [float("nan"), 2.0, 5.0], x, fwhm=5.0, shape="gaussian")
    assert x[int(np.argmax(y))] == pytest.approx(50.0, abs=1.0)
    assert np.allclose(broaden([], [], x, fwhm=5.0), 0.0)


def test_build_ir_spectrum_scaling_and_filtering():
    freqs = np.array([0.0, -500.0, 1600.0, 3800.0])
    ints = np.array([float("nan"), 10.0, 50.0, 20.0])

    x, y = build_ir_spectrum(freqs, ints, fwhm=20.0, scale=0.96, xmin=0.0, xmax=4500.0, npoints=9001)
    # Main peak should be at 1600 * 0.96 = 1536 cm^-1
    peak_x = x[int(np.argmax(y))]
    assert peak_x == pytest.approx(1536.0, abs=0.5)


def test_build_uvvis_spectrum_ev_and_nm():
    e0 = 5.0  # eV
    f0 = 0.25
    fwhm_ev = 0.4

    # On eV axis: integrate over wavenumber = eV * 8065.5439
    x_ev, eps_ev = build_uvvis_spectrum([e0], [f0], fwhm_ev=fwhm_ev, shape="gaussian", axis="eV", xmin=2.0, xmax=8.0, npoints=6001)
    assert x_ev[int(np.argmax(eps_ev))] == pytest.approx(e0, abs=0.01)

    nu_ev = x_ev * 8065.54393734921
    area_cm1 = float(np.trapezoid(eps_ev, nu_ev))
    assert area_cm1 == pytest.approx(f0 * FOSC_TO_INT_EPS_CM1, rel=1e-4)

    # On nm axis: peak aligns with ev_to_nm(e0) and wavenumber integral matches
    x_nm, eps_nm = build_uvvis_spectrum([e0], [f0], fwhm_ev=fwhm_ev, shape="gaussian", axis="nm", xmin=150.0, xmax=500.0, npoints=7001)
    assert x_nm[int(np.argmax(eps_nm))] == pytest.approx(ev_to_nm(e0), abs=0.2)

    nu_nm = nm_to_cm1(x_nm)[::-1]
    area_nm_cm1 = float(np.trapezoid(eps_nm[::-1], nu_nm))
    assert area_nm_cm1 == pytest.approx(f0 * FOSC_TO_INT_EPS_CM1, rel=1e-3)


def test_build_uvvis_spectrum_cm1():
    e0 = 5.0  # eV -> 40327.7 cm^-1
    f0 = 0.25
    x_cm1, eps_cm1 = build_uvvis_spectrum(
        [e0], [f0], fwhm_ev=0.4, shape="gaussian", axis="cm-1", xmin=20000.0, xmax=60000.0, npoints=4001
    )
    assert x_cm1[int(np.argmax(eps_cm1))] == pytest.approx(e0 * 8065.54393734921, abs=15.0)
    area = float(np.trapezoid(eps_cm1, x_cm1))
    assert area == pytest.approx(f0 * FOSC_TO_INT_EPS_CM1, rel=1e-4)
