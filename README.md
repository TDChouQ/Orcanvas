# Orcanvas

**A desktop GUI for [ORCA](https://www.faccts.de/orca/) 6 and 7: open the results, write the inputs, run the jobs — on your PC, in WSL or on a cluster.**

[中文说明](README.zh-CN.md) · [Tutorial](docs/guide/tutorial.md) · [Getting started](docs/guide/README.md) · [Examples](examples/README.md) · [Changelog](CHANGELOG.md)

![Orcanvas showing the IR spectrum of benzene](docs/screenshots/overview.png)

> Orcanvas is not affiliated with the ORCA developers (MPI für Kohlenforschung / FACCTs). ORCA itself is
> a separate program with its own licence; please cite it as its manual asks.
> Status: **public preview (0.9)**. Tested with ORCA 6.1.1 on Windows 10/11 (native and WSL) and Linux, and with ORCA 7.0.0 in WSL.

## What it does

- **Read results.** ORCA outputs (`.out`/`.log`, also UTF-16 files saved by PowerShell), `.hess`,
  trajectories, inputs, cubes, Molden files, Gaussian `.log`, `.fchk` and `.gjf`, `.mol`/`.sdf`, `.mol2`, `.pdb`, CIF and POSCAR.
  Energies, orbitals, charges, thermochemistry and — when a run failed — *why* it failed.
- **Look at them.** 3-D structures with bond orders, optimisation and scan curves (1-D and 2-D), IRC and
  NEB paths, vibrations with animations, IR / Raman / VCD / UV-Vis / ECD / NMR spectra, orbitals,
  densities, difference and transition densities, NTOs, electrostatic potential maps, GOAT ensembles,
  molecular dynamics, hydrogen bonds and close contacts, NBO donor–acceptor analysis.
- **Compare them.** An energy table across many outputs (with summed references, "high-level single point +
  low-level frequencies", unit switching and checks that rows are comparable), reaction energy diagrams,
  structure overlays with RMSD, thermochemistry recomputed at any temperature, pressure, concentration or
  quasi-RRHO treatment.
- **Follow a mechanism.** A reaction project keeps the reactants, transition states and products together, checks them
  (convergence, imaginary frequencies, matching methods, atoms), draws the diagram for one or more routes and exports
  the supporting information as Word, Excel and xyz.
- **Write the methods section.** Computational details of the outputs in English and Chinese, with
  numbered citations and a reference list (ACS / GB/T 7714, BibTeX and RIS export) checked by DOI.
- **Write inputs.** A setup dialog for single points, optimisations, frequencies, TS searches, scans, IRC,
  NEB, TD-DFT, MD and multiscale models (QM/QM2, QM/QM2/MM, QM/MM), with a live preview and checks;
  templates; reading settings back from an existing `.inp`.
- **Run them.** ORCA on this computer, in WSL, or on a cluster over SSH (Slurm, PBS/Torque, LSF, Tianhe
  `yhbatch`, or no queue): batch submission, status, output tail, cancel, fetch results, browse remote
  folders.
- **Several ORCA versions and GPU.** Configure several ORCA installations (6 and 7, Windows / WSL /
  Linux), pick one per calculation with version-difference warnings, and switch on ORCA 7 RI-JK GPU
  acceleration (with automatic GPU requests for Slurm, PBS, Torque and LSF).
- **Build.** SMILES to 3-D (with RDKit), element changes, hydrogens, a fragment library, bond lengths
  and angles by value, point-group detection and symmetrisation.
- **Command line for AI agents and scripts**: `orcanvas-cli` reads results, writes, checks and runs inputs and makes
  spectra, cubes and pictures without opening a window; every answer is one JSON object. See [docs/CLI.md](docs/CLI.md).
  `orcanvas-cli mcp` is the same as an MCP server for Claude Desktop, Claude Code, Cursor and similar programs; **Help →
  Connect an AI Assistant** shows what to copy. See [docs/MCP.md](docs/MCP.md).

## Install

### Windows: the packaged program

1. Download `Orcanvas-0.9.0-win64.zip` from the [Releases](https://github.com/TDChouQ/Orcanvas/releases) page
   and unzip it anywhere (a folder without special permissions, e.g. `D:\Programs\Orcanvas`).
2. Start `Orcanvas.exe`. The program is not code-signed yet: if Windows SmartScreen says
   "Windows protected your PC", click **More info → Run anyway**.
3. Results can be opened right away. To **run** ORCA from Orcanvas, open **Tools → Settings → External
   programs** (or **Set up ORCA** on the start page) and give the ORCA path — a Windows path, or a WSL
   distribution plus the Linux path.

MP4 export needs an `ffmpeg` on the `PATH` (GIF needs nothing).

### From source (Windows, Linux, macOS)

Python 3.10 or newer:

```bash
python -m venv .venv
.venv/bin/python -m pip install -e ".[smiles]"     # Windows: .venv\Scripts\python.exe
.venv/bin/python -m orcanvas path/to/job.out
```

On Linux, Qt 6 needs `libxcb-cursor0` (Ubuntu/Debian `sudo apt install libxcb-cursor0`).

## First five minutes

1. **Help → Open the Examples Folder** and open `02_benzene_optfreq/benzene_optfreq.out`: the Info tab
   shows the energies, the Vibrations and Spectra tabs the modes and the IR spectrum.
2. **File → New Structure from SMILES**, type `CCO`, then **Calculate → Calculation Setup** (Ctrl+G):
   pick a task and a method, look at the preview, **Save and Run**.
3. **Tools → Energy Table**: add a folder of outputs, pick a reference, read ΔE / ΔG; **Energy diagram**
   draws the profile.

New to Orcanvas? The [tutorial](docs/guide/tutorial.md) follows one small question from building the molecules to
finished figures; it also works without ORCA. The [second one](docs/guide/tutorial2.md) computes a reaction barrier. The [getting started guide](docs/guide/README.md) covers each part in
detail.

## ORCA versions

Tested with ORCA **6.1.1** and **7.0.0** (7.0.0 so far only in WSL on Windows); ORCA 6.0 outputs still read. Outputs of
other versions open with a note that the version is untested. ORCA 5 and earlier are not supported.
See [ORCA 7 status](docs/ORCA7_PLAN.md) for what is implemented and what is still open.

## Known limitations

- ORCA 6.1 cannot run an input whose *file name* contains spaces or quotes (folder names with spaces or
  non-ASCII characters are fine).
- Periodic structures (CIF, POSCAR, extended XYZ, Gaussian `Tv`) are read, shown and written; ORCA does not
  run periodic calculations, and Orcanvas does not build crystals. Bonds are not drawn across cell edges.
- QM/MM needs a force-field file made with ORCA's `orca_mm`.
- Remote submission has been tested against a simulated cluster; please report what your scheduler does
  differently.

## How it compares

Orcanvas is built around ORCA's own input syntax and output files: writing an input, running it here or
on a cluster, and reading every part of the result happen in one program. For general molecular editing
and visualisation the programs the ORCA manual lists — Avogadro 2, ChimeraX with SEQCROW, Chemcraft — are
good companions; IboView is the tool of choice for intrinsic bond orbitals.

"GaussView" and "Gaussian" are trademarks of Gaussian, Inc.; Orcanvas is not related to them.

## Citing

If Orcanvas helps your work, please cite it with the metadata in [CITATION.cff](CITATION.cff)
(GitHub's "Cite this repository" button gives BibTeX), and cite ORCA as its manual asks.

## Contributing and support

Problems and ideas: [Issues](https://github.com/TDChouQ/Orcanvas/issues) (please attach the ORCA output
and say which ORCA version and operating system). Development notes: [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Orcanvas is MIT-licensed ([LICENSE](LICENSE)). The packaged program also contains third-party software
under its own licences — Qt / PySide6 (LGPL-3.0), VTK, NumPy, Matplotlib, RDKit and others — listed in
[packaging/THIRD_PARTY_LICENSES.md](packaging/THIRD_PARTY_LICENSES.md).
