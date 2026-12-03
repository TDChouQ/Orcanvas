"""Superposing structures (Kabsch) and the overlay dialog."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from orcanvas.analysis.align import AlignError, align
from orcanvas.core.molecule import Molecule

DATA = Path(__file__).parent / "data" / "orca611"


def _rot(axis, ang):
    from orcanvas.core.symmetry import rotation

    return rotation(np.asarray(axis, float) / np.linalg.norm(axis), ang)


def test_kabsch_recovers_rigid_motion():
    from orcanvas.io.registry import load_file

    ref = load_file(DATA / "benzene_optfreq.out").molecule
    moved = Molecule(list(ref.symbols), ref.coords @ _rot([1, 2, 3], 0.7).T + [3.0, -1.0, 2.0])
    a = align(moved, ref)
    assert a.rmsd < 1e-10 and np.allclose(a.coords, ref.coords, atol=1e-8)
    noisy = Molecule(list(ref.symbols), moved.coords + np.random.default_rng(0).normal(0, 0.05, ref.coords.shape))
    assert 0.03 < align(noisy, ref).rmsd < 0.12
    # a mirror image is not superposed by a rotation
    mirror = Molecule(list(ref.symbols), ref.coords * [1, 1, -1])
    assert align(mirror, ref).rmsd < 1e-8               # benzene is planar: z → −z is a rotation too
    with pytest.raises(AlignError):
        align(Molecule(["O", "H"], np.zeros((2, 3))), ref)
    with pytest.raises(AlignError):
        align(Molecule(list(reversed(ref.symbols)), ref.coords), Molecule(list(ref.symbols), ref.coords)) \
            if ref.symbols != list(reversed(ref.symbols)) else (_ for _ in ()).throw(AlignError("order"))


def test_heavy_atoms_only():
    ref = Molecule(["O", "H", "H"], np.array([[0, 0, 0.12], [0, 0.76, -0.47], [0, -0.76, -0.47]]))
    other = Molecule(["O", "H", "H"], np.array([[0, 0, 0.12], [0, 0.70, -0.55], [0, -0.80, -0.40]]))
    assert align(other, ref).rmsd > 0.005
    # fewer than three heavy atoms: all atoms are used anyway
    assert align(other, ref, heavy_only=True).rmsd == pytest.approx(align(other, ref).rmsd)


def test_overlay_dialog(qtbot, tmp_path):
    from orcanvas.gui.dialogs.overlay import OverlayDialog
    from orcanvas.io.registry import load_file

    ref = load_file(DATA / "benzene_optfreq.out").molecule
    moved = Molecule(list(ref.symbols), ref.coords @ _rot([0, 1, 1], 1.1).T + 5.0)
    dlg = OverlayDialog([("ref", ref), ("moved", moved)], with_view=False)
    qtbot.addWidget(dlg)
    assert dlg.table.rowCount() == 2 and float(dlg.table.item(1, 2).text()) < 1e-6
    assert dlg.add_file(DATA / "h2o_optfreq.out")
    assert dlg.table.item(2, 2).text() == "原子数不同" or "atom" in dlg.table.item(2, 2).text()
    dlg.table.selectRow(1)
    dlg._make_reference()
    assert dlg.entries[0][0] == "moved"
    n = dlg.write_xyz(tmp_path / "aligned.xyz")
    assert n == 2
    frames = load_file(tmp_path / "aligned.xyz").frames
    assert len(frames) == 2 and np.allclose(frames[0].molecule.coords, frames[1].molecule.coords, atol=1e-5)


def test_mirror_image_is_not_superposed_and_esc_frees_the_view(qtbot):
    import numpy as np

    from orcanvas.analysis.align import align
    from orcanvas.core.molecule import Molecule
    from orcanvas.gui.dialogs.overlay import OverlayDialog

    # CHFClBr and its mirror image: only proper rotations are used, so they stay apart
    xyz = np.array([[0, 0, 0], [0, 0, 1.09], [1.03, 0, -0.36], [-0.5, 1.5, -0.6], [-0.6, -1.6, -0.7]], float)
    a = Molecule(["C", "H", "F", "Cl", "Br"], xyz)
    b = Molecule(["C", "H", "F", "Cl", "Br"], xyz * np.array([-1.0, 1.0, 1.0]))
    assert align(b, a).rmsd > 0.3
    dlg = OverlayDialog([("a", a), ("b", b)], index_base=1)
    qtbot.addWidget(dlg)
    worst = dlg.results[1].worst_atom
    assert dlg.table.item(1, 3).text().endswith(f"{worst + 1})")          # numbered as in the settings
    dlg.show()
    dlg.reject()                                                         # Esc
    assert dlg.plotter is None
