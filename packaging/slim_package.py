"""Remove from a built package what Orcanvas does not use.

Usage:  python packaging/slim_package.py <dist folder> [--dry-run]

* VTK is half of the package. ``vtk_modules.txt`` lists the VTK modules that were loaded while the whole test
  suite ran (PyVista's own imports included). Kept are these, the modules they import, and every shared library
  one of them needs (read from the import tables of the files, so nothing is guessed).
* RDKit comes with all its libraries; kept are those the collected extension modules need, found the same way.
* Qt plug-ins and libraries for things Orcanvas does not do, sample files of Matplotlib and PyVista.
* Copies of the C runtime that is part of Windows 10 and later (PySide6 does not run on anything older).

The package check that follows starts the program, builds a molecule and renders pictures.
"""

from __future__ import annotations

import sys
from pathlib import Path

LIST = Path(__file__).with_name("vtk_modules.txt")

#: glob patterns below ``_internal``: files that nothing in Orcanvas loads
UNUSED = (
    "PySide6/Qt6Pdf*", "PySide6/Qt6Quick*", "PySide6/Qt6Qml*", "PySide6/Qt6VirtualKeyboard*",
    "PySide6/Qt6DataVisualization*", "PySide6/Qt6WebEngine*", "PySide6/qml/**/*", "PySide6/translations/**/*",
    # network: Orcanvas uses Python for it. (QtSvg stays: Matplotlib's Qt canvas imports it.)
    "PySide6/Qt6Network*", "PySide6/QtNetwork*", "PySide6/Qt6SvgWidgets*", "PySide6/QtSvgWidgets*",
    "PySide6/plugins/tls/*", "PySide6/plugins/networkinformation/*", "PySide6/plugins/generic/*",
    "PySide6/plugins/platforminputcontexts/*", "PySide6/plugins/iconengines/*",
    "PySide6/plugins/platforms/qdirect2d*", "PySide6/plugins/platforms/qminimal*",
    "PySide6/plugins/imageformats/q[!ij]*", "PySide6/plugins/imageformats/qicns*",       # .ico and .jpg stay
    "matplotlib/mpl-data/sample_data/**/*", "matplotlib/mpl-data/fonts/afm/*",
    "matplotlib/mpl-data/fonts/pdfcorefonts/*", "matplotlib/backends/web_backend/**/*",
    "pyvista/examples/*.*",
)
#: Windows only: parts of Windows 10 and later
SYSTEM = ("api-ms-win-*.dll", "ucrtbase.dll")


def wanted() -> set[str]:
    return {ln.strip() for ln in LIST.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")}


def _needs(path: Path) -> list[str]:
    """File names of the libraries a DLL / extension module is linked to, delay-loaded ones included."""
    import pefile

    pe = pefile.PE(str(path), fast_load=True)
    pe.parse_data_directories([pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                               pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
    out = [e.dll.decode().lower() for attr in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT")
           for e in getattr(pe, attr, [])]
    pe.close()
    return out


def _closure(roots: list[Path], libs: dict[str, Path]) -> set[Path]:
    """``roots`` and every library of ``libs`` that they need, directly or through another one."""
    keep: set[Path] = set()
    todo = list(roots)
    while todo:
        p = todo.pop()
        if p not in keep:
            keep.add(p)
            todo += [libs[d] for d in _needs(p) if d in libs]
    return keep


def _dlls(folder: Path) -> dict[str, Path]:
    return {p.name.lower(): p for p in folder.glob("*.dll")}


def plan_vtk(internal: Path) -> tuple[set[Path], set[Path]]:
    """(files to keep, files to remove) of the VTK part of the package."""
    mods = {p.name.split(".")[0]: p for p in (internal / "vtkmodules").glob("*.pyd")}
    libs = _dlls(internal / "vtk.libs")
    missing = wanted() - set(mods)
    if missing:
        raise SystemExit(f"slim_package: not in the package: {', '.join(sorted(missing))} "
                         "(VTK version changed? record vtk_modules.txt again)")
    # modules without "vtk" in the name are no class library, but needed to import any of them
    keep = _closure([mods[m] for m in wanted()] + [p for n, p in mods.items() if not n.startswith("vtk")], libs)
    return keep, (set(mods.values()) | set(libs.values())) - keep


def plan_rdkit(internal: Path) -> tuple[set[Path], set[Path]]:
    libs = _dlls(internal / "rdkit.libs")
    keep = _closure(list((internal / "rdkit").rglob("*.pyd")), libs)
    return keep, set(libs.values()) - keep


def plan_unused(internal: Path) -> set[Path]:
    patterns = UNUSED + (SYSTEM if sys.platform == "win32" else ())
    return {p for pattern in patterns for p in internal.glob(pattern) if p.is_file()}


def _mb(files) -> str:
    return f"{sum(p.stat().st_size for p in files) / 1e6:.0f} MB"


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    internal = Path(argv[0]) / "_internal"
    remove: set[Path] = set()
    for name, plan in (("VTK", plan_vtk), ("RDKit", plan_rdkit)):
        keep, drop = plan(internal)
        print(f"slim_package: {name}: keeping {len(keep)} files ({_mb(keep)}), removing {len(drop)} ({_mb(drop)})")
        remove |= drop
    unused = plan_unused(internal)
    print(f"slim_package: not used: removing {len(unused)} files ({_mb(unused)})")
    remove |= unused
    if "--dry-run" not in argv:
        for p in remove:
            p.unlink()
        for d in sorted((d for d in internal.rglob("*") if d.is_dir()), key=lambda d: -len(d.parts)):
            if not any(d.iterdir()):
                d.rmdir()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
