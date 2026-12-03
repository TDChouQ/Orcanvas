"""Moving atoms and fragments with the mouse (drag mode) and the editing functions behind it."""

from __future__ import annotations

import os
import sys

import numpy as np
import pytest

from orcanvas.builder import EditError, fragment_of, move_atoms, rotate_atoms, rotation_matrix, with_coordinates
from orcanvas.core.molecule import Molecule

needs_display = pytest.mark.skipif(
    sys.platform not in ("win32", "darwin") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="needs a display with OpenGL")


def _water_dimer() -> Molecule:
    return Molecule(["O", "H", "H", "O", "H", "H"], np.array([
        [0.000, 0.000, 0.000], [0.757, 0.586, 0.000], [-0.757, 0.586, 0.000],
        [0.000, -2.900, 0.000], [0.757, -3.486, 0.000], [-0.757, -3.486, 0.000]]))


def _dist(c, i, j):
    return float(np.linalg.norm(c[i] - c[j]))


def test_fragment_move_rotate():
    mol = _water_dimer()
    assert fragment_of(mol, 4) == [3, 4, 5] and fragment_of(mol, 0) == [0, 1, 2]
    moved = move_atoms(mol, [3, 4, 5], (0.0, -1.0, 0.5))
    assert np.allclose(moved.coords[3:] - mol.coords[3:], (0, -1, 0.5)) and np.allclose(moved.coords[:3], mol.coords[:3])
    r = rotation_matrix((0, 0, 1), 90)
    assert np.allclose(r @ (1, 0, 0), (0, 1, 0)) and np.allclose(r @ r.T, np.eye(3))
    turned = rotate_atoms(mol, [3, 4, 5], rotation_matrix((1, 0, 0), 60))
    c0, c1 = mol.coords, turned.coords
    assert np.isclose(_dist(c1, 3, 4), _dist(c0, 3, 4)) and np.isclose(_dist(c1, 4, 5), _dist(c0, 4, 5))
    assert np.allclose(c1[3:].mean(axis=0), c0[3:].mean(axis=0)) and not np.allclose(c1[3:], c0[3:])
    with pytest.raises(EditError):
        move_atoms(mol, [], (1, 0, 0))
    with pytest.raises(EditError):
        rotate_atoms(mol, [9], np.eye(3))


def test_with_coordinates_keeps_user_bond_orders():
    mol = _water_dimer()
    mol.bond_overrides[(0, 1)] = 2.0
    out = with_coordinates(mol, mol.coords + 1.0)
    assert out.bond_overrides == {(0, 1): 2.0} and np.allclose(out.coords, mol.coords + 1.0)
    with pytest.raises(EditError):
        with_coordinates(mol, mol.coords[:3])


# ---------------------------------------------------------------- through the 3-D view
def _screen_pos(viewer, xyz):
    from PySide6.QtCore import QPoint

    ren = viewer.plotter.renderer
    ren.SetWorldPoint(float(xyz[0]), float(xyz[1]), float(xyz[2]), 1.0)
    ren.WorldToDisplay()
    x, y, _z = ren.GetDisplayPoint()
    it = viewer.plotter.interactor
    dpr = float(it.devicePixelRatioF())
    return QPoint(int(round(x / dpr)), int(round(it.height() - y / dpr)))


@needs_display
def test_drag_moves_turns_and_undoes(qtbot, tmp_path):
    from PySide6.QtCore import QPoint, Qt

    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    win = MainWindow(settings=Settings(), settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    win.resize(1000, 700)
    win.show()
    qtbot.waitExposed(win)
    win.open_new_molecule(_water_dimer(), "dimer")
    win.tabs.setCurrentWidget(win.build_panel)
    v = win.viewer
    v.reset_view()
    win.build_panel.btn_place.setChecked(True)
    win.build_panel.btn_drag.setChecked(True)
    assert v.drag_mode and not v.place_mode and not win.build_panel.btn_place.isChecked()   # one mode at a time
    start = v.current_coords.copy()
    it = v.plotter.interactor

    # plain press on empty space: not a drag (the camera may turn)
    assert not v.begin_drag(QPoint(5, 5))

    # Shift + drag on a hydrogen of the second water: the whole water moves, rigidly
    p = _screen_pos(v, start[4])
    qtbot.mousePress(it, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, p)
    qtbot.mouseMove(it, p + QPoint(30, 0))
    qtbot.mouseMove(it, p + QPoint(60, 10))
    qtbot.mouseRelease(it, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, p + QPoint(60, 10))
    after = v.current_coords.copy()
    shift = after[3:] - start[3:]
    assert np.linalg.norm(shift[0]) > 0.3 and np.allclose(shift, shift[0], atol=1e-6)    # rigid translation
    assert np.allclose(after[:3], start[:3])                                             # first water untouched
    dop, _up, _right = v._camera_axes()
    assert abs(float(shift[0] @ dop)) < 1e-6                                              # in the screen plane
    assert np.allclose(win._editable_molecule().coords, after)                           # it is the edited structure

    # Ctrl + drag on the first oxygen: the atom alone turns about itself → nothing moves; on H: rotates
    p = _screen_pos(v, after[1])
    qtbot.mousePress(it, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier, p)
    qtbot.mouseMove(it, p + QPoint(0, 40))
    qtbot.mouseRelease(it, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, p + QPoint(0, 40))
    turned = v.current_coords.copy()
    assert not np.allclose(turned[:3], after[:3])
    assert np.isclose(_dist(turned, 0, 1), _dist(after, 0, 1)) and np.isclose(_dist(turned, 1, 2), _dist(after, 1, 2))
    assert np.allclose(turned[:3].mean(axis=0), after[:3].mean(axis=0)) and np.allclose(turned[3:], after[3:])

    # each drag is one undo step
    assert win.undo_edit() and np.allclose(v.current_coords, after)
    assert win.undo_edit() and np.allclose(v.current_coords, start)

    # leaving the Build tab switches drag mode off
    win.tabs.setCurrentWidget(win.info_panel)
    assert not win.build_panel.btn_drag.isChecked() and not v.drag_mode
