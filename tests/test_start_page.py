"""The empty window's start page (REVIEW_FABLE_4 S11)."""

from __future__ import annotations

from pathlib import Path

from orcanvas.gui.main_window import MainWindow
from orcanvas.runtime.settings import Settings

DATA = Path(__file__).parent / "data" / "orca611"


def _win(qtbot, tmp_path, settings=None):
    win = MainWindow(settings=settings or Settings(), settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    return win


def test_start_page_until_a_file_is_open(qtbot, tmp_path):
    win = _win(qtbot, tmp_path)
    sp = win.start_page
    assert win._view_stack.currentWidget() is sp
    for b in (sp.btn_open, sp.btn_smiles, sp.btn_examples, sp.btn_orca):
        assert b.text()
    assert "ORCA" in sp.lbl_orca.text()
    assert win.load_document(DATA / "h2o_optfreq.out", show_error_dialog=False)
    assert win._view_stack.currentWidget() is win.viewer
    win.new_tab()                                         # an empty tab shows it again
    assert win._view_stack.currentWidget() is sp
    win.switch_tab(0)
    assert win._view_stack.currentWidget() is win.viewer


def test_place_mode_clears_the_way(qtbot, tmp_path):
    win = _win(qtbot, tmp_path)
    win.build_panel.place_mode_changed.emit(True)
    assert win._view_stack.currentWidget() is win.viewer


def test_missing_orca_offers_the_settings(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    win = _win(qtbot, tmp_path)
    opened = []
    monkeypatch.setattr(win, "open_settings_dialog", lambda initial_tab=0: opened.append(initial_tab))

    def fake_exec(box):
        for b in box.buttons():
            if box.buttonRole(b) == QMessageBox.ButtonRole.AcceptRole:
                b.click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    inp = tmp_path / "w.inp"
    inp.write_text("! XTB\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n")
    win.run_input_file(str(inp))
    assert opened == [1]
