# PyInstaller recipe for both platforms: one folder with two programs that share everything in _internal:
#   Orcanvas      the window (no console)
#   orcanvas-cli  the command line (docs/CLI.md)
# Used by build_windows.ps1 and build_linux.sh.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

here = Path(SPECPATH)
windows = sys.platform == "win32"

a = Analysis(
    [str(here / "launcher.py"), str(here / "cli_launcher.py")],
    datas=collect_data_files("pyvista") + collect_data_files("matplotlib") + collect_data_files("orcanvas"),
    hiddenimports=collect_submodules("vtkmodules") + ["pyvistaqt"],
    # Left out: ffmpeg (GPL; MP4 export uses an ffmpeg on PATH) and Qt modules Orcanvas does not use.
    excludes=["tkinter", "mypy", "imageio_ffmpeg"] + [
        f"PySide6.{m}" for m in (
            "QtQml", "QtQuick", "QtQuickWidgets", "QtPdf", "QtPdfWidgets", "QtVirtualKeyboard", "QtDataVisualization",
            "QtWebEngineCore", "QtWebEngineWidgets", "Qt3DCore", "QtCharts", "QtMultimedia")],
)
pyz = PYZ(a.pure)
hooks = [s for s in a.scripts if s[0] not in ("launcher", "cli_launcher")]


def program(script, name, console):
    return EXE(pyz, hooks + [s for s in a.scripts if s[0] == script], exclude_binaries=True, name=name,
               console=console, upx=False, icon=str(here / ("orcanvas.ico" if windows else "orcanvas.png")))


COLLECT(program("launcher", "Orcanvas", False), program("cli_launcher", "orcanvas-cli", True),
        a.binaries, a.datas, name="Orcanvas", upx=False)
