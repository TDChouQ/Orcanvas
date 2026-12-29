"""inputgen/restart.py and its dialog: a new input from an old output."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import numpy as np
import pytest

from orcanvas.inputgen import restart as rs
from orcanvas.io.orca_inp import read_orca_input
from orcanvas.io.outputs import parse_output

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "data" / "orca611"
TUTORIAL = ROOT / "examples" / "14_tutorial_vinyl_alcohol"


def rewritten(tmp_path, text, name="new.inp"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return read_orca_input(p)


def with_input(source: Path, old: str, new: str, tmp_path: Path) -> rs.Source:
    """A source whose echoed input is changed (the results stay)."""
    s = rs.read_source(source)
    assert old in s.result.input_text
    s.result.input_text = s.result.input_text.replace(old, new)
    return s


def test_last_structure(tmp_path):
    s = rs.read_source(DATA / "benzene_optfreq.out")
    mol, info = rewritten(tmp_path, rs.build(s, target=tmp_path / "new.inp"))
    assert np.allclose(mol.coords, parse_output(s.path).geometries[-1].coords, atol=1e-7)
    assert (info.charge, info.multiplicity) == (0, 1)
    old = [x for x in s.result.input_text.splitlines() if x.startswith(("!", "%"))]
    new = [x for x in rs.build(s, target=tmp_path / "new.inp").splitlines() if x.startswith(("!", "%"))]
    assert new == old


def test_atom_lines_keep_what_else_is_on_them():
    s = rs.read_source(DATA / "h2o_optfreq.out")
    text = "! HF-3c Opt\n* xyz -1 2\nO(1)  0 0 0 M=17.999 # label\n H 0.0 0.0 1.0 newgto \"SVP\" end\nh 0 1. 0\n*\n%eprnmr\n end\n"
    out = rs.replace_structure(text, s.symbols, s.coords, s.result).splitlines()
    assert out[1] == "* xyz -1 2" and out[2].startswith("O(1)") and out[2].endswith("M=17.999 # label")
    assert out[3].endswith('newgto "SVP" end') and out[-2:] == ["%eprnmr", " end"]
    assert float(out[3].split()[3]) == pytest.approx(s.coords[1][2], abs=1e-7)


@pytest.mark.parametrize("block", [
    "* xyzfile 1 2 start.xyz", "* int 1 2\nO 0 0 0 0 0 0\nH 1 0 0 1 0 0\nH 1 2 0 1 104 0\n*",
    "%coords\n CTyp xyz\n Charge 1\n Mult 2\n Units Bohrs\n coords\n O 0 0 0\n H 0 0 1\n H 0 1 0\n end\nend",
    "*xyz 1 2\nO 0 0 0\nH 0 0 1\n*"])                       # another number of atoms: a new block
def test_other_kinds_of_coordinates_become_cartesian(tmp_path, block):
    s = rs.read_source(DATA / "h2o_optfreq.out")
    s.result.input_text = f"! HF-3c Opt\n%maxcore 1000\n{block}\n%eprnmr\nend"
    text = rs.build(s, target=tmp_path / "new.inp")
    mol, info = rewritten(tmp_path, text)
    assert np.allclose(mol.coords, s.coords, atol=1e-7) and (info.charge, info.multiplicity) == (1, 2)
    assert "%eprnmr\nend" in text and "start.xyz" not in text and "CTyp" not in text


def test_bohrs():
    s = rs.read_source(DATA / "h2o_optfreq.out")
    out = rs.replace_structure("! HF-3c Bohrs\n* xyz 0 1\nO 0 0 0\nH 0 0 1\nH 0 1 0\n*\n", s.symbols, s.coords, s.result)
    x = np.array([[float(v) for v in ln.split()[1:]] for ln in out.splitlines()[2:5]])
    assert np.allclose(x * 0.529177210903, s.coords, atol=1e-7)


def test_displaced_along_the_imaginary_mode(tmp_path):
    s = rs.read_source(DATA / "nh3_planar_freq.out")
    assert s.reason == "imaginary" and s.imaginary == [6] == [s.displace]
    for a in (0.2, -0.35):
        moved = rs.displaced(s, 6, a) - s.coords
        assert np.linalg.norm(moved, axis=1).max() == pytest.approx(abs(a))
        assert np.sign((moved * s.result.vibrations.modes[6]).sum()) == np.sign(a)
    mol, _ = rewritten(tmp_path, rs.build(s, target=tmp_path / "new.inp", mode=6, amplitude=0.2))
    assert np.allclose(mol.coords, rs.displaced(s, 6, 0.2), atol=1e-7)
    for mode in (0, 99, -1):
        with pytest.raises(rs.RestartError) as err:
            rs.displaced(s, mode)
        assert err.value.code == "bad_mode"
    with pytest.raises(rs.RestartError) as err:
        rs.displaced(rs.read_source(TUTORIAL / "acetaldehyde_sp.out"), 6)
    assert err.value.code == "no_modes"


def test_transition_state_has_nothing_to_repair():
    s = rs.read_source(DATA / "hcn_optts_freq.out")
    assert s.is_ts and s.imaginary == [6] and s.displace is None and s.reason == "finished"


@pytest.mark.parametrize("line, task, new", [
    ("! r2SCAN-3c OptTS Freq", "opt_freq", {"r2SCAN-3c", "Opt", "Freq"}),
    ("! B3LYP def2-SVP TightOpt NumFreq TightSCF", "opt_freq", {"B3LYP", "def2-SVP", "TightOpt", "NumFreq", "TightSCF"}),
    ("! HF-3c Opt Freq", "optts_freq", {"HF-3c", "OptTS", "Freq"}),
    ("! HF-3c TightOpt # tight", "sp", {"HF-3c", "#", "tight"}),
    ("! HF-3c\n! Opt", "freq", {"HF-3c", "Freq"}),
    ("! HF-3c Opt", "keep", {"HF-3c", "Opt"})])
def test_task(line, task, new):
    out = rs.set_task(line + "\n%geom Calc_Hess true end\n* xyz 0 1\n*", task)
    words = [w for x in out.splitlines() if x.startswith("!") for w in x[1:].split()]
    assert set(words) == new and len(words) == len(new)
    assert ("%geom Calc_Hess true end" in out) == ("OptTS" not in line)


def test_orbitals(tmp_path):
    for n in ("h2o_optfreq.out", "h2o_optfreq.gbw"):
        shutil.copy(DATA / n, tmp_path)
    s = rs.read_source(tmp_path / "h2o_optfreq.out")
    s.result.input_text = ('! HF-3c Opt NoAutoStart PModel\n%moinp "x.gbw"\n%scf\n  Guess PAtom\n  MaxIter 200\nend\n'
                           "* xyz 0 1\nO 0 0 0\nH 0 0 1\nH 0 1 0\n*")
    text = rs.build(s, target=tmp_path / "new.inp", orbitals=True)
    assert text.splitlines()[1:7] == ["! HF-3c Opt", "! MORead", '%moinp "h2o_optfreq.gbw"', "%scf", "  Guess MORead",
                                      "  MaxIter 200"]
    (tmp_path / "sub").mkdir()
    assert '%moinp "../h2o_optfreq.gbw"' in rs.build(s, target=tmp_path / "sub" / "new.inp", orbitals=True)
    s.gbw = None
    with pytest.raises(rs.RestartError) as err:
        rs.build(s, target=tmp_path / "new.inp", orbitals=True)
    assert err.value.code == "no_orbitals"


def test_the_old_files_are_never_overwritten(tmp_path):
    s = rs.read_source(shutil.copy(DATA / "h2o_optfreq.out", tmp_path))
    with pytest.raises(rs.RestartError) as err:
        rs.build(s, target=tmp_path / "H2O_optfreq.inp")
    assert err.value.code == "same_name"
    first = rs.free_name(s.path)
    assert first.name == "h2o_optfreq_restart.inp"
    first.with_suffix(".out").write_text("x")
    assert rs.free_name(s.path).name == "h2o_optfreq_restart2.inp"
    assert rs.free_name(first.with_suffix(".out")).name == "h2o_optfreq_restart2.inp"


@pytest.mark.parametrize("name, code", [("h2o2_scan.out", "path_job"), ("paths/hcn_irc.out", "path_job"),
                                        ("bad_keyword.out", "no_input")])
def test_what_cannot_be_continued(name, code):
    with pytest.raises(rs.RestartError) as err:
        rs.read_source(DATA / name)
    assert err.value.code == code


def test_follow_up_single_point_goes_along(tmp_path):
    from orcanvas.runtime.jobs import followup_of

    for n in ("vinyl_alcohol_syn.out", "vinyl_alcohol_syn_sp.inp"):
        shutil.copy(TUTORIAL / n, tmp_path)
    s = rs.read_source(tmp_path / "vinyl_alcohol_syn.out")
    target = rs.free_name(s.path)
    files = rs.write(s, target, rs.build(s, target=target))
    assert [f.name for f in files] == ["vinyl_alcohol_syn_restart.inp", "vinyl_alcohol_syn_restart_sp.inp"]
    assert followup_of(target) == files[1] and "* xyzfile 0 1 vinyl_alcohol_syn_restart.xyz" in files[1].read_text()
    (tmp_path / "vinyl_alcohol_syn_sp.inp").unlink()             # no single point any more: no dangling pointer
    assert "follow-up" not in rs.build(s, target=target)


def test_minimum_after_a_transition_state_drops_its_settings():
    text = """! r2SCAN-3c OptTS TightOpt
