"""Version 3: cube files, isosurfaces, orca_plot, and the Orbitals tab."""

from __future__ import annotations

import os
from pathlib import Path
import time

import numpy as np
import pytest

from orcanvas.core.molecule import Molecule
from orcanvas.core.units import BOHR_TO_ANGSTROM
from orcanvas.gui.isosurface import enclosed_fraction, isosurface, orbital_surfaces
from orcanvas.io.cube import CubeData, CubeFormatError, read_cube, read_cube_header_shape, write_cube
from orcanvas.io.registry import load_file
from orcanvas.runtime.orca_plot import OrcaPlotError, density_answers, mo_answers, mo_cube_path, plot_mo_cube
from orcanvas.runtime.tools import ToolConfig

DATA = Path(__file__).parent / "data" / "orca611"


def _norm(cube: CubeData, k: int = 0) -> float:
    dv = abs(np.linalg.det(cube.axes)) / BOHR_TO_ANGSTROM ** 3
    return float((cube.volumes[k] ** 2).sum() * dv)


def _plane_normal(m: Molecule) -> np.ndarray:
    x = m.coords
    n = np.cross(x[1] - x[0], x[2] - x[0])
    return n / np.linalg.norm(n)


# ----------------------------------------------------------------- reading ORCA cubes
@pytest.mark.parametrize("name, symbols", [("h2o_homo.mo4a.cube", ["O", "H", "H"]),
                                           ("ch3_uks.mo4b.cube", ["C", "H", "H", "H"])])
def test_orca_plot_cube_is_normalised_and_oriented(name, symbols):
    """orca_plot 6.1.1 cubes: units right (∫ψ² ≈ 1) and data order right (π lobes ⟂ plane)."""
    c = read_cube(DATA / name)
    assert c.molecule.symbols == symbols and c.orbital_ids == [4] and c.shape == (30, 30, 30)
    assert _norm(c) == pytest.approx(1.0, abs=0.01)
    assert c.is_signed and c.suggested_isovalue() == pytest.approx(0.05)
    n = _plane_normal(c.molecule)
    for _, surf in orbital_surfaces(c, 0.05):
        d = surf.points.mean(axis=0) - c.molecule.coords[0]
        assert abs(d @ n) > 0.5 and np.linalg.norm(d - (d @ n) * n) < 0.1


def test_cube_opens_as_document():
    doc = load_file(DATA / "h2o_homo.mo4a.cube")
    assert doc.kind == "cube" and doc.cube is not None and doc.molecule.natoms == 3
    assert doc.molecule.distance(0, 1) == pytest.approx(0.957, abs=0.01)


def test_cube_round_trip_and_multiple_sets(tmp_path):
    c = read_cube(DATA / "h2o_homo.mo4a.cube")
    two = CubeData(origin=c.origin, axes=c.axes, volumes=[c.volumes[0], -2 * c.volumes[0]],
                   molecule=c.molecule, orbital_ids=[4, 5])
    write_cube(tmp_path / "two.cube", two)
    back = read_cube(tmp_path / "two.cube")
    assert back.orbital_ids == [4, 5] and len(back.volumes) == 2
    np.testing.assert_allclose(back.volumes[1], -2 * c.volumes[0], rtol=1e-4, atol=1e-9)
    np.testing.assert_allclose(back.origin, c.origin, atol=1e-5)
    write_cube(tmp_path / "one.cube", two, index=1)
    assert read_cube(tmp_path / "one.cube").orbital_ids == [5]
    assert read_cube_header_shape(tmp_path / "one.cube") == (30, 30, 30)


def test_cube_in_angstrom_and_fortran_exponents(tmp_path):
    text = ("t\nc\n    1    0.0 0.0 0.0\n   -2    0.5 0.0 0.0\n   -2    0.0 0.5 0.0\n   -2    0.0 0.0 0.5\n"
            "    1    1.0 0.0 0.0 0.0\n 0.1 0.2 0.3 0.4\n 0.5 0.6 0.7 0.12345-101\n")
    f = tmp_path / "a.cube"
    f.write_text(text)
    c = read_cube(f)
    np.testing.assert_allclose(c.axes, np.eye(3) * 0.5)
    assert c.volumes[0][1, 1, 1] == pytest.approx(0.12345e-101)
    assert c.volumes[0][0, 0, 1] == pytest.approx(0.2)  # last axis fastest


