"""Thermochemistry conditions, OptTS from a Hessian file, follow-up single points (<stem>_sp.inp)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from orcanvas.core.molecule import Molecule
from orcanvas.inputgen import JobSpec, auxiliary_files, build_input, followup_input, followup_name, validate
from orcanvas.inputgen.from_input import spec_from_input_text

WATER = Molecule(["O", "H", "H"], np.array([[0, 0, 0.1173], [0, 0.7572, -0.4692], [0, -0.7572, -0.4692]]))


def _round_trip(spec: JobSpec, stem: str = "job") -> JobSpec:
    text = build_input(spec, WATER, stem=stem)
    rb = spec_from_input_text(text, stem=stem)
    assert build_input(rb.spec, WATER, stem=stem) == text
    return rb.spec


def test_freq_conditions():
    text = build_input(JobSpec(task="opt_freq", freq_temperature=350, freq_pressure=2), WATER)
    assert "%freq\n  Temp 350\n  Pressure 2\nend" in text
    assert "%freq" not in build_input(JobSpec(task="opt_freq"), WATER)          # defaults: nothing written
    assert "%freq" not in build_input(JobSpec(task="opt", freq_temperature=350), WATER)
    rb = _round_trip(JobSpec(task="freq", freq_temperature=400.5))
    assert rb.freq_temperature == 400.5 and rb.freq_pressure == 1.0
    assert [i.code for i in validate(JobSpec(task="freq", freq_temperature=0), WATER)] == ["bad_thermo"]
    # a hand-written one-line block
    rb = spec_from_input_text("! r2SCAN-3c Freq\n%freq Temp 433.15 end\n* xyzfile 0 1 ts.xyz\n")
    assert rb.spec.freq_temperature == 433.15 and "%freq" not in rb.spec.extra_blocks


def test_optts_from_hessian_file():
    text = build_input(JobSpec(task="optts_freq", method="HF-3c", irc_hess_file=r"C:\\runs\\ts.hess"), WATER)
    assert 'InHess Read\n  InHessName "ts.hess"' in text and "Calc_Hess" not in text
    assert "Calc_Hess true" in build_input(JobSpec(task="optts_freq", method="HF-3c"), WATER)
    rb = spec_from_input_text(text, base_dir="/runs")
    assert Path(rb.spec.irc_hess_file).parts[-2:] == ("runs", "ts.hess")
    _round_trip(JobSpec(task="optts_freq", method="HF-3c", irc_hess_file="ts.hess"))


def test_followup_single_point_is_a_second_input(tmp_path):
    spec = JobSpec(task="opt_freq", method="r2SCAN-3c", followup="wB97X-D3 def2-TZVP", solvation="SMD",
                   solvent="water", charge=-1, multiplicity=2, nprocs=6, maxcore_mb=3000)
    text = build_input(spec, WATER, stem="m1")
    # ORCA 6.1 $new_job inherits gCP/D3/RI from r2SCAN-3c: never written into the same input
    assert "$new_job" not in text and text.startswith("# Orcanvas follow-up: m1_sp.inp runs")
    aux = auxiliary_files(spec, "m1")
    assert followup_name("m1") == "m1_sp.inp" and list(aux) == ["m1_sp.inp"]
    assert aux["m1_sp.inp"] == followup_input(spec, "m1")
    assert aux["m1_sp.inp"].splitlines()[1:] == ["! wB97X-D3 def2-TZVP SMD(water)", "%pal nprocs 6 end",
                                                  "%maxcore 3000", "* xyzfile -1 2 m1.xyz"]
    (tmp_path / "m1.inp").write_text(text)
    (tmp_path / "m1_sp.inp").write_text(aux["m1_sp.inp"])
    rb = spec_from_input_text(text, base_dir=tmp_path, stem="m1")
    assert rb.spec.followup == "wB97X-D3 def2-TZVP SMD(water)" and rb.spec.trailing == ""
    assert build_input(rb.spec, WATER, stem="m1") == text
    assert spec_from_input_text(text, stem="m1").spec.followup == ""        # file not there: nothing
    assert [i.code for i in validate(JobSpec(task="sp", followup="HF-3c"), WATER)] == ["followup_needs_opt"]
    assert followup_input(JobSpec(task="opt", followup="  "), "x") == ""
    assert not build_input(JobSpec(task="opt"), WATER).startswith("# Orcanvas follow-up")


def test_old_new_job_followup_is_split_on_reading():
    old = build_input(JobSpec(task="opt", method="HF-3c", nprocs=1, maxcore_mb=1000), WATER, stem="w") + (
        "\n$new_job\n! B3LYP def2-SVP\n%pal nprocs 1 end\n%maxcore 1000\n* xyzfile 0 1 w.xyz\n")
    rb = spec_from_input_text(old, stem="w")
    assert rb.spec.followup == "B3LYP def2-SVP" and rb.spec.trailing == ""
    assert ("rb.followup_split", {"name": "w_sp.inp"}) in rb.notes
    assert "$new_job" not in build_input(rb.spec, WATER, stem="w")


def test_unknown_second_job_kept_verbatim():
    tail = "$new_job\n! B3LYP def2-SVP Freq\n%pal nprocs 2 end\n* xyzfile 0 1 other.xyz\n"
    text = build_input(JobSpec(task="opt"), WATER, stem="job") + "\n" + tail
    rb = spec_from_input_text(text, stem="job")
    assert rb.spec.followup == "" and rb.spec.trailing.startswith("$new_job")
    assert ("rb.kept_trailing", {}) in rb.notes
    again = build_input(rb.spec, WATER, stem="job")
    assert again.rstrip().endswith(tail.rstrip())
    # a second job reading another structure file is not taken over either
    other = "$new_job\n! HF-3c\n%pal nprocs 1 end\n%maxcore 1000\n* xyzfile 0 1 a.xyz\n"
    assert spec_from_input_text(build_input(JobSpec(task="opt"), WATER) + other, stem="b").spec.followup == ""


def test_followup_keeps_a_custom_solvent_block(tmp_path):
    spec = JobSpec(task="opt", method="r2SCAN-3c", followup="wB97X-D3 def2-TZVP", solvation="CPCM", solvent="water",
                   extra_blocks="%cpcm\n  epsilon 30.0\n  refrac 1.4\nend", nprocs=2, maxcore_mb=1000)
    fu = followup_input(spec, "m")
    assert "%cpcm\n  epsilon 30.0\n  refrac 1.4\nend" in fu
    text = build_input(spec, WATER, stem="m")
    (tmp_path / "m_sp.inp").write_text(fu)
    rb = spec_from_input_text(text, base_dir=tmp_path, stem="m")
    assert rb.spec.followup == "wB97X-D3 def2-TZVP CPCM(water)"
    # a follow-up that names its own solvent model gets no copy of the block
    own = JobSpec(**{**spec.__dict__, "followup": "B3LYP def2-SVP SMD(water)"})
    assert "%cpcm" not in followup_input(own, "m")


def test_hand_edited_followup_is_left_alone_with_a_note(tmp_path):
    spec = JobSpec(task="opt", method="XTB", followup="HF-3c", nprocs=1, maxcore_mb=1000)
    text = build_input(spec, WATER, stem="w")
    (tmp_path / "w_sp.inp").write_text(followup_input(spec, "w").replace("%maxcore 1000", "%maxcore 1000\n%scf MaxIter 300 end"))
    rb = spec_from_input_text(text, base_dir=tmp_path, stem="w")
    assert rb.spec.followup == "" and ("rb.followup_custom", {"name": "w_sp.inp"}) in rb.notes
    assert "# Orcanvas follow-up:" not in build_input(rb.spec, WATER, stem="w")


def test_setup_dialog_asks_before_replacing_a_foreign_sp_input(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    from orcanvas.gui.dialogs.job_setup import JobSetupDialog

    target = tmp_path / "w.inp"
    mine = tmp_path / "w_sp.inp"
    mine.write_text("! B3LYP def2-SVP\n* xyzfile 0 1 other.xyz\n")             # the user's own single point
    dlg = JobSetupDialog(WATER, default_dir=tmp_path, default_stem="w",
                         initial_spec=JobSpec(task="opt", method="XTB", followup="HF-3c"))
    qtbot.addWidget(dlg)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    answers = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: answers.append(a[2]) or QMessageBox.StandardButton.No)
    dlg._save(run=False)
    assert answers and "w_sp.inp" in answers[0]
    assert mine.read_text().startswith("! B3LYP") and not target.exists()           # nothing written
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    dlg._save(run=False)
    assert mine.read_text().startswith("# Orcanvas follow-up of w.inp") and target.exists()


def test_typed_text_without_the_pointer_writes_no_followup(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from orcanvas.gui.dialogs.job_setup import JobSetupDialog

    target = tmp_path / "t.inp"
    dlg = JobSetupDialog(WATER, default_dir=tmp_path, default_stem="t",
                         initial_spec=JobSpec(task="opt", method="XTB", followup="HF-3c"))
    qtbot.addWidget(dlg)
    dlg.chk_edit_text.setChecked(True)
    dlg.preview.setPlainText("\n".join(ln for ln in dlg.preview.toPlainText().splitlines()
                                       if not ln.startswith("# Orcanvas follow-up")))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    dlg._save(run=False)
    assert target.exists() and not (tmp_path / "t_sp.inp").exists()


def test_thermo_values_keep_their_digits():
    text = build_input(JobSpec(task="freq", freq_temperature=298.1234, freq_pressure=0.986923), WATER)
    assert "Temp 298.1234" in text and "Pressure 0.986923" in text
    assert spec_from_input_text(text).spec.freq_temperature == 298.1234


def test_second_job_and_followup_do_not_carry_over_to_the_next_input(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from orcanvas.gui.dialogs.job_setup import JobSetupDialog

    first = JobSpec(task="opt", method="XTB", followup="HF-3c",
                    trailing="$new_job\n! B3LYP\n* xyzfile 0 1 other.xyz")
    dlg = JobSetupDialog(WATER, default_dir=tmp_path, default_stem="a", initial_spec=first)
    qtbot.addWidget(dlg)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "a.inp"), ""))
    dlg._save(run=False)
    nxt = JobSetupDialog(WATER, default_dir=tmp_path, default_stem="b")
    qtbot.addWidget(nxt)
    spec = nxt.spec()
    assert spec.method == "XTB" and spec.followup == "" and spec.trailing == ""
    assert "$new_job" not in nxt.input_text()
