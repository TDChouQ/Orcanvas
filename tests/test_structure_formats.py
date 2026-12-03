"""Version 2C: structure formats other than XYZ (read, write, round trip) and internal coordinates."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from orcanvas.core.molecule import Molecule
from orcanvas.core.zmatrix import ZMatrixError, ZRow, zmatrix_to_cartesian
from orcanvas.io.orca_inp import read_orca_input
from orcanvas.io.registry import SUPPORTED_EXTENSIONS, load_file
from orcanvas.io.structure_formats import (
    StructureFormatError,
    read_gjf,
    read_mol,
    write_structure,
)

DATA = Path(__file__).parent / "data" / "formats"


def _dist_matrix(mol: Molecule) -> np.ndarray:
    d = mol.coords[:, None, :] - mol.coords[None, :, :]
    return np.linalg.norm(d, axis=-1)


# ----------------------------------------------------------------- Z-matrix
def test_zmatrix_reproduces_internal_coordinates():
    rows = [ZRow("C"), ZRow("C", 0, 1.54), ZRow("H", 0, 1.09, 1, 110.0),
            ZRow("H", 1, 1.09, 0, 111.0, 2, 60.0), ZRow("H", 1, 1.09, 0, 109.0, 2, -75.0)]
    m = Molecule([r.symbol for r in rows], zmatrix_to_cartesian(rows))
    assert m.distance(0, 1) == pytest.approx(1.54)
    assert m.angle(2, 0, 1) == pytest.approx(110.0)
    assert m.angle(3, 1, 0) == pytest.approx(111.0)
    assert m.dihedral(3, 1, 0, 2) == pytest.approx(60.0)
    assert m.dihedral(4, 1, 0, 2) == pytest.approx(-75.0)


@pytest.mark.parametrize("rows", [
    [ZRow("C"), ZRow("H", 1, 1.0)],                      # reference to itself
    [ZRow("C"), ZRow("H", 0, -1.0)],                     # negative length
    [ZRow("C"), ZRow("C", 0, 1.0), ZRow("C", 1, 1.0, 1, 90.0)],  # repeated reference
    [ZRow("C"), ZRow("C", 0, 1.0), ZRow("C", 1, 1.0, 0, 180.0),
     ZRow("H", 2, 1.0, 1, 90.0, 0, 0.0)],                # collinear dihedral frame
])
def test_zmatrix_errors(rows):
    with pytest.raises(ZMatrixError):
        zmatrix_to_cartesian(rows)


# ----------------------------------------------------------------- Gaussian input
def test_gjf_zmatrix_with_variables_and_constants():
    frames, notes = read_gjf(DATA / "h2o2_zmat_vars.gjf")
    m = frames[0].molecule
    assert m.symbols == ["O", "O", "H", "H"]
    assert m.distance(0, 1) == pytest.approx(1.45)
    assert m.distance(0, 2) == pytest.approx(0.97)
    assert m.angle(2, 0, 1) == pytest.approx(100.0)
    assert m.dihedral(3, 1, 0, 2) == pytest.approx(115.0)
    assert (m.charge, m.multiplicity) == (0, 1)
    assert notes[0][0] == "zmatrix_converted"
    assert "peroxide" in frames[0].comment


def test_gjf_labels_dummy_atom_and_negative_variable():
    m = read_gjf(DATA / "ethane_labels.com")[0][0].molecule
    assert m.symbols == ["C", "C", "H", "H", "H", "H", "H", "H"]  # X2 removed
    assert m.distance(0, 1) == pytest.approx(1.54)
    # staggered: H7 at +60, H8 at -60 from H4 about the C-C bond (indices shift by one after X2)
    assert m.dihedral(5, 1, 0, 2) == pytest.approx(60.0)
    assert m.dihedral(6, 1, 0, 2) == pytest.approx(-60.0)
    assert m.dihedral(7, 1, 0, 2) == pytest.approx(180.0)


def test_gjf_cartesian_with_frozen_flags_fragments_and_atomic_numbers():
    m = read_gjf(DATA / "water_cart_frozen.gjf")[0][0].molecule
    assert m.symbols == ["O", "H", "H"]
    assert (m.charge, m.multiplicity) == (-1, 2)
    assert m.coords[1, 1] == pytest.approx(0.7572)


@pytest.mark.parametrize("text, match", [
    ("hello\n", "route"),
    ("# hf/sto-3g geom=check\n\nt\n\n0 1\n\n", "checkpoint"),
    ("# hf/sto-3g\n\nt\n\n0 1\nO\nH 1 r\n\n", "variable"),
    ("# hf/sto-3g\n\nt\n\n0 1\nO\nH 1 0.96\nH 0.0 1.0 0.0\n\n", "mixed"),
    ("# hf/sto-3g\n\nt\n\nzero one\nO 0 0 0\n\n", "charge"),
])
def test_gjf_errors(tmp_path, text, match):
    f = tmp_path / "bad.gjf"
    f.write_text(text, encoding="utf-8")
    with pytest.raises(StructureFormatError, match=match):
        read_gjf(f)


# ----------------------------------------------------------------- Molfile / SDF / mol2 / PDB
def test_molfile_v2000_and_v3000_agree():
    a = read_mol(DATA / "ethanol_v2000.mol")[0][0].molecule
    b = read_mol(DATA / "ethanol_v3000.mol")[0][0].molecule
    assert a.symbols == b.symbols and a.formula() == "C2H6O"
    np.testing.assert_allclose(a.coords, b.coords, atol=1e-4)
    assert len(a.bonds) == len(b.bonds) == 8


def test_sdf_records_become_frames_with_charge_and_bond_orders():
    doc = load_file(DATA / "three.sdf")
    assert [f.molecule.formula() for f in doc.frames] == ["C2H6O", "C2H3O2", "C6H6"]
    assert doc.frames[1].molecule.charge == -1
    # RDKit writes benzene in Kekulé form
    assert sorted(o for *_, o in doc.frames[2].molecule.bonds if o > 1) == [2.0, 2.0, 2.0]
    assert any(n.code == "multi_structure" for n in doc.notes)


def test_2d_molfile_gets_a_note():
    doc = load_file(DATA / "pyridine_2d.mol")
    assert any(n.code == "structure_2d" for n in doc.notes)


def test_pdb_from_rdkit_matches_molfile():
    pdb = load_file(DATA / "ethanol.pdb").molecule
    mol = load_file(DATA / "ethanol_v2000.mol").molecule
    assert pdb.symbols == mol.symbols
    np.testing.assert_allclose(pdb.coords, mol.coords, atol=1e-3)


def test_pdb_models_and_elements_without_element_column():
    doc = load_file(DATA / "two_models.pdb")
    assert len(doc.frames) == 2 and doc.molecule.symbols == ["O", "H", "H"]
    assert load_file(DATA / "zncl2_noelem.pdb").molecule.symbols == ["Zn", "Cl", "Cl"]


def test_aromatic_bond_type_4_is_order_one_and_a_half(tmp_path):
    text = (DATA / "ethanol_v2000.mol").read_text().replace("  2  3  1  0", "  2  3  4  0")
    (tmp_path / "a.mol").write_text(text)
    assert (1, 2, 1.5) in load_file(tmp_path / "a.mol").molecule.bonds


def test_mol2_atom_types_and_bond_orders():
    m = load_file(DATA / "acetic_acid.mol2").molecule
    assert m.formula() == "C2H4O2"
    assert (1, 2, 2.0) in m.bonds


# ----------------------------------------------------------------- writers
@pytest.mark.parametrize("ext", [".xyz", ".mol", ".sdf", ".pdb", ".gjf"])
def test_write_then_read_round_trip(tmp_path, ext):
    src = load_file(DATA / "three.sdf").frames[1].molecule  # acetate, charge -1
    out = tmp_path / f"acetate{ext}"
    write_structure(out, [src])
    back = load_file(out).molecule
    assert back.symbols == src.symbols
    np.testing.assert_allclose(_dist_matrix(back), _dist_matrix(src), atol=2e-3)
    if ext in (".mol", ".sdf", ".gjf"):
        assert back.charge == -1


def test_write_pdb_long_and_two_letter_names(tmp_path):
    mol = Molecule(["Cl"] * 12 + ["C"] * 120, np.arange(132 * 3, dtype=float).reshape(132, 3) * 0.37)
    out = tmp_path / "big.pdb"
    write_structure(out, [mol])
    assert load_file(out).molecule.symbols == mol.symbols


def test_write_unknown_extension(tmp_path):
    with pytest.raises(ValueError):
        write_structure(tmp_path / "x.mmcif", [Molecule(["H"], [[0, 0, 0]])])


# ----------------------------------------------------------------- ORCA internal coordinates
def test_orca_int_block(tmp_path):
    f = tmp_path / "h2o2.inp"
    f.write_text("! HF\n* int 0 1\nO 0 0 0 0.0 0.0 0.0\nO 1 0 0 1.45 0.0 0.0\n"
                 "H 1 2 0 0.97 100.0 0.0\nH 2 1 3 0.97 100.0 115.0\n*\n", encoding="utf-8")
    m, info = read_orca_input(f)
    assert m.dihedral(3, 1, 0, 2) == pytest.approx(115.0)
    assert m.angle(3, 1, 0) == pytest.approx(100.0)
    assert "converted" in info.notes[0]


def test_orca_int_with_paras_is_reported(tmp_path):
    f = tmp_path / "p.inp"
    f.write_text("! HF\n%paras R = 1.0 end\n* int 0 1\nH 0 0 0 0 0 0\nH 1 0 0 {R} 0 0\n*\n", encoding="utf-8")
    m, info = read_orca_input(f)
    assert m is None
    assert "paras" in info.notes[-1]


@pytest.mark.parametrize("stem", ["chiral_int", "chiral_gzmt"])
def test_internal_coordinates_match_orca_including_chirality(stem):
    """ORCA 6.1.1 converted the same Z-matrix (chiral CHFClBr); geometry and handedness must agree."""
    from orcanvas.io.orca_out import parse_orca_output

    orca_dir = Path(__file__).parent / "data" / "orca611"
    mine, _ = read_orca_input(orca_dir / f"{stem}.inp")
    orca = parse_orca_output(orca_dir / "chiral_int.out").geometries[0]
    np.testing.assert_allclose(_dist_matrix(mine), _dist_matrix(orca), atol=1e-5)
    for k in (3, 4):
        assert mine.dihedral(k, 0, 1, 2) == pytest.approx(orca.dihedral(k, 0, 1, 2), abs=1e-3)


def test_two_dimensional_scan_document_and_plot(qtbot):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings
    from matplotlib.backend_bases import MouseEvent

    doc = load_file(Path(__file__).parent / "data" / "orca611" / "h2o_scan2d.out")
    coords, e = doc.scan2d
    assert coords.shape == (9, 2) and len(e) == 9 and len(doc.frames) == 9
    assert sorted(set(np.round(coords[:, 0], 3))) == [0.9, 1.0, 1.1]
    assert not any(n.code == "scan_multi_d" for n in doc.notes)
    win = MainWindow(settings=Settings(), settings_path=Path("unused.json"), restore_state=False)
    qtbot.addWidget(win)
    win.load_document(Path(__file__).parent / "data" / "orca611" / "h2o_scan2d.out", show_error_dialog=False)
    panel = win.trajectory_panel
    ax = panel.ax
    assert "Å" in ax.get_xlabel() and "°" in ax.get_ylabel()
    assert len(panel.figure.axes) == 2                       # map + colour bar
    # click near (1.0 Å, 105°) → that point becomes the current frame
    target = int(np.argmin(np.abs(coords[:, 0] - 1.0) + np.abs(coords[:, 1] - 105.0) / 100))
    px, py = ax.transData.transform((1.0, 105.0))
    panel._on_plot_click(MouseEvent("button_press_event", panel.canvas, px, py, button=1))
    assert panel._current_index == target