@pytest.mark.parametrize("text", ["only one line\n", "t\nc\n 0 0 0 0\n 2 1 0 0\n 2 0 1 0\n 2 0 0 1\n",
                                  "t\nc\n 1 0 0 0\n 2 1 0 0\n 2 0 1 0\n 2 0 0 1\n 1 1 0 0 0\n 0.1 0.2\n"])
def test_bad_cubes(tmp_path, text):
    f = tmp_path / "bad.cube"
    f.write_text(text)
    with pytest.raises(CubeFormatError):
        read_cube(f)


# ----------------------------------------------------------------- isosurface geometry
def test_isosurface_on_a_skewed_grid():
    """Analytic p-type function sampled on a non-orthogonal grid: surface points sit on the isovalue."""
    axes = np.array([[0.15, 0.0, 0.0], [0.075, 0.13, 0.0], [0.03, 0.02, 0.14]])
    n = 64
    origin = -0.5 * n * axes.sum(axis=0)
    idx = np.stack(np.meshgrid(np.arange(n), np.arange(n), np.arange(n), indexing="ij"), axis=-1)
    world = origin + idx @ axes
    f = lambda p: (p[..., 0] + 0.5 * p[..., 2]) * np.exp(-(p ** 2).sum(-1))  # noqa: E731
    cube = CubeData(origin=origin, axes=axes, volumes=[f(world)], molecule=Molecule(["H"], [[0, 0, 0]]))
    surf = isosurface(cube, 0.1)
    assert surf.n_points > 100
    assert np.abs(f(surf.points) - 0.1).max() < 0.01
    assert 0.0 < enclosed_fraction(cube, 0.1) < 1.0


# ----------------------------------------------------------------- orca_plot
def test_orca_plot_answers_and_names():
    assert mo_answers(7, "beta", 80) == "2\n7\n3\n1\n4\n80\n11\n12\n"
    assert density_answers("spindens", 50) == "1\n3\ny\n4\n50\n11\n12\n"
    assert mo_cube_path(Path("/x/job.gbw"), 12, "alpha").name == "job.mo12a.cube"


def test_orca_plot_errors_and_reuse(tmp_path):
    gbw = tmp_path / "h2o.gbw"
    with pytest.raises(OrcaPlotError) as e:
        plot_mo_cube(ToolConfig(), gbw, 4)
    assert e.value.code == "not_configured"
    cfg = ToolConfig(path="/definitely/missing/orca_plot")
    with pytest.raises(OrcaPlotError) as e:
        plot_mo_cube(cfg, gbw, 4)
    assert e.value.code == "no_gbw"
    gbw.write_bytes(b"x")
    time.sleep(0.05)
    cached = mo_cube_path(gbw, 4)
    cached.write_bytes((DATA / "h2o_homo.mo4a.cube").read_bytes())
    assert plot_mo_cube(cfg, gbw, 4, grid=30) == cached  # same grid, newer than the gbw: reused
    with pytest.raises(OrcaPlotError):
        plot_mo_cube(cfg, gbw, 4, grid=40)  # different grid: tries to run the (missing) program


needs_wsl = pytest.mark.skipif(
    os.environ.get("ORCANVAS_TEST_WSL") != "1" or not os.environ.get("ORCANVAS_WSL_ORCA"),
    reason="needs ORCA in WSL (ORCANVAS_TEST_WSL=1, ORCANVAS_WSL_ORCA)",
)


@needs_wsl
def test_orca_plot_in_wsl_makes_a_normalised_homo(tmp_path):
    from orcanvas.runtime.jobs import start_job

    orca = os.environ["ORCANVAS_WSL_ORCA"]
    base = dict(distro=os.environ.get("ORCANVAS_WSL_DISTRO", ""), env_setup=os.environ.get("ORCANVAS_WSL_ENV", ""))
    work = tmp_path / "轨道 测试"
    work.mkdir()
    inp = work / "h2o.inp"
    inp.write_text("! HF def2-SVP\n* xyz 0 1\nO 0 0 0\nH 0 0.757 0.586\nH 0 -0.757 0.586\n*\n", newline="\n")
    assert start_job(inp, ToolConfig(mode="wsl", path=orca, **base)).wait(timeout=180) == "finished"
    plot = ToolConfig(mode="wsl", path=orca.rsplit("/", 1)[0] + "/orca_plot", **base)
    path = plot_mo_cube(plot, work / "h2o.gbw", 4, grid=50)
    cube = read_cube(path)
    assert cube.shape == (50, 50, 50)
    assert _norm(cube) == pytest.approx(1.0, abs=0.01)


