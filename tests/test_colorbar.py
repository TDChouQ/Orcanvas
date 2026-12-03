"""ESP colour bar: settings, units, ranges, stand-alone export, attaching to images."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from orcanvas.gui.colorbar import ColorbarSpec, attach_colorbar, render_colorbar, save_colorbar


def test_spec_units_and_title():
    s = ColorbarSpec(unit="kj", title="ESP")
    assert s.factor == pytest.approx(4.184) and s.full_title == "ESP (kJ/mol)"
    assert ColorbarSpec(unit="au").factor == pytest.approx(1 / 627.5095)
    assert ColorbarSpec(cmap_key="rainbow").cmap == "jet_r"


@pytest.mark.parametrize("name, transparent", [("cb.png", False), ("cb.tif", True), ("cb.svg", False)])
def test_save_colorbar(tmp_path, name, transparent):
    out = save_colorbar(tmp_path / name, ColorbarSpec(vmin=-40, vmax=40), length_cm=5, dpi=600,
                        transparent=transparent)
    assert out.is_file()
    if out.suffix == ".svg":
        assert "ESP" in out.read_text(encoding="utf-8")
        return
    img = Image.open(out)
    assert round(img.info["dpi"][0]) == 600
    assert img.size[1] > 5 / 2.54 * 600 * 0.6       # roughly 5 cm tall
    corner = img.convert("RGBA").getpixel((0, 0))
    assert (corner[3] == 0) if transparent else corner == (255, 255, 255, 255)


def test_attach_vertical_and_horizontal():
    img = np.full((600, 800, 3), 255, np.uint8)
    v = attach_colorbar(img, ColorbarSpec(), 300, False)
    assert v.shape[0] == 600 and v.shape[1] > 800
    h = attach_colorbar(img, ColorbarSpec(orientation="horizontal"), 300, False)
    assert h.shape[1] == 800 and h.shape[0] > 600
    t = attach_colorbar(np.zeros((600, 800, 4), np.uint8), ColorbarSpec(), 300, True)
    assert t.shape[2] == 4 and t[0, -1, 3] == 0
    assert render_colorbar(ColorbarSpec(n_ticks=3, decimals=2), 500, 300).shape[0] == 500


def test_controls_symmetric_auto_and_units(qtbot):
    from orcanvas.gui.panels.colorbar_controls import ColorbarControls, _nice

    assert [_nice(x) for x in (0.7, 1.3, 2.2, 3.7, 47, 120)] == pytest.approx([0.8, 1.5, 2.5, 4.0, 50.0, 120.0])
    w = ColorbarControls()
    qtbot.addWidget(w)
    seen = []
    w.changed.connect(lambda: seen.append(1))
    w.set_values(np.linspace(-37.0, 52.0, 200))
    assert (w.spin_min.value(), w.spin_max.value()) == (-60.0, 60.0)
    w.spin_min.setValue(-20.0)
    assert w.spin_max.value() == 20.0
    w.combo_unit.setCurrentIndex(w.combo_unit.findData("kj"))     # ±20 kcal/mol = ±83.7 kJ/mol → ±100
    assert (w.spin_min.value(), w.spin_max.value()) == (-100.0, 100.0)
    w.chk_sym.setChecked(False)
    w.spin_max.setValue(35.0)
    assert w.spin_min.value() == -100.0
    w.combo_unit.setCurrentIndex(w.combo_unit.findData("kcal"))   # not symmetric: exact conversion
    assert w.spin_max.value() == pytest.approx(35.0 / 4.184, abs=1e-3)
    assert w.spec().unit == "kcal" and seen


def test_hidden_colour_bar_on_screen(qtbot, tmp_path):
    from pathlib import Path

    from orcanvas.gui.isosurface import isosurface
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.io.cube import read_cube
    from orcanvas.runtime.settings import Settings

    data = Path(__file__).parent / "data" / "orca611" / "h2o_homo.mo4a.cube"
    win = MainWindow(settings=Settings(), settings_path=Path("unused.json"), restore_state=False)
    qtbot.addWidget(win)
    win.load_document(data, show_error_dialog=False)
    mesh = isosurface(read_cube(data), 0.05)
    mesh.point_data["esp_show"] = mesh.points[:, 0]
    spec = ColorbarSpec(vmin=-1, vmax=1, show=False)
    win.viewer.set_surfaces([("esp", mesh, {"scalars": "esp_show", "clim": (-1, 1), "cmap": spec.cmap,
                                            "title": spec.full_title, "colorbar": spec}, 1.0)])
    assert len(win.viewer.plotter.scalar_bars) == 0
    assert win.viewer._surface_names == ["surface_esp"]
    spec2 = spec.copy(show=True)
    win.viewer.set_surfaces([("esp", mesh, {"scalars": "esp_show", "clim": (-1, 1), "cmap": spec2.cmap,
                                            "title": spec2.full_title, "colorbar": spec2}, 1.0)])
    assert len(win.viewer.plotter.scalar_bars) == 1
