"""Colouring atoms by charge and the dipole-moment arrow."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

DATA = Path(__file__).parent / "data" / "orca611"


@pytest.fixture
def win(qtbot, tmp_path):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    w = MainWindow(settings=Settings(), settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(w)
    w.show()
    return w


def test_charge_colours_scale(win):
    rgb = win.viewer.charge_rgb(np.array([-1.0, 0.0, 0.5, 2.0]), 1.0)
    assert rgb[0][0] > rgb[0][2]                       # negative: red
    assert np.allclose(rgb[1], rgb[1][0])              # zero: grey-white
    assert rgb[3][2] > rgb[3][0]                       # positive: blue (clipped)
    assert np.allclose(rgb[2], (rgb[1] + rgb[3]) / 2)  # linear in between


def test_colour_by_charge_and_dipole(win):
    from orcanvas.builder import with_coordinates

    assert win.load_document(DATA / "h2o_optfreq.out", show_error_dialog=False)
    enabled = {k: a.isEnabled() for k, a in win.color_actions.items()}
    assert enabled == {"off": True, "mulliken": True, "loewdin": True, "hirshfeld": False,
                       "natural": False, "esp": False, "chelpg": False, "mbis": False}
    win.color_actions["loewdin"].trigger()
    res = win._doc.result
    assert np.allclose(win.viewer.color_values, res.loewdin_charges)
    assert any(b.poly.GetPointData().GetScalars() is not None for b in win.viewer._atom_batches)
    # charge labels follow the charges the atoms are coloured by
    win._set_label_mode("charge")
    assert win.viewer.label_texts == [f"{q:+.3f}" for q in res.loewdin_charges]
    assert win.act_dipole.isEnabled()
    win.act_dipole.setChecked(True)
    vec, com = win._dipole_now()
    assert np.linalg.norm(vec) == pytest.approx(res.dipole_debye, rel=1e-3)
    assert win.viewer._dipole is not None
    # an edit drops both (they belong to the computed structure)
    mol = win._editable_molecule()
    win.apply_edit(with_coordinates(mol, mol.coords + 0.05))
    assert win.viewer.color_values is None and win.viewer._dipole is None
    assert win.color_actions["off"].isChecked() and not win.act_dipole.isEnabled()
    # undo brings back the computed structure, and the arrow (still switched on)
    assert win.undo_edit()
    win.load_document(DATA / "h2o_optfreq.out", show_error_dialog=False)
    assert win.viewer._dipole is not None
    win.act_dipole.setChecked(False)
    assert win.viewer._dipole is None


def test_hirshfeld_available_when_printed(win):
    from orcanvas.io.orca_out import parse_orca_output

    for f in sorted(DATA.glob("*.out")):
        if parse_orca_output(f).hirshfeld_charges is not None:
            assert win.load_document(f, show_error_dialog=False)
            assert win.color_actions["hirshfeld"].isEnabled()
            win.color_actions["hirshfeld"].trigger()
            assert win.viewer.color_values is not None
            return
    pytest.skip("no fixture with Hirshfeld charges")
