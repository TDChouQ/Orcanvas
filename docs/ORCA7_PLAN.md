# Supporting ORCA 7 next to ORCA 6

Goal: one Orcanvas that works with ORCA 6.x and ORCA 7.x. Tested with ORCA 6.1.1 and ORCA 7.0.0 run in
WSL from Orcanvas on Windows (ORCA 6.1.1 also natively on Windows in earlier releases); ORCA 7.0.0 has not
been tried natively on Windows or Linux.

## What already held for any version

- Outputs are read by text markers ("FINAL SINGLE POINT ENERGY", "VIBRATIONAL FREQUENCIES",
  "THERMOCHEMISTRY AT", ...) and not by line positions. An output from a version outside
  `orcanvas/orca_versions.py: TESTED_ORCA_MAJOR` loads normally with a note asking to check
  the numbers.
- Settings → ORCA → Test reports the version of the configured program (`orca --version`)
  and says when it is not a tested one.
- Files are read in whatever encoding they come in (UTF-8, UTF-8 with BOM, UTF-16 from
  PowerShell redirection).

## Done

- [x] **Sample outputs and tested versions**: added ORCA 7.0.0 test fixtures under `tests/data/orca700/`
  and added `7` to `TESTED_ORCA_MAJOR` (6.0 / 6.1 / 7.0). ORCA 5 and earlier remain unsupported.
- [x] **Reading ORCA 7 outputs**: IRC path summary reads the new `SDispl.` column (cumulative
  displacement in Bohr as the x-axis; ORCA 6 keeps step number) and `Direction down` IRCs; failure
  detection extracts the reason when ORCA 7 stops with `... aborting the run`; `Info` panel shows the
  integral approximation (`RI-J`, `RIJCOSX`, `RI-JK`, …) and whether the GPU was used.
- [x] **Methods section**: ORCA 6 and 7 cite the 2012 WIREs paper plus the ORCA 6.0 update paper;
  describes `RI-JK` with its JK auxiliary basis reference, `EnGrad` tasks and GPU runs, and warns when
  ORCA 6 and 7 outputs are mixed (P86 changed in ORCA 7).
- [x] **Several ORCA installations**: Settings → External programs → ORCA Installations manages
  multiple installs (name, Windows / WSL / Linux, path, environment line, detected version via Test,
  default); Calculation Setup selects **Run with** (remembered) or **Target version** (6 / 7, default 7)
  when the version is unknown; Remote Servers detects the remote ORCA version on **Test Connection** or
  lets you pick 6 / 7; running an existing `.inp` asks which installation when several are set up.
- [x] **Version table and `.inp` read-back**: single ORCA 6 / 7 syntax table (`inputgen/versions.py`)
  covering `SmartSCF`, `COSX26`, `NormalPNO/2026`, `TightPNO/2026`, `PAL<n>(<i>x<j>)`,
  `%irc Direction down`, `* MolFile`, `DHS`, `MOIST`/`GSOLV`, `SURFF` and `UseGPU`; reading an ORCA 7
  `.inp` back keeps these words as written. Fixed RI-MP2 with `def2-QZVP` to write `def2-QZVPP/C`
  (`def2-QZVP/C` does not exist in 6.1.1 or 7.0.0).
- [x] **ORCA 7 GPU switch**: **Use GPU (ORCA 7, RI-JK only)** + **AuxJK basis** (`def2/JKsmall` for
  `def2-SVP`, `def2/JK` otherwise), writing `RI-JK`, `%basis AUXJK` and `%method UseGPU true`, with
  guards blocking ORCA 6, range-separated hybrids (`wB97X-D4`, `wB97M-V`, `CAM-B3LYP`, `wB97X-3c`) and
  methods without exact (HF) exchange. Verified on caffeine PBE0/def2-SVP (agrees with the
  hand-written reference input to 1e-9 Eh).
- [x] **ORCA 6 / 7 warnings**: warns in the dialog for ORCA 7 + BP86/P86, ORCA 7 + IRC, and ORCA 7
  syntax on an ORCA 6 target; asks before running an ORCA 7 input with an ORCA 6 installation; notes
  after a run when the output's ORCA version differs from the installation's.
- [x] **`orca_plot`**: probes the interactive menu first, so orbitals, densities and TD-DFT densities
  work with both ORCA 6.1 and ORCA 7.0 despite the renumbered menu in 7.0.
- [x] **Cluster GPU directives**: remote job scripts request one GPU when the input uses `UseGPU true`
  (Slurm `--gres=gpu:1`, PBS Pro `ngpus=1`, Torque `gpus=1`, LSF `-gpu "num=1"`; Tianhe shows a note to
  add the GPU directive under extra directives).
- [x] **ORCA 7 SCF solver**: **SCF solver** (`Default (LeanSCF)`, `SmartSCF`, `SmartSCF(AH)`) in
  Calculation Setup (ORCA 7 only), with `.inp` read-back and `SMARTSCF CONVERGED` output reading.
- [x] **`RI-JK` without GPU**: **Integral approximation** (`Default`, `RI-JK`) and **AuxJK basis** in
  Calculation Setup (CPU and GPU), guarding ORCA 6 analytic frequencies and unsupported method
  families, with `.inp` read-back.
