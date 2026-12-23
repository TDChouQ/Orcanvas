"""``orcanvas-cli image``: the 3-D view without a window on screen."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from orcanvas.cli_image import ImageError, render

DATA = Path(__file__).parent / "data"
BENZENE = DATA / "orca611" / "benzene_optfreq.out"


@pytest.fixture(autouse=True)
def _own_settings(monkeypatch, tmp_path, qtbot):
    monkeypatch.setenv("ORCANVAS_CONFIG_DIR", str(tmp_path / "cfg"))


def _render(*args, **kw):
    try:
        return render(*args, **kw)
    except ImageError as exc:
        if exc.code == "cannot_write":       # no OpenGL (headless CI container)
            pytest.skip(f"no render window: {exc}")
        raise


def test_picture_has_the_size_asked_for_and_shows_the_molecule(tmp_path):
    out = tmp_path / "b.png"
    data = _render(str(BENZENE), out, size=(700, 500))
    assert data["files"] == [str(out)] and (data["width"], data["height"]) == (700, 500) and data["natoms"] == 12
    img = np.asarray(Image.open(out).convert("RGB"))
    assert img.shape == (500, 700, 3) and tuple(img[2, 2]) == (255, 255, 255)
    dark = (img.min(axis=2) < 120).mean()
    assert 0.02 < dark < 0.6


def test_nothing_is_shown_and_no_settings_are_written(tmp_path, monkeypatch):
    from orcanvas.gui import main_window
    from PySide6.QtCore import Qt

    seen = []
    show = main_window.MainWindow.show
    monkeypatch.setattr(main_window.MainWindow, "show", lambda self: (
        seen.append(self.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)), show(self)))
    _render(str(BENZENE), tmp_path / "b.png", size=(400, 300))
    assert seen == [True]
    assert not (tmp_path / "cfg" / "settings.json").exists()


def test_orbital_and_mode(tmp_path):
    data = _render(str(DATA / "formats" / "h2o.molden"), tmp_path / "o.png", plot="homo", size=(400, 400), view="x")
    assert data["plot"] == "homo" and data["isovalue"] > 0
    plain = tmp_path / "plain.png"
    arrows = tmp_path / "arrows.png"
    _render(str(BENZENE), plain, size=(400, 300))
    _render(str(BENZENE), arrows, size=(400, 300), mode=10)
    assert (np.asarray(Image.open(plain).convert("RGB")) != np.asarray(Image.open(arrows).convert("RGB"))).any()


@pytest.mark.parametrize("kw, code", [
    ({"mode": 999}, "bad_mode"), ({"frame": 999}, "bad_frame"), ({"style": "nonsense"}, "usage"),
    ({"view": "w"}, "usage"), ({"size": (10, 10)}, "usage"), ({"smiles": "C"}, "usage")])
def test_wrong_requests(tmp_path, kw, code):
    with pytest.raises(ImageError) as err:
        render(str(BENZENE), tmp_path / "x.png", **kw)
    assert err.value.code == code and not (tmp_path / "x.png").exists()


def test_unreadable_file(tmp_path):
    bad = tmp_path / "notes.txt"
    bad.write_text("nothing here", encoding="utf-8")
    with pytest.raises(ImageError) as err:
        render(str(bad), tmp_path / "x.png")
    assert err.value.code == "cannot_read"


def test_view_with_a_coloured_surface(qtbot, monkeypatch):
    """An ESP surface adds a colour bar whose title has no bounds in the scene."""
    from vtkmodules.vtkRenderingCore import vtkTextActor

    from orcanvas.gui.viewer3d import Viewer3D
    from orcanvas.io.registry import load_file

    title = vtkTextActor()
    assert title.GetBounds() is None
    viewer = Viewer3D()
    qtbot.addWidget(viewer)
    viewer.set_molecule(load_file(BENZENE).molecule)
    viewer.plotter.add_actor(title, name="bar_title")
    monkeypatch.setattr(viewer, "_surface_names", ["bar_title"])
    viewer.reset_view(include_surfaces=True)
    viewer.close_plotter()
