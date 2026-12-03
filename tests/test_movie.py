"""Animation export: GIF/MP4 writer, frame sources, and rendering through the 3-D view."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np
import pytest

from orcanvas.gui.movie import (
    GIF_MAX_FRAMES,
    MovieError,
    MovieWriter,
    auto_stride,
    draw_caption,
    mp4_available,
    trajectory_indices,
    vibration_frames,
)

DATA = Path(__file__).parent / "data" / "orca611"
needs_ffmpeg = pytest.mark.skipif(not mp4_available(), reason="no ffmpeg (pip install imageio-ffmpeg)")
needs_display = pytest.mark.skipif(
    sys.platform not in ("win32", "darwin") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="needs a display with OpenGL")


def _frames(n=12, h=61, w=91):
    out = []
    for k in range(n):
        a = np.full((h, w, 3), 255, np.uint8)
        x = 5 + 5 * k
        a[20:40, x:x + 10] = (200, 30, 30)          # a red "atom" moving right
        a[45:50, :] = (30, 30, 200)
        out.append(a)
    return out


def test_gif_writer(tmp_path):
    from PIL import Image

    w = MovieWriter(tmp_path / "a.gif", fps=10)
    for f in _frames():
        w.add(f)
    p = w.close()
    im = Image.open(p)
    assert im.n_frames == 12 and im.size == (91, 61) and im.info["duration"] == 100 and im.info["loop"] == 0
    im.seek(5)
    rgb = np.asarray(im.convert("RGB"))
    assert tuple(rgb[30, 32]) == (200, 30, 30) and tuple(rgb[30, 5]) == (255, 255, 255)
    assert not (tmp_path / "a.gif.part").exists()


@needs_ffmpeg
def test_mp4_writer_makes_sizes_even(tmp_path):
    import subprocess

    from orcanvas.gui.movie import ffmpeg_executable

    w = MovieWriter(tmp_path / "a.mp4", fps=12)
    for f in _frames(24):
        w.add(f)
    p = w.close()
    assert p.stat().st_size > 500
    info = subprocess.run([ffmpeg_executable(), "-hide_banner", "-i", str(p)], capture_output=True, text=True).stderr
    assert "h264" in info and "90x60" in info and "12 fps" in info


def test_writer_errors_and_abort(tmp_path):
    with pytest.raises(MovieError):
        MovieWriter(tmp_path / "a.avi", fps=10)
    w = MovieWriter(tmp_path / "b.gif", fps=10)
    w.add(_frames(1)[0])
    with pytest.raises(MovieError):
        w.add(np.zeros((10, 10, 3), np.uint8))                # smaller than the first frame
    w.abort()
    assert not list(tmp_path.glob("b.gif*"))
    with pytest.raises(MovieError):
        MovieWriter(tmp_path / "c.gif", fps=10).close()        # no frames
    w = MovieWriter(tmp_path / "d.gif", fps=10)
    w.count = GIF_MAX_FRAMES
    with pytest.raises(MovieError):
        w.add(_frames(1)[0])


def test_frame_sources():
    assert trajectory_indices(10, 0, 9, 4) == [0, 4, 8, 9]
    assert trajectory_indices(10, 2, 5, 1, bounce=True) == [2, 3, 4, 5, 4, 3]
    assert trajectory_indices(10, 7, 3, 1) == [7]                   # end before start
    assert trajectory_indices(0, 0, 0, 1) == []
    assert auto_stride(12000) == 40 and auto_stride(50) == 1
    eq = np.zeros((2, 3))
    mode = np.array([[0, 0, 1.0], [0, 0, -1.0]])
    fr = vibration_frames(eq, mode, 0.5, periods=2, per_period=8, caption="Mode 1")
    assert len(fr) == 16 and fr[0].caption == "Mode 1"
    assert np.allclose(fr[2].coords[0, 2], 0.5) and np.allclose(fr[8].coords, fr[0].coords)   # periodic


def test_caption_is_drawn():
    a = np.full((60, 200, 3), 255, np.uint8)
    b = draw_caption(a, "Mode 7: 1650.20 cm-1")
    assert b.shape == a.shape and (b != 255).any() and (b[:20] == 255).all()   # text sits at the bottom
    assert draw_caption(a, "") is a


# ---------------------------------------------------------------- through the 3-D view
@needs_display
def test_export_vibration_and_trajectory(qtbot, tmp_path):
    from PIL import Image

    from orcanvas.gui.dialogs.export_movie import ExportMovieDialog, MovieOptions
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    win = MainWindow(settings=Settings(), settings_path=tmp_path / "settings.json", restore_state=False)
    qtbot.addWidget(win)
    win.resize(800, 600)
    win.show()
    assert win.load_document(DATA / "hcn_optts_freq.out", show_error_dialog=False)
    vib = win.vibrations_panel
    vib.select_mode(vib._visible_mode_indices[0], start_animation=True)
    win.tabs.setCurrentWidget(vib)
    assert win._movie_kind() == "vibration"
    eq = vib.animation_source()[0]
    out = win.export_movie_dialog(options=MovieOptions(path=str(tmp_path / "ts.gif"), fps=20, scale=1,
                                                       background="white", captions=True, periods=1, per_period=10))
    im = Image.open(out)
    total = 0
    for k in range(im.n_frames):          # identical neighbours (sin 72° = sin 108°) are merged by Pillow
        im.seek(k)
        total += im.info["duration"]
    assert total == 10 * 50 and im.n_frames >= 8
    assert not vib._playing and np.allclose(win.viewer.current_coords, eq)   # back at the equilibrium

    # the dialog knows the frame count and refuses an oversized GIF
    dlg = ExportMovieDialog("trajectory", what="x", default_path=str(tmp_path / "t.gif"), n_frames=12000)
    qtbot.addWidget(dlg)
    assert dlg.spin_stride.value() == 40 and dlg.frame_count() == 301
    dlg.spin_stride.setValue(1)
    assert not dlg.buttons.button(dlg.buttons.StandardButton.Ok).isEnabled()

    assert win.load_document(DATA / "paths" / "hcn_irc.out", show_error_dialog=False)
    n = len(win._doc.frames)
    win.trajectory_panel.set_frame(3)
    camera = win.viewer.plotter.camera_position
    fmt = "mp4" if mp4_available() else "gif"
    out = win.export_movie_dialog("trajectory", options=MovieOptions(
        path=str(tmp_path / f"irc.{fmt}"), fps=10, scale=1, background="current", captions=True,
        start=0, end=n - 1, stride=1, bounce=True))
    assert out is not None and out.stat().st_size > 1000
    assert np.allclose(win.viewer.current_coords, win._doc.frames[3].molecule.coords)   # shown frame restored
    assert win.viewer.plotter.camera_position == camera                                # view restored
