"""Panels (info, trajectory, vibrations, spectra), the i18n tables and the command-line screenshot mode."""

from __future__ import annotations

import ast
import math
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

from orcanvas.core.molecule import Molecule
from orcanvas.core.units import HARTREE_TO_EV, HARTREE_TO_KCAL_MOL, HARTREE_TO_KJ_MOL
from orcanvas.gui.dialogs.settings import SettingsDialog, derive_companion_tool_path
from orcanvas.gui.i18n import TRANSLATIONS, set_language, tr
from orcanvas.gui.panels.info import InfoPanel, format_energy_pair
from orcanvas.gui.panels.spectrum import SpectrumPanel
from orcanvas.gui.panels.trajectory import TrajectoryPanel, convert_trajectory_energies
from orcanvas.gui.panels.vibrations import (
    VibrationsPanel,
    build_mode_animation_frames,
    compute_displaced_coords,
    format_frequency,
)
from orcanvas.gui.viewer3d import ray_sphere_pick
from orcanvas.io.registry import load_file
from orcanvas.runtime.settings import Settings
from orcanvas.runtime.tools import ToolConfig

DATA = Path(__file__).parent / "data" / "orca611"
SRC_ROOT = Path(__file__).parent.parent / "src" / "orcanvas"


# ------------------------------------------------------------------ i18n completeness
def test_i18n_tables_complete_and_matching():
    en_keys = set(TRANSLATIONS["en"].keys())
    zh_keys = set(TRANSLATIONS["zh_CN"].keys())
    assert en_keys == zh_keys, f"Key mismatch: en-zh={en_keys - zh_keys}, zh-en={zh_keys - en_keys}"

    for lang in ("en", "zh_CN"):
        for key, val in TRANSLATIONS[lang].items():
            assert isinstance(val, str) and val.strip(), f"Empty translation for {lang}:{key}"


def test_all_gui_tr_calls_exist_in_i18n():
    """Walk every AST call to ``tr('literal')`` in src/orcanvas and verify it is translated."""
    missing: list[tuple[str, str]] = []
    for py_file in sorted(SRC_ROOT.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "tr"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                key = node.args[0].value
                if key not in TRANSLATIONS["en"] or key not in TRANSLATIONS["zh_CN"]:
                    missing.append((py_file.name, key))
    assert not missing, f"Untranslated tr() keys found: {missing}"


# ------------------------------------------------------------------ pure math (no OpenGL)
def test_vibration_animation_coords_math():
    eq = np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
    mode = np.array([[0.0, 0.0, -0.5], [0.0, 0.0, 0.5]])

    c0 = compute_displaced_coords(eq, mode, amplitude=0.6, phase=0.0)
    assert c0 == pytest.approx(eq)

    c_pos = compute_displaced_coords(eq, mode, amplitude=0.6, phase=math.pi / 2.0)
    assert c_pos == pytest.approx(eq + 0.6 * mode)

    c_neg = compute_displaced_coords(eq, mode, amplitude=0.6, phase=3.0 * math.pi / 2.0)
    assert c_neg == pytest.approx(eq - 0.6 * mode)

    mol = Molecule(symbols=["H", "H"], coords=eq)
    frames = build_mode_animation_frames(mol, mode, amplitude=0.5, n_frames=20, mode_index=6, frequency_cm1=-692.45)
    assert len(frames) == 20
    assert frames[0].molecule.coords == pytest.approx(eq)
    assert frames[5].molecule.coords == pytest.approx(eq + 0.5 * mode)
    assert frames[15].molecule.coords == pytest.approx(eq - 0.5 * mode)

    assert format_frequency(-692.451) == "692.45i"
    assert format_frequency(1637.68) == "1637.68"


def test_trajectory_energy_unit_conversion():
    energies = [-10.0, -10.01, None, -9.99]

    eh = convert_trajectory_energies(energies, "Eh")
    assert eh[0] == pytest.approx(-10.0)
    assert eh[1] == pytest.approx(-10.01)
    assert math.isnan(eh[2])
    assert eh[3] == pytest.approx(-9.99)

    kcal = convert_trajectory_energies(energies, "kcal/mol")
    assert kcal[1] == pytest.approx(0.0, abs=1e-12)
    assert kcal[0] == pytest.approx(0.01 * HARTREE_TO_KCAL_MOL, rel=1e-9)
    assert kcal[3] == pytest.approx(0.02 * HARTREE_TO_KCAL_MOL, rel=1e-9)
    assert math.isnan(kcal[2])

    kj = convert_trajectory_energies(energies, "kJ/mol")
    assert kj[1] == pytest.approx(0.0, abs=1e-12)
    assert kj[0] == pytest.approx(0.01 * HARTREE_TO_KJ_MOL, rel=1e-9)

    ev = convert_trajectory_energies(energies, "eV")
    assert ev[1] == pytest.approx(0.0, abs=1e-12)
    assert ev[0] == pytest.approx(0.01 * HARTREE_TO_EV, rel=1e-9)


def test_ray_sphere_pick_and_companion_path():
    centers = np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 3.0], [5.0, 0.0, 0.0]])
    radii = np.array([0.5, 0.5, 0.5])
    # Ray along +z from z=-5 hits sphere 0 before sphere 1
    assert ray_sphere_pick(np.array([0.0, 0.0, -5.0]), np.array([0.0, 0.0, 1.0]), centers, radii) == 0
    # Ray along -z from z=+10 hits sphere 1 first
    assert ray_sphere_pick(np.array([0.0, 0.0, 10.0]), np.array([0.0, 0.0, -1.0]), centers, radii) == 1
    # Miss
    assert ray_sphere_pick(np.array([0.0, 3.0, -5.0]), np.array([0.0, 0.0, 1.0]), centers, radii) is None

    assert derive_companion_tool_path("/home/user/apps/orca.6.1.1/orca", "orca_plot", "wsl") == "/home/user/apps/orca.6.1.1/orca_plot"
    assert derive_companion_tool_path(r"D:\orca_6_1_1\orca.exe", "orca_2mkl", "native").lower().endswith("orca_2mkl.exe")


