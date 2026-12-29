# PyInstaller recipe for both platforms: one folder with two programs that share everything in _internal:
#   Orcanvas      the window (no console)
#   orcanvas-cli  the command line (docs/CLI.md)
# Used by build_windows.ps1 and build_linux.sh.
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

here = Path(SPECPATH)
windows = sys.platform == "win32"

a = Analysis(
    [str(here / "launcher.py"), str(here / "cli_launcher.py")],
    datas=collect_data_files("pyvista") + collect_data_files("matplotlib") + collect_data_files("orcanvas"),
    # What PyInstaller cannot see: Matplotlib loads the SVG writer by its file type, and RDKit's compiled
    # force-field helpers import the last two themselves
    hiddenimports=collect_submodules("vtkmodules") + ["pyvistaqt", "matplotlib.backends.backend_svg",
                                                      "rdkit.ForceField", "rdkit.ForceField.rdForceField"],
    runtime_hooks=[str(here / "shared_modules.py")],
    # Left out: ffmpeg (GPL; MP4 export uses an ffmpeg on PATH), Qt modules Orcanvas does not use,
    # Pillow's AVIF format (4 MB; no figure is saved in it), and tools of developers that some libraries can use.
    excludes=["tkinter", "mypy", "imageio_ffmpeg", "PIL._avif", "pygments", "pytest", "_pytest", "pkg_resources",
              "setuptools", "numpy.f2py", "sqlite3", "IPython", "rdkit.Chem.Draw"] + [
        f"PySide6.{m}" for m in (
            "QtQml", "QtQuick", "QtQuickWidgets", "QtPdf", "QtPdfWidgets", "QtVirtualKeyboard", "QtDataVisualization",
            "QtNetwork", "QtSvgWidgets", "QtWebEngineCore", "QtWebEngineWidgets", "Qt3DCore", "QtCharts", "QtMultimedia")],
)
pyz = PYZ(a.pure)
# the programs carry an empty archive and read the modules from _internal/modules.pyz (shared_modules.py)
empty = PYZ([], name=os.path.join(workpath, "empty.pyz"))
hooks = [s for s in a.scripts if s[0] not in ("launcher", "cli_launcher")]


def program(script, name, console):
    return EXE(empty, hooks + [s for s in a.scripts if s[0] == script], exclude_binaries=True, name=name,
               console=console, upx=False, icon=str(here / ("orcanvas.ico" if windows else "orcanvas.png")))


COLLECT(program("launcher", "Orcanvas", False), program("cli_launcher", "orcanvas-cli", True),
        a.binaries, a.datas, [("modules.pyz", pyz.name, "DATA")], name="Orcanvas", upx=False)
