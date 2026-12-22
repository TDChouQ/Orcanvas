"""Remove the VTK modules Orcanvas does not use from a built package.

Usage:  python packaging/slim_vtk.py <dist folder> [--dry-run]

``vtk_modules.txt`` lists the VTK modules that were loaded while the whole test suite ran (PyVista's own
imports included). Kept are these, the modules they import, and every shared library one of them needs
(read from the import tables of the files, so nothing is guessed). Everything else in ``vtkmodules`` and
``vtk.libs`` is removed. The package check that follows starts the program and renders a picture.
"""

from __future__ import annotations

import sys
from pathlib import Path

LIST = Path(__file__).with_name("vtk_modules.txt")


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


def plan(internal: Path) -> tuple[list[Path], list[Path]]:
    """(files to keep, files to remove) of the VTK part of the package."""
    mods = {p.name.split(".")[0]: p for p in (internal / "vtkmodules").glob("*.pyd")}
    libs = {p.name.lower(): p for p in (internal / "vtk.libs").glob("*.dll")}
    missing = wanted() - set(mods)
    if missing:
        raise SystemExit(f"slim_vtk: not in the package: {', '.join(sorted(missing))} "
                         "(VTK version changed? record vtk_modules.txt again)")
    keep: set[Path] = set()
    todo = [mods[m] for m in wanted()]
    # not extension modules of a class library, but needed to import any of them
    todo += [p for name, p in mods.items() if not name.startswith("vtk")]
    while todo:
        p = todo.pop()
        if p in keep:
            continue
        keep.add(p)
        todo += [libs[d] for d in _needs(p) if d in libs]
    everything = set(mods.values()) | set(libs.values())
    return sorted(keep), sorted(everything - keep)


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    keep, drop = plan(Path(argv[0]) / "_internal")
    size = sum(p.stat().st_size for p in drop) / 1e6
    print(f"slim_vtk: keeping {len(keep)} files ({sum(p.stat().st_size for p in keep) / 1e6:.0f} MB), "
          f"removing {len(drop)} ({size:.0f} MB)")
    if "--dry-run" not in argv:
        for p in drop:
            p.unlink()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
