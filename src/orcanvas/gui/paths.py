"""Where the settings and log files are (Qt only: importable before VTK and the main window)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QStandardPaths


def default_settings_path() -> Path:
    """Return ``<AppConfigLocation>/settings.json``."""
    loc = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppConfigLocation)
    base = Path(loc) if loc else (Path.home() / ".config" / "Orcanvas")
    return base / "settings.json"


def default_log_path() -> Path:
    """Return ``<AppDataLocation>/orcanvas.log``."""
    loc = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
    base = Path(loc) if loc else (Path.home() / ".local" / "share" / "Orcanvas")
    return base / "orcanvas.log"
