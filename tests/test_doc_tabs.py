"""Several documents in one window: tabs above the 3-D view."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

DATA = Path(__file__).parent / "data" / "orca611"
A = DATA / "benzene_optfreq.out"
B = DATA / "ch2o_tddft.out"


@pytest.fixture
def win(qtbot, tmp_path):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    w = MainWindow(settings=Settings(), settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(w)
    return w


def test_files_open_in_their_own_tabs(win):
    assert not win.doc_tabs.isVisible() and win.doc_tabs.count() == 1
    assert win.load_document(A)
    assert win.doc_tabs.count() == 1                       # the empty tab is reused
    assert win.load_document(B)
    assert win.doc_tabs.count() == 2 and not win.doc_tabs.isHidden()
    assert [win.doc_tabs.tabText(i) for i in range(2)] == [A.name, B.name]
    assert win.document.path == B and win.viewer.molecule.natoms == 4
    assert win.info_panel._doc is win.document
    win.switch_tab(0)
    assert win.document.path == A and win.viewer.molecule.natoms == 12
    assert A.name in win.windowTitle()
    assert win.vibrations_panel._doc is win.document and win.tabs.isTabEnabled(2)
    # the same file again: its tab comes forward, no third tab
    win.switch_tab(1)
    assert win.load_document(A)
    assert win.doc_tabs.count() == 2 and win.doc_tabs.currentIndex() == 0 and win.document.path == A


def test_each_tab_keeps_its_edits_undo_and_selection(win):
    win.load_document(A)
    mol = win._editable_molecule()
    moved = mol.copy()
    moved.coords = moved.coords + np.array([0.5, 0.0, 0.0])
    win.apply_edit(moved, [0, 1])
    assert win.workspaces[0].unsaved and win.doc_tabs.tabText(0) == "*" + A.name
    win.load_document(B)
    assert not win._history.can_undo and not win.act_undo.isEnabled()
    win.viewer.set_selected_atoms([2])
    win.switch_tab(0)
    assert win.document.kind == "edited" and np.allclose(win.viewer.molecule.coords, moved.coords)
    assert win.act_undo.isEnabled() and sorted(win.viewer.selected_atoms) == [0, 1]
    assert not win.tabs.isTabEnabled(2)                     # vibrations belong to the computed structure
    assert win.undo_edit() and win.document.kind == "edited"
    win.switch_tab(1)
    assert win.viewer.selected_atoms == [2]


def test_closing_tabs(win, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    win.load_document(A)
    win.load_document(B)
    mol = win._editable_molecule()
    win.apply_edit(mol.copy(), [])
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.No)
    assert not win.close_tab() and asked and win.doc_tabs.count() == 2         # unsaved: kept
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    assert win.close_tab()
    assert win.doc_tabs.count() == 1 and win.document.path == A and win.doc_tabs.isHidden()
    assert win.close_tab()                                                     # the last one: empty window
    assert win.doc_tabs.count() == 1 and win.document is None and win.viewer.molecule is None
    assert win.tabs.currentWidget() is win.build_panel and win.windowTitle() == "Orcanvas"


def test_saved_structure_closes_without_asking(win, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    assert win.new_from_smiles("O", show_errors=False) or pytest.skip("RDKit not installed")
    assert win.workspaces[0].unsaved
    target = tmp_path / "water.xyz"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    win.save_current_xyz()
    assert target.is_file() and not win.workspaces[0].unsaved and win.doc_tabs.tabText(0) == "water.xyz"
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: pytest.fail("asked although saved"))
    assert win.close_tab()


def test_replace_instead_of_new_tab_when_switched_off(win):
    win.act_open_in_new_tab.setChecked(False)
    assert win._settings.open_in_new_tab is False
    win.load_document(A)
    win.load_document(B)
    assert win.doc_tabs.count() == 1 and win.document.path == B


def test_moving_and_cycling_tabs(win):
    for p in (A, B, DATA / "c20h42_opt.out"):
        win.load_document(p)
    win.doc_tabs.moveTab(2, 0)                 # what a drag does
    assert [Path(w.doc.path).name for w in win.workspaces] == ["c20h42_opt.out", A.name, B.name]
    assert win.document.path.name == "c20h42_opt.out"
    win.next_tab()
    assert win.document.path == A
    win.next_tab(-1)
    win.next_tab(-1)
    assert win.document.path == B
    win.close_other_tabs(win.doc_tabs.currentIndex())
    assert [Path(w.doc.path).name for w in win.workspaces] == [B.name]


def test_camera_is_kept_per_tab(win):
    win.load_document(A)
    before = win.viewer.camera_state()
    if before is None:
        pytest.skip("no render window here")
    win.viewer.plotter.camera.Azimuth(40)
    turned = win.viewer.camera_state()
    win.load_document(B)
    win.switch_tab(0)
    assert np.allclose(win.viewer.camera_state()[0], turned[0])


def test_overlay_and_energy_table_take_the_open_tabs(win):
    win.load_document(A)
    win.load_document(DATA / "c20h42_opt.out")
    win.load_document(B)
    dlg = win.open_overlay()
    assert dlg.btn_tabs.isVisibleTo(dlg) and len(dlg.entries) == 1
    assert dlg.add_open_tabs() == 2 and dlg.add_open_tabs() == 0          # each tab once
    assert [lab for lab, _ in dlg.entries] == [B.name, A.name, "c20h42_opt.out"]
    dlg.reject()
    et = win.open_energy_table()
    et.btn_tabs.click()
    assert et.btn_tabs.isVisibleTo(et) and len(et.rows) == 3


def test_remote_result_opens_in_a_new_tab_even_over_unsaved_edits(win, qtbot):
    win.load_document(A)
    win.apply_edit(win._editable_molecule().copy(), [])
    win._remote_result_fetched(str(B))
    qtbot.waitUntil(lambda: win.doc_tabs.count() == 2, timeout=15000)
    assert win.workspaces[0].unsaved and win.document.path == B
