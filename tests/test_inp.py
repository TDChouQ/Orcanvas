"""Focused unit tests for orcanvas.io.orca_inp and additional IO edge cases."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from orcanvas.core.units import BOHR_TO_ANGSTROM
from orcanvas.io.orca_hess import parse_hess
from orcanvas.io.orca_inp import read_orca_input
from orcanvas.io.orca_out import parse_orca_output
from orcanvas.io.registry import UnsupportedFileError, load_file
from orcanvas.io.xyz import read_xyz, write_xyz

DATA = Path(__file__).parent / "data" / "orca611"


def test_read_orca_input_inline_xyz():
    mol, info = read_orca_input(DATA / "h2o_optfreq.inp")
    assert mol is not None
    assert mol.symbols == ["O", "H", "H"]
    assert mol.charge == 0 and mol.multiplicity == 1
    assert info.charge == 0 and info.multiplicity == 1
    assert info.nprocs == 4
    assert info.maxcore == 1000
    assert any("B3LYP" in kw for kw in info.keywords)


def test_read_orca_input_xyzfile_relative(tmp_path: Path):
    xyz = tmp_path / "geom.xyz"
    xyz.write_text("2\nH2\nH 0.0 0.0 0.0\nH 0.0 0.0 0.74\n", encoding="utf-8")
    inp = tmp_path / "job.inp"
    inp.write_text("! HF def2-SVP PAL8\n%maxcore 2000\n* xyzfile 0 1 geom.xyz\n", encoding="utf-8")

    mol, info = read_orca_input(inp)
    assert mol is not None
    assert mol.symbols == ["H", "H"]
    assert mol.distance(0, 1) == pytest.approx(0.74)
    assert info.nprocs == 8
    assert info.maxcore == 2000


def test_read_orca_input_internal_coords(tmp_path: Path):
    inp = tmp_path / "zmat.inp"
    inp.write_text(
        "! HF STO-3G\n* gzmt 0 1\nO\nH 1 0.96\nH 1 0.96 2 104.5\n*\n",
        encoding="utf-8",
    )
    mol, info = read_orca_input(inp)
    assert mol is not None and mol.symbols == ["O", "H", "H"]
    assert mol.distance(0, 1) == pytest.approx(0.96)
    assert mol.angle(1, 0, 2) == pytest.approx(104.5)
    assert info.charge == 0 and info.multiplicity == 1
    assert info.coord_format == "gzmt"
    assert len(info.notes) >= 1


def test_read_orca_input_percent_coords_bohr(tmp_path: Path):
    inp = tmp_path / "block.inp"
    inp.write_text(
        "! B3LYP def2-SVP\n"
        "%pal\n"
        "  nprocs 6\n"
        "end\n"
        "%coords\n"
        "  CTyp xyz\n"
        "  Charge -1\n"
        "  Mult 2\n"
        "  Units Bohrs\n"
        "  coords\n"
        "    H 0.0 0.0 0.0\n"
        "    H 0.0 0.0 2.0\n"
        "  end\n"
        "end\n",
        encoding="utf-8",
    )
    mol, info = read_orca_input(inp)
    assert mol is not None
    assert info.nprocs == 6
    assert mol.charge == -1 and mol.multiplicity == 2
    assert mol.distance(0, 1) == pytest.approx(2.0 * BOHR_TO_ANGSTROM)


def test_xyz_write_roundtrip_and_allxyz(tmp_path: Path):
    frames = read_xyz(DATA / "h2o_optfreq_trj.xyz")
    out_xyz = tmp_path / "copy.xyz"
    write_xyz(out_xyz, frames)
    reread = read_xyz(out_xyz)
    assert len(reread) == len(frames)
    assert reread[0].energy == pytest.approx(frames[0].energy, abs=1e-9)

    out_all = tmp_path / "copy.allxyz"
    write_xyz(out_all, frames, allxyz=True)
    assert ">\n" in out_all.read_text(encoding="utf-8")
    reread_all = read_xyz(out_all)
    assert len(reread_all) == len(frames)


def test_unsupported_file_errors(tmp_path: Path):
    unknown = tmp_path / "foo.unknown"
    unknown.write_text("hello", encoding="utf-8")
    with pytest.raises(UnsupportedFileError):
        load_file(unknown)

    fake_out = tmp_path / "not_orca.out"
    fake_out.write_text("Gaussian 16 output\nNormal termination\n", encoding="utf-8")
    with pytest.raises(UnsupportedFileError):
        load_file(fake_out)


def test_h2o_hess_com_frame_and_last_mulliken():
    """Verify exact physical consistency of .hess COM-frame coords and final Mulliken block."""
    h = parse_hess(DATA / "h2o_optfreq.hess")
    r = parse_orca_output(DATA / "h2o_optfreq.out")

    # Last Mulliken block in h2o_optfreq.out (line 3049, optimized geometry)
    assert r.mulliken_charges == pytest.approx([-0.293610, 0.146805, 0.146805], abs=1e-6)

    # .hess $atoms stores Bohr shifted to the center-of-mass frame
    out_coords = r.geometries[-1].coords
    com = np.sum(h.masses[:, None] * out_coords, axis=0) / np.sum(h.masses)
    assert h.coords == pytest.approx(out_coords - com, abs=1e-5)
    assert r.run_time_s == pytest.approx(8.393, abs=1e-3)
    assert r.zpe == pytest.approx(0.02120201, abs=1e-8)
    assert r.enthalpy == pytest.approx(-76.29686144, abs=1e-8)


def test_vibrations_prefer_out_and_check_sibling_hess(tmp_path: Path):
    """M3: the .out's own vibrations win; a sibling .hess is used only if it matches."""
    doc = load_file(DATA / "h2o_optfreq.out")
    assert doc.vibrations_source == "out"

    # .out without vibrations + a matching .hess -> use the .hess
    text = (DATA / "h2o_optfreq.out").read_text(encoding="utf-8")
    cut = text[: text.index("VIBRATIONAL FREQUENCIES")]
    (tmp_path / "job.out").write_text(cut, encoding="utf-8")
    (tmp_path / "job.hess").write_text((DATA / "h2o_optfreq.hess").read_text(encoding="utf-8"), encoding="utf-8")
    doc2 = load_file(tmp_path / "job.out")
    assert doc2.vibrations_source == "hess"

    # same .out + a .hess from a different molecule -> ignored with a note
    (tmp_path / "job.hess").write_text((DATA / "nh3_planar_freq.hess").read_text(encoding="utf-8"), encoding="utf-8")
    doc3 = load_file(tmp_path / "job.out")
    assert doc3.vibrations is None
    assert any(n.code == "sibling_mismatch" for n in doc3.notes)


