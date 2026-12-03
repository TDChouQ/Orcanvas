"""TD-DFT difference/transition densities, natural transition orbitals, UHF natural and
quasi-restricted orbitals, cube arithmetic and 2-D slices."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from orcanvas.analysis.cube_ops import (
    CubeOpError,
    combine,
    grid_points,
    integrate,
    plane_axis,
    plane_best_fit,
    plane_from_atoms,
    project_atoms,
    sample,
    slice_values,
    square,
)
from orcanvas.io.cube import read_cube
from orcanvas.io.orca_out import parse_orca_output
from orcanvas.runtime.orca_plot import (
    OrcaPlotError,
    cis_cube_path,
    cis_state_number,
    orbital_file_cube_path,
    plot_cis_density,
)
from orcanvas.runtime.tools import ToolConfig

DATA = Path(__file__).parent / "data" / "orca611"
NTO = DATA / "nto"


# ----------------------------------------------------------------------------------- parsing
def test_nto_blocks_and_tda_flag():
    r = parse_orca_output(NTO / "ch2o_nto.out")
    assert r.tddft_tda is True
    assert [n.state for n in r.nto_states] == [1, 2, 3]
    s1 = r.nto_states[0]
    assert s1.file == "ch2o_nto.s1.nto"
    assert s1.energy_ev == pytest.approx(4.025)
    assert s1.pairs == [(7, 8, "a", pytest.approx(0.99985656))]
    assert len(r.excited_states) == 4
    plain = parse_orca_output(DATA / "ch2o_tddft.out")
    assert plain.nto_states == [] and plain.tddft_tda is True


def test_uno_and_qro_files():
    r = parse_orca_output(NTO / "ch3_uno.out")
    assert r.orbital_files == {"unso": "ch3_uno.unso", "uno": "ch3_uno.uno", "qro": "ch3_uno.qro"}
    assert len(r.qro_orbitals) == 29
    assert r.qro_orbitals[4] == (4, 1, pytest.approx(-0.140004))
    assert [o for o in r.qro_orbitals if o[1] == 2][-1][0] == 3
    assert r.tddft_tda is None


# ----------------------------------------------------------------------------- orca_plot helpers
def test_cis_numbering_and_names(tmp_path):
    assert cis_state_number(3, True) == 3
    assert cis_state_number(3, None) == 3
    assert cis_state_number(3, False) == 5          # full TD-DFT: X+Y vectors are odd
    assert cis_cube_path(tmp_path / "a.gbw", "diff", 1).name == "a.cisdp01.cube"
    assert cis_cube_path(tmp_path / "a.gbw", "trans", 12).name == "a.cistp12.cube"
    assert orbital_file_cube_path(tmp_path / "a.gbw", 4).name == "a.mo4a.cube"
    assert orbital_file_cube_path(tmp_path / "a.s1.nto", 7).name == "a.s1.mo7a.cube"
    assert orbital_file_cube_path(tmp_path / "a.uno", 4).name == "a.uno.mo4a.cube"
    gbw = tmp_path / "a.gbw"
    gbw.write_bytes(b"x")
    with pytest.raises(OrcaPlotError) as e:
        plot_cis_density(ToolConfig(path="/x/orca_plot"), gbw, 1)
    assert e.value.code == "no_cis"


# ------------------------------------------------------------------------------- cube arithmetic
def test_cube_arithmetic_and_interpolation():
    cube = read_cube(DATA / "h2o_homo.mo4a.cube")
    assert integrate(square(cube)).total == pytest.approx(1.0, abs=0.02)
    zero = combine([(1.0, cube, 0), (-1.0, cube, 0)])
    assert float(np.abs(zero.volumes[0]).max()) == 0.0
    assert np.allclose(sample(cube, grid_points(cube)), cube.volumes[0], atol=1e-6)
    # a copy shifted by half a step is interpolated back onto the first grid
    import copy

    shifted = copy.deepcopy(cube)
    shifted.origin = cube.origin + 0.5 * cube.axes[0]
    res = combine([(1.0, cube, 0), (-1.0, shifted, 0)])
    assert res.shape == cube.shape
    it = integrate(res)
    assert abs(it.total) < 0.05 and it.positive > 0 > it.negative


def test_planes_and_slices():
    cube = read_cube(DATA / "h2o_homo.mo4a.cube")
    xyz = cube.molecule.coords
    p = plane_best_fit(xyz)
    assert all(abs(d) < 1e-6 for *_x, d in project_atoms(xyz, p))       # water is planar
    q = plane_from_atoms(xyz, 0, 1, 2)
    assert abs(abs(float(q.normal @ p.normal)) - 1.0) < 1e-6
    with pytest.raises(CubeOpError):
        plane_from_atoms(np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0.0]]), 0, 1, 2)
    s, t, v = slice_values(cube, p, 3.0, n=81)
    assert v.shape == (81, 81) and np.isfinite(v).all()
    # the HOMO of water (1b1) is the out-of-plane p orbital: ~zero in the molecular plane
    assert float(np.nanmax(np.abs(v))) < 0.02 * float(np.abs(cube.volumes[0]).max())
    off = plane_axis(cube, "z", 50.0)                                    # far outside the box
    assert np.isnan(slice_values(cube, off, 1.0, n=5)[2]).all()


# ------------------------------------------------------------------------------------- the panel
def test_orbitals_panel_states_nto_and_other_files(qtbot, tmp_path):
    import shutil

    from orcanvas.gui.panels.orbitals import OrbitalsPanel
    from orcanvas.io.registry import load_file

    for f in ("ch2o_nto.out", "ch3_uno.out"):
        shutil.copy(NTO / f, tmp_path / f)
    for f in ("ch2o_nto.gbw", "ch2o_nto.cis", "ch2o_nto.s1.nto", "ch3_uno.gbw", "ch3_uno.qro", "ch3_uno.uno"):
        (tmp_path / f).write_bytes(b"x")
    panel = OrbitalsPanel()
    qtbot.addWidget(panel)
    panel.set_tool_config(ToolConfig(path="/x/orca_plot"))
    panel.set_document(load_file(tmp_path / "ch2o_nto.out"))
    assert panel.view_tabs.isTabVisible(2) and panel.combo_state.count() == 4
    assert panel.btn_diff.isEnabled() and panel.btn_trans.isEnabled()
    assert panel.nto_table.rowCount() == 1 and panel.nto_table.item(0, 1).text() == "8a"
    assert panel.btn_hole.isEnabled()
    panel.combo_state.setCurrentIndex(1)                   # s2.nto is not there
    assert panel.nto_table.rowCount() == 0 and not panel.btn_hole.isEnabled()
    assert panel.combo_orbfile.isHidden()

    panel.set_document(load_file(tmp_path / "ch3_uno.out"))
    assert not panel.view_tabs.isTabVisible(2)
    kinds = [panel.combo_orbfile.itemData(i) for i in range(panel.combo_orbfile.count())]
    assert kinds == ["gbw", "uno", "qro"]                  # .unso is not next to the output
    panel.combo_orbfile.setCurrentIndex(2)
    assert panel.orbital_file() == tmp_path / "ch3_uno.qro"
    assert [panel.table.item(4, c).text() for c in range(4)] == ["4", "1", "-3.810", "SOMO"]
    assert panel.selected_orbital()[0] == 4
    assert not panel.view_tabs.isTabEnabled(1)


def test_slice_and_cube_math_dialogs(qtbot, tmp_path):
    from orcanvas.gui.dialogs.cube_tools import CubeMathDialog, SliceDialog, contour_levels

    cube = read_cube(DATA / "h2o_homo.mo4a.cube")
    dlg = SliceDialog(cube, "HOMO", selected=[0, 1, 2])
    qtbot.addWidget(dlg)
    assert dlg.combo_plane.currentData() == "atoms"
    for i in range(dlg.combo_plane.count()):
        dlg.combo_plane.setCurrentIndex(i)
    out = tmp_path / "s.csv"
    dlg.write_csv(out)
    assert out.read_text(encoding="utf-8").startswith("s_A,t_A,value")
    lv = contour_levels(np.array([-1.0, 0.5]), "linear", 4)
    assert (lv < 0).sum() == 4 and (lv > 0).sum() == 4
    assert (contour_levels(np.array([0.0, 0.3]), "log", 4) > 0).all()

    got = []
    m = CubeMathDialog([("HOMO", cube)])
    qtbot.addWidget(m)
    m.result_ready.connect(lambda c, label: got.append(label))
    m.combo_op.setCurrentIndex(1)
    res = m.compute()
    assert integrate(res).total == pytest.approx(1.0, abs=0.02)
    assert got and "HOMO" in got[0]
    m.combo_op.setCurrentIndex(0)
    assert m.add_cube_file(DATA / "h2o_homo.mo4a.cube")
    m.add_term(-1.0, 1)
    res = m.compute()
    assert float(np.abs(res.volumes[0]).max()) == 0.0


# ------------------------------------------------------------------------------------ real ORCA
needs_wsl = pytest.mark.skipif(
    os.environ.get("ORCANVAS_TEST_WSL") != "1" or not os.environ.get("ORCANVAS_WSL_ORCA"),
    reason="needs ORCA in WSL (ORCANVAS_TEST_WSL=1, ORCANVAS_WSL_ORCA)",
)


def _wsl():
    orca = os.environ["ORCANVAS_WSL_ORCA"]
    base = dict(distro=os.environ.get("ORCANVAS_WSL_DISTRO", ""), env_setup=os.environ.get("ORCANVAS_WSL_ENV", ""))
    return (ToolConfig(mode="wsl", path=orca, **base),
            ToolConfig(mode="wsl", path=orca.rsplit("/", 1)[0] + "/orca_plot", **base))


@needs_wsl
def test_real_difference_density_transition_density_and_nto(tmp_path):
    from orcanvas.runtime.jobs import start_job
    from orcanvas.runtime.orca_plot import plot_mo_cube

    orca, plot = _wsl()
    inp = tmp_path / "ch2o.inp"
    inp.write_text((NTO / "ch2o_nto.inp").read_text().replace("nprocs 2", "nprocs 1"), newline="\n")
    assert start_job(inp, orca).wait(timeout=600) == "finished"
    res = parse_orca_output(tmp_path / "ch2o.out")
    assert res.nto_states and (tmp_path / res.nto_states[0].file).is_file()
    gbw = tmp_path / "ch2o.gbw"
    diff = read_cube(plot_cis_density(plot, gbw, 1, "diff", tda=res.tddft_tda, grid=50))
    it = integrate(diff)
    assert abs(it.total) < 0.05                     # electrons only move
    assert 0.4 < it.positive < 1.2                  # n → π*: most of an electron moves
    trans = read_cube(plot_cis_density(plot, gbw, 2, "trans", tda=res.tddft_tda, grid=40))
    assert abs(integrate(trans).total) < 1e-3
    h, p, spin, w = res.nto_states[0].pairs[0]
    hole = read_cube(plot_mo_cube(plot, tmp_path / res.nto_states[0].file, h, grid=50))
    assert integrate(square(hole)).total == pytest.approx(1.0, abs=0.03)
    assert (tmp_path / "ch2o.s1.mo7a.cube").is_file()


@needs_wsl
def test_real_qro_somo(tmp_path):
    from orcanvas.runtime.jobs import start_job
    from orcanvas.runtime.orca_plot import plot_mo_cube

    orca, plot = _wsl()
    inp = tmp_path / "ch3.inp"
    inp.write_text((NTO / "ch3_uno.inp").read_text().replace("nprocs 2", "nprocs 1"), newline="\n")
    assert start_job(inp, orca).wait(timeout=600) == "finished"
    res = parse_orca_output(tmp_path / "ch3.out")
    qro = tmp_path / res.orbital_files["qro"]
    somo = [i for i, occ, _e in res.qro_orbitals if occ == 1][0]
    path = plot_mo_cube(plot, qro, somo, grid=50)
    assert path.name == f"ch3.qro.mo{somo}a.cube"
    assert integrate(square(read_cube(path))).total == pytest.approx(1.0, abs=0.03)
    assert not (tmp_path / f"ch3.mo{somo}a.cube").exists()    # the .gbw's name stays free