- [x] **DLPNO accuracy presets**: **DLPNO accuracy** (`Default (NormalPNO)`, `LoosePNO`, `NormalPNO`,
  `TightPNO`, `NormalPNO/2026`, `TightPNO/2026`) in Calculation Setup for DLPNO methods, blocking
  `/2026` presets on ORCA 6 and open-shell jobs, with `.inp` read-back.
- [x] **DHS-TS transition-state search**: **TS search (DHS)** (`DHS-TS`, `%dhs product`, optional
  `OptimizeInitials true`) in Calculation Setup (ORCA 7 only), reusing the NEB product picker and
  validation, with `.inp` read-back.
- [x] **Solvation free energy (`GSOLV`)**: **Solvation free energy (GSOLV, ORCA 7)** checkbox in
  Calculation Setup (ORCA 7 + `CPCM` on `sp` / `opt` / `opt_freq`; blocks ORCA 6, SMD, none, `%cpcm`,
  unsupported tasks, TD-DFT, multiscale, XTB, and `freq` without `opt`), `.inp` read-back, and
  `SOLVATION FREE ENERGY (GSOLV)` output parsing shown in the Info panel (Eh and kcal/mol).
- [x] **SURFF force field (`SURFF` / `L-Opt`)**: `SURFF` method in Calculation Setup (ORCA 7 only, `sp`
  and `opt` written as `L-Opt`, no basis/dispersion/solvation), optional **Read bonds from a .mol file**
  (`* MolFile` + auxiliary `<stem>.mol` from perceived bonds), `.inp` read-back, and sibling `.xyz` /
  `_trj.xyz` fallback when an output has no coordinate block.
- [x] **Review fixes** (after a review of the work above):
  - RI-JK and the GPU only for methods with exact exchange: ORCA 7.0.0 drops RI-JK for PBE, r2SCAN,
    TPSS and other pure functionals and then stops ("no AuxJ basis set"); HF, B3LYP, PBE0, TPSSh and
    M062X agree between GPU and CPU RI-JK to 5e-12 Eh on water, wB97X-D4 on the GPU is 6 Eh off.
  - `orca_plot` / `orca_vpot` come from the installation matching the output's ORCA version: ORCA
    6.1.1's tools cannot read an ORCA 7.0.0 `.gbw` ("from a different ORCA version", "OUT OF MEMORY");
    7.0.0's `orca_plot` prints the same warning for a 6.1.1 `.gbw` but plots it, its `orca_vpot` fails.
  - Calculation Setup scrolls (it had grown to about 1300 px), so it fits a 1366x768 screen.
  - Installations without a known version (settings from 0.6) are detected in the background.
  - SURFF: SCF settings greyed out and left out of the input; bond/angle/dihedral constraints refused
    (L-Opt only takes fixed atoms).
  - The post-run version mismatch no longer opens a modal dialog.
- [x] **Second review fixes**:
  - A "different ORCA version" warning stops a plot only when the tool really fails: ORCA 7.0.0's
    `orca_plot` reads 6.1.1 files despite the warning; `orca_vpot` needs the same version, and the
    `<name>.SHARKINP.tmp` a failed one leaves is removed.
  - The GPU only for checked methods: hand-typed range-separated hybrids (`wr2SCAN`, `wB2PLYP`, …) ran to
    the end on the GPU 3.5–7.6 Eh off; six hand-typed hybrids were checked and are allowed.
  - `orca_plot` / `orca_vpot` / `orca_2mkl` paths stay empty (automatic); paths older versions filled in
    are emptied on reading the settings.
  - The post-run version note survives opening the result; detected versions are only written to the
    configuration they were detected for, and survive a settings dialog that was open meanwhile.
- [x] **Third review fixes**:
  - Inputs edited by hand (text mode) with `UseGPU`: also `UseGPU 1` (ORCA 7.0.0 accepts it) and
    `%method functional ...`; range-separated names behind `SCS-`/`SOS-`/`RI-`/`DLPNO-`, `wPr2SCAN50`
    and `COACH` are refused; a method Orcanvas has not checked on the GPU gets a warning.
  - A changed environment command or WSL distribution in the settings forgets the stored version,
    like a changed path.
  - `orca_vpot` runs in a temporary folder of its own, so it never touches `<name>.SHARKINP.tmp` of a
    job running in the result folder (orca_vpot deletes that file itself, even after success).
  - Small ones: nine more pure functional names refused with RI-JK; the note under the job list
    follows the job that finished last; companion paths compared without quotes, `..`, doubled
    separators or a missing `.exe` (case kept on Linux and in WSL, another named WSL distribution is
    another program); one detection retry at a time; the low-priority test skips only a job that
    finished.
- [x] **User documentation**: updated `CHANGELOG.md`, `README.md`, `README.zh-CN.md`,
  `docs/guide/README.md`, `docs/guide/README.zh-CN.md`, and screenshots.

## Still open

- [ ] Remote GPU runs have not been tested on a real cluster yet (scheduler directives are unit- and
  mock-tested), nor has remote ORCA version detection at Test Connection.
- [ ] ORCA 7.0.0 natively on Windows or Linux has not been tried.
- [ ] The packaged (PyInstaller) build of this version has not been made or started yet.
