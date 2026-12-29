# Changelog

All notable changes to Orcanvas. Versions follow `MAJOR.MINOR.PATCH`; the version is set in
`src/orcanvas/__init__.py` only.

## 1.0.0 (2026-12)

### Added
- **MCP server** (`orcanvas-cli mcp`): AI programs such as Claude Desktop, Claude Code and Cursor can use Orcanvas
  directly: read results, compare energies, write and check inputs, get pictures, and start, follow and stop ORCA
  calculations. See `docs/MCP.md`.
- **Help → Connect an AI Assistant** shows the text to copy into the AI program.

### Changed
- **Faster start**: the window is ready in about half the time (2.3 s instead of 4.2 s on the test computer). Plots are
  drawn when their page is opened, libraries load while the window is being built, and the packaged program keeps
  Matplotlib's list of fonts instead of making it again at every start.
- **Smaller Windows package**: the download is about a tenth smaller.

### Fixed
- `orcanvas-cli orca`, `run` and `cube` (from a `.gbw`) did not find the ORCA paths set in the window unless
  `ORCANVAS_CONFIG_DIR` was set.
- Windows package: plots, energy diagrams and colour bars could not be saved as SVG.
- The button *Warnings & Notes* on the Info page showed no "&".

## 0.9.0 (2026-12)

### Added
- **Reaction project** (Tools): reactants, transition states and products of a mechanism in one window. Frequency runs
  and single points on the same structure are paired by themselves; states can hold several molecules, and several
  routes are drawn in one diagram. Saved as a small `.orcrxn` file; outputs that were moved are found again by name.
- **Checks** for the whole project: normal end, convergence, number of imaginary frequencies, method, solvent,
  temperature, pressure, program version, atoms and charge, and whether a single point used the structure of its
  frequency run.
- **Export of the supporting information**: Word (computational details with references, energies, imaginary
  frequencies, diagram, coordinates), Excel (all numbers) and xyz (all structures), in English or Chinese.
- **Continue a Calculation** (Calculate): writes the next input from an output, from its last structure, displaced along
  an imaginary mode, or with the old orbitals (`MORead`).
- **CHELPG and MBIS charges** on the Info page, in atom colours and labels, and in `orcanvas-cli data ... charges`.
- `orcanvas-cli reaction` and `orcanvas-cli restart`.
- A second tutorial, *a reaction barrier, from transition states to supporting information*, with the example
  `15_tutorial_reaction`.

### Changed
- Energy diagram: levels that several routes share are drawn once in black, the names of the others have the colour of
  their route, and negative values have a minus sign instead of a hyphen.
- The spectrum is drawn when its page is opened, so outputs with a spectrum open faster.
- Windows package: the two programs share one copy of their Python modules.

### Fixed
- Curves on the Trajectory page (optimisation, scan, IRC, NEB, MD) were squeezed into a narrow strip when the file was
  opened with another page in front.
- Vibration table: the selected row had white text on light blue.

## 0.8.4 (2026-12)

### Fixed
- **Outputs with several calculations** (`$new_job`, `%compound`, ORCA 7 `GSOLV`): results of different calculations
  were mixed, so the energy of the last one could stand next to the charge, structure or thermal correction of
  the first. Everything shown is now from one calculation, the last by default; choose another at the top of the
  Info page. Trajectory, Hessian and orbitals are read from that calculation's own files (`job_job2.gbw`,
  `job_Compound_1.gbw` …) instead of always `job.gbw`.
- **Energy table**: a thermal correction from another calculation of the same file is used only when structure, charge
  and multiplicity are the same, and the table and the CSV say which calculation and method it is from.
- **Methods section**: RI, dispersion and solvent are described for each calculation of an output, not taken from
  all of them together; the inputs of `%compound` runs are read.
- **Fractional occupations** (CASSCF, smearing): no HOMO, LUMO or gap is given any more, as there is none. The
  partly occupied orbitals are listed with their occupations and marked in the orbital list and the level diagram.
- **Excited states with spin–orbit coupling**: the spectrum page says whether the spectrum is corrected and switches
  between the two. CASSCF and NEVPT2 spectra can be switched as well.

### Added
- Failed runs are explained in more cases (unknown block or option, missing `end`, a block before the coordinates,
  impossible multiplicity, missing file, atoms at the same place, element not in the basis set, missing auxiliary
  basis, too little memory), each with one sentence on what to do.
