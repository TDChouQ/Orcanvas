"""Bond orders: perception from geometry, user edits (Modify Bond), drawing, MOL output."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from orcanvas.builder import add_hydrogens, delete_atoms, set_bond_order, set_element
from orcanvas.core.bond_orders import assign_bond_orders, length_order
from orcanvas.core.bonds import perceive_bonds
from orcanvas.core.molecule import Molecule
from orcanvas.io.registry import load_file
from orcanvas.io.structure_formats import mol_block, read_mol

DATA = Path(__file__).parent / "data" / "orca611"


def _orders(mol: Molecule) -> Counter:
    return Counter(o for *_, o in mol.copy().ensure_bonds())


def test_orders_of_optimised_molecules():
    assert _orders(load_file(DATA / "co2_optfreq.out").molecule) == {2.0: 2}
    assert _orders(load_file(DATA / "benzene_optfreq.out").molecule) == {1.5: 6, 1.0: 6}
    assert _orders(load_file(DATA / "ch2o_tddft.out").molecule) == {2.0: 1, 1.0: 2}
    assert _orders(load_file(DATA / "c20h42_opt.out").molecule) == {1.0: 61}
    assert _orders(load_file(DATA / "h2o_optfreq.out").molecule) == {1.0: 2}


def test_length_scale():
    assert length_order("C", "C", 1.54) == 1.0
    assert length_order("C", "C", 1.34) == pytest.approx(2.0, abs=0.15)
    assert length_order("C", "C", 1.20) == pytest.approx(3.0, abs=0.15)
    assert length_order("C", "Li", 1.2) == 0.0         # no multiple bonds to metals


def _linear(symbols, dists):
    x = np.concatenate([[0.0], np.cumsum(dists)])
    return list(symbols), np.column_stack([x, np.zeros_like(x), np.zeros_like(x)])


def test_valence_limits_and_special_groups():
    # acetylene-like H–C≡C–H
    s, c = _linear("HCCH", [1.06, 1.20, 1.06])
    assert [o for *_, o in assign_bond_orders(s, c, perceive_bonds(s, c))] == [1.0, 3.0, 1.0]
    # a short C–C between two saturated carbons stays single (no free valence)
    m = Molecule(["C", "C", "H", "H", "H", "H", "H", "H"],
                 [[0, 0, 0], [1.40, 0, 0], [-0.4, 1, 0], [-0.4, -0.5, 0.9], [-0.4, -0.5, -0.9],
                  [1.8, 1, 0], [1.8, -0.5, 0.9], [1.8, -0.5, -0.9]])
    assert _orders(m)[2.0] == 0
    # partial bonds keep 0.5
    s, c = _linear("OHO", [1.14, 1.14])
    assert {o for *_, o in assign_bond_orders(s, c, perceive_bonds(s, c))} == {0.5}


def test_set_bond_order_like_gaussview():
    m = Molecule(["C", "C"], [[0, 0, 0], [1.54, 0, 0]])
    m, _ = add_hydrogens(m)
    assert m.formula() == "C2H6"
    m, (i, j) = set_bond_order(m, 0, 1, 2)
    assert m.formula() == "C2H4" and m.distance(i, j) == pytest.approx(1.34, abs=0.01)
    assert {(a, b): o for a, b, o in m.copy().ensure_bonds()}[(0, 1)] == 2.0
    m, (i, j) = set_bond_order(m, i, j, 3)
    assert m.formula() == "C2H2" and m.distance(i, j) == pytest.approx(1.20, abs=0.01)
    m, (i, j) = set_bond_order(m, i, j, 1)
    assert m.formula() == "C2H6"
    m, (i, j) = set_bond_order(m, i, j, 0)              # break: two methanes
    assert m.formula() == "C2H8" and not any({a, b} == {i, j} for a, b, _ in m.copy().ensure_bonds())
    # without adjusting, only the bond changes
    m2 = Molecule(["C", "C"], [[0, 0, 0], [1.54, 0, 0]])
    m2, _ = set_bond_order(m2, 0, 1, 2, adjust_hydrogens=False, adjust_length=False)
    assert m2.formula() == "C2" and m2.distance(0, 1) == pytest.approx(1.54)


def test_user_bonds_survive_edits():
    m = Molecule(["C", "C", "C"], [[0, 0, 0], [1.5, 0, 0], [2.3, 1.2, 0]])
    m, _ = add_hydrogens(m)
    m, (i, j) = set_bond_order(m, 1, 2, 2)
    h = next(k for k, s in enumerate(m.symbols) if s == "H")
    m = delete_atoms(m, [h])                              # indices shift; the C=C stays
    bonds = {(a, b): o for a, b, o in m.copy().ensure_bonds()}
    assert bonds[(1, 2)] == 2.0
    m = set_element(m, [0], "Si")
    assert {(a, b): o for a, b, o in m.copy().ensure_bonds()}[(1, 2)] == 2.0
    m, _ = add_hydrogens(m)                               # the double bond counts for valence
    assert m.formula() == "C2H6Si"


def test_mol_file_keeps_orders(tmp_path):
    benz = load_file(DATA / "benzene_optfreq.out").molecule
    f = tmp_path / "b.mol"
    f.write_text(mol_block(benz, "benzene"), encoding="utf-8")
    back = read_mol(f)[0][0].molecule
    assert Counter(o for *_, o in back.bonds) == {1.5: 6, 1.0: 6}


def _win(qtbot):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    win = MainWindow(settings=Settings(), settings_path=Path("unused.json"), restore_state=False)
    qtbot.addWidget(win)
    return win


def test_viewer_draws_strands_and_build_panel_edits(qtbot):
    win = _win(qtbot)
    assert win.load_document(DATA / "benzene_optfreq.out", show_error_dialog=False)
    v = win.viewer
    geo = v._bond_geometry()
    assert len(geo["full"][0]) == 12 and len(geo["dashed"][0]) == 6      # aromatic inner lines
    ring = set(range(6))
    assert all(r in ring for r in geo["dashed"][2])                     # drawn towards the ring
    assert v._multi_bond_batch is None and v._partial_bond_batch is not None
    win.act_bond_orders.setChecked(False)
    assert len(v._bond_geometry()["dashed"][0]) == 0
    win.act_bond_orders.setChecked(True)
    # CO2: two double bonds = four thin strands
    assert win.load_document(DATA / "co2_optfreq.out", show_error_dialog=False)
    geo = v._bond_geometry()
    assert len(geo["thin"][0]) == 4 and not geo["full"][0]
    offs = sorted(geo["thin"][1])
    assert offs[0] == -offs[-1] != 0
    # Build tab: select C–O, make it single → hydrogens added, view updated
    panel = win.build_panel
    win.tabs.setCurrentWidget(panel)
    c = v.molecule.symbols.index("C")
    o = v.molecule.symbols.index("O")
    panel.set_selection([c, o])
    assert panel.current_bond_order() == 2.0 and panel.bond_buttons[2.0].isChecked()
    assert panel.set_bond(1.0)
    assert v.molecule.formula() == "CH2O2"                              # formic acid
    assert len(v._bond_geometry()["thin"][0]) == 2                     # one C=O left
    win.undo_edit()
    assert v.molecule.formula() == "CO2"
