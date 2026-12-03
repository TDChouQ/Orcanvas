"""GOAT conformer ensembles: the output's table, the .finalensemble.xyz frames, the panel."""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

from orcanvas.io.orca_out import parse_orca_output
from orcanvas.io.registry import load_file

GOAT = Path(__file__).parent / "data" / "orca611" / "goat"
OUT = GOAT / "glycol_goat.out"


def test_goat_table_parsed():
    r = parse_orca_output(OUT)
    ens = r.goat_ensemble
    assert len(ens) >= 2
    assert ens[0][0] == 0 and ens[0][1] == 0.0
    assert [row[0] for row in ens] == list(range(len(ens)))
    assert all(b[1] >= a[1] for a, b in zip(ens, ens[1:]))          # sorted by energy
    assert ens[-1][4] == pytest.approx(100.0, abs=0.05)                 # cumulative %
    info = r.goat_info
    assert info["file"] == "glycol_goat.finalensemble.xyz"
    assert info["temperature"] == pytest.approx(298.15)
    assert {"lowest_eh", "sconf", "gconf", "n_below"} <= set(info)


def test_goat_document_frames_and_energies(tmp_path):
    for f in GOAT.glob("glycol_goat.*"):
        shutil.copy(f, tmp_path / f.name)
    doc = load_file(tmp_path / "glycol_goat.out")
    assert doc.frames_source == "goat" and doc.ensemble is not None
    assert len(doc.frames) == len(doc.ensemble)
    e = np.array([f.energy for f in doc.frames])
    rel = (e - e[0]) * 627.509474
    assert np.allclose(rel, [row[1] for row in doc.ensemble], atol=2e-3)
    assert np.allclose(doc.molecule.coords, doc.frames[0].molecule.coords)
    # without the ensemble file: a note, frames from the output
    (tmp_path / "glycol_goat.finalensemble.xyz").unlink()
    doc2 = load_file(tmp_path / "glycol_goat.out")
    assert doc2.ensemble is None
    assert any(n.code == "goat_no_ensemble" for n in doc2.notes)


def test_goat_panel(qtbot, tmp_path):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    for f in GOAT.glob("glycol_goat.*"):
        shutil.copy(f, tmp_path / f.name)
    win = MainWindow(settings=Settings(), settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    win.show()
    assert win.load_document(tmp_path / "glycol_goat.out", show_error_dialog=False)
    tp = win.trajectory_panel
    assert win.tabs.currentWidget() is tp
    n = len(win._doc.ensemble)
    assert not tp.table_ens.isHidden() and tp.table_ens.rowCount() == n
    assert tp.current_frame_index == 0
    tp.table_ens.selectRow(n - 1)
    assert tp.current_frame_index == n - 1
    assert np.allclose(win.viewer.current_coords, win._doc.frames[n - 1].molecule.coords)
    tp.set_frame(0)
    assert tp.table_ens.currentRow() == 0
    assert tp.ax.get_lines()[0].get_linestyle() == "None"
    win.load_document(Path(__file__).parent / "data" / "orca611" / "h2o_optfreq.out", show_error_dialog=False)
    assert tp.table_ens.isHidden()


def test_goat_energy_is_the_lowest_conformer():
    from orcanvas.io.orca_out import parse_orca_output

    r = parse_orca_output(GOAT / "glycol_goat.out")
    assert r.final_energy == r.goat_info["lowest_eh"] == -15.452155
    assert abs(r.goat_info["start_eh"] - (-15.44465373858)) < 1e-9


def test_goat_table_without_the_writing_line_and_renamed_output(tmp_path):
    import shutil

    from orcanvas.io.orca_out import parse_orca_output
    from orcanvas.io.registry import load_file

    lines = (GOAT / "glycol_goat.out").read_text(errors="replace").splitlines(True)
    cut = [k for k, ln in enumerate(lines) if "Writing final ensemble to" in ln][0]
    alt = tmp_path / "renamed.out"
    alt.write_text("".join(lines[:cut] + lines[cut + 1:]))
    r = parse_orca_output(alt)
    assert r.terminated_normally and len(r.goat_ensemble) == 13 and "file" not in r.goat_info
    shutil.copy(GOAT / "glycol_goat.finalensemble.xyz", tmp_path / "renamed.finalensemble.xyz")
    doc = load_file(alt)
    assert doc.ensemble is not None and len(doc.frames) == 13