def test_density_files_are_both_needed(tmp_path):
    """Without ``.densities`` (left on the server when very large) orca_plot stops with a raw ORCA error."""
    from orcanvas.runtime.orca_plot import (
        OrcaPlotError, densities_available, esp_on_points, missing_density_files, plot_density_cube,
    )

    gbw = tmp_path / "w.gbw"
    gbw.write_bytes(b"x")
    assert missing_density_files(gbw) == ["w.densities", "w.densitiesinfo"]
    (tmp_path / "w.densitiesinfo").write_bytes(b"x")
    assert missing_density_files(gbw) == ["w.densities"] and not densities_available(gbw)
    cfg = ToolConfig(path="orca_plot")
    for call in (lambda: plot_density_cube(cfg, gbw), lambda: esp_on_points(cfg, gbw, [[0, 0, 3.0]])):
        with pytest.raises(OrcaPlotError) as e:
            call()
        assert e.value.code == "no_densities" and "w.densities" in str(e.value)
    (tmp_path / "w.densities").write_bytes(b"x")
    assert densities_available(gbw)


@needs_wsl
def test_orca_plot_in_wsl_densities_integrate_to_electron_counts(tmp_path):
    """CH3 radical (UKS): ∫ρ = 9 electrons, ∫ρ_spin = 1 unpaired electron."""
    from orcanvas.runtime.jobs import start_job
    from orcanvas.runtime.orca_plot import densities_available, plot_density_cube

    orca = os.environ["ORCANVAS_WSL_ORCA"]
    base = dict(distro=os.environ.get("ORCANVAS_WSL_DISTRO", ""), env_setup=os.environ.get("ORCANVAS_WSL_ENV", ""))
    inp = tmp_path / "ch3.inp"
    inp.write_text("! UKS B3LYP def2-SVP\n* xyz 0 2\nC 0 0 0\nH 1.079 0 0\nH -0.5395 0.934441 0\n"
                   "H -0.5395 -0.934441 0\n*\n", newline="\n")
    assert start_job(inp, ToolConfig(mode="wsl", path=orca, **base)).wait(timeout=180) == "finished"
    gbw = tmp_path / "ch3.gbw"
    assert densities_available(gbw)
    plot = ToolConfig(mode="wsl", path=orca.rsplit("/", 1)[0] + "/orca_plot", **base)
    dv = lambda c: abs(np.linalg.det(c.axes)) / BOHR_TO_ANGSTROM ** 3  # noqa: E731
    rho = read_cube(plot_density_cube(plot, gbw, "eldens", grid=60))
    spin = read_cube(plot_density_cube(plot, gbw, "spindens", grid=60))
    assert rho.kind == "density" and spin.kind == "spin"
    assert rho.shape == (60, 60, 60)
    # a 60-point grid under-samples the carbon 1s cusp, so ∫ρ comes out a little low
    assert float(rho.volumes[0].sum() * dv(rho)) == pytest.approx(9.0, abs=0.5)
    assert float(spin.volumes[0].sum() * dv(spin)) == pytest.approx(1.0, abs=0.05)
    assert float(spin.volumes[0].min()) < 0.0 < float(spin.volumes[0].max())


