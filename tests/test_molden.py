"""Orbitals from .molden files: basis functions, conventions of different programs, the Orbitals tab."""

from pathlib import Path

import numpy as np
import pytest

from orcanvas.core.gto import Shell, Wavefunction, cartesian_function, radial_norm, solid_harmonic
from orcanvas.core.molecule import Molecule
from orcanvas.io.molden import CARTESIAN_ORDER, MoldenError, read_molden
from orcanvas.io.registry import load_file

DATA = Path(__file__).parent / "data"


@pytest.mark.parametrize("l", range(7))
def test_solid_harmonics_are_orthonormal(l):
    funcs = [solid_harmonic(l, m) for m in range(-l, l + 1)]
    sh = Shell(0, l, np.array([0.8]), np.array([1.0]), funcs)
    wf = Wavefunction(Molecule(["H"], np.zeros((1, 3))), [sh], np.eye(2 * l + 1), np.ones(2 * l + 1))
    assert np.allclose(wf.overlap_matrix(), np.eye(2 * l + 1), atol=1e-10)


@pytest.mark.parametrize("l", range(5))
def test_cartesian_functions_are_normalised(l):
    funcs = [cartesian_function(p) for p in CARTESIAN_ORDER[l]]
    assert len(funcs) == (l + 1) * (l + 2) // 2
    sh = Shell(0, l, np.array([1.3]), np.array([1.0]), funcs)
    wf = Wavefunction(Molecule(["H"], np.zeros((1, 3))), [sh], np.eye(len(funcs)), np.ones(len(funcs)))
    assert np.allclose(np.diag(wf.overlap_matrix()), 1.0)


def test_overlap_matches_the_grid():
    """The analytic overlap (used for the convention check) agrees with a sum over grid points."""
    mol = Molecule(["C", "H"], np.array([[0.0, 0.0, 0.0], [0.3, 0.4, 0.7]]))
    shells = [Shell(0, 2, np.array([0.9, 0.4]), np.array([0.5, 0.6]), [solid_harmonic(2, m) for m in range(-2, 3)]),
              Shell(1, 3, np.array([0.7]), np.array([1.0]), [solid_harmonic(3, m) for m in range(-3, 4)]),
              Shell(1, 1, np.array([0.5]), np.array([1.0]), [solid_harmonic(1, m) for m in (1, -1, 0)])]
    n = sum(s.size for s in shells)
    wf = Wavefunction(mol, shells, np.eye(n), np.ones(n))
    origin, step, shape = wf.default_grid(60)
    v = wf.orbitals_on_grid(np.eye(n), origin, step, shape).reshape(n, -1)
    assert np.allclose(v @ v.T * np.prod(step), wf.overlap_matrix(), atol=2e-3)


def _molden(coef, *, title="", flags="[5D]\n[7F]\n[9G]\n", l="d", nfun=5, exps=(1.1, 0.4)):
    lines = ["[Molden Format]", "[Title]", title, "[Atoms] Angs", "Fe 1 26 0.0 0.0 0.0", "[GTO]", "  1 0",
             f" {l} {len(exps)} 1.0"]
    lines += [f"  {e:.10f} {c:.10f}" for e, c in zip(exps, coef)]
    lines += ["", flags.rstrip("\n"), "[MO]"]
    for k in range(nfun):
        lines += [" Sym= A1", f" Ene= {k - 2.0}", " Spin= Alpha", " Occup= 2.0"]
        lines += [f" {i + 1} {1.0 if i == k else 0.0}" for i in range(nfun)]
    return "\n".join(lines) + "\n"


def test_both_ways_of_writing_contractions(tmp_path):
    """ORCA multiplies the normalisation of the primitives into the coefficients; others do not."""
    exps = np.array([1.1, 0.4])
    c = np.array([0.4, 0.7])
    s = Shell(0, 2, exps, c, [solid_harmonic(2, 0)])
    c = c / np.sqrt(s.self_overlap())
    std = tmp_path / "std.molden"
    std.write_text(_molden(c))
    orca = tmp_path / "bare.molden"
    orca.write_text(_molden(c * radial_norm(2, exps)))
    a, b = read_molden(std), read_molden(orca)
    assert a.convention == "standard" and a.norm_ok
    assert b.convention != "standard" and b.norm_ok
    va = a.wavefunction.orbital_cube(1, points=30).volumes[0]
    vb = b.wavefunction.orbital_cube(1, points=30).volumes[0]
    assert np.allclose(va, vb, atol=1e-7) and abs(va).max() > 0.05


def test_numbering_and_kind(tmp_path):
    p = tmp_path / "x.molden"
    p.write_text(_molden([0.3, 0.8]))
    doc = load_file(p)
    assert doc.kind == "molden" and doc.wavefunction is not None
    assert doc.result.program == "" and doc.result.orbitals.first_number == 1
    q = tmp_path / "x.molden.input"
    q.write_text(_molden([0.3, 0.8], title="created by orca_2mkl"))
    assert load_file(q).result.orbitals.first_number == 0


def test_geometry_or_vibrations_only(tmp_path):
    p = tmp_path / "v.molden"
    p.write_text("[Molden Format]\n[Freq]\n 1600.0\n-300.5\n[FR-COORD]\nO 0 0 0\nH 0 0 1.8\n[FR-NORM-COORD]\n"
                 "vibration 1\n0 0 0.1\n0 0 -1.0\nvibration 2\n0.2 0 0\n1 0 0\n[INT]\n 10.0\n 20.0\n")
    doc = load_file(p)
    assert doc.wavefunction is None and doc.vibrations.frequencies.tolist() == [0, 0, 0, 0, 1600.0, -300.5]
    assert np.allclose((doc.vibrations.modes[4:] ** 2).sum(axis=(1, 2)), 1.0)
    assert doc.molecule.coords[1, 2] == pytest.approx(1.8 * 0.529177, abs=1e-5)


def test_not_a_molden_file(tmp_path):
    p = tmp_path / "x.molden"
    p.write_text("hello\n")
    with pytest.raises(MoldenError):
        load_file(p)


def test_orbitals_tab_draws_without_orca_plot(qtbot, tmp_path):
    from orcanvas.gui.panels.orbitals import OrbitalsPanel

    p = tmp_path / "x.molden"
    p.write_text(_molden([0.3, 0.8]))
    panel = OrbitalsPanel()
    qtbot.addWidget(panel)
    doc = load_file(p)
    assert panel.has_content(doc)
    panel.set_document(doc)
    assert panel.table.item(0, 0).text() == "1"
    assert panel.btn_plot.isEnabled() and not panel.btn_esp.isEnabled()
    panel.spin_grid.setValue(30)
    panel.select_orbital(2)
    with qtbot.waitSignal(panel.cube_shown, timeout=10000):
        assert panel.plot_selected()
    assert panel._cube.kind == "orbital" and panel._cube.shape == (30, 30, 30)
    with qtbot.waitSignal(panel.cube_shown, timeout=10000):
        assert panel.plot_density("eldens")
    assert panel._cube.kind == "density"
    # 5 orbitals with 2 electrons each
    c = panel._cube
    total = c.volumes[0].sum() * np.prod(np.diag(c.axes)) / 0.529177210903 ** 3
    assert total == pytest.approx(10.0, abs=0.15)
