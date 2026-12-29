"""Where the settings and log files are (Qt only: importable before VTK and the main window)."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
import sys

from PySide6.QtCore import QCoreApplication, QStandardPaths


def name_program() -> None:
    """The settings folder is named after these: without them Qt looks one level too high."""
    QCoreApplication.setOrganizationName("Orcanvas")
    QCoreApplication.setApplicationName("Orcanvas")


def default_settings_path() -> Path:
    """``<AppConfigLocation>/settings.json``, or in the folder ``ORCANVAS_CONFIG_DIR`` names."""
    if folder := os.environ.get("ORCANVAS_CONFIG_DIR", "").strip():
        return Path(folder).absolute() / "settings.json"
    loc = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppConfigLocation)
    base = Path(loc) if loc else (Path.home() / ".config" / "Orcanvas")
    return base / "settings.json"


def default_log_path() -> Path:
    """``<AppDataLocation>/orcanvas.log``, or in the folder ``ORCANVAS_CONFIG_DIR`` names."""
    if folder := os.environ.get("ORCANVAS_CONFIG_DIR", "").strip():
        return Path(folder).absolute() / "orcanvas.log"
    loc = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
    base = Path(loc) if loc else (Path.home() / ".local" / "share" / "Orcanvas")
    return base / "orcanvas.log"


def keep_matplotlib_cache() -> None:
    """Packaged program: keep Matplotlib's list of the installed fonts next to the settings.

    PyInstaller gives Matplotlib a new empty folder at every start, so the list would be made again each
    time (more than a second). To be called before Matplotlib is imported.
    """
    if not getattr(sys, "frozen", False):
        return
    folder = default_settings_path().parent / "matplotlib"
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    made = os.environ.get("MPLCONFIGDIR", "")
    os.environ["MPLCONFIGDIR"] = str(folder)
    if made and Path(made) != folder:
        with contextlib.suppress(OSError):      # only an empty folder; it would stay when the program is ended early
            Path(made).rmdir()