# ------------------------------------------------------------------ pytest-qt widget tests (no OpenGL)
def test_info_panel_normal_open_shell_and_truncated(qtbot, tmp_path: Path):
    set_language("zh_CN")
    panel = InfoPanel()
    qtbot.addWidget(panel)

    # Normal H2O opt+freq
    doc_h2o = load_file(DATA / "h2o_optfreq.out")
    panel.set_document(doc_h2o)
    assert not panel.abnormal_banner.isVisibleTo(panel)
    assert "-76.32184297" in panel.summary_plain_text
    assert panel.atom_table.rowCount() == 3
    assert panel.atom_table.item(0, 0).text() == "0"

    panel.set_atom_index_base(1)
    assert panel.atom_table.item(0, 0).text() == "1"

    # Open-shell radical CH3 shows <S^2> and Mulliken spin column
    doc_ch3 = load_file(DATA / "ch3_uks_sp.out")
    panel.set_document(doc_ch3)
    assert "0.753556" in panel.summary_plain_text
    headers = [panel.atom_table.horizontalHeaderItem(c).text() for c in range(panel.atom_table.columnCount())]
    assert tr("info.col.mulliken_spin") in headers

    # Truncated file shows red abnormal-termination banner
    raw = (DATA / "h2o_optfreq.out").read_text(encoding="utf-8", errors="replace")
    cut = tmp_path / "cut.out"
    cut.write_text(raw[: len(raw) // 3], encoding="utf-8")
    panel.set_document(load_file(cut))
    assert panel.abnormal_banner.isVisibleTo(panel)

    assert "kcal/mol" in format_energy_pair(-76.32, "kcal/mol")


def test_trajectory_panel_scan_and_export(qtbot, tmp_path: Path):
    panel = TrajectoryPanel()
    qtbot.addWidget(panel)

    doc = load_file(DATA / "h2o2_scan.out")
    panel.set_document(doc)
    assert panel.slider.maximum() == 6

    emitted: list[int] = []
    panel.frame_changed.connect(emitted.append)
    panel.set_frame(2)
    assert panel.current_frame_index == 2
    assert emitted == [2]

    # Switch through all energy units without error
    for idx in range(panel.combo_unit.count()):
        panel.combo_unit.setCurrentIndex(idx)


def test_plot_made_on_a_hidden_page_fills_it_when_shown(qtbot):
    """The curve was laid out for the tiny hidden canvas and stayed a narrow strip."""
    panel = TrajectoryPanel()
    qtbot.addWidget(panel)
    panel.canvas.resize(60, 60)
    panel.set_document(load_file(DATA / "paths" / "hcn_irc.out"))
    panel.resize(600, 800)
    panel.show()
    qtbot.waitExposed(panel)
    qtbot.waitUntil(lambda: panel.figure.axes[0].get_position().width > 0.7, timeout=3000)


def test_vibrations_panel_nh3_modes(qtbot):
    panel = VibrationsPanel()
    qtbot.addWidget(panel)

    doc = load_file(DATA / "nh3_planar_freq.out")
    panel.set_document(doc)
    # 12 total modes, 6 trans/rot hidden by default -> 6 visible
    assert panel.table.rowCount() == 6
    assert panel.table.item(0, 1).text() == "692.45i"

    # Show trans/rot modes -> all 12 visible
    panel.chk_show_zero.setChecked(True)
    assert panel.table.rowCount() == 12

    arrows_seen: list[object] = []
    panel.arrows_updated.connect(arrows_seen.append)
    ok = panel.select_mode(6, start_animation=False, show_arrows=True)
    assert ok
    assert panel.selected_mode == 6
    assert any(isinstance(a, np.ndarray) and a.shape == (4, 3) for a in arrows_seen)


def test_spectrum_panel_ir_and_uvvis_csv(qtbot, tmp_path: Path):
    panel = SpectrumPanel()
    qtbot.addWidget(panel)

    # Benzene IR
    doc_ir = load_file(DATA / "benzene_optfreq.out")
    panel.set_document(doc_ir)
    assert panel.combo_source.currentData() == "ir"
    assert panel._last_x.size == 0        # a hidden page is drawn when it is shown or exported
    panel.show()
    assert panel._last_x.size and not panel._stale
    panel.hide()
    assert panel.ax.get_xlim()[0] > panel.ax.get_xlim()[1]  # reversed 4000 -> 0

    ir_csv = tmp_path / "ir.csv"
    panel.write_csv(ir_csv)
    ir_txt = ir_csv.read_text(encoding="utf-8")
    assert "# Curve (IR)" in ir_txt and "# Sticks (IR)" in ir_txt

    # CH2O UV-Vis across nm, eV, cm-1
    doc_uv = load_file(DATA / "ch2o_tddft.out")
    panel.set_document(doc_uv)
    assert panel.combo_source.currentData() == "uvvis"
    for i in range(panel.combo_xunit.count()):
        panel.combo_xunit.setCurrentIndex(i)

    uv_csv = tmp_path / "uv.csv"
    panel.write_csv(uv_csv)
    uv_txt = uv_csv.read_text(encoding="utf-8")
    assert "# Curve (UV-Vis" in uv_txt and "# Sticks (UV-Vis)" in uv_txt


def test_settings_dialog_roundtrip_and_autofill(qtbot, tmp_path: Path):
    initial = Settings(
        language="zh_CN",
        atom_index_base=0,
        energy_unit="Eh",
        display_style="ball_and_stick",
        background_color="#e9eef5",
    )
    dlg = SettingsDialog(initial, distros=["Ubuntu"], initial_tab=0)
    qtbot.addWidget(dlg)

    # Change general settings
    dlg.combo_lang.setCurrentIndex(dlg.combo_lang.findData("en"))
    dlg.combo_base.setCurrentIndex(dlg.combo_base.findData(1))
    dlg.combo_energy.setCurrentIndex(dlg.combo_energy.findData("kcal/mol"))
    dlg.combo_style.setCurrentIndex(dlg.combo_style.findData("spacefill"))

    # Configure ORCA in WSL mode (on Windows) or native mode (elsewhere)
    orca_grp = dlg.tool_groups["orca"]
    wsl_idx = orca_grp.combo_mode.findData("wsl")
    if wsl_idx >= 0:
        orca_grp.combo_mode.setCurrentIndex(wsl_idx)
        assert not orca_grp.btn_browse.isEnabled()
        orca_grp.edit_path.setText("/home/user/apps/orca.6.1.1/orca")
        orca_grp.combo_distro.setCurrentText("Ubuntu")
        orca_grp.edit_env.setText("source ~/env/orca.sh")
        # companion tools stay empty (automatic); the button clears a path set by hand
        dlg.tool_groups["orca_plot"].edit_path.setText("/opt/elsewhere/orca_plot")
        dlg.autofill_companion_tools()
        assert dlg.tool_groups["orca_plot"].edit_path.text() == ""
        assert dlg.tool_groups["orca_2mkl"].edit_path.text() == ""

        # Invalid WSL path shows warning icon, yet still saves cleanly
        orca_grp.edit_path.setText("C:\\bad\\windows_path_in_wsl")
        assert not orca_grp.lbl_warn.isHidden()
        orca_grp.edit_path.setText("/home/user/apps/orca.6.1.1/orca")
        assert orca_grp.lbl_warn.isHidden()
    else:
        orca_grp.edit_path.setText("/opt/orca/orca")
        dlg.autofill_companion_tools()

    out = dlg.to_settings()
    cfg_path = tmp_path / "settings.json"
    out.save(cfg_path)
    reloaded = Settings.load(cfg_path)

    assert reloaded.language == "en"
    assert reloaded.atom_index_base == 1
    assert reloaded.energy_unit == "kcal/mol"
    assert reloaded.display_style == "spacefill"
    assert reloaded.tools["orca"].path == out.tools["orca"].path
    assert reloaded.tools["orca_plot"].path == out.tools["orca_plot"].path
    assert reloaded.tools["orca_2mkl"].path == out.tools["orca_2mkl"].path


# ------------------------------------------------------------------ subprocess screenshot smoke tests
def _has_gui_display() -> bool:
    if sys.platform in ("win32", "darwin"):
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


@pytest.mark.skipif(not _has_gui_display(), reason="No display/OpenGL environment available for GUI screenshot smoke test")
@pytest.mark.parametrize(
    "cli_args",
    [
        [str(DATA / "h2o_optfreq.out"), "--tab", "info"],
        [str(DATA / "h2o2_scan.out"), "--tab", "trajectory", "--frame", "3"],
        [str(DATA / "nh3_planar_freq.out"), "--tab", "vibrations", "--mode", "6"],
        [str(DATA / "benzene_optfreq.out"), "--tab", "spectra"],
        [str(DATA / "ch2o_tddft.out"), "--tab", "spectra"],
        ["--settings"],
    ],
)
def test_cli_screenshot_smoke(cli_args: list[str], tmp_path: Path):
    out_png = tmp_path / "shot.png"
    cmd = [sys.executable, "-m", "orcanvas", *cli_args, "--screenshot", str(out_png), "--size", "1200x800"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, f"CLI failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert out_png.is_file() and out_png.stat().st_size > 10_000


def test_tool_group_offers_this_platforms_native_mode(qtbot):
    import sys as _sys

    from orcanvas.gui.dialogs.settings import _ToolConfigGroup
    from orcanvas.runtime.tools import ToolConfig

    grp = _ToolConfigGroup("orca", "ORCA", "/home/user/orca/orca", ["Ubuntu"], is_orca=True)
    qtbot.addWidget(grp)
    modes = [grp.combo_mode.itemData(i) for i in range(grp.combo_mode.count())]
    label = grp.combo_mode.itemText(grp.combo_mode.findData("native"))
    if _sys.platform == "win32":
        assert modes == ["native", "wsl"] and "Windows" in label
        assert not grp.edit_env.isEnabled()          # native Windows has no environment line
    else:
        assert modes == ["native"] and ("Linux" in label or "macOS" in label)
        assert not grp.combo_distro.isVisibleTo(grp)
        assert grp.edit_env.isEnabled()
        grp.edit_path.setText("/opt/orca/orca")
        grp.edit_env.setText("source ~/env/orca.sh")
        cfg = grp.to_config()
        assert cfg == ToolConfig(mode="native", path="/opt/orca/orca", distro=cfg.distro,
                                 env_setup="source ~/env/orca.sh", mount_root=cfg.mount_root)