@needs_wsl
def test_orca_vpot_in_wsl_units_and_sign(tmp_path):
    """OH⁻: far away V → −1/r (r in Bohr: checks the point units); the ρ=0.001 surface is negative."""
    from orcanvas.runtime.jobs import start_job
    from orcanvas.runtime.orca_plot import esp_on_points, plot_density_cube

    orca = os.environ["ORCANVAS_WSL_ORCA"]
    folder = orca.rsplit("/", 1)[0]
    base = dict(distro=os.environ.get("ORCANVAS_WSL_DISTRO", ""), env_setup=os.environ.get("ORCANVAS_WSL_ENV", ""))
    inp = tmp_path / "oh.inp"
    inp.write_text("! HF def2-SVP\n* xyz -1 1\nO 0 0 0\nH 0 0 0.97\n*\n", newline="\n")
    assert start_job(inp, ToolConfig(mode="wsl", path=orca, **base)).wait(timeout=180) == "finished"
    vpot = ToolConfig(mode="wsl", path=folder + "/orca_vpot", **base)
    r_bohr = 25.0
    far = np.array([[r_bohr * BOHR_TO_ANGSTROM, 0, 0], [0, -r_bohr * BOHR_TO_ANGSTROM, 0]])
    # what a running job of the same name would have here: orca_vpot runs in its own folder and
    # must neither read nor delete it
    (tmp_path / "oh.SHARKINP.tmp").write_text("running job")
    v = esp_on_points(vpot, tmp_path / "oh.gbw", far)
    np.testing.assert_allclose(v, -1.0 / r_bohr, rtol=0.03)
    assert (tmp_path / "oh.SHARKINP.tmp").read_text() == "running job"
    assert not [p for p in tmp_path.iterdir() if "orcanvas_vpot" in p.name]
    plot = ToolConfig(mode="wsl", path=folder + "/orca_plot", **base)
    surf = isosurface(read_cube(plot_density_cube(plot, tmp_path / "oh.gbw", "eldens", grid=50)), 0.001)
    assert float(esp_on_points(vpot, tmp_path / "oh.gbw", surf.points).max()) < 0.0


# ----------------------------------------------------------------- GUI
def _win(qtbot):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    win = MainWindow(settings=Settings(), settings_path=Path("unused.json"), restore_state=False)
    qtbot.addWidget(win)
    return win


def test_open_cube_shows_isosurfaces(qtbot):
    from orcanvas.gui.i18n import set_language

    set_language("zh_CN")
    win = _win(qtbot)
    assert win.load_document(DATA / "h2o_homo.mo4a.cube", show_error_dialog=False)
    panel = win.orbitals_panel
    assert win.tabs.currentWidget() is panel
    assert win.viewer.has_surfaces
    assert "%" in panel.lbl_fraction.text()
    panel.chk_negative.setChecked(False)
    assert win.viewer._surface_names == ["surface_pos"]
    panel.chk_show.setChecked(False)
    assert not win.viewer.has_surfaces
    panel.chk_show.setChecked(True)
    panel.spin_iso.setValue(0.2)
    assert win.viewer.has_surfaces
    # another document clears the surfaces
    win.load_document(DATA / "co2_optfreq.xyz", show_error_dialog=False)
    assert not win.viewer.has_surfaces


def test_orbital_list_for_unrestricted_output(qtbot):
    from orcanvas.gui.i18n import set_language

    set_language("zh_CN")
    win = _win(qtbot)
    assert win.load_document(DATA / "ch3_uks_b3lyp.out", show_error_dialog=False)
    panel = win.orbitals_panel
    assert win.tabs.isTabEnabled(win.tabs.indexOf(panel))
    assert not panel.combo_spin.isHidden()
    assert panel.selected_orbital() == (4, "alpha")  # α HOMO of CH3 (5 α electrons)
    assert panel.table.item(4, 3).text() == "HOMO"
    panel.combo_spin.setCurrentIndex(1)
    assert panel.selected_orbital() == (3, "beta")
    assert "ch3_uks_b3lyp.gbw" in panel.lbl_orb_status.text()  # no .gbw next to the fixture
    assert not panel.btn_plot.isEnabled()
    assert not panel.plot_selected()


