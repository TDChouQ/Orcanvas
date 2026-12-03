"""Publication image export: 3-D view (PNG/TIFF, white/transparent, DPI) and plots."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

DATA = Path(__file__).parent / "data" / "orca611"


def _win(qtbot):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    win = MainWindow(settings=Settings(), settings_path=Path("unused.json"), restore_state=False)
    qtbot.addWidget(win)
    win.resize(900, 700)
    win.show()
    return win


@pytest.mark.parametrize("name, background, mode", [("a.png", "white", "RGB"), ("b.png", "transparent", "RGBA"),
                                                    ("c.tif", "white", "RGB"), ("d.tif", "transparent", "RGBA")])
def test_3d_export_formats_and_backgrounds(qtbot, tmp_path, name, background, mode):
    win = _win(qtbot)
    win.load_document(DATA / "h2o_homo.mo4a.cube", show_error_dialog=False)
    try:
        win.viewer.plotter.screenshot(return_img=True)
    except Exception as exc:  # no OpenGL (headless CI container)
        pytest.skip(f"no render window: {exc}")
    w0, h0 = win.viewer.plotter.window_size
    out = tmp_path / name
    size = win.viewer.export_image(out, scale=2, background=background, dpi=600, crop=False)
    img = Image.open(out)
    assert img.mode == mode and img.size == size == (2 * w0, 2 * h0)
    assert round(img.info["dpi"][0]) == 600
    corner = img.getpixel((2, 2))
    if background == "white":
        assert corner[:3] == (255, 255, 255)
    else:
        assert corner[3] == 0
    if name.endswith(".tif"):
        assert img.info.get("compression") == "tiff_lzw"
    cropped = win.viewer.export_image(tmp_path / f"crop_{name}", scale=2, background=background, dpi=600)
    assert cropped[0] < size[0] and cropped[1] <= size[1]
    # the window keeps its own background and axes afterwards
    assert win.viewer._background_color.lower() != "white"


def test_3d_export_rejects_other_formats(qtbot, tmp_path):
    win = _win(qtbot)
    win.load_document(DATA / "h2o_homo.mo4a.cube", show_error_dialog=False)
    with pytest.raises(ValueError):
        win.viewer.export_image(tmp_path / "x.jpg")


@pytest.mark.parametrize("flt, suffix, transparent", [("PNG 白底 (*.png)", ".png", False),
                                                      ("TIFF 透明 (*.tif)", ".tif", True),
                                                      ("SVG 矢量图 (*.svg)", ".svg", False)])
def test_plot_export(tmp_path, flt, suffix, transparent):
    from matplotlib.figure import Figure

    from orcanvas.gui.panels.spectrum import export_figure

    fig = Figure()
    fig.add_subplot(111).plot([0, 1], [0, 1])
    out = export_figure(fig, tmp_path / "plot", flt)
    assert out.suffix == suffix and out.is_file()
    if suffix != ".svg":
        img = Image.open(out)
        assert round(img.info["dpi"][0]) == 600
        corner = img.convert("RGBA").getpixel((1, 1))
        assert (corner[3] == 0) if transparent else (corner == (255, 255, 255, 255))


def test_export_dialog_remembers_choices(qtbot, tmp_path):
    from orcanvas.gui.dialogs.export_image import ExportImageDialog

    dlg = ExportImageDialog(default_path=str(tmp_path / "m.png"), view_size=(800, 600))
    qtbot.addWidget(dlg)
    dlg.combo_format.setCurrentIndex(dlg.combo_format.findData("tiff"))
    assert dlg.output_path.endswith(".tif")
    dlg.combo_background.setCurrentIndex(dlg.combo_background.findData("transparent"))
    dlg.spin_scale.setValue(4)
    assert "3200 × 2400" in dlg.lbl_size.text()
    dlg._accept()
    again = ExportImageDialog(default_path=str(tmp_path / "n.png"), view_size=(800, 600))
    qtbot.addWidget(again)
    assert again.background == "transparent" and again.scale == 4 and again.output_path.endswith(".tif")


def test_esp_export_gets_a_matplotlib_colour_bar(qtbot, tmp_path):
    import numpy as np

    from orcanvas.gui.isosurface import isosurface
    from orcanvas.io.cube import read_cube

    win = _win(qtbot)
    win.load_document(DATA / "h2o_homo.mo4a.cube", show_error_dialog=False)
    try:
        win.viewer.plotter.screenshot(return_img=True)
    except Exception as exc:
        pytest.skip(f"no render window: {exc}")
    mesh = isosurface(read_cube(DATA / "h2o_homo.mo4a.cube"), 0.05)
    mesh.point_data["esp"] = mesh.points[:, 0]
    style = {"scalars": "esp", "clim": (-1.0, 1.0), "cmap": "RdBu", "title": "ESP (kcal/mol)"}
    win.viewer.set_surfaces([("esp", mesh, style, 1.0)])
    plain = tmp_path / "plain.png"
    win.viewer.export_image(plain, scale=1, crop=False)
    w_scene = win.viewer.plotter.window_size[0]
    assert Image.open(plain).size[0] > w_scene          # colour bar appended on the right
    assert all(a.GetVisibility() for a in win.viewer.plotter.scalar_bars.values())  # restored on screen
    win.viewer.clear_surfaces()
    win.viewer.export_image(plain, scale=1, crop=False)
    assert Image.open(plain).size[0] == w_scene