- The Info page names results that the output has and Orcanvas does not show yet: CHELPG and MBIS charges, EPR g and
  hyperfine tensors, zero-field splitting, local energy decomposition.
- `orcanvas-cli`: `--step N` for one calculation of an output, `--states` for the set of excited states; `info` lists
  both, and the partly occupied orbitals.

## 0.8.3 (2026-12)

### Fixed
- **Densities and ESP from remote jobs**: `.densitiesinfo` was left on the server (and lost when the job ran in a
  scratch folder), so the density and ESP buttons stayed grey for fetched results. It is now copied back. For older
  jobs, fetch the results again; jobs that ran in a scratch folder have to be run again.
- When a density file is missing, the message names the file.

## 0.8.2 (2026-12)

### Added
- **Tutorial** in English and Chinese ([docs/guide/tutorial.md](docs/guide/tutorial.md)): acetaldehyde against vinyl
  alcohol, from building the molecules through the ORCA runs, the checks, the energy table and diagram to exported
  figures and the methods section. The finished runs are the new example `14_tutorial_vinyl_alcohol`, so it can be
  followed without ORCA.

## 0.8.1 (2026-12)

### Added
- **Command line for AI agents and scripts**: `orcanvas-cli` (in the Windows package `orcanvas-cli.exe`) answers
  every command with one JSON object. It reads results (energies, structures, frequencies, orbitals, charges,
  excited states, NMR, scans, paths, NBO), converts structures, recomputes thermochemistry, compares energies,
  makes spectra, cube files and pictures, writes and checks ORCA inputs, runs ORCA and looks at a running job, and
  drafts the methods section. No window opens. `orcanvas-cli commands` describes itself; see
  [docs/CLI.md](docs/CLI.md).

### Fixed
- Resetting the view while an ESP-coloured surface with a colour bar is shown no longer fails.

## 0.8.0 (2026-12)

### Added
- **Software rendering** for computers whose graphics driver leaves the 3-D view black or empty (old drivers,
  remote desktops, virtual machines): **Help → Graphics and Diagnostics**, the general settings page or
  `--software-gl`. Orcanvas looks once whether the first structure is really drawn and offers the switch if not.
- **Graphics and Diagnostics** page: versions, graphics card, OpenGL and screens as text to copy into a report.
- **Error reports**: an unexpected error opens a window with the full report (folder and user names removed) to
  copy or to open as a filled-in GitHub issue. Nothing is sent automatically.
- **Gaussian results**: `.log` / `.out` (energies, optimisation, frequencies, relaxed and rigid scans, IRC, TD-DFT,
  NMR, charges, thermochemistry, reasons for a failed run) and formatted checkpoint files `.fchk` (orbitals and
  densities). A `.fchk` with the same name next to a `.log` is used for its orbitals. Checked with Gaussian 16.
- **Molden files** (`.molden`, `.molden.input`): orbitals and densities, computed by Orcanvas without `orca_plot`,
  up to i functions.
- **NBO results** in ORCA and Gaussian outputs: natural charges and spins, and **Tools → NBO Analysis** with the
  donor–acceptor interactions E(2) and the natural bond orbitals (filter, highlight in the 3-D view, CSV).
  Checked with NBO 3.1 in Gaussian 16; the NBO 6/7 layout is taken from the ORCA manual only.
- **Hydrogen bonds and close contacts** as dashed lines, with distances (**View → Weak Interactions**).
- **New-version notice**: at most once a day Orcanvas asks GitHub for the latest version number; it downloads and
  installs nothing. Can be switched off in the settings; **Help → Check for Updates** asks at once.
- `--plot homo|lumo|N|eldens|spindens|esp` together with `--screenshot` draws a surface from the command line.
- `ORCANVAS_CONFIG_DIR` names another folder for the settings and the log.

### Changed
- The Windows package leaves out the VTK libraries Orcanvas never loads (zip about 30 MB smaller).

### Fixed
- `orca_plot` could not be started in WSL when the program was given a relative path to the output.

## 0.7.0 (2026-12)

### Added
- **ORCA 7.0.0 support** alongside ORCA 6.1.1 (ORCA 7.0.0 tested in WSL on Windows; ORCA 6.0 outputs still read,
  other versions open with the "untested version" note, ORCA 5 and earlier remain unsupported).
