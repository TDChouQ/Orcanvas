# Changelog

All notable changes to Orcanvas. Versions follow `MAJOR.MINOR.PATCH`; the version is set in
`src/orcanvas/__init__.py` only.

## 0.6.4 (2026-12)

### Added
- **Tools → Methods Section for a Paper**: the computational details of one or more ORCA outputs in English
  and Chinese, ready for a manuscript. It reads the version, functional, dispersion, basis set, RI / RIJCOSX
  and auxiliary basis, solvation, tasks, convergence settings and thermochemistry from the outputs, can
  describe several levels together (e.g. optimization at one level, single points at another), and cites
  by number with an ACS (English) or GB/T 7714-2015 (Chinese) reference list, exportable as BibTeX or RIS.
  The 79 references were taken from their Crossref records; ORCA 6.1's own list of suggested citations is
  used as well, with three levels of how much of it to cite. What cannot be described or cited is listed
  for the user to check instead of being guessed.

## 0.6.3 (2026-12)

### Added
- An icon in the notification area (bottom right on Windows) while Orcanvas runs: its tooltip says how
  many calculations are running, a click brings the window back, its menu opens a file, shows the jobs
  or quits, and a notification pops up when a local or remote calculation ends while the window is in
  the background. Closing the window still quits the program.

### Docs
- The guide explains the ways to open files (drop on the window, File → Open, drop on the program icon).

## 0.6.2 (2026-12)

### Changed
- Faster start: a small splash window appears at once while the 3D viewer and plotting libraries
  load, and the main window is built about 0.5 s faster (no throw-away OpenGL probe at start-up on
  Windows, no style sheet on the start page, no empty NMR redraw).

### Fixed
- The packaged Windows program showed a blank icon in the taskbar; it now shows the Orcanvas icon.

## 0.6.1 (2026-12)

### Fixed
- The Windows program had the default Python / PyInstaller icon; it now has the Orcanvas icon
  (Explorer, taskbar, Alt+Tab), drawn sharp at every size. Runs from source show it in the
  taskbar too.
- The energy diagram dialog cut the y-axis title off the preview (exported images were fine).
- Chinese text in plots showed as boxes on Linux with the usual Noto CJK fonts.

## 0.6.0 — first public preview (2026-12)

The first public release. Tested with ORCA 6.1.1 on Windows 10/11 (native and WSL) and Linux.

### Added
- Multiscale inputs and outputs: QM/QM2 (ONIOM with xtb, HF-3c, PBEh-3c, r²SCAN-3c, PM3/AM1 or a custom
  method), three-layer QM/QM2/MM and QM/MM with an `orca_mm` force field; whole-system energies and
  structures from the outputs.
- Periodic structures read and written (CIF with symmetry expansion, POSCAR/CONTCAR, Gaussian `Tv`,
  extended XYZ), with the unit cell drawn. No periodic calculations: ORCA is a molecular program.
- Thermochemistry recomputed at any temperature, pressure, frequency scaling, quasi-RRHO treatment,
  low-mode raising and 1 mol/L standard state; temperature scans; isotope masses from the input.
- Energy table across many outputs (summed references, single point + thermal correction pairing,
  checks for method, atom balance and temperature) and reaction energy diagrams (PNG/TIFF/SVG).
- Remote computing over SSH: Slurm, PBS Pro/OpenPBS, Torque, LSF, Tianhe `yhbatch` or no queue; batch
  submission, status, cancel, fetch, remote folder browser, user job-script templates.
- UTF-16 outputs saved by Windows PowerShell 5.1 and inputs with a BOM are read; inputs ORCA cannot read
  are stopped before running.
- Start page for an empty window; Help menu with the guide, examples, issue page and licences.
- Example set (`examples/`) and getting-started guide (`docs/guide/`).

### Fixed (pre-release audit, REVIEW_FABLE_4)
- Multiscale atom fields counted from 1 while the screen counted from 0; now they follow the screen.
- QM/HF-3C optimisations showed the starting structure; the optimised one now comes from `_trj.xyz` / `.xyz`.
- Thermochemistry ignored isotope masses (D₂O was off by 0.67 kcal/mol in G).
- Editing a periodic structure dropped its cell, and saving then wrote a made-up box.
- Closing the main window while the remote browser was busy aborted the program.
- The About box pointed to a wrong project page; the Windows package lacked the licence texts.

## 0.5.0 (private release candidate)
- Calculation setup for all common ORCA tasks, checked against ORCA 6.1.1; input templates; reading
  settings back from `.inp`.
- Running ORCA on Windows, in WSL and on Linux with a job list, live output and reliable cancel.
- Orbitals, densities, difference and transition densities, NTOs, cube arithmetic, 2-D slices.
- Building: element changes, hydrogens, fragment library, bond orders, point groups, symmetrisation.
- Reaction paths (IRC, NEB), MD trajectories, NMR, Raman, VCD, ECD, GOAT, structure overlay.

## 0.1.0 (private release candidate)
- Viewing ORCA 6.1 outputs: structures, optimisation, scans, vibrations, IR and UV-Vis spectra,
  energies and failure reasons; Windows package.