_FAKE_PLOT = r'''
import sys, shutil, os, time
from pathlib import Path
time.sleep(float(os.environ.get("FAKE_PLOT_SLEEP", "0")))  # tests of cancelling
if len(sys.argv) == 5:  # orca_vpot gbw scfp points out: V = x (Bohr) so the test can check the mapping
    rows = Path(sys.argv[3]).read_text().split()
    n = int(rows[0]); pts = [rows[1 + 3 * i:4 + 3 * i] for i in range(n)]
    Path(sys.argv[4]).write_text(f"{n}\n" + "".join(f"{p[0]} {p[1]} {p[2]} {p[0]}\n" for p in pts))
    sys.exit(0)
gbw = Path(sys.argv[1]); src = Path(sys.argv[2])
answers = sys.stdin.read().split()
state = {"type": 1, "mo": 0, "op": 0}
keys = {"1": "type", "2": "mo", "3": "op", "4": "grid"}
i = 0
while i < len(answers):
    a = answers[i]
    if a in keys and i + 1 < len(answers):
        state[keys[a]] = int(answers[i + 1]); i += 2; continue
    if a == "y":
        i += 1; continue
    if a == "11":
        name = {1: f"mo{state['mo']}{'ab'[state['op']]}", 2: "eldens", 3: "spindens"}[state["type"]]
        text = src.read_text()
        if state["type"] == 3:
            lines = text.splitlines(True); lines[1] = "Spin density\n"
            nat = abs(int(lines[2].split()[0]))
            lines[2] = lines[2].replace("-", " ", 1); del lines[6 + nat]; text = "".join(lines)
        (gbw.parent / f"{gbw.stem}.{name}.cube").write_text(text)
    i += 1
'''


def _fake_orca_plot(tmp_path: Path) -> ToolConfig:
    import sys

    script = tmp_path / "fake_plot.py"
    script.write_text(_FAKE_PLOT)
    src = DATA / "ch3_uks.mo4b.cube"
    if sys.platform == "win32":
        exe = tmp_path / "orca_plot.bat"
        exe.write_text(f'@if "%4"=="" ("{sys.executable}" "{script}" %1 "{src}") else ("{sys.executable}" "{script}" %1 %2 %3 %4)\r\n')
    else:
        exe = tmp_path / "orca_plot"
        exe.write_text(f'#!/bin/sh\nif [ $# -eq 4 ]; then exec "{sys.executable}" "{script}" "$@"; fi\n'
                       f'exec "{sys.executable}" "{script}" "$1" "{src}"\n')
        exe.chmod(0o755)
    return ToolConfig(mode="native", path=str(exe))


def test_orbital_and_spin_density_through_the_panel(qtbot, tmp_path):
    """Full GUI flow with a stand-in orca_plot that answers the same menu."""
    work = tmp_path / "calc"
    work.mkdir()
    out = work / "ch3.out"
    out.write_bytes((DATA / "ch3_uks_b3lyp.out").read_bytes())
    (work / "ch3.gbw").write_bytes(b"gbw")
    win = _win(qtbot)
    win.orbitals_panel.set_tool_config(_fake_orca_plot(tmp_path))
    assert win.load_document(out, show_error_dialog=False)
    panel = win.orbitals_panel
    assert panel.btn_plot.isEnabled() and not panel.btn_eldens.isEnabled()  # no .densitiesinfo yet
    panel.combo_spin.setCurrentIndex(1)
    panel.table.selectRow(4)
    assert panel.plot_selected()
    qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    assert (work / "ch3.mo4b.cube").is_file(), panel.lbl_orb_status.text()
    assert win.viewer.has_surfaces and "4" in panel.lbl_source.text()
    (work / "ch3.densities").write_text("x")
    (work / "ch3.densitiesinfo").write_text("x")
    panel.set_tool_config(panel._tool)
    assert panel.btn_spindens.isEnabled()
    assert panel.plot_density("spindens")
    qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    assert (work / "ch3.spindens.cube").is_file(), panel.lbl_orb_status.text()
    assert panel._cube.kind == "spin" and panel.spin_iso.value() == pytest.approx(0.005)



