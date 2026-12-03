"""Version 4A: structure editing (core functions and the Build tab)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from orcanvas.builder import (
    EditError,
    EditHistory,
    GROUPS,
    add_hydrogens,
    delete_atoms,
    set_angle,
    set_dihedral,
    set_distance,
    set_element,
    substitute,
)
from orcanvas.builder.edit import free_directions
from orcanvas.core.molecule import Molecule
from orcanvas.core.smiles import molecule_from_smiles, smiles_available
from orcanvas.io.xyz import read_xyz

DATA = Path(__file__).parent / "data" / "orca611"
needs_rdkit = pytest.mark.skipif(not smiles_available(), reason="RDKit not installed")


def _one(sym: str) -> Molecule:
    return Molecule([sym], [[0.0, 0.0, 0.0]])


def _min_contact(m: Molecule) -> float:
    d = np.linalg.norm(m.coords[:, None] - m.coords[None], axis=-1)
    return float(d[np.triu_indices(m.natoms, 1)].min())


# ----------------------------------------------------------------- hydrogens
@pytest.mark.parametrize("sym, formula, angle", [("C", "CH4", 109.47), ("N", "H3N", 109.47),
                                                  ("O", "H2O", 109.47), ("S", "H2S", 109.47),
                                                  ("B", "BH3", 120.0), ("Cl", "ClH", None)])
def test_hydrides_from_one_atom(sym, formula, angle):
    m, new = add_hydrogens(_one(sym))
    assert m.formula() == formula and new == list(range(1, m.natoms))
    if angle is not None:
        assert m.angle(1, 0, 2) == pytest.approx(angle, abs=0.01)


def test_hydrogens_follow_bond_order_and_geometry():
    eth, _ = add_hydrogens(Molecule(["C", "C"], [[0, 0, 0], [1.34, 0, 0]]))   # C=C
    assert eth.formula() == "C2H4"
    assert eth.dihedral(2, 0, 1, 4) == pytest.approx(180.0, abs=1e-6) or eth.dihedral(2, 0, 1, 4) == pytest.approx(0.0, abs=1e-6)
    ethane, _ = add_hydrogens(Molecule(["C", "C"], [[0, 0, 0], [1.53, 0, 0]]))
    assert ethane.formula() == "C2H6"
    assert abs(ethane.dihedral(2, 0, 1, 5)) == pytest.approx(180.0, abs=1e-6)  # staggered
    assert add_hydrogens(Molecule(["C", "C"], [[0, 0, 0], [1.20, 0, 0]]))[0].formula() == "C2H2"


@needs_rdkit
@pytest.mark.parametrize("smiles", ["c1ccncc1", "c1cc[nH]c1", "c1ccoc1", "CC(=O)Nc1ccc(O)cc1", "C#N",
                                    "OC(=O)c1ccccc1", "C1CCCC1", "CS(=O)(=O)C", "c1ccc2ccccc2c1",
                                    "C=CC=C", "CC#CC", "CN(C)C=O", "c1cnc[nH]1", "O=C1CCCCC1"])
def test_hydrogens_regenerate_the_formula(smiles):
    m = molecule_from_smiles(smiles)
    skeleton = delete_atoms(m, [i for i, s in enumerate(m.symbols) if s == "H"])
    back, _ = add_hydrogens(skeleton)
    assert back.formula() == m.formula()
    assert _min_contact(back) > 0.9


def test_free_directions_shapes():
    for steric, k in ((4, 0), (4, 1), (4, 2), (3, 1), (2, 1)):
        nb = free_directions([], steric)[:k] if k else []
        free = free_directions(nb, steric)
        allv = [*nb, *free]
        assert len(allv) == steric
        ideal = {4: 109.47, 3: 120.0, 2: 180.0}[steric]
        for a in range(steric):
            for b in range(a + 1, steric):
                ang = np.degrees(np.arccos(np.clip(allv[a] @ allv[b], -1, 1)))
                assert ang == pytest.approx(ideal, abs=0.05)


# ----------------------------------------------------------------- other edits
def test_element_delete_and_errors():
    w = read_xyz(DATA / "h2o_optfreq.xyz")[0].molecule
    s = set_element(w, [0], "s")
    assert s.symbols == ["S", "H", "H"]
    assert delete_atoms(w, [2]).symbols == ["O", "H"]
    with pytest.raises(EditError):
        delete_atoms(w, [0, 1, 2])
    with pytest.raises(EditError):
        set_element(w, [0], "Xx")


def test_distance_angle_dihedral_move_only_one_side():
    ethane, _ = add_hydrogens(Molecule(["C", "C"], [[0, 0, 0], [1.53, 0, 0]]))
    m = set_distance(ethane, 0, 1, 1.60)
    assert m.distance(0, 1) == pytest.approx(1.60)
    np.testing.assert_allclose(m.coords[[0, 2, 3, 4]], ethane.coords[[0, 2, 3, 4]])  # C0 side fixed
    assert m.distance(1, 5) == pytest.approx(1.09)                                     # H moved with C1
    m = set_dihedral(ethane, 2, 0, 1, 5, 60.0)
    assert m.dihedral(2, 0, 1, 5) == pytest.approx(60.0)
    assert m.distance(0, 1) == pytest.approx(1.53) and m.angle(5, 1, 0) == pytest.approx(109.47, abs=0.01)
    m = set_angle(ethane, 2, 0, 1, 115.0)
    assert m.angle(2, 0, 1) == pytest.approx(115.0)
    assert m.distance(0, 1) == pytest.approx(1.53)
    with pytest.raises(EditError):
        set_angle(ethane, 2, 0, 1, 180.0)


@needs_rdkit
def test_ring_dihedral_moves_only_the_end_atom():
    ring = molecule_from_smiles("C1CCCCC1")
    heavy = [i for i, s in enumerate(ring.symbols) if s == "C"]
    a, b, c, d = heavy[:4]
    m = set_dihedral(ring, a, b, c, d, 30.0)
    assert m.dihedral(a, b, c, d) == pytest.approx(30.0, abs=1e-6)
    moved = np.linalg.norm(m.coords - ring.coords, axis=1) > 1e-9
    assert moved[d] and not moved[a] and not moved[b] and not moved[c]
    assert moved.sum() <= 3  # d and its two hydrogens


@pytest.mark.parametrize("group", sorted(GROUPS))
def test_every_group_replaces_a_hydrogen_cleanly(group):
    ch4, _ = add_hydrogens(_one("C"))
    m, new = substitute(ch4, 1, group)
    assert m.natoms == ch4.natoms - 1 + len(GROUPS[group])
    assert new == list(range(m.natoms - len(GROUPS[group]), m.natoms))
    assert 0.9 < m.distance(0, new[0]) < 2.3
    assert _min_contact(m) > 0.9


def test_group_attaches_to_a_non_terminal_atom():
    ethane, _ = add_hydrogens(Molecule(["C", "C"], [[0, 0, 0], [1.53, 0, 0]]))
    stripped = delete_atoms(ethane, [2])          # CH2–CH3 radical: one free position on C0
    m, new = substitute(stripped, 0, "OH")
    assert m.formula() == "C2H6O"
    assert m.distance(0, new[0]) == pytest.approx(1.42)
    assert _min_contact(m) > 0.9


def test_history():
    h = EditHistory()
    a, b, c = _one("C"), _one("N"), _one("O")
    h.push(a)
    h.push(b)
    assert h.undo(c).symbols == ["N"]
    assert h.undo(b).symbols == ["C"]
    assert h.undo(a) is None and h.can_redo
    assert h.redo(a).symbols == ["N"]
    h.push(b)
    assert not h.can_redo


@needs_rdkit
def test_force_field_cleanup_keeps_atom_order():
    from orcanvas.builder.cleanup import mmff_cleanup

    m = molecule_from_smiles("CCO")
    bad = set_distance(m, 0, 1, 1.75)
    clean = mmff_cleanup(bad)
    assert clean.symbols == m.symbols
    assert clean.distance(0, 1) == pytest.approx(1.51, abs=0.03)


# ----------------------------------------------------------------- GUI
def _win(qtbot):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    win = MainWindow(settings=Settings(), settings_path=Path("unused.json"), restore_state=False)
    qtbot.addWidget(win)
    return win


def test_build_tab_edit_undo_redo(qtbot):
    from orcanvas.gui.i18n import set_language

    set_language("zh_CN")
    win = _win(qtbot)
    assert win.load_document(DATA / "h2o_optfreq.out", show_error_dialog=False)
    panel = win.build_panel
    win.tabs.setCurrentWidget(panel)
    win.viewer.set_selected_atoms([1])
    assert panel.btn_group.isEnabled()
    panel.combo_group.setCurrentText("CH3")
    assert panel.substitute_group()
    assert win.document.kind == "edited" and win.viewer.molecule.formula() == "CH4O"
    assert win.tabs.currentWidget() is panel
    assert not win.tabs.isTabEnabled(2)          # vibrations no longer belong to this structure
    assert "已修改" in win.windowTitle()
    # bond length through the panel
    win.viewer.set_selected_atoms([0, 2])
    panel.spin_value.setValue(1.10)
    assert panel.apply_parameter()
    assert win.viewer.molecule.distance(0, 2) == pytest.approx(1.10)
    assert win.undo_edit() and win.viewer.molecule.distance(0, 2) == pytest.approx(1.42)  # O–C after the substitution
    assert win.undo_edit() and win.viewer.molecule.formula() == "H2O"
    assert not win.undo_edit()
    assert win.redo_edit() and win.viewer.molecule.formula() == "CH4O"
    # charge/multiplicity of the job carry over into the calculation setup
    win.open_job_setup()
    assert "* xyz 0 1" in win._job_dialog.input_text()
    win._job_dialog.close()


def test_new_structure_from_one_atom(qtbot):
    win = _win(qtbot)
    panel = win.build_panel
    panel.combo_element.setCurrentText("N")
    panel.start_new()
    assert win.document.kind == "new" and win.viewer.molecule.formula() == "H3N"
    win.viewer.set_selected_atoms([1])
    panel.combo_element.setCurrentText("C")
    assert panel.change_element()
    assert win.viewer.molecule.formula() == "CH2N"
    assert win.viewer.molecule.distance(0, 1) == pytest.approx(1.47)  # terminal atom moved to a C–N bond length
    win.viewer.set_selected_atoms([1])
    assert panel.add_h(selected_only=True)
    assert win.viewer.molecule.formula() == "CH5N"


def test_atom_table_edit_apply_and_selection(qtbot):
    win = _win(qtbot)
    win.load_document(DATA / "h2o_optfreq.out", show_error_dialog=False)
    win.open_atom_table()
    dlg = win._atom_table
    assert dlg.table.rowCount() == 3 and dlg.table.item(0, 1).text() == "O"
    dlg.table.item(0, 1).setText("S")
    dlg.table.item(1, 2).setText("abc")
    assert not dlg.apply()                                   # bad number stops the edit
    assert win.viewer.molecule.symbols[0] == "O"
    dlg.table.item(1, 2).setText("0.5")
    dlg.spin_charge.setValue(-1)
    dlg.spin_mult.setValue(2)
    assert dlg.apply()
    m = win.viewer.molecule
    assert m.symbols == ["S", "H", "H"] and m.coords[1, 0] == pytest.approx(0.5)
    win.open_job_setup()
    assert "* xyz -1 2" in win._job_dialog.input_text()
    win._job_dialog.close()
    dlg.add_row()
    assert dlg.table.rowCount() == 4 and dlg.apply()
    assert win.viewer.molecule.natoms == 4
    dlg.table.selectRow(2)
    assert win.viewer.selected_atoms == [2]
    win.viewer.set_selected_atoms([0, 1])
    assert sorted({i.row() for i in dlg.table.selectedIndexes()}) == [0, 1]
    assert win.undo_edit() and win.viewer.molecule.natoms == 3
    dlg.close()


def test_place_fragment_core():
    from orcanvas.builder import place_fragment

    m, new = place_fragment(None, None, [1.0, 2.0, 3.0], "element", "c")
    assert m.formula() == "CH4" and new == [0, 1, 2, 3, 4]
    assert m.coords[0] == pytest.approx([1.0, 2.0, 3.0])
    m, _ = place_fragment(m, 1, None, "element", "N")             # H → NH2
    assert m.formula() == "CH5N"
    m, _ = place_fragment(m, None, [8.0, 0, 0], "group", "C6H5")  # separate benzene
    assert m.formula() == "C7H11N"
    # a click right on top of the molecule still makes a separate CH4, pushed clear of it
    before = m.natoms
    m2, new = place_fragment(m, None, m.coords[0] + [0.5, 0.3, 0.0], "element", "C")
    assert [m2.symbols[i] for i in new] == ["C", "H", "H", "H", "H"]
    gaps = np.linalg.norm(m2.coords[new][:, None] - m2.coords[:before][None], axis=2)
    assert gaps.min() > 1.8
    assert not any((i in new) != (j in new) for i, j, _ in m2.copy().ensure_bonds())
    with pytest.raises(EditError):
        place_fragment(m, 0, None, "element", "O")               # saturated carbon
    with pytest.raises(EditError):
        place_fragment(m, None, [0, 0, 0], "element", "Xx")


def test_click_to_place_from_an_empty_window(qtbot):
    win = _win(qtbot)
    panel = win.build_panel
    assert win.tabs.isTabEnabled(win.tabs.indexOf(panel))       # usable before any file is open
    win.tabs.setCurrentWidget(panel)
    panel.btn_place.setChecked(True)
    assert win.viewer.place_mode
    panel.combo_element.setCurrentText("C")
    win.viewer.place_requested.emit(None, np.zeros(3))          # click in the empty view
    assert win.viewer.molecule.formula() == "CH4"
    h = win.viewer.molecule.symbols.index("H")
    panel.combo_place.setCurrentIndex(panel.combo_place.findData("group"))
    panel.combo_group.setCurrentText("OH")
    win.viewer.place_requested.emit(h, win.viewer.molecule.coords[h])   # click a hydrogen
    assert win.viewer.molecule.formula() == "CH4O"
    win.viewer.place_requested.emit(0, win.viewer.molecule.coords[0])   # saturated carbon
    assert "饱和" in win.statusBar().currentMessage() or "saturated" in win.statusBar().currentMessage()
    assert win.undo_edit() and win.viewer.molecule.formula() == "CH4"
    win.tabs.setCurrentIndex(0)
    assert not panel.btn_place.isChecked() and not win.viewer.place_mode


def test_real_mouse_clicks_in_place_mode(qtbot):
    """Real clicks on the render window (needs OpenGL: skipped in headless containers)."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    win = _win(qtbot)
    win.resize(1000, 700)
    win.show()
    qtbot.waitExposed(win)
    try:
        win.viewer.plotter.screenshot(return_img=True)
    except Exception as exc:
        pytest.skip(f"no render window: {exc}")
    win.tabs.setCurrentWidget(win.build_panel)
    win.build_panel.btn_place.setChecked(True)
    inter = win.viewer.plotter.interactor
    center = QPoint(inter.width() // 2, inter.height() // 2)
    QTest.mouseClick(inter, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, center)
    qtbot.waitUntil(lambda: win.viewer.molecule is not None and win.viewer.molecule.formula() == "CH4", timeout=5000)
    win.viewer.reset_view()
    QTest.qWait(200)
    # the middle of the view: either the (saturated) carbon or a hydrogen in front of it
    QTest.mouseClick(inter, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(inter.width() // 2, inter.height() // 2))
    QTest.qWait(300)
    first = win.viewer.molecule.formula()
    assert first in ("CH4", "C2H6")
    n_before = win.viewer.molecule.natoms
    QTest.mouseClick(inter, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(inter.width() // 10, inter.height() // 2))  # empty space on the left
    QTest.qWait(300)
    assert win.viewer.molecule.natoms == n_before + 5, (win.viewer.molecule.formula(),
                                                         win.statusBar().currentMessage(), first)
    m = win.viewer.molecule
    new_c = m.coords[n_before]
    assert np.min(np.linalg.norm(m.coords[:n_before] - new_c, axis=1)) > 2.0   # a separate fragment


def test_edit_keeps_the_camera_distance(qtbot):
    # regression: every keep_camera rebuild used to call disable_parallel_projection(), which
    # pulled a perspective camera in to ~3.9 Å (parallel_scale / sin(15°)) — a sudden zoom-in
    win = _win(qtbot)
    assert win.load_document(DATA / "benzene_optfreq.out", show_error_dialog=False)
    cam = win.viewer.plotter.camera
    pos, fp = np.array(cam.GetPosition()), np.array(cam.GetFocalPoint())
    win.viewer.set_molecule(win.viewer._molecule.copy(), keep_camera=True)
    assert np.allclose(cam.GetPosition(), pos) and np.allclose(cam.GetFocalPoint(), fp)
    assert not cam.GetParallelProjection()
