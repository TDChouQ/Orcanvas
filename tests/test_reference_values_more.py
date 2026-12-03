"""Reference ("truth") values for 2-D scans, optimisation cycles, orbitals, failures and solvation — read from the ORCA 6.1.1 fixtures.

Line references are to the fixture files in tests/data/orca611.
"""
from pathlib import Path
import random

import numpy as np
import pytest

from orcanvas.io.orca_out import parse_orca_output
from orcanvas.io.registry import load_file
from orcanvas.io.scan import read_relaxscan_dat
from orcanvas.io.xyz import read_xyz_ex
from orcanvas.runtime.paths import PathConversionError, win_to_wsl
from orcanvas.runtime.tools import suggest_safe_basename, validate_input_basename

DATA = Path(__file__).parent / "data" / "orca611"
HARTREE_TO_EV = 27.211386245988


# ---------------------------------------------------------------- M2: multi-parameter scans
def test_scan2d_dat_keeps_energy_in_last_column():
    x, e = read_relaxscan_dat(DATA / "h2o_scan2d.relaxscanact.dat")
    assert x.shape == (9, 2)
    assert list(x[4]) == pytest.approx([1.0, 105.0])
    assert e[4] == pytest.approx(-75.51195626, abs=1e-8)


def test_scan2d_output_and_document():
    r = parse_orca_output(DATA / "h2o_scan2d.out")
    assert [p.kind for p in r.scan_parameters] == ["Bond", "Angle"]
    assert r.scan_parameters[1].values[1] == pytest.approx(105.0)
    assert r.scan_parameters[0].energies[0] == pytest.approx(-75.49955695, abs=1e-8)
    doc = load_file(DATA / "h2o_scan2d.out")
    assert doc.scan is None  # never drawn as a 1-D curve
    assert doc.scan2d is not None  # drawn as a 2-D map (scan_multi_d is only for 3+ coordinates)
    assert len(doc.frames) == 9


def test_scan1d_unchanged():
    doc = load_file(DATA / "h2o2_scan.out")
    assert doc.scan is not None and len(doc.scan[0]) == 7
    assert doc.frames_source == "allxyz" and len(doc.frames) == 7


# ---------------------------------------------------------------- S1: optimisation convergence
def test_opt_cycles_h2o():
    r = parse_orca_output(DATA / "h2o_optfreq.out")
    assert len(r.opt_cycles) == 4
    c0, c1 = r.opt_cycles[0], r.opt_cycles[1]
    assert c0.energy_change is None  # cycle 1 has no energy change
    assert c0.rms_gradient == pytest.approx(0.0071800625)
    assert c1.energy_change == pytest.approx(-0.0001617255)
    assert c1.max_step == pytest.approx(0.0087933595)
    assert c1.criteria["rms_gradient"] == (pytest.approx(1e-4), False)
    assert r.opt_status == "converged"


def test_opt_status_incomplete_for_cut_output(tmp_path):
    text = (DATA / "h2o_optfreq.out").read_text(encoding="utf-8")
    cut = tmp_path / "running.out"
    cut.write_text(text[: text.index("THE OPTIMIZATION HAS CONVERGED")], encoding="utf-8")
    r = parse_orca_output(cut)
    assert r.opt_status == "incomplete"
    assert r.terminated_normally is False


# ---------------------------------------------------------------- S2: orbitals
def test_orbitals_restricted_h2o():
    o = parse_orca_output(DATA / "h2o_optfreq.out").orbitals
    assert o.restricted
    assert o.homo_lumo() == (4, 5)
    assert o.energy_alpha[4] == pytest.approx(-0.288148)
    assert o.energy_alpha[5] == pytest.approx(0.047711)
    assert o.gap_ev() == pytest.approx((0.047711 + 0.288148) * HARTREE_TO_EV, abs=1e-4)


def test_orbitals_unrestricted_ch3():
    o = parse_orca_output(DATA / "ch3_uks_sp.out").orbitals
    assert not o.restricted
    assert o.homo_lumo("alpha") == (4, 5)
    assert o.homo_lumo("beta") == (3, 4)
    assert o.energy_beta[0] == pytest.approx(-10.178523)


# ---------------------------------------------------------------- S3: failure reasons
@pytest.mark.parametrize(
    "name, code, fragment",
    [
        ("h2o_scf_fail.out", "scf_not_converged", "SCF NOT CONVERGED"),
        ("h2o_scf_fail.out", "error_termination", "LEANSCF"),
        ("bad_keyword.out", "input_error", "B3LYPP"),
        ("intcheck_error.out", "orca_error", "Incompatible choice for integral handling"),
        ("xtb_missing.out", "xtb_missing", "XTBEXE"),
    ],
)
def test_failure_reasons(name, code, fragment):
    r = parse_orca_output(DATA / name)
    assert r.terminated_normally is False
    hits = [e for e in r.errors if e.code == code]
    assert hits, [(e.code, e.detail) for e in r.errors]
    assert any(fragment in e.detail for e in hits)


def test_successful_runs_have_no_errors():
    for name in ("h2o_optfreq.out", "benzene_optfreq.out", "ch2o_tddft.out", "hcn_optts_freq.out"):
        assert parse_orca_output(DATA / name).errors == [], name


# ---------------------------------------------------------------- S4 / S6 / misc values
def test_single_point_energy_with_trailing_text(tmp_path):
    f = tmp_path / "x.out"
    f.write_text(
        "Program Version 6.1.1\nFINAL SINGLE POINT ENERGY      -76.321840032021 (SCF not fully converged!)\n",
        encoding="utf-8",
    )
    assert parse_orca_output(f).final_energy == pytest.approx(-76.321840032021)


