"""Where the settings and log files are (Qt only: importable before VTK and the main window)."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QStandardPaths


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