def test_esp_mapped_on_density_surface(qtbot, tmp_path):
    """ESP button: density cube → ρ=0.001 surface → orca_vpot at its points (Bohr) → colours."""
    work = tmp_path / "calc"
    work.mkdir()
    out = work / "ch3.out"
    out.write_bytes((DATA / "ch3_uks_b3lyp.out").read_bytes())
    (work / "ch3.gbw").write_bytes(b"gbw")
    (work / "ch3.densities").write_text("x")
    (work / "ch3.densitiesinfo").write_text("x")
    win = _win(qtbot)
    fake = _fake_orca_plot(tmp_path)
    win.orbitals_panel.set_tool_config(fake, fake)
    win.load_document(out, show_error_dialog=False)
    panel = win.orbitals_panel
    assert panel.btn_esp.isEnabled()
    assert panel.plot_esp()
    qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    assert panel.esp_mode, panel.lbl_orb_status.text()
    mesh = panel._esp_mesh
    np.testing.assert_allclose(mesh.point_data["esp"], mesh.points[:, 0] / BOHR_TO_ANGSTROM * 627.5095, rtol=1e-5)
    assert win.viewer._surface_names == ["surface_esp_title", "surface_esp"] and "kcal/mol" in panel.lbl_fraction.text()
    assert panel.spin_iso.value() == pytest.approx(0.001) and not panel.spin_iso.isEnabled()
    assert not [p for p in work.iterdir() if "orcanvas_vpot" in p.name]   # orca_vpot's own folder removed
    panel.cbar.spin_max.setValue(5.0)
    assert panel.cbar.spin_min.value() == -5.0           # symmetric by default
    assert win.viewer.has_surfaces


def test_level_layout_places_degenerate_levels_side_by_side():
    from orcanvas.core.units import HARTREE_TO_EV
    from orcanvas.gui.panels.orbital_levels import level_layout

    e = np.array([-10.0, -9.0, -9.0, -8.0, 1.0, 1.0, 2.0, 3.0]) / HARTREE_TO_EV
    occ = np.array([2, 2, 2, 2, 0, 0, 0, 0])
    lv = level_layout(e, occ, "alpha", homo=3, window=2)
    assert [x.index for x in lv] == [2, 3, 4, 5]
    pair = [x for x in lv if x.index in (4, 5)]
    assert pair[0].x1 < pair[1].x0 and pair[0].energy_ev == pytest.approx(1.0)
    assert [x.occupied for x in lv] == [True, True, False, False]
    assert len(level_layout(e, occ, "alpha", homo=None, window=2)) == 8


def test_level_diagram_selects_and_plots(qtbot, tmp_path):
    work = tmp_path / "calc"
    work.mkdir()
    out = work / "ch3.out"
    out.write_bytes((DATA / "ch3_uks_b3lyp.out").read_bytes())
    (work / "ch3.gbw").write_bytes(b"gbw")
    win = _win(qtbot)
    win.orbitals_panel.set_tool_config(_fake_orca_plot(tmp_path))
    win.load_document(out, show_error_dialog=False)
    panel = win.orbitals_panel
    levels = panel.levels.levels
    assert {lv.spin for lv in levels} == {"alpha", "beta"}
    panel.levels.level_clicked.emit(3, "beta")
    assert panel.selected_orbital() == (3, "beta")
    panel.levels.level_activated.emit(4, "beta")
    qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    assert (work / "ch3.mo4b.cube").is_file()


# ----------------------------------------------------------------------------- safety
def _calc(tmp_path: Path) -> Path:
    work = tmp_path / "calc"
    work.mkdir()
    (work / "ch3.gbw").write_bytes(b"gbw")
    (work / "ch3.densities").write_text("x")
    (work / "ch3.densitiesinfo").write_text("x")
    return work / "ch3.gbw"


def test_existing_cube_of_another_grid_is_kept(tmp_path):
    from orcanvas.runtime.orca_plot import own_cube_path

    gbw = _calc(tmp_path)
    cfg = _fake_orca_plot(tmp_path)
    users = mo_cube_path(gbw, 4, "beta")
    users.write_text("my own cube, do not touch\n")
    made = plot_mo_cube(cfg, gbw, 4, "beta", grid=30)
    assert users.read_text() == "my own cube, do not touch\n"      # still there, unchanged
    assert made == own_cube_path(users, 30) and read_cube(made).molecule.natoms == 4
    assert not list(gbw.parent.glob("*.orcanvas-hold*"))
    assert plot_mo_cube(cfg, gbw, 4, "beta", grid=30) == made      # reused next time