def test_thermochemistry_h2o():
    r = parse_orca_output(DATA / "h2o_optfreq.out")
    assert r.temperature_k == pytest.approx(298.15)
    assert r.pressure_atm == pytest.approx(1.0)
    assert r.entropy_correction == pytest.approx(-0.02144408)
    assert r.gibbs_correction == pytest.approx(0.00353745)
    assert r.dipole_vector_au[2] == pytest.approx(-0.788455299)


def test_solvation_and_hirshfeld():
    r = parse_orca_output(DATA / "h2o_cpcm_hirsh.out")
    assert r.solvation_energy == pytest.approx(-0.01017390702453)
    assert r.hirshfeld_charges == pytest.approx([-0.347791, 0.173897, 0.173897])
    assert r.final_energy == pytest.approx(-76.330300088242)


def test_linear_molecule_and_ts():
    co2 = parse_orca_output(DATA / "co2_optfreq.out").vibrations.frequencies
    assert [f for f in co2 if abs(f) > 1e-3] == pytest.approx([690.05, 690.05, 1358.85, 2449.40])
    r = parse_orca_output(DATA / "hcn_optts_freq.out")
    assert r.n_vibration_blocks == 2  # Calc_Hess + final Freq: the last one is used
    assert r.vibrations.frequencies[6] == pytest.approx(-1335.84)
    doc = load_file(DATA / "hcn_optts_freq.out")
    assert doc.vibrations_source == "out"
    assert any(n.code == "vib_multiple_blocks" for n in doc.notes)


def test_tddft_triplets_multiplicity():
    es = parse_orca_output(DATA / "ch2o_tddft_triplets.out").excited_states
    assert len(es) == 8
    assert es[0].multiplicity == 3 and es[0].energy_ev == pytest.approx(3.293829)
    assert es[1].multiplicity == 1 and es[1].energy_ev == pytest.approx(4.027876)
    assert sum(1 for s in es if s.multiplicity == 3) == 4


# ---------------------------------------------------------------- robustness
@pytest.mark.parametrize("name", sorted(p.name for p in DATA.glob("*.out")))
def test_truncation_fuzz_never_raises(name, tmp_path):
    """Cut every fixture at 25 random places: the parser must never raise."""
    text = (DATA / name).read_text(encoding="utf-8", errors="replace")
    rng = random.Random(name)
    cut = tmp_path / "cut.out"
    for _ in range(25):
        cut.write_text(text[: rng.randrange(1, len(text))], encoding="utf-8")
        parse_orca_output(cut)


def test_truncated_xyz_drops_last_frame(tmp_path):
    t = (DATA / "benzene_optfreq_trj.xyz").read_text(encoding="utf-8")
    f = tmp_path / "running_trj.xyz"
    f.write_text(t[: int(len(t) * 0.8)], encoding="utf-8")
    frames, truncated = read_xyz_ex(f)
    assert truncated and len(frames) == 3
    doc = load_file(f)
    assert any(n.code == "xyz_truncated" for n in doc.notes)


def test_unknown_extension_sniffed(tmp_path):
    f = tmp_path / "slurm-1234.txt"
    f.write_text((DATA / "h2o_optfreq.out").read_text(encoding="utf-8"), encoding="utf-8")
    assert load_file(f).kind == "orca_out"


def test_sibling_trajectory_from_another_job_is_ignored(tmp_path):
    (tmp_path / "job.out").write_text((DATA / "h2o_optfreq.out").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "job_trj.xyz").write_text((DATA / "benzene_optfreq_trj.xyz").read_text(encoding="utf-8"),
                                          encoding="utf-8")
    doc = load_file(tmp_path / "job.out")
    assert doc.frames_source == "out" and len(doc.frames) == 5
    assert any(n.code == "sibling_mismatch" for n in doc.notes)


# ---------------------------------------------------------------- runtime
def test_input_name_validation():
    assert validate_input_basename("氢分子.inp") == []
    assert validate_input_basename("h2o_opt.inp") == []
    assert "unsafe_chars" in validate_input_basename("h2 test.inp")
    assert "unsafe_chars" in validate_input_basename("a'b.inp")
    assert suggest_safe_basename("h2o 测试 #1.inp") == "h2o_测试__1.inp"


def test_network_path_rejected_for_wsl():
    with pytest.raises(PathConversionError):
        win_to_wsl(r"\\fileserver\share\job")
    assert win_to_wsl(r"E:\x y\z", mount_root="/") == "/e/x y/z"


# ---------------------------------------------------------------- found on the owner's real outputs
_GOAT_SNIPPET = """\
                         Program Version 6.1.1  -  RELEASE  -
================================================================================
                                       INPUT FILE
================================================================================
NAME = 1_goat.inp
|  1> ! GOAT XTB
|  2> * xyzfile 0 1 start.xyz
|  3>
|  4>                          ****END OF INPUT****
================================================================================
Environment variable XTBEXE for xtb has been set!
                *                GEOMETRY OPTIMIZATION CYCLE   1            *
       The optimization did not converge but reached the maximum number of
                             ****ORCA TERMINATED NORMALLY****
"""


def test_goat_is_not_reported_as_failed_optimisation(tmp_path):
    f = tmp_path / "1_goat.out"
    f.write_text(_GOAT_SNIPPET, encoding="utf-8")
    r = parse_orca_output(f)
    assert "GOAT" in r.job_types
    assert r.opt_status is None
    assert r.errors == []  # "XTBEXE ... has been set!" is not the missing-xtb error
