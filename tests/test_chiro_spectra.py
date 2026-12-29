"""Raman, VCD and ECD: parsing of ORCA 6.1 output, curve builders and the spectrum panel."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from orcanvas.core.spectra import (
    ROT_STRENGTH_TO_DEPS,
    build_ecd_spectrum,
    build_vcd_spectrum,
    raman_intensities,
)
from orcanvas.io.orca_out import parse_orca_output

DATA = Path(__file__).parent / "data" / "orca611"
CHIRO = DATA / "chiro"


def test_raman_table_parsed():
    v = parse_orca_output(CHIRO / "ch2o_raman.out").vibrations
    assert v is not None and v.raman_activity is not None
    assert np.all(np.isnan(v.raman_activity[:6]))
    assert v.raman_activity[10] == pytest.approx(188.168769)
    assert v.raman_depolarization[10] == pytest.approx(0.165816)
    assert v.vcd is None


def test_vcd_table_parsed():
    v = parse_orca_output(CHIRO / "methyloxirane_vcd.out").vibrations
    assert v is not None and v.vcd is not None and v.raman_activity is None
    assert np.count_nonzero(np.isfinite(v.vcd)) == 24
    assert v.vcd[6] == pytest.approx(-3.14)
    assert v.vcd[12] == pytest.approx(31.08)
    assert v.frequencies[12] == pytest.approx(985.0, abs=0.1)


def test_cd_rotatory_strengths_both_gauges():
    states = parse_orca_output(CHIRO / "methyloxirane_ecd.out").excited_states
    assert len(states) == 10
    assert states[0].rotatory_strength == pytest.approx(38.72911)
    assert states[0].rotatory_velocity == pytest.approx(26.97077)
    assert states[2].rotatory_strength == pytest.approx(-26.99152)
    # sum rule-ish sanity: signs present on both sides
    r = [s.rotatory_strength for s in states]
    assert min(r) < 0 < max(r)


def test_achiral_cd_is_zero_and_plain_tddft_unchanged():
    states = parse_orca_output(DATA / "ch2o_tddft.out").excited_states
    assert all(s.rotatory_strength == pytest.approx(0.0, abs=1e-9) for s in states)
    assert states[0].fosc > 0 or states[0].energy_ev > 0


def test_cd_band_area():
    # ∫ Δε/ν̃ dν̃ = R / 2.296e-39 for a single narrow line (Gaussian; ν̃ ≈ ν̃_i over the band)
    x = np.linspace(60000, 70000, 40001)
    nu_ev = 65000 / 8065.5439
    _, y = build_ecd_spectrum([nu_ev], [10.0], x, fwhm_ev=0.05, axis="cm-1")
    area = np.trapezoid(y / x, x)
    assert area == pytest.approx(10e-40 / ROT_STRENGTH_TO_DEPS, rel=2e-3)
    _, yv = build_vcd_spectrum([1000.0], [-5.0], np.linspace(900, 1100, 20001), fwhm=2.0, shape="gaussian")
    assert np.trapezoid(yv / np.linspace(900, 1100, 20001), np.linspace(900, 1100, 20001)) == pytest.approx(
        -5e-44 / ROT_STRENGTH_TO_DEPS, rel=2e-3)


def test_ecd_signs_follow_rotatory_strengths():
    states = parse_orca_output(CHIRO / "methyloxirane_ecd.out").excited_states
    e = [s.energy_ev for s in states]
    r = [s.rotatory_strength for s in states]
    x, y = build_ecd_spectrum(e, r, axis="ev", fwhm_ev=0.1)
    # at the first (isolated, positive) state the curve is positive
    i = int(np.argmin(np.abs(x - e[0])))
    assert y[i] > 0
    # and it is negative near the third state (−27, neighbours small or of the same sign)
    j = int(np.argmin(np.abs(x - e[2])))
    assert y[j] < 0


def test_raman_intensity_conversion():
    f = np.array([np.nan, 500.0, 3000.0])
    s = np.array([np.nan, 10.0, 10.0])
    inten = raman_intensities(f, s, laser_nm=532.0, temperature=298.15)
    assert np.isnan(inten[0])
    # low-frequency modes are boosted by 1/ν̃ and the Bose factor
    assert inten[1] > inten[2]
    assert np.nanmax(inten) == pytest.approx(10.0)


def test_spectrum_panel_sources(qtbot, tmp_path):
    from orcanvas.gui.panels.spectrum import SpectrumPanel
    from orcanvas.io.registry import load_file

    panel = SpectrumPanel()
    qtbot.addWidget(panel)

    def sources():
        return [panel.combo_source.itemData(i) for i in range(panel.combo_source.count())]

    panel.set_document(load_file(CHIRO / "ch2o_raman.out"))
    assert sources() == ["ir", "raman"]
    panel.set_source("raman")
    assert not panel.combo_raman.isHidden() and panel.spin_laser.isHidden()
    panel.combo_raman.setCurrentIndex(1)
    assert not panel.spin_laser.isHidden()
    out = tmp_path / "raman.csv"
    panel.write_csv(out)
    assert "# Sticks (Raman)" in out.read_text(encoding="utf-8")

    panel.set_document(load_file(CHIRO / "methyloxirane_vcd.out"))
    assert sources() == ["ir", "vcd"]
    panel.set_source("vcd")
    panel.ensure_drawn()
    lo, hi = panel.ax.get_ylim()
    assert lo == pytest.approx(-hi)
    assert panel.ax.get_xlim()[0] > panel.ax.get_xlim()[1]

    panel.set_document(load_file(CHIRO / "methyloxirane_ecd.out"))
    assert sources() == ["uvvis", "ecd"]
    panel.set_source("ecd")
    assert not panel.combo_gauge.isHidden()
    panel.ensure_drawn()
    lo, hi = panel.ax.get_ylim()
    assert lo < 0 < hi
    first = panel._last_stick_y[0]
    panel.combo_gauge.setCurrentIndex(1)
    panel.ensure_drawn()
    assert panel._last_stick_y[0] != first
    out = tmp_path / "ecd.csv"
    panel.write_csv(out)
    assert "R_velocity_1e-40_cgs" in out.read_text(encoding="utf-8")

    panel.set_document(load_file(DATA / "ch2o_tddft.out"))     # achiral: CD table of zeros
    assert sources() == ["uvvis"]

    panel.set_document(load_file(DATA / "benzene_optfreq.out"))
    assert sources() == ["ir"]
    assert panel.combo_raman.isHidden() and panel.combo_gauge.isHidden()
