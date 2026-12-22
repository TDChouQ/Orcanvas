"""Hydrogen bonds and close contacts: the geometric rules and the dashed lines in the 3-D view."""

import numpy as np
import pytest

from orcanvas.core.contacts import ContactFinder
from orcanvas.core.molecule import Molecule

WATER_DIMER = Molecule(
    ["O", "H", "H", "O", "H", "H"],
    np.array([[-1.551, -0.115, 0.0], [-1.934, 0.763, 0.0], [-0.599, 0.041, 0.0],
              [1.350, 0.111, 0.0], [1.680, -0.374, -0.759], [1.680, -0.374, 0.759]]))


def _finder(mol):
    return ContactFinder(mol.symbols, mol.ensure_bonds())


def test_water_dimer_has_one_hydrogen_bond():
    f = _finder(WATER_DIMER)
    (hb,) = f.hydrogen_bonds(WATER_DIMER.coords)
    assert (hb.donor, hb.hydrogen, hb.acceptor) == (0, 2, 3)
    assert hb.distance == pytest.approx(1.950, abs=0.002) and hb.angle > 165
    # its own atoms are not listed again as contacts
    assert f.close_contacts(WATER_DIMER.coords, skip=[hb]) == []
    assert {c[:2] for c in f.close_contacts(WATER_DIMER.coords)} == {(0, 3), (2, 3)}


def test_bent_and_distant_ones_do_not_count():
    f = _finder(WATER_DIMER)
    far = WATER_DIMER.coords.copy()
    far[3:, 0] += 0.7
    assert f.hydrogen_bonds(far) == []
    bent = WATER_DIMER.coords.copy()
    bent[3:] += np.array([-1.9, 2.0, 0.0])
    assert all(h.angle >= 120 for h in f.hydrogen_bonds(bent))


def test_ammonium_nitrogen_is_no_acceptor():
    nh4 = np.array([[0, 0, 0], [0.59, 0.59, 0.59], [-0.59, -0.59, 0.59], [-0.59, 0.59, -0.59], [0.59, -0.59, -0.59]])
    water = np.array([[0, 0, -3.2], [0, 0, -2.24], [0.9, 0, -3.5]])
    mol = Molecule(["N", "H", "H", "H", "H", "O", "H", "H"], np.vstack([nh4, water]))
    assert not [h for h in _finder(mol).hydrogen_bonds(mol.coords) if h.acceptor == 0]


def test_contacts_need_more_than_three_bonds():
    # n-butane, gauche: H atoms three bonds apart are close but never listed
    pytest.importorskip("rdkit")
    from orcanvas.core.smiles import molecule_from_smiles

    mol = molecule_from_smiles("CCCC")
    f = _finder(mol)
    near = set(f._within_three_bonds().tolist())
    assert all(i * mol.natoms + j not in near for i, j, _d in f.close_contacts(mol.coords))


def test_dashed_lines_in_the_view(qtbot):
    from orcanvas.gui.viewer3d import Viewer3D

    v = Viewer3D()
    qtbot.addWidget(v)
    try:
        v.set_molecule(WATER_DIMER)
        assert v.contact_counts == (0, 0)
        v.set_contacts(hbonds=True, distances=True)
        assert v.contact_counts == (1, 0) and "hbond_lines" in v.plotter.renderer.actors
        v.set_contacts(contacts=True)
        assert v.contact_counts == (1, 0)
        far = WATER_DIMER.coords.copy()
        far[3:, 0] += 1.5
        v.update_coordinates(far)                       # follows the animation
        assert v.contact_counts == (0, 0) and "hbond_lines" not in v.plotter.renderer.actors
        v.update_coordinates(WATER_DIMER.coords)
        v.set_show_hydrogens(False)                     # drawn from the donor atom instead
        assert v.contact_counts == (1, 0)
        v.set_contacts(hbonds=False, contacts=False)
        assert "hbond_lines" not in v.plotter.renderer.actors
    finally:
        v.close_plotter()


def test_big_system_is_fast_enough():
    import time

    rng = np.random.default_rng(1)
    n = 1300                                            # waters on a grid: 3900 atoms
    side = int(np.ceil(n ** (1 / 3)))
    grid = np.array([(i, j, k) for i in range(side) for j in range(side) for k in range(side)][:n]) * 3.1
    w = np.array([[0, 0, 0], [0.76, 0.59, 0], [-0.76, 0.59, 0]])
    rot = [np.linalg.qr(rng.normal(size=(3, 3)))[0] for _ in range(n)]
    xyz = np.concatenate([g + w @ r for g, r in zip(grid, rot)])
    mol = Molecule(["O", "H", "H"] * n, xyz)
    f = _finder(mol)
    t = time.perf_counter()
    assert len(f.hydrogen_bonds(xyz)) > 100
    assert time.perf_counter() - t < 1.5


def test_settings_keep_the_switches(tmp_path):
    from orcanvas.runtime.settings import Settings

    s = Settings(show_hbonds=True, show_contact_distances=True)
    back = Settings.from_dict(s.to_dict())
    assert back.show_hbonds and back.show_contact_distances and not back.show_contacts
