"""Calculation setup dialog and the jobs tab."""

from __future__ import annotations

from pathlib import Path

from orcanvas.gui.dialogs.job_setup import JobSetupDialog
from orcanvas.gui.i18n import set_language
from orcanvas.gui.panels.jobs import JobsPanel
from orcanvas.io.xyz import read_xyz
from orcanvas.runtime.tools import ToolConfig

DATA = Path(__file__).parent / "data" / "orca611"


def _water():
    return read_xyz(DATA / "h2o_optfreq.xyz")[0].molecule


def test_setup_dialog_preview_and_validation(qtbot, tmp_path):
    set_language("zh_CN")
    sel = [0, 1]
    dlg = JobSetupDialog(_water(), default_dir=tmp_path, default_stem="h2o", selected_atoms=lambda: sel)
    qtbot.addWidget(dlg)
    dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("opt_freq"))
    dlg.combo_method.setCurrentText("B3LYP")
    dlg.combo_basis.setCurrentText("def2-TZVP")
    dlg.combo_solv.setCurrentIndex(dlg.combo_solv.findData("CPCM"))
    dlg.combo_solvent.setCurrentText("ethanol")
    text = dlg.input_text()
    assert text.startswith("! B3LYP def2-TZVP D3BJ CPCM(ethanol) Opt Freq")
    assert dlg.btn_save.isEnabled()
    # odd electron count with singlet -> error, save disabled
    dlg.spin_mult.setValue(2)
    assert not dlg.btn_save.isEnabled()
    assert "不匹配" in dlg.lbl_issues.text()
    dlg.spin_mult.setValue(1)
    # composite method disables basis/dispersion
    dlg.combo_method.setCurrentText("r2SCAN-3c")
    assert not dlg.combo_basis.isEnabled()
    # scan from the selected bond
    dlg._add_scan_from_selection()
    assert dlg.combo_task.currentData() == "scan"
    assert "B 0 1 = " in dlg.input_text()


def test_jobs_panel_refuses_unconfigured_or_unsafe(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    panel = JobsPanel()
    qtbot.addWidget(panel)
    bad = tmp_path / "h2 test.inp"
    bad.write_text("! HF\n", encoding="utf-8")
    assert panel.submit(bad, ToolConfig(mode="native", path="orca")) is None
    assert shown and "空格" in shown[-1]