# ----------------------------------------------------------------------------- IRC / NEB / MD inputs
def _hcn():
    import numpy as np

    from orcanvas.core.molecule import Molecule

    return Molecule(["C", "N", "H"], np.array([[0, 0, 0], [0, 0, 1.19], [1.13, 0, 0.62]]))


def test_irc_input():
    from orcanvas.inputgen import JobSpec, build_input, validate

    text = build_input(JobSpec(task="irc", method="r2SCAN-3c"), _hcn(), stem="ts")
    assert "! r2SCAN-3c IRC" in text and "  Direction both" in text and "  InitHess calc_anfreq" in text
    assert "irc_hessian_computed" in [i.code for i in validate(JobSpec(task="irc"), _hcn())]
    text = build_input(JobSpec(task="irc", method="XTB", irc_direction="backward"), _hcn())
    assert "InitHess calc_numfreq" in text and "Direction backward" in text     # xtb: no analytic Hessian
    text = build_input(JobSpec(task="irc", irc_hess_file=r"D:\calc\2_optts.hess", irc_maxiter=60), _hcn())
    assert '  InitHess read\n  Hess_Filename "2_optts.hess"' in text and "MaxIter 60" in text


def test_neb_input_and_files():
    from orcanvas.inputgen import JobSpec, auxiliary_files, build_input, validate

    reactant = _hcn()
    product = reactant.copy()
    product.coords[2] = [0, 0, 2.2]
    spec = JobSpec(task="neb_ts", method="XTB", neb_product=product, neb_images=6)
    text = build_input(spec, reactant, stem="hcn_neb")
    assert "! XTB NEB-TS" in text and 'NEB_End_XYZFile "hcn_neb_product.xyz"' in text and "NImages 6" in text
    files = auxiliary_files(spec, "hcn_neb")
    assert list(files) == ["hcn_neb_product.xyz"] and files["hcn_neb_product.xyz"].startswith("3\n")
    spec.neb_ts_guess = reactant.copy()
    assert 'NEB_TS_XYZFile "hcn_neb_ts_guess.xyz"' in build_input(spec, reactant, stem="hcn_neb")
    codes = [i.code for i in validate(JobSpec(task="neb_ci"), reactant)]
    assert "neb_no_product" in codes
    wrong = product.copy()
    wrong.symbols = ["N", "C", "H"]
    codes = [i.code for i in validate(JobSpec(task="neb_ci", neb_product=wrong), reactant)]
    assert "neb_atoms_differ" in codes


