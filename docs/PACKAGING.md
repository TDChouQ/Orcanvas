# Packaging

## Windows (folder package)

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1 -Out ..\Orcanvas_build
```

PyInstaller 6.22 in the project `.venv`, recipe `packaging/orcanvas.spec` (since 0.8.1). Result: in
`<Out>\dist\Orcanvas\` the window program `Orcanvas.exe`, the command line `orcanvas-cli.exe` (a console program,
[CLI.md](CLI.md)) and the `_internal` folder both use.

First trial (2026-12-01, v0.1.0-rc1, Python 3.11.9, PySide6 6.12.1, VTK 9.7.2):

| | |
|---|---|
| folder size | ~480 MB (1590 files) |
| zip (Compress-Archive, optimal) | ~161 MB |
| cold start to first screenshot | ~9 s (`--screenshot` of a benzene IR spectrum, started from `C:\`, outside the venv) |
| result | identical rendering to running from source |

Second build (2026-12-02, v0.5, with RDKit for SMILES / clean-up): folder ~513 MB,
`Orcanvas-0.5.0-win64.zip` (174 MB) next to the build folder. Smoke test from `C:\` outside the venv:
opening a cube (orbitals tab, 8 s to screenshot), SMILES → structure (RDKit inside the
package works), opening a real output on the orbitals tab — all exit 0.

Third build (2026-12-02, v0.6.0.dev0: remote jobs, job-script templates, document tabs): 92 s,
folder 614 MB (1689 files), `Orcanvas-0.6.0.dev0-win64.zip` 212 MB. Smoke test from `C:\` outside
the venv: a GOAT output (9 s to screenshot), a cube (3 s), a TD-DFT output (3 s), SMILES → structure
(4 s), all exit 0; `orcanvas.runtime.remote`, `orcanvas.runtime.jobscript`, `orcanvas.gui.doc_tabs`
and `builder/fragments.json` are in the package.

Release build 0.6.0 (2026-12-03, after the REVIEW_FABLE_4 fixes): the script now leaves out
imageio-ffmpeg (GPL ffmpeg, 101 MB; MP4 export uses an ffmpeg on PATH) and the Qt Quick/QML, Pdf,
VirtualKeyboard, DataVisualization and WebEngine modules, and adds `licenses/` (one folder per
component, from `packaging/collect_licenses.py`, plus the LGPL-3.0 / GPL-3.0 texts), README,
CHANGELOG, the guide and `examples/`. `packaging/check_package.py --run` checks the licences, that no
ffmpeg is inside, the version (`--version-file`, the program has no console) and opens an example.
Folder 496 MB (1754 files), `Orcanvas-0.6.0-win64.zip` 166 MB with a `.sha256` next to it. Started
from `C:\` outside the venv: the start page, SMILES → structure and an IRC output each opened in 3–4 s.

The build runs at below-normal priority (`Start-Process … ; $p.PriorityClass='BelowNormal'`)
so the computer stays usable.

Most of the size is VTK and Qt. After PyInstaller, `packaging/slim_package.py` removes the VTK libraries that
none of the modules in `packaging/vtk_modules.txt` needs (it reads the import tables of the DLLs, so
dependencies stay). The list was recorded while the whole test suite ran; when new code uses another VTK
module, add it there. In the same way it keeps only the RDKit libraries that the packaged RDKit modules need, and it
removes files of Qt, Matplotlib and PyVista that Orcanvas does not use and copies of Windows' own C runtime.
Windows only: `build_linux.sh` does not call it. Modules that are never imported are left out in
`packaging/orcanvas.spec` (`excludes`).

Release build 0.8.0 (2026-12-22): the first one with `slim_package.py` (then `slim_vtk.py`), 252 files and 106 MB less. Folder 415 MB,
`Orcanvas-0.8.0-win64.zip` 136 MB (0.7.0: 166 MB). From the unpacked zip, started from `C:\`: an IRC output,
SMILES → structure, an orbital from a Gaussian `.log` + `.fchk`, vibrations with `--software-gl`; and by pressing
the buttons in the window, an orbital (`orca_plot`) and an electrostatic potential (`orca_vpot`) with ORCA in WSL.

Release build 0.8.1 (2026-12-23): the first one from `packaging/orcanvas.spec`, with `orcanvas-cli.exe`. Folder 431 MB,
`Orcanvas-0.8.1-win64.zip` 151 MB: each of the two programs carries its own copy of the Python modules (about 15 MB).
From the unpacked zip, started from `C:\`: twelve calls of the command line, among them a small ORCA run in WSL, an
orbital cube and an ESP picture; and SMILES → structure and an ORCA output in the window program.

Release build 0.8.2 (2026-12-25): adds the tutorial and its example. Folder 434 MB, `Orcanvas-0.8.2-win64.zip` 153 MB.
Tried from the unpacked zip in the same way as 0.8.1, and with the files of `14_tutorial_vinyl_alcohol`: the relative
energies of the tutorial and the HOMO from the `.molden.input`.

Release build 0.8.3 (2026-12-25): same size. Tried in the same way; an ESP without its `.densities` file names the
missing file.

Release build 0.8.4 (2026-12-28): same size. Tried in the same way, and with an output of two calculations, a CASSCF
output and a spectrum with spin–orbit coupling; an orbital and an ESP were made from the window.

Release build 0.9.0 (2026-12-29): `Orcanvas.exe` and `orcanvas-cli.exe` share one archive of Python modules,
`_internal/modules.pyz` (`packaging/orcanvas.spec`, `packaging/shared_modules.py`). Folder 414 MB,
`Orcanvas-0.9.0-win64.zip` 136 MB. Tried from the unpacked zip in the same way as 0.8.4; also a reaction project with its
supporting information from the command line and from the window, and an input continued with the old orbitals and run.

Release build 1.0.0 (2026-12-29): the first one with `slim_package.py`. Folder 392 MB, `Orcanvas-1.0.0-win64.zip`
124 MB. Tried from the unpacked zip in the same way as 0.9.0; also the MCP server with ORCA in WSL. Two trial builds lacked parts
that PyInstaller cannot see or that were left out by mistake (`QtSvg` for Matplotlib's Qt canvas, RDKit's force field, the
SVG writer). After a change of `excludes`, `hiddenimports` or `slim_package.py`, compare the modules that the test suite
loads with those in the package.

`check_package.py --run` also tries `orcanvas-cli` (and its MCP server) and draws an orbital from `tests/data/formats/h2o.molden` (`--plot homo`).

Licences of everything the package contains, and how to replace the Qt libraries (LGPL): `packaging/THIRD_PARTY_LICENSES.md`.

Not done (decided for 0.6.0): an installer — the zip runs without administrator rights and an unsigned
installer is stopped more often by SmartScreen; code signing; macOS and Linux release packages.