- **Several ORCA installations** (**Tools → Settings → External programs → ORCA Installations**): name,
  run mode (Windows native / WSL / Linux native), path, environment command, detected version via
  **Test**, and a default installation. **Calculation Setup** lets you choose which installation (or
  remote server) to **Run with** (remembered), shows `Input written for ORCA x.y.z`, and offers a
  **Target version** (6 / 7, default 7) when the version is unknown. Installations without a known
  version (settings from 0.6, or added without **Test**) are detected in the background after start-up
  and when the settings change. Running an existing `.inp` asks which installation to use when several
  are configured. **Remote Servers → Test Connection** also
  detects the remote ORCA version, or you can set 6 / 7 by hand.
- **ORCA 7 GPU switch** in **Calculation Setup**: **Use GPU (ORCA 7, RI-JK only)** and **AuxJK basis**
  (`def2/JKsmall` for `def2-SVP`, `def2/JK` otherwise), writing `RI-JK`, `%basis AUXJK` and
  `%method UseGPU true`. Not offered for ORCA 6, range-separated hybrids (`wB97X-D4`, `wB97M-V`,
  `CAM-B3LYP`, `wB97X-3c`), or methods without exact (HF) exchange (pure functionals such as `PBE`,
  `r2SCAN`, `TPSS`, which ORCA 7.0.0 refuses with RI-JK); a method typed by hand only when it has been
  checked (`B3PW91`, `M06`, `PW6B95`, `BHandHLYP`, `TPSS0`, `r2SCAN0`), since a range-separated one such as
  `wr2SCAN` runs on the GPU with energies several Eh off. An input edited by hand that turns the GPU on
  (`UseGPU true` or `UseGPU 1`) is refused with a range-separated method on the `!` line or in
  `%method functional`, and gets a warning when none of its methods has been checked. Checked on caffeine PBE0/def2-SVP
  (matches the hand-written reference input to 1e-9 Eh) and on water with HF, B3LYP, PBE0, TPSSh and
  M062X (GPU and CPU RI-JK agree to 1e-11 Eh).
- **ORCA 7 SCF solver choice** in **Calculation Setup**: **SCF solver** (`Default (LeanSCF)`, `SmartSCF`,
  `SmartSCF(AH)`), enabled only when targeting ORCA 7, with `.inp` read-back and `SMARTSCF CONVERGED`
  output reading; its note says to compare energies with the default solver at `TightSCF` (they can
  differ by 3e-5 Eh at the default convergence).
- **Integral approximation (`RI-JK`)** in **Calculation Setup**: **Integral approximation**
  (`Default` / `RI-JK`) with **AuxJK basis** on CPU as well as GPU, for methods with exact exchange,
  allowing analytic frequencies with `RI-JK` on ORCA 7 (blocked on ORCA 6) and `.inp` read-back.
- **DLPNO accuracy presets** in **Calculation Setup**: **DLPNO accuracy** (`Default (NormalPNO)`,
  `LoosePNO`, `NormalPNO`, `TightPNO`, and ORCA 7 closed-shell `NormalPNO/2026`, `TightPNO/2026`)
  for DLPNO methods, blocking `/2026` presets on ORCA 6 and open-shell jobs, with `.inp` read-back.
- **DHS-TS transition-state search (ORCA 7)** in **Calculation Setup**: **TS search (DHS)** (`DHS-TS`,
  `%dhs product "<stem>_dhs_end.xyz"`, optional `OptimizeInitials true`), reusing the NEB product picker
  and validation, disabled on ORCA 6, with `.inp` read-back.
- **Solvation free energy (`GSOLV`, ORCA 7)** in **Calculation Setup** and **Info panel**: checkbox
  **Solvation free energy (GSOLV, ORCA 7)** next to the solvent (enabled for ORCA 7 + `CPCM` on
  single-point, `Opt`, or `Opt + Freq` jobs without `%cpcm`, multiscale, or XTB), with `.inp` read-back
  and `SOLVATION FREE ENERGY (GSOLV)` output parsing shown in the **Info** panel (Eh and kcal/mol).