%geom
  Calc_Hess true
  Recalc_Hess 5   # every fifth step
  MaxIter 80
  TS_Mode {M 0} end
end
* xyz 0 1
*
"""
    out = rs.set_task(text, "opt_freq")
    assert not any(w in out for w in ("Calc_Hess", "TS_Mode", "OptTS")) and "MaxIter 80" in out
    assert out.count("end") == 1 and "# every fifth step" in out
    assert "%geom" not in rs.set_task("! HF-3c OptTS\n%geom Calc_Hess true end\n* xyz 0 1\n*\n", "opt_freq")
    assert "Calc_Hess true" in rs.set_task(text, "freq") and "Recalc_Hess 5" in rs.set_task(text, "optts_freq")
    plain = text.replace("OptTS", "Opt")                       # the user's own choice for a minimum stays
    assert "Calc_Hess true" in rs.set_task(plain, "opt_freq")


def test_restart_of_a_restart_has_one_origin_line(tmp_path):
    text = (DATA / "nh3_planar_freq.out").read_text(encoding="utf-8", errors="replace")
    first = next(x for x in text.splitlines() if x.startswith("|  1>"))
    (tmp_path / "again.out").write_text(text.replace(first, "|  1> # continues older.out: last structure\n" + first))
    s = rs.read_source(tmp_path / "again.out")
    assert "# continues older.out" in s.result.input_text
    out = rs.build(s, target=rs.free_name(s.path))
    assert out.count("# continues") == 1 and out.startswith("# continues again.out: last structure")


# ---------------------------------------------------------------------- dialog
def test_dialog_proposes_what_the_output_needs(qtbot, tmp_path):
    from orcanvas.gui.dialogs.restart import RestartDialog

    for n in ("nh3_planar_freq.out", "nh3_planar_freq.gbw"):
        shutil.copy(DATA / n, tmp_path)
    d = RestartDialog(path=tmp_path / "nh3_planar_freq.out")
    qtbot.addWidget(d)
    assert d.radio_mode.isChecked() and d.combo_mode.currentData() == 6 and d.combo_task.currentData() == "opt_freq"
    assert d.chk_orbitals.isChecked() and '%moinp "nh3_planar_freq.gbw"' in d.text.toPlainText()
    one = d.text.toPlainText()
    d.combo_side.setCurrentIndex(1)
    assert d.text.toPlainText() != one and "displaced -0.2" in d.text.toPlainText()
    d.text.appendPlainText("# mine")
    assert d.lbl_note.text()
    ran = []
    d.run_requested.connect(ran.append)
    files = d.save(run=True)
    assert files[0].name == "nh3_planar_freq_restart.inp" and "# mine" in files[0].read_text(encoding="utf-8")
    assert ran == [str(files[0])]


def test_dialog_explains_what_does_not_work(qtbot, tmp_path):
    from orcanvas.gui.dialogs.restart import RestartDialog

    d = RestartDialog(path=DATA / "h2o2_scan.out")
    qtbot.addWidget(d)
    assert "SCAN" in d.lbl_reason.text() and not d.btn_run.isEnabled() and not d.text.toPlainText()
    assert d.set_source(DATA / "hcn_optts_freq.out") and d.radio_last.isChecked() and d.btn_run.isEnabled()
    d.ed_target.setText(str(DATA / "hcn_optts_freq.inp"))
    d.rebuild()
    assert not d.btn_save.isEnabled() and "hcn_optts_freq" in d.lbl_note.text()


# ---------------------------------------------------------------------- with ORCA itself
@pytest.mark.skipif(os.environ.get("ORCANVAS_TEST_WSL") != "1", reason="needs ORCA in WSL")
def test_orca_runs_a_restart_with_displacement_and_orbitals(tmp_path):
    """Planar NH3 (a transition state) pushed along its imaginary mode ends as the pyramid."""
    from orcanvas.runtime.jobs import start_job
    from orcanvas.runtime.tools import ToolConfig

    for n in ("nh3_planar_freq.out", "nh3_planar_freq.gbw"):
        shutil.copy(DATA / n, tmp_path)
    s = rs.read_source(tmp_path / "nh3_planar_freq.out")
    target = rs.free_name(s.path)
    text = rs.build(s, target=target, mode=s.displace, task="opt_freq", orbitals=True)
    rs.write(s, target, text.replace("nprocs 4", "nprocs 2"))
    cfg = ToolConfig(mode="wsl", path=os.environ["ORCANVAS_WSL_ORCA"], distro=os.environ.get("ORCANVAS_WSL_DISTRO", ""),
                     env_setup=os.environ.get("ORCANVAS_WSL_ENV", ""))
    job = start_job(target, cfg, low_priority=True)
    assert job.wait(timeout=300) == "finished"
    out = target.with_suffix(".out")
    r = parse_output(out)
    assert r.terminated_normally and r.opt_status == "converged"
    assert min(r.vibrations.frequencies) > -10 and r.final_energy < s.result.final_energy - 1e-3
    assert "nh3_planar_freq.gbw" in out.read_text(encoding="utf-8", errors="replace")
