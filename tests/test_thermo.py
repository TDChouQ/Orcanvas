"""Thermochemistry recomputed from frequencies, checked against ORCA 6.1.1's own section."""

from pathlib import Path

import numpy as np
import pytest

from orcanvas.analysis import thermo
from orcanvas.io.orca_out import parse_orca_output

DATA = Path(__file__).parent / "data" / "orca611"
KCAL = 627.509474

FILES = ["benzene_optfreq.out", "co2_optfreq.out", "hcn_optts_freq.out", "nh3_planar_freq.out",
         "h2o_optfreq.out", "chiro/methyloxirane_vcd.out", "chiro/ch2o_raman.out"]


@pytest.mark.parametrize("name", FILES)
def test_matches_orca(name):
    r = parse_orca_output(DATA / name)
    res = thermo.from_result(r, thermo.ThermoOptions(temperature=r.temperature_k))
    ref = thermo.orca_terms(r)
    assert set(thermo.TERMS) <= set(ref)
    for k in thermo.TERMS:
        assert getattr(res, k) == pytest.approx(ref[k], abs=5e-7), k
    assert res.g == pytest.approx(r.gibbs_energy, abs=1e-6)
    assert res.g_corr == pytest.approx(r.gibbs_correction, abs=1e-6)
    assert res.h == pytest.approx(r.enthalpy, abs=1e-6)


def test_parser_reads_the_section():
    r = parse_orca_output(DATA / "co2_optfreq.out")
    assert r.point_group == "D(inf)h" and r.symmetry_number == 2
    assert r.thermo_terms["qrrho"] == 1.0 and r.thermo_terms["cutoff"] == 1.0
    assert r.thermo_terms["e_el"] == pytest.approx(-186.38822299)
    res = thermo.from_result(r)
    assert res.linear and res.e_rot == pytest.approx(res.kt)


def test_imaginary_modes_left_out():
    r = parse_orca_output(DATA / "hcn_optts_freq.out")
    res = thermo.from_result(r)
    assert res.n_imaginary == 1
    assert len(res.modes) == 3 * 3 - 6 - 1


def test_standard_state_one_molar():
    r = parse_orca_output(DATA / "h2o_optfreq.out")
    gas = thermo.from_result(r)
    sol = thermo.from_result(r, thermo.ThermoOptions(concentration=1.0))
    # RT ln(24.46) at 298.15 K: the textbook 1.89 kcal/mol
    assert (sol.g - gas.g) * KCAL == pytest.approx(1.894, abs=0.002)
    assert sol.h == gas.h


def test_temperature_and_pressure():
    r = parse_orca_output(DATA / "benzene_optfreq.out")
    base = thermo.from_result(r)
    hot = thermo.from_result(r, thermo.ThermoOptions(temperature=500.0))
    assert hot.zpe == pytest.approx(base.zpe)
    assert hot.h > base.h and hot.g < base.g
    p2 = thermo.from_result(r, thermo.ThermoOptions(pressure=2.0))
    # S(trans) drops by R ln 2
    assert (base.ts_trans - p2.ts_trans) == pytest.approx(thermo.R_EH * 298.15 * np.log(2.0), rel=1e-9)
    scan = thermo.temperature_scan(r.vibrations.frequencies, r.geometries[-1].symbols, r.geometries[-1].coords,
                                   e_el=-229.2, symmetry_number=12, temperatures=[200, 300, 400])
    gs = [s.g for s in scan]
    assert gs[0] > gs[1] > gs[2]


def test_scaling_and_low_mode_treatments():
    r = parse_orca_output(DATA / "chiro/methyloxirane_vcd.out")
    base = thermo.from_result(r)
    scaled = thermo.from_result(r, thermo.ThermoOptions(scale=0.97))
    assert scaled.zpe == pytest.approx(base.zpe * 0.97, rel=1e-9)
    rrho = thermo.from_result(r, thermo.ThermoOptions(qrrho_entropy=False))
    assert rrho.ts_vib != base.ts_vib and rrho.zpe == base.zpe
    raised = thermo.from_result(r, thermo.ThermoOptions(raise_low=100.0, qrrho_entropy=False))
    assert min(m[0] for m in raised.modes) >= 100.0
    hg = thermo.from_result(r, thermo.ThermoOptions(qrrho_enthalpy=True))
    assert hg.zpe == base.zpe and hg.h != base.h


def test_qrrho_limits():
    """Far above ω0 quasi-RRHO equals RRHO; far below it gives the free-rotor entropy."""
    o = thermo.ThermoOptions()
    off = thermo.ThermoOptions(qrrho_entropy=False)
    hi = thermo._vib_terms(3000.0, 298.15, o)[2], thermo._vib_terms(3000.0, 298.15, off)[2]
    assert hi[0] == pytest.approx(hi[1], abs=1e-8)       # within 0.01 µEh
    lo = thermo._vib_terms(5.0, 298.15, o)[2]
    assert lo < thermo._vib_terms(5.0, 298.15, off)[2]