def test_md_input():
    from orcanvas.inputgen import JobSpec, build_input, validate

    text = build_input(JobSpec(task="md", method="XTB", md_steps=500, md_dump_stride=5), _hcn(), stem="w")
    assert "! XTB MD" in text and "Thermostat CSVR 300_K Timecon 20_fs" in text
    assert 'Dump Position Stride 5 Filename "w_traj.xyz"' in text and "Run 500" in text
    nve = build_input(JobSpec(task="md", method="XTB", md_thermostat="none"), _hcn())
    assert "Thermostat" not in nve
    assert "md_timestep_large" in [i.code for i in validate(JobSpec(task="md", md_timestep_fs=3.0), _hcn())]
    assert "bad_md_settings" in [i.code for i in validate(JobSpec(task="md", md_steps=0), _hcn())]


def test_rerun_md_does_not_append_to_the_old_trajectory(tmp_path):
    from orcanvas.runtime.jobs import md_dump_files, retire_md_dumps

    inp = tmp_path / "w.inp"
    inp.write_text('! XTB MD\n%md\n  Dump Position Stride 1 Filename "w_traj.xyz"\n  Run 5\nend\n', encoding="utf-8")
    assert md_dump_files(inp) == [tmp_path / "w_traj.xyz"]
    assert retire_md_dumps(inp) == []
    (tmp_path / "w_traj.xyz").write_text("old run\n", encoding="utf-8")
    moved = retire_md_dumps(inp)
    assert len(moved) == 1 and moved[0].read_text(encoding="utf-8") == "old run\n"
    assert not (tmp_path / "w_traj.xyz").exists()


def test_setup_dialog_irc_neb_md(qtbot, tmp_path, monkeypatch):
    from orcanvas.gui.dialogs.job_setup import JobSetupDialog

    (tmp_path / "ts.hess").write_text("$orca_hessian_file\n", encoding="utf-8")
    dlg = JobSetupDialog(_hcn(), default_dir=tmp_path, default_stem="ts")
    qtbot.addWidget(dlg)
    dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("irc"))
    assert dlg.grp_irc.isVisibleTo(dlg) and not dlg.grp_md.isVisibleTo(dlg)
    assert dlg.edit_irc_hess.text().endswith("ts.hess")              # the OptTS Hessian is offered
    assert 'Hess_Filename "ts.hess"' in dlg.input_text()
    # NEB: no product yet → cannot save
    dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("neb_ts"))
    assert not dlg.btn_save.isEnabled()
    product = _hcn()
    product.coords[2] = [0, 0, 2.2]
    dlg.set_neb_structure("product", product, "hnc.xyz")
    assert dlg.btn_save.isEnabled() and "NEB_End_XYZFile" in dlg.input_text()
    out = tmp_path / "sub" / "hcn_neb.inp"
    out.parent.mkdir()
    monkeypatch.setattr("orcanvas.gui.dialogs.job_setup.QFileDialog.getSaveFileName", lambda *a, **k: (str(out), ""))
    dlg._save(run=False)
    assert 'NEB_End_XYZFile "hcn_neb_product.xyz"' in out.read_text(encoding="utf-8")
    assert (out.parent / "hcn_neb_product.xyz").is_file()
    # IRC saved elsewhere: the Hessian is copied next to the input
    dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("irc"))
    out2 = tmp_path / "sub" / "hcn_irc.inp"
    monkeypatch.setattr("orcanvas.gui.dialogs.job_setup.QFileDialog.getSaveFileName", lambda *a, **k: (str(out2), ""))
    dlg._save(run=False)
    assert 'Hess_Filename "hcn_irc_init.hess"' in out2.read_text(encoding="utf-8")
    assert (out.parent / "hcn_irc_init.hess").is_file()
    # MD: total time shown, trajectory named after the input
    dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("md"))
    dlg.spin_md_steps.setValue(4000)
    assert "2 ps" in dlg.lbl_md_total.text()


def test_constraints_only_for_optimisations():
    from orcanvas.inputgen import Constraint, JobSpec, build_input

    mol = _hcn()
    for task, present in (("opt", True), ("scan", True), ("irc", False), ("md", False), ("sp", False)):
        spec = JobSpec(task=task, method="XTB2", constraints=[Constraint((0, 1))])
        assert ("Constraints" in build_input(spec, mol)) is present, task
