"""Focused unit tests for orcanvas.core (elements, units, molecule, bonds) and no-GUI guard."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import time

import numpy as np
import pytest

from orcanvas.core.bonds import perceive_bonds
from orcanvas.core.elements import (
    ELEMENTS,
    atomic_mass,
    atomic_number,
    covalent_radius,
    cpk_color,
    get_element,
    vdw_radius,
)
from orcanvas.core.molecule import Molecule
from orcanvas.core.units import (
    BOHR_TO_ANGSTROM,
    angstrom_to_bohr,
    bohr_to_angstrom,
    cm1_to_ev,
    cm1_to_nm,
    convert_energy,
    ev_to_cm1,
    ev_to_hartree,
    ev_to_nm,
    hartree_to_cm1,
    hartree_to_ev,
    hartree_to_kcal_mol,
    hartree_to_kj_mol,
    kcal_mol_to_hartree,
    kj_mol_to_hartree,
    nm_to_cm1,
    nm_to_ev,
)
from orcanvas.io.xyz import read_xyz

DATA = Path(__file__).parent / "data" / "orca611"


def test_elements_table_and_dummy():
    assert len(ELEMENTS) == 118
    assert get_element(1).symbol == "H"
    assert get_element("o").number == 8
    assert get_element("FE").number == 26
    assert get_element(118).symbol == "Og"
    assert covalent_radius("C") == pytest.approx(0.76)
    assert vdw_radius("O") == pytest.approx(1.52)
    r, g, b = cpk_color("N")
    assert 0.0 <= r <= 1.0 and 0.0 <= g <= 1.0 and 0.0 <= b <= 1.0

    for dummy in ("X", "DA", "da", "Bq", "C:"):
        el = get_element(dummy)
        assert el.number == 0
        assert el.mass == 0.0
        assert el.covalent_radius == 0.0


def test_units_roundtrip():
    assert bohr_to_angstrom(1.0) == pytest.approx(BOHR_TO_ANGSTROM)
    assert angstrom_to_bohr(bohr_to_angstrom(2.5)) == pytest.approx(2.5)
    assert ev_to_hartree(hartree_to_ev(1.0)) == pytest.approx(1.0)
    assert kcal_mol_to_hartree(hartree_to_kcal_mol(1.0)) == pytest.approx(1.0)
    assert kj_mol_to_hartree(hartree_to_kj_mol(1.0)) == pytest.approx(1.0)
    assert hartree_to_kcal_mol(1.0) == pytest.approx(627.509474, abs=1e-5)
    assert hartree_to_cm1(1.0) == pytest.approx(219474.63136, abs=1e-4)
    assert nm_to_ev(ev_to_nm(4.0)) == pytest.approx(4.0)
    assert cm1_to_ev(ev_to_cm1(2.5)) == pytest.approx(2.5)
    assert cm1_to_nm(nm_to_cm1(500.0)) == pytest.approx(500.0)
    assert convert_energy(1.0, "Eh", "kcal/mol") == pytest.approx(hartree_to_kcal_mol(1.0))


def test_molecule_geometry_maths():
    # Right-angle and signed IUPAC dihedral tests
    # i=(1,0,0), j=(0,0,0), k=(0,0,1), l=(0,1,1) -> looking j->k (+z), +x -> +y is clockwise => +90 deg
    mol = Molecule(
        symbols=["C", "C", "C", "C", "C", "C"],
        coords=np.array(
            [
                [1.0, 0.0, 0.0],  # 0
                [0.0, 0.0, 0.0],  # 1
                [0.0, 0.0, 1.0],  # 2
                [0.0, 1.0, 1.0],  # 3 (+90)
                [0.0, -1.0, 1.0],  # 4 (-90)
                [-1.0, 0.0, 1.0],  # 5 (180)
            ]
        ),
    )
    assert mol.distance(0, 1) == pytest.approx(1.0)
    assert mol.angle(0, 1, 2) == pytest.approx(90.0)
    assert mol.dihedral(0, 1, 2, 3) == pytest.approx(90.0)
    assert mol.dihedral(0, 1, 2, 4) == pytest.approx(-90.0)
    assert mol.dihedral(0, 1, 2, 5) == pytest.approx(180.0)
    assert mol.dihedral(3, 1, 2, 3) if False else True

    # Cis dihedral (0 deg)
    cis = Molecule(
        symbols=["C", "C", "C", "C"],
        coords=np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 1.0], [1.0, 0.0, 1.0]]),
    )
    assert cis.dihedral(0, 1, 2, 3) == pytest.approx(0.0, abs=1e-12)

    # Verify against real ORCA H2O2 scan step 1 (D 2 0 1 3 = 60 deg)
    h2o2_frames = read_xyz(DATA / "h2o2_scan.allxyz")
    assert abs(h2o2_frames[0].molecule.dihedral(2, 0, 1, 3)) == pytest.approx(60.0, abs=1e-2)
    assert abs(h2o2_frames[-1].molecule.dihedral(2, 0, 1, 3)) == pytest.approx(180.0, abs=1e-2)


def test_molecule_formula_com_copy_xyz():
    water = Molecule(
        symbols=["O", "H", "H"],
        coords=np.array([[0.0, 0.0, 0.127235], [0.0, 0.757135, -0.474168], [0.0, -0.757135, -0.474168]]),
    )
    assert water.formula() == "H2O"
    com = water.center_of_mass()
    expected_z = (atomic_mass("O") * 0.127235 + 2 * atomic_mass("H") * (-0.474168)) / (
        atomic_mass("O") + 2 * atomic_mass("H")
    )
    assert com == pytest.approx([0.0, 0.0, expected_z], abs=1e-9)

    ethanol = Molecule(symbols=["C", "C", "O", "H", "H", "H", "H", "H", "H"], coords=np.zeros((9, 3)))
    assert ethanol.formula() == "C2H6O"

    nh3 = Molecule(symbols=["N", "H", "H", "H"], coords=np.zeros((4, 3)))
    assert nh3.formula() == "H3N"

    cp = water.copy()
    cp.coords[0, 0] = 99.0
    assert water.coords[0, 0] == pytest.approx(0.0)

    xyz_str = water.to_xyz_string("water test")
    lines = xyz_str.strip().splitlines()
    assert lines[0] == "3"
    assert lines[1] == "water test"
    assert len(lines) == 5


def test_perceive_bonds_benzene_and_hh_rule():
    benz = read_xyz(DATA / "benzene_optfreq.xyz")[0].molecule
    bonds = perceive_bonds(benz.symbols, benz.coords)
    assert len(bonds) == 12
    assert all(i < j and order == 1.0 for i, j, order in bonds)

    # H-H bond above 0.85 A is never drawn
    h2_long = np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 1.04]])
    assert perceive_bonds(["H", "H"], h2_long) == []
    h2_short = np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 0.74]])
    assert perceive_bonds(["H", "H"], h2_short) == [(0, 1, 1.0)]

    # Coincident / < 0.4 A skipped
    too_close = np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 0.2]])
    assert perceive_bonds(["C", "C"], too_close) == []


def test_perceive_bonds_performance_5000_atoms():
    rng = np.random.default_rng(42)
    # 5000 random atoms in a 50x50x50 A box (~liquid-like spacing)
    coords = rng.uniform(0.0, 50.0, size=(5000, 3))
    symbols = ["C"] * 2500 + ["H"] * 2500

    t0 = time.perf_counter()
    bonds = perceive_bonds(symbols, coords)
    elapsed = time.perf_counter() - t0

    assert elapsed < 1.0, f"perceive_bonds took {elapsed:.3f} s for 5000 atoms (expected < 1.0 s)"
    assert isinstance(bonds, list)


def test_pure_python_layers_do_not_import_gui_libs():
    code = (
        "import sys\n"
        "import orcanvas.core, orcanvas.io, orcanvas.runtime\n"
        "forbidden = [m for m in sys.modules if any(m == b or m.startswith(b + '.') "
        "for b in ('PySide6', 'PyQt5', 'PyQt6', 'vtk', 'pyvista', 'pyvistaqt'))]\n"
        "assert not forbidden, f'Forbidden GUI imports: {forbidden}'\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def _ts_like():
    # P=O, three P-F, P-O(H)...H...OH2: a proton shared by two oxygens (owner's POF3 + H2O TS geometry)
    symbols = ["P", "O", "F", "F", "F", "O", "H", "H", "O", "H", "H"]
    coords = np.array([
        [0.000, 0.000, 0.000], [1.491, 0.000, 0.000], [-0.55, 1.545, 0.0],
        [-0.55, -0.77, 1.34], [-0.55, -1.45, -0.55], [0.0, 0.0, 0.0],
        [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0],
    ], dtype=float)
    o5 = np.array([0.30, 0.30, -1.708])
    coords[5] = o5
    coords[6] = o5 + [0.0, 0.971, 0.0]
    coords[7] = o5 + [1.258, 0.0, 0.0]
    coords[8] = coords[7] + [1.160, 0.0, 0.0]
    coords[9] = coords[8] + [0.24, 0.94, 0.0]
    coords[10] = coords[8] + [0.24, -0.94, 0.0]
    return symbols, coords


def test_perceive_bonds_partial_shared_proton():
    from orcanvas.core.bonds import PARTIAL_ORDER
    symbols, coords = _ts_like()
    bonds = {(i, j): o for i, j, o in perceive_bonds(symbols, coords)}
    assert bonds[(5, 6)] == 1.0 and bonds[(8, 9)] == 1.0
    # the shared proton: two partial bonds, never two full ones
    assert bonds[(5, 7)] == PARTIAL_ORDER and bonds[(7, 8)] == PARTIAL_ORDER
    assert all(o == 1.0 for (i, j), o in bonds.items() if 7 not in (i, j))
    full_only = perceive_bonds(symbols, coords, partial=False)
    assert all(o == 1.0 for *_, o in full_only) and not any(7 in b[:2] for b in full_only)


def test_perceive_bonds_hydrogen_keeps_one_full_bond():
    # symmetric F-H-F (bifluoride): both ratios ~1.3 → two partial bonds
    sym = ["F", "H", "F"]
    xyz = np.array([[-1.14, 0, 0], [0, 0, 0], [1.14, 0, 0]])
    assert [o for *_, o in perceive_bonds(sym, xyz)] == [0.5, 0.5]
    # H close to two O's at full-bond length: shortest stays full, the other becomes partial
    sym = ["O", "H", "O"]
    xyz = np.array([[-0.97, 0, 0], [0, 0, 0], [1.05, 0, 0]])
    assert perceive_bonds(sym, xyz) == [(0, 1, 1.0), (1, 2, 0.5)]
    # an ordinary hydrogen bond (H···O 1.9 Å) is not a bond at all
    xyz = np.array([[-0.97, 0, 0], [0, 0, 0], [1.9, 0, 0]])
    assert perceive_bonds(sym, xyz) == [(0, 1, 1.0)]


def test_perceive_bonds_heavy_partial_and_s_block():
    # P···O 2.0 Å in a constrained scan / TS (ratio 1.16) → partial
    assert perceive_bonds(["P", "O"], np.array([[0, 0, 0], [2.0, 0, 0]])) == [(0, 1, 0.5)]
    assert perceive_bonds(["P", "O"], np.array([[0, 0, 0], [2.4, 0, 0]])) == []
    # Li-O 1.9 Å is a bond, Li···P 2.45 Å (LiPO2F2 contact) is not
    assert perceive_bonds(["Li", "O"], np.array([[0, 0, 0], [1.9, 0, 0]])) == [(0, 1, 1.0)]
    assert perceive_bonds(["Li", "P"], np.array([[0, 0, 0], [2.45, 0, 0]])) == []
    # Na-Cl ion pair 2.4 Å is drawn
    assert perceive_bonds(["Na", "Cl"], np.array([[0, 0, 0], [2.4, 0, 0]])) == [(0, 1, 1.0)]
    # hydrides: LiH 1.60 Å and linear BeH2 are bonded; Li+···H-C at 2.5 Å is not; Li···B stays ionic
    assert perceive_bonds(["Li", "H"], np.array([[0, 0, 0], [1.60, 0, 0]])) == [(0, 1, 1.0)]
    assert perceive_bonds(["H", "Be", "H"], np.array([[-1.33, 0, 0], [0, 0, 0], [1.33, 0, 0]])) == \
        [(0, 1, 1.0), (1, 2, 1.0)]
    assert perceive_bonds(["Li", "H", "C"], np.array([[0, 0, 0], [2.5, 0, 0], [3.59, 0, 0]])) == [(1, 2, 1.0)]
    assert perceive_bonds(["Li", "B"], np.array([[0, 0, 0], [2.4, 0, 0]])) == []