- **SURFF force field (`SURFF` / `L-Opt`, ORCA 7)** in **Calculation Setup** and output reader: `SURFF`
  method for single-point and `L-Opt` geometry optimisation (ORCA 7 only), optional **Read bonds from a
  .mol file** (`* MolFile <charge> <mult> <stem>.mol` with an auxiliary `.mol` file written from perceived
  bonds), `.inp` read-back, and coordinate/trajectory fallback to sibling `<stem>.xyz` / `<stem>_trj.xyz`
  when an output omits Cartesian coordinate blocks. SCF, grid and RI settings are greyed out and not written
  for SURFF; an `L-Opt` can fix atoms but not bonds, angles or dihedrals (ORCA 7.0.0 refuses those).
- **Cluster GPU requests**: when an input uses `UseGPU true`, remote job scripts request one GPU —
  Slurm `--gres=gpu:1`, PBS Pro `ngpus=1`, Torque `gpus=1`, LSF `-gpu "num=1"` (for Tianhe the GPU
  directive is not known; add it under extra directives).
- **ORCA 6 / 7 version warnings**: in the setup dialog for ORCA 7 + BP86/P86 (energies differ from
  ORCA 6), ORCA 7 + IRC (different defaults), and ORCA-7-only syntax on an ORCA 6 target; a confirmation
  prompt before running an ORCA 7 input with an ORCA 6 installation; and a post-run note when the
  output's ORCA version differs from the installation's (in the job list, the status bar and the tray
  notification, without a dialog that would hold up the job list).
- **Info panel**: shows the integral approximation (`RI-J`, `RIJCOSX`, `RI-JK`, …) and, for ORCA 7
  outputs, whether the GPU was used (`GPU: Yes` / `No`).
- **ORCA 7 outputs and input syntax**: reads ORCA 7 IRC path summaries (cumulative displacement `SDispl.`
  in Bohr as the x-axis, keeping step number for ORCA 6) and `Direction down` IRCs; shows the failure
  reason when ORCA 7 stops with `... aborting the run`; knows ORCA-7-only syntax (`SmartSCF`, `COSX26`,
  `NormalPNO/2026`, `TightPNO/2026`, `PAL<n>(<i>x<j>)`, `%irc Direction down`, `* MolFile`, `DHS`,
  `MOIST`/`GSOLV`, `SURFF`, `UseGPU`) and keeps it as written when reading an `.inp` back.

### Changed
- **Calculation Setup** fits laptop screens: the settings on the left scroll, while the input preview and
  the Save / Run buttons stay in view (the form had grown to about 1300 px).
- **Methods Section for a Paper**: ORCA 6 and 7 cite the 2012 WIREs paper plus the ORCA 6.0 update
  paper; describes `RI-JK` with its JK auxiliary basis reference, `EnGrad` tasks and GPU runs, and adds
  a note when ORCA 6 and 7 outputs are mixed (P86 changed in ORCA 7).
- **`orca_plot`**: reads the interactive menu before running orbitals, densities and TD-DFT densities,
  so both ORCA 6.1 and ORCA 7.0 (which renumbered its menu) work. `orca_plot` and `orca_vpot` are now
  taken from the configured ORCA installation that matches the output's version (ORCA 6.1.1's tools
  cannot read an ORCA 7.0.0 `.gbw`; 7.0.0's `orca_plot` reads a 6.1.1 `.gbw`, its `orca_vpot` does
  not), unless a path elsewhere is set by hand; a tool that fails on a `.gbw` from another version gets
  a clear message instead of "OUT OF MEMORY ERROR". The settings no longer fill these three
  paths in: empty means automatic, and a path that is only the program next to a configured ORCA (as
  earlier versions wrote) is emptied when the settings are read.

### Fixed
- **Electrostatic potential next to a running job**: `orca_vpot` now runs in a temporary folder of its own
  (with links to the `.gbw` and density files). In the result folder it read and deleted
  `<name>.SHARKINP.tmp`, which aborts an ORCA job of the same name still running there (since 0.6.4),
  and a stale one, left by a failed `orca_vpot`, made the next one fail.
- RI-MP2 with `def2-QZVP` now writes `def2-QZVPP/C` instead of `def2-QZVP/C` (which does not exist in
  ORCA 6.1.1 or 7.0.0).

### Docs
- Updated README, getting-started guide (English and Chinese) and `docs/ORCA7_PLAN.md` for ORCA 7,
  multiple ORCA installations and GPU calculations, with English and Chinese screenshots.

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
