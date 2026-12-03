"""Dragging files onto the window opens them (every supported format)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent

ROOT = Path(__file__).parent / "data"
FILES = ["orca611/h2o_optfreq.out", "orca611/h2o_optfreq.hess", "orca611/chiral_int.inp",
         "orca611/h2o_homo.mo4a.cube", "formats/h2o2_zmat_vars.gjf", "formats/three.sdf",
         "formats/acetic_acid.mol2", "formats/two_models.pdb", "orca611/co2_optfreq.xyz"]


def _drop(win, paths):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    ev = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier)
    win.dropEvent(ev)
    return ev


@pytest.mark.parametrize("rel", FILES)
def test_drop_opens_file(qtbot, rel):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    win = MainWindow(settings=Settings(), settings_path=Path("unused.json"), restore_state=False)
    qtbot.addWidget(win)
    ev = _drop(win, [ROOT / rel])
    assert ev.isAccepted()
    qtbot.waitUntil(lambda: win.document is not None and win.document.path.name == Path(rel).name, timeout=15000)
    assert win.viewer.molecule is not None and win.viewer.molecule.natoms > 0


def test_drop_several_files_opens_each_in_a_tab(qtbot):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    win = MainWindow(settings=Settings(), settings_path=Path("unused.json"), restore_state=False)
    qtbot.addWidget(win)
    _drop(win, [ROOT / FILES[4], ROOT / FILES[5], ROOT / FILES[6]])
    qtbot.waitUntil(lambda: sum(w.doc is not None for w in win.workspaces) == 3, timeout=20000)
    names = sorted(Path(w.doc.path).name for w in win.workspaces)
    assert names == sorted(Path(f).name for f in FILES[4:7]) and win.doc_tabs.count() == 3