def test_atom_and_symmetry_override():
    res = thermo.compute([], ["Ar"], np.zeros((1, 3)), e_el=-527.0)
    assert res.e_rot == 0 and res.ts_rot == 0 and res.zpe == 0
    r = parse_orca_output(DATA / "benzene_optfreq.out")
    one = thermo.from_result(r, thermo.ThermoOptions(symmetry_number=1))
    assert one.symmetry_number == 1
    assert (one.ts_rot - thermo.from_result(r).ts_rot) == pytest.approx(thermo.R_EH * 298.15 * np.log(12), rel=1e-9)
    assert one.ts_rot == pytest.approx(0.01217776, abs=5e-7)   # ORCA's sn=1 row


def test_no_frequencies():
    r = parse_orca_output(DATA / "h2o_optfreq.out")
    r.vibrations = None
    assert thermo.from_result(r) is None


# XTB2 runs made for this check (tests/data/orca611/thermo): a non-default temperature and pressure,
# an open-shell radical, and modes below 150 cm⁻¹.  Low modes make ORCA's quasi-RRHO entropy differ
# from Grimme's formula as written by a few µEh (< 0.005 kcal/mol); every other term to rounding.
@pytest.mark.parametrize("name, t, p, mult", [("thermo/wdimer.out", 350.0, 2.0, 1),
                                              ("thermo/propyl.out", 400.0, 1.0, 2)])
def test_matches_orca_other_conditions(name, t, p, mult):
    r = parse_orca_output(DATA / name)
    assert (r.temperature_k, r.pressure_atm, r.multiplicity) == (t, p, mult)
    res = thermo.from_result(r, thermo.ThermoOptions(temperature=t, pressure=p))
    ref = thermo.orca_terms(r)
    for k in thermo.TERMS:
        tol = 1e-5 if k == "ts_vib" else 5e-7
        assert getattr(res, k) == pytest.approx(ref[k], abs=tol), k
    assert res.ts_el == pytest.approx(thermo.R_EH * t * np.log(2) if mult == 2 else 0.0)
    assert (res.g - r.gibbs_energy) * KCAL == pytest.approx(0.0, abs=0.005)


def test_isotope_masses():
    """REVIEW_FABLE_4 B3: masses set in the input (D2O, H with M 2.01410) are the ones used."""
    r = parse_orca_output(DATA / "thermo" / "d2o.out")
    assert r.masses is not None and sum(r.masses) == pytest.approx(20.03, abs=0.01)
    assert r.vibrations.masses is not None and r.vibrations.masses[1] == pytest.approx(2.014, abs=1e-3)
    res = thermo.from_result(r)
    assert res.total_mass == pytest.approx(20.03, abs=0.01)
    assert res.g == pytest.approx(r.gibbs_energy, abs=1e-6)
    orca = thermo.orca_terms(r)
    for k in ("ts_rot", "ts_trans", "zpe"):
        assert getattr(res, k) == pytest.approx(orca[k], abs=1e-6)
    # with the standard masses the rotational and translational entropy would be wrong
    plain = thermo.compute(r.vibrations.frequencies, r.geometries[-1].symbols, r.geometries[-1].coords,
                           e_el=res.e_el, symmetry_number=r.symmetry_number)
    assert abs(plain.g - r.gibbs_energy) * KCAL > 0.5


def test_isotope_masses_energy_table():
    from orcanvas.analysis.energy_table import apply_thermo, read_row

    row = read_row(DATA / "thermo" / "d2o.out")
    g_orca = row.g
    apply_thermo([row], thermo.ThermoOptions(temperature=row.temperature_k))
    assert row.g == pytest.approx(g_orca, abs=1e-6)


def test_several_temperatures_in_one_output():
    """REVIEW_FABLE_4 S21: %freq Temp 280, 300, 320 – the last is shown, and that is said."""
    from orcanvas.io.registry import load_file

    r = parse_orca_output(DATA / "thermo" / "h2o_multi_t.out")
    assert r.thermo_temperatures == pytest.approx([280.0, 300.0, 320.0]) and r.temperature_k == pytest.approx(320.0)
    res = thermo.from_result(r, thermo.ThermoOptions(temperature=320.0))
    assert res.g == pytest.approx(r.gibbs_energy, abs=1e-6)
    notes = {n.code: n.params for n in load_file(DATA / "thermo" / "h2o_multi_t.out").notes}
    assert notes["thermo_multi_t"]["shown"] == "320" and "280" in notes["thermo_multi_t"]["temps"]


def test_tiny_modes_are_flagged():
    """REVIEW_FABLE_4 S22: a 0.5 cm⁻¹ "vibration" is counted but reported."""
    r = parse_orca_output(DATA / "h2o_optfreq.out")
    f = np.concatenate([[0.5], np.asarray(r.vibrations.frequencies)])
    res = thermo.compute(f, r.geometries[-1].symbols, r.geometries[-1].coords, e_el=0.0)
    assert res.n_tiny == 1
    assert thermo.from_result(r).n_tiny == 0