def test_cancel_stops_orca_plot_and_restores_the_users_cube(tmp_path, monkeypatch):
    import threading
    import time as _t

    from orcanvas.runtime.orca_plot import plot_density_cube

    monkeypatch.setenv("FAKE_PLOT_SLEEP", "30")
    gbw = _calc(tmp_path)
    cfg = _fake_orca_plot(tmp_path)
    users = gbw.with_name("ch3.eldens.cube")
    users.write_text("keep me\n")
    stop = threading.Event()
    threading.Timer(0.8, stop.set).start()
    t0 = _t.monotonic()
    with pytest.raises(OrcaPlotError) as e:
        plot_density_cube(cfg, gbw, "eldens", grid=30, cancel=stop.is_set)
    assert e.value.code == "cancelled" and _t.monotonic() - t0 < 10
    assert users.read_text() == "keep me\n" and not list(gbw.parent.glob("*.orcanvas-hold*"))


def test_panel_drops_results_for_a_closed_document_and_can_cancel(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_PLOT_SLEEP", "1.5")
    work = tmp_path / "calc"
    work.mkdir()
    out = work / "ch3.out"
    out.write_bytes((DATA / "ch3_uks_b3lyp.out").read_bytes())
    (work / "ch3.gbw").write_bytes(b"gbw")
    win = _win(qtbot)
    win.orbitals_panel.set_tool_config(_fake_orca_plot(tmp_path))
    assert win.load_document(out, show_error_dialog=False)
    panel = win.orbitals_panel
    panel.combo_spin.setCurrentIndex(1)
    panel.table.selectRow(4)
    assert panel.plot_selected() and panel.btn_cancel_plot.isVisibleTo(panel)
    # switch to another file while orca_plot runs: its result must not be drawn there
    assert win.load_document(DATA / "h2o_optfreq.out", show_error_dialog=False)
    assert not panel.busy
    qtbot.waitUntil(lambda: not panel._retired, timeout=20000)
    assert not win.viewer.has_surfaces and panel._cube is None
    # cancel button: stops the run, buttons come back
    assert win.load_document(out, show_error_dialog=False)
    panel.combo_spin.setCurrentIndex(1)
    panel.table.selectRow(4)
    assert panel.plot_selected()
    panel.cancel_running()
    assert not panel.busy and panel.btn_plot.isEnabled()
    panel.shutdown()
    assert not panel._retired and not win.viewer.has_surfaces


MENU_611 = """Current-settings:
       1 - Enter type of plot
       2 - Enter no of orbital to plot
       3 - Enter operator of orbital (0=alpha,1=beta)
       4 - Enter number of grid intervals
       5 - Select output file format
       6 - Plot CIS/TD-DFT difference densities
       7 - Plot CIS/TD-DFT transition densities
       8 - Set AO(=1) vs MO(=0) to plot
       9 - List all available densities
      10 - Perform Density Algebraic Operations

      11 - Generate the plot
      12 - exit this program
Enter a number: """


def test_orca_plot_menu_is_checked(tmp_path):
    """REVIEW_FABLE_4 S17-1: a renumbered orca_plot menu stops the plot instead of drawing the wrong thing."""
    import sys

    from orcanvas.runtime.orca_plot import OrcaPlotError, menu_mismatch, plot_mo_cube

    assert menu_mismatch(MENU_611) == "" and menu_mismatch("no menu at all") == ""
    moved = MENU_611.replace("6 - Plot CIS/TD-DFT difference", "6 - Plot something else").replace(
        "11 - Generate the plot", "11 - Set grid").replace("12 - exit this program", "12 - Generate the plot")
    assert "diff" in menu_mismatch(moved) and "exit" in menu_mismatch(moved)
    if sys.platform == "win32":
        pytest.skip("the stand-in program is a shell script")
    gbw = tmp_path / "job.gbw"
    gbw.write_bytes(b"x")
    (tmp_path / "menu.txt").write_text(moved)
    exe = tmp_path / "orca_plot"
    exe.write_text(f'#!/bin/sh\ncat "{tmp_path / "menu.txt"}"\ncp "{DATA / "h2o_homo.mo4a.cube"}" "{tmp_path}/job.mo4a.cube"\n')
    exe.chmod(0o755)
    with pytest.raises(OrcaPlotError) as err:
        plot_mo_cube(ToolConfig(mode="native", path=str(exe)), gbw, 4, reuse=False)
    assert err.value.code == "menu" and not (tmp_path / "job.mo4a.cube").exists()
