"""Periodic structures: read and write the cell (CIF, POSCAR, gjf Tv, extended XYZ)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from orcanvas.core.molecule import Molecule
from orcanvas.io.periodic import (
    PeriodicFormatError,
    cart_to_frac,
    cell_from_parameters,
    cell_parameters,
    cell_volume,
    read_cif,
    read_poscar,
)
from orcanvas.io.registry import load_file
from orcanvas.io.structure_formats import write_structure

DATA = Path(__file__).parent / "data" / "periodic"


def test_cell_maths():
    cell = cell_from_parameters(5.0, 6.0, 7.0, 80.0, 95.0, 110.0)
    assert cell_parameters(cell) == pytest.approx((5.0, 6.0, 7.0, 80.0, 95.0, 110.0))
    hexa = cell_from_parameters(3.0, 3.0, 5.0, 90, 90, 120)
    assert cell_volume(hexa) == pytest.approx(3.0 * 3.0 * np.sin(np.radians(120)) * 5.0)


def test_cif_with_symmetry_gives_the_full_cell():
    frames, notes = read_cif(DATA / "rutile.cif")
    mol = frames[0].molecule
    assert sorted(mol.symbols) == ["O"] * 4 + ["Ti"] * 2          # Ti2O4 in the cell
    assert cell_parameters(mol.cell)[:3] == pytest.approx((4.594, 4.594, 2.959))
    codes = dict(notes)
    assert codes["cif_symmetry"]["n"] == 16 and codes["cif_symmetry"]["unique"] == 2
    # Ti–O distances 1.95–1.98 Å (with the minimum image)
    ti = mol.coords[[i for i, s in enumerate(mol.symbols) if s == "Ti"][0]]
    d = []
    for o in (mol.coords[i] for i, s in enumerate(mol.symbols) if s == "O"):
        f = cart_to_frac(o - ti, mol.cell)
        f -= np.round(f)
        d.append(np.linalg.norm(f @ mol.cell))
    assert 1.9 < min(d) < 2.0


def test_poscar_selective_and_round_trip(tmp_path):
    frames, notes = read_poscar(DATA / "POSCAR")
    mol = frames[0].molecule
    assert mol.symbols.count("Li") == 8 and mol.symbols.count("O") == 4
    assert mol.cell == pytest.approx(np.eye(3) * 4.6114)
    assert "poscar_selective" in dict(notes)
    for name in ("out.vasp", "CONTCAR", "out.cif", "out.gjf", "out.xyz"):
        p = tmp_path / name
        write_structure(p, [mol])
        back = load_file(p).molecule
        assert back.cell is not None and back.cell == pytest.approx(mol.cell, abs=1e-6), name
        assert sorted(back.symbols) == sorted(mol.symbols)
        a = np.sort(cart_to_frac(back.coords, back.cell) % 1.0, axis=0)
        b = np.sort(cart_to_frac(mol.coords, mol.cell) % 1.0, axis=0)
        assert a == pytest.approx(b, abs=1e-6), name


def test_gjf_tv_and_notes(tmp_path):
    doc = load_file(DATA / "nacl_tv.gjf")
    assert doc.molecule.symbols == ["Na", "Cl"]
    assert cell_parameters(doc.molecule.cell)[3:] == pytest.approx((60.0, 60.0, 60.0))
    assert any(n.code == "periodic_loaded" for n in doc.notes)
    two = tmp_path / "slab.gjf"
    two.write_text((DATA / "nacl_tv.gjf").read_text().replace(" Tv   2.820000   2.820000   0.000000\n", ""))
    d2 = load_file(two)
    assert d2.molecule.cell is None and any(n.code == "gjf_tv_partial" for n in d2.notes)


def test_vasp4_cartesian_and_errors(tmp_path):
    p = tmp_path / "POSCAR_v4"
    p.write_text("Si\n 5.43\n 1 0 0\n 0 1 0\n 0 0 1\n 2\nCartesian\n 0 0 0\n 0.25 0.25 0.25\n")
    mol = load_file(p).molecule
    assert mol.symbols == ["Si", "Si"] and mol.coords[1] == pytest.approx([1.3575] * 3)
    bad = tmp_path / "POSCAR_bad"
    bad.write_text("relaxed 2 atoms\n1\n1 0 0\n0 1 0\n0 0 1\n2\nDirect\n0 0 0\n0.5 0.5 0.5\n")
    with pytest.raises(PeriodicFormatError):
        read_poscar(bad)
    with pytest.raises(PeriodicFormatError):
        read_cif(DATA / "POSCAR")


def test_molecule_without_cell_as_poscar(tmp_path):
    w = Molecule(["O", "H", "H"], np.array([[0, 0, 0], [0.96, 0, 0], [-0.24, 0.93, 0]]))
    write_structure(tmp_path / "POSCAR", [w])
    back = load_file(tmp_path / "POSCAR").molecule
    assert np.diag(back.cell) == pytest.approx(np.ptp(w.coords, axis=0) + 10.0)
    assert w.copy().cell is None


def test_cell_drawn_and_hidden(qtbot, tmp_path):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    win = MainWindow(settings=Settings(), settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    win.show()
    assert win.load_document(DATA / "rutile.cif", show_error_dialog=False)
    assert "unit_cell" in win.viewer.plotter.actors
    win.act_cell.setChecked(False)
    assert "unit_cell" not in win.viewer.plotter.actors
    win.act_cell.setChecked(True)
    assert win.load_document(Path(__file__).parent / "data" / "orca611" / "h2o_optfreq.out", show_error_dialog=False)
    assert "unit_cell" not in win.viewer.plotter.actors


def _edits():
    """Every public edit of builder.edit that returns a structure, with arguments for a 2-atom cell."""
    from orcanvas.builder import edit

    return [
        ("with_coordinates", lambda m: edit.with_coordinates(m, m.coords + 0.1)),
        ("delete_atoms", lambda m: edit.delete_atoms(m, [1])),
        ("add_hydrogens", lambda m: edit.add_hydrogens(m)[0]),
        ("set_element", lambda m: edit.set_element(m, [0], "K")),
        ("set_distance", lambda m: edit.set_distance(m, 0, 1, 2.5)),
        ("set_bond_order", lambda m: edit.set_bond_order(m, 0, 1, 1.0)[0]),
        ("move_atoms", lambda m: edit.move_atoms(m, [0], [0.1, 0, 0])),
        ("rotate_atoms", lambda m: edit.rotate_atoms(m, [1], edit.rotation_matrix([0, 0, 1], 10.0))),
        ("substitute", lambda m: edit.substitute(m, 0, "CH3")[0]),
        ("place_fragment", lambda m: edit.place_fragment(m, None, [8.0, 8.0, 8.0], "element", "O")[0]),
    ]


@pytest.mark.parametrize("name, fn", _edits())
def test_cell_survives_edits(name, fn):
    """REVIEW_FABLE_4 B4: editing a periodic structure keeps its cell."""
    cell = np.diag([5.64, 5.64, 5.64])
    m = Molecule(["Na", "Cl"], np.array([[0.0, 0.0, 0.0], [2.82, 2.82, 2.82]]), cell=cell)
    out = fn(m)
    assert out.cell is not None and np.allclose(out.cell, cell), name


def test_edit_then_save_poscar_keeps_lattice(tmp_path):
    from orcanvas.builder.edit import delete_atoms

    first = load_file(DATA / "POSCAR").molecule
    edited = delete_atoms(first, [first.natoms - 1])
    write_structure(tmp_path / "POSCAR", [edited])
    back = load_file(tmp_path / "POSCAR").molecule
    assert np.allclose(back.cell, first.cell, atol=1e-6)
    assert back.natoms == first.natoms - 1


def test_extended_xyz_every_frame_has_its_cell(tmp_path):
    """REVIEW_FABLE_4 S6: each frame carries a cell; a variable-cell trajectory keeps each one."""
    lines = []
    for k in range(5):
        a = 4.0 + (0.5 if k == 2 else 0.0)
        lat = f'Lattice="{a} 0 0 0 4 0 0 0 4" pbc="T T T"' if k in (0, 2, 4) else "step"
        lines += ["2", lat, "Na 0 0 0", f"Cl {2 + 0.01 * k} 2 2"]
    f = tmp_path / "traj.xyz"
    f.write_text("\n".join(lines) + "\n")
    doc = load_file(f)
    cells = [fr.molecule.cell for fr in doc.frames]
    assert all(c is not None for c in cells)
    assert [float(c[0, 0]) for c in cells] == [4.0, 4.0, 4.5, 4.5, 4.0]
    # the big-file (lazy) reader does the same
    from orcanvas.io.xyz_index import read_trajectory

    lazy, _ = read_trajectory(f, force_lazy=True)
    lazy.default_cell = cells[0]
    assert float(lazy[2].molecule.cell[0, 0]) == 4.5 and float(lazy[3].molecule.cell[0, 0]) == 4.0


def test_poscar_volume_scale_with_cartesian(tmp_path):
    """REVIEW_FABLE_4 S7: a negative scale (the cell volume) scales Cartesian positions too."""
    p = tmp_path / "POSCAR"
    p.write_text("Si\n -160.103007\n 1 0 0\n 0 1 0\n 0 0 1\n Si\n 2\nCartesian\n 0 0 0\n 0.25 0.25 0.25\n")
    mol = load_file(p).molecule
    assert np.diag(mol.cell) == pytest.approx([5.43] * 3, abs=1e-4)
    assert mol.coords[1] == pytest.approx([1.3575] * 3, abs=1e-4)


def test_cif_unknown_positions_and_disorder(tmp_path):
    """REVIEW_FABLE_4 S8: '?' positions are left out with a note; partial occupancy is said."""
    f = tmp_path / "x.cif"
    f.write_text("data_x\n_cell_length_a 5\n_cell_length_b 5\n_cell_length_c 5\n_cell_angle_alpha 90\n"
                 "_cell_angle_beta 90\n_cell_angle_gamma 90\nloop_\n_atom_site_label\n_atom_site_type_symbol\n"
                 "_atom_site_fract_x\n_atom_site_fract_y\n_atom_site_fract_z\n_atom_site_occupancy\n"
                 "Na1 Na 0 0 0 1.0\nCl1 Cl 0.5 0.5 0.5 0.5\nO1 O ? ? ? 1\n")
    doc = load_file(f)
    assert doc.molecule.symbols == ["Na", "Cl"]
    codes = {n.code: n.params for n in doc.notes}
    assert codes["cif_no_position"] == {"n": 1} and codes["cif_disorder"] == {"n": 1}
