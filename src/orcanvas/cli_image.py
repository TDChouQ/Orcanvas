"""Pictures for the command line (``orcanvas-cli image``): the program's own 3-D view, never shown on screen.

The window is built as usual but Qt is told not to show it, so nothing flashes up; the settings file is
read (ORCA installations, colours) and not written.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

VIEWS = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1), "-x": (-1, 0, 0), "-y": (0, -1, 0), "-z": (0, 0, -1)}
#: seconds to wait for orca_plot / orca_vpot
PLOT_TIMEOUT = 600.0


class ImageError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _pump(app, seconds: float) -> None:
    end = time.monotonic() + seconds
    while True:
        app.processEvents()
        if time.monotonic() >= end:
            return
        time.sleep(0.01)


def render(file: str | None, out: str | Path, *, smiles: str | None = None, frame: int | None = None,
           plot: str | None = None, mode: int | None = None, size: tuple[int, int] = (1600, 1200),
           background: str = "white", style: str | None = None, labels: str | None = None,
           view: str | None = None, window: bool = False, lang: str = "en",
           step: int | None = None) -> dict:
    """Draw ``file`` (or a SMILES structure) into ``out`` (.png, .tif) and describe the picture.

    ``window`` takes the whole program window with its panels instead of the bare 3-D view.
    """
    out = Path(out).absolute()
    if out.suffix.lower() not in ((".png",) if window else (".png", ".tif", ".tiff")):
        raise ImageError("unsupported_format", "pictures are written as .png" + ("" if window else " or .tif"))
    if (file is None) == (smiles is None):
        raise ImageError("usage", "give either a file or --smiles")
    if view is not None and view not in VIEWS:
        raise ImageError("usage", f"view must be one of {', '.join(VIEWS)}")
    w, h = size
    if not (160 <= w <= 8000 and 120 <= h <= 8000):
        raise ImageError("usage", "size must be between 160x120 and 8000x8000")

    from orcanvas.gui.paths import default_settings_path
    from orcanvas.runtime import software_gl
    from PySide6.QtCore import QCoreApplication, Qt
    from PySide6.QtWidgets import QApplication

    QCoreApplication.setOrganizationName("Orcanvas")
    QCoreApplication.setApplicationName("Orcanvas")
    if sys.platform == "win32":
        os.environ.setdefault("WSL_UTF8", "1")
    settings_path = default_settings_path()
    app = QApplication.instance()
    if app is None:
        if software_gl.requested(settings_path, False):
            software_gl.activate(settings_path.parent)
        app = QApplication([sys.argv[0] if sys.argv else "orcanvas-cli"])
        app.setStyle("Fusion")

    from orcanvas.gui.i18n import set_language
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.gui.viewer3d import DISPLAY_STYLES, LABEL_MODES
    from orcanvas.runtime.settings import Settings

    for value, known, what in ((style, DISPLAY_STYLES, "style"), (labels, LABEL_MODES, "labels")):
        if value is not None and value not in known:
            raise ImageError("usage", f"{what} must be one of {', '.join(known)}")
    set_language(lang)
    win = MainWindow(settings=Settings.load(settings_path), settings_path=settings_path, restore_state=False)
    try:
        return _draw(app, win, file, out, smiles, frame, plot, mode, (w, h), background, style, labels, view,
                     window, Qt, step)
    finally:
        win.close()
        _pump(app, 0.0)


def _draw(app, win, file, out, smiles, frame, plot, mode, size, background, style, labels, view, window, Qt,
          step=None) -> dict:
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    w, h = size
    # the bare view is drawn at half the size and magnified twice: smoother edges, readable labels
    scale = 1 if window else 2
    if window:
        win.resize(w, h)
        win.resizeDocks([win.dock], [max(460, int(w * 0.36))], Qt.Orientation.Horizontal)
    if file is not None:
        if not win.load_document(str(Path(file).absolute()), show_error_dialog=False, step=step):
            if step is not None:
                raise ImageError("bad_step", f"cannot open calculation {step} of {file}")
            raise ImageError("cannot_read", f"cannot open {file}")
    elif not win.new_from_smiles(smiles, show_errors=False):
        raise ImageError("bad_smiles", f"no structure from SMILES {smiles!r} (is RDKit installed?)")
    doc = win.document
    if doc is None or doc.molecule is None:
        raise ImageError("no_structure", "the file holds no structure to draw")
    if style is not None:
        win._set_style(style)
    if labels is not None:
        win._set_label_mode(labels)
    if frame is not None:
        n = len(doc.frames)
        k = frame + n if frame < 0 else frame
        if not 0 <= k < n:
            raise ImageError("bad_frame", f"frame {frame} is not in the file ({n} frames)")
        win.select_tab_by_name("trajectory")
        win.trajectory_panel.set_frame(k)
        frame = k
    if mode is not None:
        if doc.vibrations is None:
            raise ImageError("no_vibrations", "the file holds no vibrations")
        win.select_tab_by_name("vibrations")
        if not win.vibrations_panel.select_mode(mode, start_animation=False, show_arrows=True):
            raise ImageError("bad_mode", f"mode {mode} is not in the file")
    if not window:
        for bar in (win.menuBar(), win.statusBar(), win.dock):
            bar.hide()
        from PySide6.QtWidgets import QToolBar

        for bar in win.findChildren(QToolBar):
            bar.hide()
        # Windows below the minimum size of the program window are not possible: draw larger, then reduce
        ratio = win.devicePixelRatioF() or 1.0
        win.setMinimumSize(1, 1)
        win.resize(max(400, round(w / scale / ratio)), max(300, round(h / scale / ratio)))
    win.show()
    _pump(app, 0.3)
    viewer = win.viewer
    if plot is not None:
        panel = win.orbitals_panel
        win.select_tab_by_name("orbitals")
        if not panel.plot_named(plot):
            raise ImageError("cannot_plot", panel.lbl_orb_status.text() or f"{plot} cannot be drawn from this file")
        end = time.monotonic() + PLOT_TIMEOUT
        while panel.busy and time.monotonic() < end:
            _pump(app, 0.05)
        if panel.busy or not panel.has_surface:
            raise ImageError("cannot_plot", panel.lbl_orb_status.text() or f"{plot} was not drawn")
        _pump(app, 0.2)
    viewer.reset_view(include_surfaces=plot is not None or doc.cube is not None)
    if view is not None:
        v = VIEWS[view]
        viewer.plotter.view_vector(v, viewup=(0, 0, 1) if v[2] == 0 else (0, 1, 0))
    _pump(app, 0.2)
    if window:
        viewer.plotter.render()
        _pump(app, 0.1)
        pm = win.grab_composited_pixmap()
        if pm.isNull() or not pm.save(str(out), "PNG"):
            raise ImageError("cannot_write", f"cannot write {out}")
        got = (pm.width(), pm.height())
    else:
        try:
            got = viewer.export_image(out, scale=scale, background=background, crop=False)
        except (OSError, ValueError, RuntimeError) as exc:
            raise ImageError("cannot_write", str(exc)) from exc
        if got != (w, h) and viewer._colorbar_spec is None:
            from PIL import Image

            with Image.open(out) as im:
                im.load()
                dpi = im.info.get("dpi", (300, 300))
                k = min(im.width / w, im.height / h)      # same shape as asked for: cut evenly, then reduce
                cw, ch = round(w * k), round(h * k)
                left, top = (im.width - cw) // 2, (im.height - ch) // 2
                im = im.crop((left, top, left + cw, top + ch)).resize((w, h), Image.LANCZOS)
            im.save(out, dpi=dpi)
            got = (w, h)
    data = {"files": [str(out)], "width": got[0], "height": got[1], "natoms": doc.molecule.natoms}
    for key, value in (("frame", frame), ("mode", mode), ("plot", plot)):
        if value is not None:
            data[key] = value
    if plot is not None:
        data["surface"] = win.orbitals_panel.lbl_source.text()
        data["isovalue"] = win.orbitals_panel.spin_iso.value()
    return data
