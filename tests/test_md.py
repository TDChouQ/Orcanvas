"""Molecular-dynamics trajectories: ORCA %md (fixture: Zundel H5O2+, GFN2-xTB) and CP2K AIMD."""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

from orcanvas.io.md import KJMOL_PER_EH, frame_info, read_cp2k_ener, read_orca_md_csv
from orcanvas.io.registry import load_file

DATA = Path(__file__).parent / "data"
ORCA_MD = DATA / "orca611" / "md"
CP2K = DATA / "cp2k"


def test_comment_lines():
    s, t, e, prog = frame_info("# ORCA AIMD Position Step 12, t=6.00 fs, E_Pot=-53605.78297513 kJ mol^-1, "
                               "Unit is Angstrom")
    assert (s, t, prog) == (12, 6.0, "orca") and e == pytest.approx(-53605.78297513 / KJMOL_PER_EH)
    s, t, e, prog = frame_info(" i =        4, time =        2.000, E =       -17.1990000000")
    assert (s, t, e, prog) == (4, 2.0, -17.199, "cp2k")
    assert frame_info("Coordinates from ORCA-job x E -5.5") is None


def test_orca_md_output():
    doc = load_file(ORCA_MD / "zundel_md.out")
    md = doc.md
    assert md is not None and doc.frames_source == "md"
    assert len(doc.frames) == 31                                   # 60 steps, stride 2, plus step 0
    assert md.frame_time[0] == 0.0 and md.frame_time[-1] == pytest.approx(30.0)
    assert list(md.frame_step[:3]) == [0, 2, 4]
    assert len(md.table["time"]) == 61
    assert set(md.quantities()) >= {"e_pot", "e_tot", "temp", "e_kin"}
    # frame potential (kJ/mol in the xyz comment) agrees with the csv (Eh)
    k = int(np.argmin(np.abs(md.table["time"] - md.frame_time[5])))
    assert doc.frames[5].energy == pytest.approx(md.table["e_pot"][k], abs=2e-6)
    assert md.table["temp"][0] == pytest.approx(350.0)
    assert any(n.code == "md_loaded" for n in doc.notes)


def test_orca_md_trajectory_opened_directly(tmp_path):
    doc = load_file(ORCA_MD / "zundel_md_traj.xyz")
    assert doc.md is not None and "zundel_md-md-ener.csv" in doc.md.sources
    # without the csv the frames' own potential energies are used
    shutil.copy(ORCA_MD / "zundel_md_traj.xyz", tmp_path / "zundel_md_traj.xyz")
    doc = load_file(tmp_path / "zundel_md_traj.xyz")
    assert doc.md.quantities() == ["e_pot"] and len(doc.md.table["time"]) == 31


def test_orca_csv_reader():
    tab = read_orca_md_csv(ORCA_MD / "zundel_md-md-ener.csv")
    assert np.isnan(tab["cons"][0]) and np.isfinite(tab["cons"][1])     # empty first-row cells
    assert np.allclose(tab["e_tot"], tab["e_pot"] + tab["e_kin"], atol=2e-6)


def test_cp2k_trajectory():
    doc = load_file(CP2K / "water-pos-1.xyz")
    md = doc.md
    assert md is not None and md.program == "cp2k" and "water-1.ener" in md.sources
    assert len(doc.frames) == 6 and md.frame_time[-1] == 2.5
    assert md.table["temp"][-1] == 350.0
    tab = read_cp2k_ener(CP2K / "water-1.ener")
    assert np.allclose(tab["e_tot"], tab["e_kin"] + tab["e_pot"])


def _win(qtbot):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    win = MainWindow(settings=Settings(), settings_path=Path("unused.json"), restore_state=False)
    qtbot.addWidget(win)
    return win


def test_gui_md_curves_playback_and_bonds(qtbot, tmp_path, monkeypatch):
    win = _win(qtbot)
    assert win.load_document(ORCA_MD / "zundel_md.out", show_error_dialog=False)
    panel = win.trajectory_panel
    assert win.tabs.currentWidget() is panel                   # MD opens on the trajectory tab
    assert panel.combo_md.isVisibleTo(panel) and panel.combo_md.count() >= 4
    panel.ensure_drawn()                                       # the window is not shown here
    assert panel._md_artists is not None
    panel.combo_md.setCurrentIndex(panel.combo_md.findData("temp"))
    assert panel._md_frame_value(0) == pytest.approx(350.0)
    panel.combo_md.setCurrentIndex(panel.combo_md.findData("e_pot"))
    assert panel._md_frame_value(0) == pytest.approx(0.0)              # relative to the first step
    # playback advances by the stride; the marker moves without a full redraw
    panel.spin_stride.setValue(3)
    panel.set_frame(0)
    panel.ensure_drawn()
    artists = panel._md_artists
    panel._on_tick()
    assert panel.current_frame_index == 3 and panel._md_artists is artists
    # every frame re-perceives bonds: all 7 atoms stay bonded in some way
    for i in range(0, 31, 5):
        panel.set_frame(i)
        bonded = {a for b in win.viewer._bonds for a in b[:2]}
        assert len(bonded) == 7
    out = tmp_path / "md.csv"
    monkeypatch.setattr("orcanvas.gui.panels.trajectory.QFileDialog.getSaveFileName",
                        lambda *a, **k: (str(out), ""))
    panel._export_csv()
    rows = out.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("step,time_fs,temperature_K") and len(rows) == 62
