"""Put the licence texts of everything in a PyInstaller package into <dist>/licenses/.

Usage (after PyInstaller, with the same Python environment):
    python packaging/collect_licenses.py <dist folder>
It copies, for each installed distribution whose modules are in the package, the licence files
that distribution ships (``License-File`` entries in its metadata, or LICENSE*/COPYING*/NOTICE*
files in its dist-info), adds Python's own licence and the full LGPL-3.0 / GPL-3.0 texts that
Qt's licence refers to, and writes licenses/INDEX.txt (name, version, files).
"""

from __future__ import annotations

import importlib.metadata as md
import shutil
import sys
import sysconfig
from pathlib import Path

HERE = Path(__file__).resolve().parent
#: always included (whatever the metadata says): name -> why
REQUIRED = ("PySide6", "shiboken6", "PySide6_Essentials", "PySide6_Addons", "vtk", "numpy", "matplotlib",
            "pyvista", "pyvistaqt", "pillow", "rdkit", "scooby", "pooch", "contourpy", "cycler",
            "fonttools", "kiwisolver", "pyparsing", "python-dateutil", "six", "packaging", "platformdirs",
            "requests", "certifi", "charset-normalizer", "idna", "urllib3", "QtPy", "typing_extensions")


def _licence_files(dist: md.Distribution) -> list[Path]:
    files = []
    for f in dist.files or []:
        name = Path(str(f)).name.upper()
        in_dist_info_licences = ".dist-info/licenses/" in str(f).replace("\\", "/").lower()
        if (name.startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE", "AUTHORS")) or in_dist_info_licences) \
                and not name.endswith((".PY", ".PYC")):
            p = Path(dist.locate_file(f))
            if p.is_file():
                files.append(p)
    return files


def main(dist_dir: str) -> int:
    dist = Path(dist_dir)
    internal = dist / "_internal"
    out = dist / "licenses"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    bundled = {p.name.lower() for p in internal.iterdir()} if internal.is_dir() else set()
    index = []
    seen = set()
    for d in md.distributions():
        name = d.metadata["Name"] or "?"
        key = name.lower().replace("-", "_")
        if key in seen:
            continue
        top = {str(f).split("/")[0].lower() for f in (d.files or [])}
        in_package = bool(top & bundled) or name in REQUIRED or key in {r.lower() for r in REQUIRED}
        if not in_package or name.lower() in ("pyinstaller", "pyinstaller-hooks-contrib", "pip", "setuptools",
                                               "pytest", "pytest-qt", "pluggy", "iniconfig", "altgraph", "pefile",
                                               "pywin32-ctypes", "orcanvas"):
            continue
        files = _licence_files(d)
        lic = d.metadata.get("License-Expression") or d.metadata.get("License") or ""
        lic = lic.splitlines()[0][:80] if lic else ""
        if not files and not lic:
            continue
        seen.add(key)
        target = out / f"{name}-{d.version}"
        target.mkdir()
        for k, f in enumerate(files):
            dest = target / f.name
            if dest.exists():                  # numpy ships several LICENSE.txt (its vendored parts)
                dest = target / f"{f.parent.name}-{k}-{f.name}"
            shutil.copy2(f, dest)
        if not files:
            # PySide6 / shiboken6 wheels carry no licence file: say what the metadata says and where the
            # full texts and the sources are (Qt and PySide6 are LGPL-3.0, dynamically linked)
            home = d.metadata.get("Home-page") or next((u.split(",", 1)[-1].strip() for u in
                                                        d.metadata.get_all("Project-URL") or []), "")
            (target / "LICENSE-NOTICE.txt").write_text(
                f"{name} {d.version} is distributed under: {lic}\n"
                "The full licence texts are ../LGPL-3.0.txt and ../GPL-3.0.txt.\n"
                + (f"Project and source code: {home}\n" if home else "")
                + "Qt source code: https://download.qt.io/official_releases/qt/\n"
                "PySide6 source code: https://code.qt.io/cgit/pyside/pyside-setup.git/\n",
                encoding="utf-8")
            files = [target / "LICENSE-NOTICE.txt"]
        index.append(f"{name} {d.version}\t{lic}\t" + ", ".join(f.name for f in files))
    # Python itself
    py_lic = Path(sysconfig.get_paths()["stdlib"]).parent / "LICENSE.txt"
    if not py_lic.is_file():
        py_lic = Path(sys.base_prefix) / "LICENSE.txt"
    if py_lic.is_file():
        (out / "Python").mkdir()
        shutil.copy2(py_lic, out / "Python" / "LICENSE.txt")
        index.append(f"Python {sys.version.split()[0]}\tPSF-2.0\tLICENSE.txt")
    # the full GNU texts Qt / PySide6 (LGPL-3.0) refer to
    for name in ("LGPL-3.0.txt", "GPL-3.0.txt"):
        src = HERE / "licenses" / name
        if src.is_file():
            shutil.copy2(src, out / name)
    (out / "INDEX.txt").write_text("\n".join(sorted(index, key=str.lower)) + "\n", encoding="utf-8")
    print(f"{len(index)} licence sets in {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
