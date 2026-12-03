# Packaging

## Windows (folder package)

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1 -Out ..\Orcanvas_build
```

PyInstaller 6.22 in the project `.venv`, `--onedir --windowed`. Result:
`<Out>\dist\Orcanvas\Orcanvas.exe` plus its `_internal` folder.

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

Most of the size is VTK (vtk.libs 243 MB) and Qt. A further reduction would be an explicit list of
the VTK modules actually imported instead of `--collect-submodules vtkmodules`.

Licences of everything the package contains, and how to replace the Qt libraries (LGPL): `packaging/THIRD_PARTY_LICENSES.md`.

Not done (decided for 0.6.0): an installer — the zip runs without administrator rights and an unsigned
installer is stopped more often by SmartScreen; code signing; macOS and Linux release packages.
