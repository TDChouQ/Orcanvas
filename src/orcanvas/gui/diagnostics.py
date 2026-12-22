"""What a problem report needs to know about the computer, and whether the 3-D view really draws.

``environment_text`` lists versions, graphics card and screens; ``scrub`` takes personal folder and
user names out of a text before it goes into a report; ``view_problem`` compares what the 3-D view
shows with what it should show (a graphics driver without a working OpenGL 3.2 leaves it black).
"""

from __future__ import annotations

from collections import deque
import getpass
import logging
from pathlib import Path
import platform
import re
import sys

import numpy as np
from PySide6.QtGui import QColor, QGuiApplication, QImage

from orcanvas import __version__
from orcanvas.runtime import software_gl

logger = logging.getLogger("orcanvas")

#: the oldest OpenGL VTK can draw with
MIN_OPENGL = (3, 2)
#: warnings and errors VTK printed (the first ones say most; a broken driver repeats them per frame)
_vtk_messages: deque[str] = deque(maxlen=12)
_vtk_observed = False


# ---------------------------------------------------------------------- VTK messages
def capture_vtk_messages() -> None:
    """Keep VTK's first warnings and errors for the report and write them to the log.

    Without this the packaged program (no console) loses them, or VTK opens its own message window."""
    global _vtk_observed
    if _vtk_observed:
        return
    from vtkmodules.vtkCommonCore import VTK_STRING, vtkOutputWindow

    def keep(_obj, _event, text="") -> None:
        if len(_vtk_messages) < (_vtk_messages.maxlen or 0):
            line = " ".join(str(text).split())[:600]
            _vtk_messages.append(line)
            logger.warning("VTK: %s", line)

    keep.CallDataType = VTK_STRING
    win = vtkOutputWindow.GetInstance()
    win.AddObserver("ErrorEvent", keep)
    win.AddObserver("WarningEvent", keep)
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        win.SetDisplayModeToNever()
    _vtk_observed = True


# ---------------------------------------------------------------------- environment
def gl_info(render_window) -> dict[str, str]:
    """``vendor`` / ``renderer`` / ``version`` of the OpenGL the 3-D view draws with ({} if none)."""
    if render_window is None:
        return {}
    try:
        text = render_window.ReportCapabilities() or ""
    except Exception:  # noqa: BLE001 - no context
        return {}
    out = {}
    for key in ("vendor", "renderer", "version"):
        m = re.search(rf"OpenGL {key} string:\s*(.+)", text)
        if m:
            out[key] = m.group(1).strip()
    return out


def gl_version(info: dict[str, str]) -> tuple[int, int] | None:
    m = re.match(r"(?:OpenGL ES )?(\d+)\.(\d+)", info.get("version", ""))
    return (int(m.group(1)), int(m.group(2))) if m else None


def _remote_session() -> bool:
    if sys.platform != "win32":
        return False
    import ctypes

    return bool(ctypes.windll.user32.GetSystemMetrics(0x1000))      # SM_REMOTESESSION


def environment_text(render_window=None) -> str:
    """Versions, graphics and screens, one per line (English: it goes into a GitHub issue)."""
    import PySide6
    from vtkmodules.vtkCommonCore import vtkVersion

    kind = "package" if getattr(sys, "frozen", False) else "source"
    lines = [
        f"Orcanvas {__version__} ({kind})",
        f"System: {platform.platform()}",
        f"Python {platform.python_version()}, PySide6 {PySide6.__version__}, VTK {vtkVersion.GetVTKVersion()}",
    ]
    info = gl_info(render_window)
    if info:
        lines.append(f"Graphics: {info.get('renderer', '?')} ({info.get('vendor', '?')})")
        lines.append(f"OpenGL: {info.get('version', '?')}")
    else:
        lines.append("Graphics: no OpenGL information")
    soft = "on" if software_gl.is_active() else "off"
    if software_gl.last_error():
        soft += f" (could not be switched on: {software_gl.last_error()})"
    lines.append(f"Software rendering: {soft}")
    if _remote_session():
        lines.append("Remote desktop session: yes")
    for i, scr in enumerate(QGuiApplication.screens()):
        g = scr.geometry()
        lines.append(f"Screen {i + 1}: {g.width()}x{g.height()}, scale {scr.devicePixelRatio():g}")
    if _vtk_messages:
        lines.append("VTK messages:")
        lines += [f"  {m}" for m in _vtk_messages]
    return scrub("\n".join(lines))


# ---------------------------------------------------------------------- personal data
_PATH = re.compile(r"""(?:(?<![A-Za-z])[A-Za-z]:[\\/]|\\\\[^\\/\s"'<>|]+[\\/]|(?<![\w.:/\\])/(?=[\w.~-]+/))[^"'<>|\r\n:*?]*""")


def _short_path(m: re.Match[str]) -> str:
    text = m.group(0)
    parts = [p for p in re.split(r"[\\/]+", text) if p]
    for marker in ("orcanvas", "site-packages", "_internal", "Lib", "lib"):
        if marker in parts[:-1]:
            i = len(parts) - 1 - parts[::-1].index(marker)
            return "…/" + "/".join(parts[i:])
    return "…/" + parts[-1] if parts else text


def scrub(text: str) -> str:
    """``text`` without folder names (only file names and paths inside the program stay) and
    without the user's login name."""
    text = _PATH.sub(_short_path, text)
    try:
        names = {getpass.getuser(), Path.home().name}
    except Exception:  # noqa: BLE001 - no login name in this environment
        names = set()
    for name in names:
        if len(name) >= 3:
            text = re.sub(rf"(?<![\w]){re.escape(name)}(?![\w])", "<user>", text)
    return text


# ---------------------------------------------------------------------- is the view drawn?
def _rgb(img: QImage) -> np.ndarray:
    img = img.convertToFormat(QImage.Format.Format_RGB888)
    w, h = img.width(), img.height()
    a = np.frombuffer(img.constBits(), np.uint8, img.sizeInBytes()).reshape(h, img.bytesPerLine())
    return a[:, : 3 * w].reshape(h, w, 3).astype(int)


def image_problem(img: QImage, background: str, has_molecule: bool) -> str:
    """"background" (another colour than asked for), "empty" (a molecule is loaded but nothing of it is
    drawn) or "" when the picture looks right.

    The lower left corner, where the axes are, does not count."""
    if img.isNull() or img.width() < 60 or img.height() < 60:
        return ""
    a = _rgb(img)
    h, w = a.shape[:2]
    c = QColor(background)
    want = np.array([c.red(), c.green(), c.blue()])
    corners = [a[4:12, 4:12], a[4:12, w - 12: w - 4], a[h - 12: h - 4, w - 12: w - 4]]
    if all(np.abs(np.median(k.reshape(-1, 3), axis=0) - want).max() > 40 for k in corners):
        return "background"
    if has_molecule:
        differs = np.abs(a - want).max(axis=2) > 12
        differs[h - max(h // 4, 30):, : max(w // 4, 30)] = False
        if differs.mean() < 1e-4:
            return "empty"
    return ""


def view_problem(viewer) -> str:
    """"version" (OpenGL too old), "background" / "empty" (see :func:`image_problem`) or ""."""
    ver = gl_version(gl_info(viewer.plotter.render_window))
    if ver is not None and ver < MIN_OPENGL:
        return "version"
    widget = viewer.plotter.interactor
    grab = getattr(widget, "grabFramebuffer", None)     # what Qt puts on the screen
    if grab is None or not widget.isVisible():
        return ""
    mol = viewer.molecule
    return image_problem(grab(), viewer.background_color, mol is not None and mol.natoms > 0)
