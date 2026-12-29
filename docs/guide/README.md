# Getting started with Orcanvas

[中文](README.zh-CN.md) · [Back to the README](../../README.md)

This guide follows the program from the first start to a finished reaction profile. Every file named
here is in the examples folder (**Help → Open the Examples Folder**, or `examples/` in the source tree).
Orcanvas is tested on ORCA 6.1.1 and 7.0.0 (7.0.0 so far only in WSL on Windows); ORCA 6.0 outputs still read.

**First time here?** Start with the [tutorial](tutorial.md): one small question from building the molecules to finished
figures, in eight steps. This guide is for looking things up.

## 1. First start

![The start page](../screenshots/start.png)

An empty window shows the start page: open a file (or drop it on the window), build a molecule from
SMILES, open an example, or set up ORCA. The line under the buttons says whether ORCA is set up.
Looking at results needs no setup at all; ORCA is only needed to run inputs.

**Setting up ORCA** (Tools → Settings → External programs): choose how ORCA runs —

| Where ORCA is | Settings |
|---|---|
| Windows | *Windows native*, the full path of `orca.exe` |
| WSL | *WSL*, the distribution (e.g. `Ubuntu`), the Linux path (e.g. `/home/me/orca_6_1_1/orca`) and, if ORCA needs it, an environment line such as `source ~/env/orca.sh` (Open MPI paths, `XTBEXE` for xtb) |
| Linux | *Linux native*, the full path and the environment line |

The **Test** button runs ORCA once and shows its version (an installation whose version is not known yet, for
instance from Orcanvas 0.6 settings, is detected in the background when Orcanvas starts). You can add more than one ORCA installation
(for instance ORCA 6.1 and 7.0 side by side; see section 6). `orca_plot`, `orca_vpot` and `orca_2mkl`
make orbital and density cubes. They usually need no setting: Orcanvas takes them from the folder of
the installation that matches the output file's ORCA version (ORCA 6.1's tools cannot read an ORCA 7.0
`.gbw`; ORCA 7.0's `orca_plot` reads a 6.1 `.gbw`, but its `orca_vpot` does not, so the electrostatic
potential needs the same version). Leave the three paths empty (a path that is just the program next to a
configured ORCA, as older versions filled in, is emptied when the settings are read; **Pick Companion
Tools Automatically** empties them too). Enter a path only when they live somewhere else; that
program is then used for every file.

## 2. Reading a result

### Opening files

Three ways, all with the same result:

- **Drop on the window**: with the program open, drag files from Explorer anywhere onto the window
  (start page, 3-D view or the panel) and let go; they are read and opened. Several files at once each
  get their own tab.
- **File → Open** (Ctrl+O), or *Open file…* on the start page; **File → Recent Files** lists the last ones.
- **Drop on the program icon**: drag a file onto `Orcanvas.exe` (or its shortcut), or right-click the
  file → *Open with* → Orcanvas; the program starts with that file open.

Files it opens: ORCA outputs (`.out`, `.log`), Hessians (`.hess`), inputs (`.inp`), trajectories and
structures (`.xyz`, `.allxyz`), cubes (`.cube`, `.cub`), Molden files (`.molden`, `.molden.input`), Gaussian
outputs (`.log`, `.out`), formatted checkpoint files (`.fchk`) and inputs (`.gjf`, `.com`), `.mol`,
`.sdf`, `.mol2`, `.pdb`, `.cif`, POSCAR/CONTCAR (`.vasp`). Large files (long trajectories, big outputs)
are read in the background, so the window never freezes. Opening a file that is already open switches
to its tab and reads it again — handy for following a calculation that is still running.

### Reading an output

Open `02_benzene_optfreq/benzene_optfreq.out`.

![Benzene with its IR spectrum](../screenshots/overview.png)

- **Info**: final energy, integral approximation (`RI-J`, `RIJCOSX`, `RI-JK`, …), GPU use (for ORCA 7),
  HOMO/LUMO, thermochemistry, charges, dipole; for a failed run, the reason (SCF not converged, a wrong
  keyword, a missing program, or an ORCA 7 `... aborting the run` reason) and what to do about it. An output with
  several calculations (`$new_job`, `%compound`) has a *Calculation* list at the top: structure, energy, frequencies,
  orbitals and spectra are always those of the one chosen there. With partly occupied orbitals (CASSCF) these are
  listed instead of HOMO, LUMO and gap.
- **Trajectory**: the optimisation steps with their energies and convergence criteria.
- **Vibrations**: every mode; click one to animate it, export a GIF or MP4.
- **Spectra**: IR, Raman, VCD, UV-Vis, ECD and NMR as the output has them; line shape, width, scaling;
  export as PNG, SVG or CSV. When the output also has the spectrum corrected for spin–orbit coupling, or both CASSCF
  and NEVPT2 states, *States* switches between them.
- **Orbitals**: the orbital list and an energy-level diagram; *Make and show the selected orbital* runs
  `orca_plot` (works with both ORCA 6.1 and 7.0; Orcanvas reads its menu first) and shows the isosurface.
  For `.molden` and `.fchk` files Orcanvas computes orbitals and densities itself, without `orca_plot`.
  Cubes can also be opened directly:

![An orbital isosurface](../screenshots/orbital.png)

Reaction paths (`06_hcn_isomerisation/hcn_irc.out`, NEB outputs) and scans (`04_h2o2_scan`,
`05_water_scan2d`) open with their energy curves (for ORCA 7 IRCs the x-axis is cumulative displacement
in Bohr from the new `SDispl.` column, and `Direction down` IRCs load cleanly; ORCA 6 keeps step number):

![IRC of HCN → HNC](../screenshots/irc.png)

**Gaussian results** open the same way. For orbitals, make a formatted checkpoint file (`formchk job.chk job.fchk`)
and keep it next to the `.log` under the same name; Orcanvas then uses it by itself.

**Hydrogen bonds and close contacts**: **View → Weak Interactions** draws them as dashed lines, with the distances
if you like.

**NBO**: when the output contains NBO results, **Tools → NBO Analysis** lists the donor–acceptor interactions E(2)
and the natural bond orbitals; click a row to highlight its atoms. Natural charges are in **Info** with the others.

## 3. Writing and running an input

**File → New Structure from SMILES** (or open any structure), then **Calculate → Calculation Setup**
(Ctrl+G).

![Calculation setup](../screenshots/job_setup.png)

Choose the task, method, basis, dispersion and solvent; the right side shows the input as it will be
written, and the list under it what would go wrong (an odd electron count, too much memory for the
machine, a missing xtb …). **Save and Run** starts ORCA at low priority; the Jobs tab shows the live
output, and the result opens when it finishes. **Save and Submit to Remote** sends it to a cluster
(Calculate → Remote Servers sets them up: SSH host, user, ORCA path, scheduler, and optionally your own
job script as a template).

Things worth knowing:

- Atom numbers in the dialog are the ones on screen (Settings → General chooses whether they start at 0,
  as ORCA counts, or at 1). The multiscale section repeats the chosen atoms as `O3 H4 H5` so you can check
  them.
- *Follow-up single point* writes a second input (`name_sp.inp`) that runs on the optimised structure
  once the first job has finished normally and converged.
- **Calculate → Continue a Calculation** writes the next input from an output: from its last structure, displaced along
  an imaginary mode, and with the old orbitals (`MORead`) when the `.gbw` file is there. The proposal depends on what
  is wrong with the output; the new input always gets a name of its own.
- An existing `.inp` can be opened and edited in the dialog; whatever the form does not cover is kept as
  written.
- While Orcanvas runs, its icon sits in the notification area (bottom right on Windows): hovering shows
  how many calculations are running, a click brings the window back, and its menu opens a file, shows
  the jobs or quits. When a local or remote calculation ends while the window is in the background, a
  notification pops up. Closing the window still quits the program.

## 4. Comparing many results

**Tools → Energy Table** collects outputs (files or whole folders).

![Energy table](../screenshots/energy_table.png)

- *Compare* picks E, H, G, or G from a single point plus the thermal correction of a frequency run of the
  same structure (found automatically, shown in blue). Both may be in one file (`$new_job`, `%compound`): the row
  is the last calculation, marked `[2/2]`, and the text below names the one the correction is from.
- *Use Selection as Reference*: one row or several (A + B).
- Rows computed with another method are greyed; rows whose atoms differ from the reference are marked
  red with ⚠, and thermochemistry at mixed temperatures is reported above the table.
- *Thermochemistry…* recomputes every frequency run under one set of conditions (temperature, pressure,
  1 mol/L standard state, quasi-RRHO); *Energy diagram…* draws the profile:

![Energy diagram](../screenshots/energy_diagram.png)

### A whole mechanism

**Tools → Reaction Project** keeps the outputs of a mechanism together; [tutorial 2](tutorial2.md) goes through it.

- *Add Folder* pairs each frequency run with the single point on the same structure. *Combine* and *Add Species* make a
  state of several molecules (transition state + water); *Route* tells competing pathways apart.
- The checks look at normal end, convergence, the number of imaginary frequencies, method, solvent, temperature,
  program version, atoms and charge, and whether a single point really used the structure of its frequency run.
- *Export SI* writes the supporting information as Word, Excel and xyz: computational details, energies, imaginary
  frequencies, diagram and coordinates, all read from the outputs.
- *Save* writes a small `.orcrxn` file with the places of the outputs, relative to itself. When outputs have moved,
  *Find Moved Files* finds them again by name.

## 5. The methods section of a paper

**Tools → Methods Section for a Paper** writes the computational details of the open outputs, in English
and in Chinese, ready to paste into a manuscript.

![Methods section](../screenshots/methods.png)

- It reads the ORCA version, functional, dispersion correction, basis set, RI / RIJCOSX / RI-JK and the
  auxiliary basis (including the JK basis reference), solvation model and solvent, the tasks
  (optimization, frequencies, EnGrad, transition state, scan, IRC, NEB, GOAT, MD, TD-DFT, NMR …),
  convergence settings, GPU use (when ORCA 7 ran RI-JK on the GPU), and the temperature, pressure and
  quasi-RRHO treatment of the thermochemistry. It writes only what the outputs confirm.
- Tick several outputs to describe them together, e.g. optimization and frequencies at level A and single
  points at level B, with a sentence on how the Gibbs energies were combined (flagged for you to check).
  If ORCA 6 and ORCA 7 outputs are mixed, a note warns about version differences (such as P86 changing
  in ORCA 7).
- The text cites by number (ORCA 6 and 7 cite the 2012 WIREs paper plus the ORCA 6.0 update paper); the
  reference list is in ACS style (English) and GB/T 7714-2015 (Chinese), and can be exported as BibTeX or
  RIS. Every reference was checked against Crossref by its DOI; some come straight from the list of
  suggested citations ORCA 6.1 and 7.0 print at the end of each output.
- *References*: Concise cites what the methods need (program, functional, basis set, dispersion,
  solvation …); Standard adds the algorithm papers ORCA marks as high priority; Full adds ORCA's suggested
  additional citations.
- *Please check* lists what to complete or confirm by hand: a method missing from the reference library,
  no dispersion correction, a transition state with the wrong number of imaginary frequencies.

## 6. Several ORCA versions and the GPU

Orcanvas is tested on ORCA **6.1.1** and **7.0.0** (7.0.0 so far only in WSL on Windows); ORCA 6.0 outputs still read.
Outputs of other versions open with an "untested version" note. ORCA 5 and earlier are not supported.

### ORCA installations

![ORCA installations in Settings](../screenshots/orca_installs.png)

Under **Tools → Settings → External programs → ORCA Installations**, you can keep several ORCA versions
side by side. Each entry holds a name, how it runs (Windows native / WSL / Linux native), the path, an
optional environment command, and the version detected by the **Test** button. Mark one installation as
the default.

- **Calculation Setup**: **Run with** chooses the installation (or a remote server) and remembers your
  last choice. The preview shows `Input written for ORCA x.y.z`. When no version has been detected yet,
  a **Target version** choice (`ORCA 6` / `ORCA 7`, default 7) appears instead.
- **Remote servers**: **Test Connection** also detects the remote ORCA version, or you can pick ORCA 6 or
  ORCA 7 by hand.
- **Running an existing `.inp`**: when more than one installation is configured, Orcanvas asks which one
  should run it.
- **ORCA 7 syntax and read-back**: Orcanvas knows ORCA-7-only syntax (`SmartSCF`, `COSX26`,
  `NormalPNO/2026`, `TightPNO/2026`, `PAL<n>(<i>x<j>)`, `%irc Direction down`, `* MolFile`, `DHS`,
  `MOIST`/`GSOLV`, `SURFF`, `UseGPU`) and keeps these words as written when reading an ORCA 7 `.inp`
  back. RI-MP2 with `def2-QZVP` writes `def2-QZVPP/C` (`def2-QZVP/C` does not exist in ORCA 6.1.1 or
  7.0.0).
- **SCF solver (ORCA 7)**: **Calculation Setup** offers **SCF solver** (`Default (LeanSCF)`, `SmartSCF`,
  `SmartSCF(AH)`) when targeting ORCA 7 (orbital-gradient convergence check, slightly higher memory).
- **Integral approximation (`RI-JK`)**: **Calculation Setup** offers **Integral approximation**
  (`Default`, `RI-JK`) together with **AuxJK basis** on CPU as well as GPU, for methods with exact (HF)
  exchange (HF, hybrid, meta-hybrid and range-separated hybrid functionals); analytic frequencies with
  `RI-JK` require ORCA 7 (blocked on ORCA 6).
- **DLPNO accuracy**: for DLPNO methods, **Calculation Setup** offers **DLPNO accuracy** (`Default (NormalPNO)`,
  `LoosePNO`, `NormalPNO`, `TightPNO`, and ORCA 7 closed-shell-only `NormalPNO/2026`, `TightPNO/2026`,
  2–4× slower than the standard presets).
- **TS search (DHS, ORCA 7)**: **Calculation Setup** offers **TS search (DHS)** (`DHS-TS` with `%dhs product`
  and optional `OptimizeInitials true`, ORCA 7 only), reusing the NEB product picker; run a `Freq` job on
  the resulting TS structure afterwards to confirm one imaginary mode.
- **Solvation free energy (`GSOLV`, ORCA 7)**: **Calculation Setup** offers **Solvation free energy (GSOLV,
  ORCA 7)** next to the solvent for ORCA 7 + `CPCM` single-point, `Opt`, and `Opt + Freq` jobs (no SMD,
  `%cpcm`, TD-DFT, multiscale, or XTB), and the **Info** panel displays the parsed `dGsolv` in Eh and
  kcal/mol.
- **SURFF force field (`SURFF` / `L-Opt`, ORCA 7)**: **Calculation Setup** offers `SURFF` for ORCA 7 single-point
  and `L-Opt` geometry optimisations (fixed topology, no basis/dispersion/solvent) with an optional **Read
  bonds from a .mol file** (`* MolFile`) checkbox; outputs without coordinate blocks fall back to sibling
  `.xyz` / `_trj.xyz` files. SCF convergence, SCF solver, integral approximation, grid and optimisation
  criteria are greyed out and set back to their defaults, and the GPU box is unticked (a force field has no
  SCF); switching to another method does not bring the old choices back. An `L-Opt` can only fix atoms: ORCA 7.0.0 refuses
  bond, angle and dihedral constraints ("Non Cartesian constraint found").
- **`orca_plot`**: orbitals, densities and TD-DFT densities work with both ORCA 6.1 and 7.0. ORCA 7
  renumbered its interactive menu; Orcanvas reads the menu first instead of assuming fixed item numbers.
  `orca_plot` and `orca_vpot` come from the installation matching the output's ORCA version; when they
  cannot read a `.gbw` from another version, the Orbitals tab says which versions do not match.

### Version-difference warnings

Orcanvas flags the main differences between ORCA 6 and ORCA 7 so results are not mixed by accident:

- **ORCA 7 + BP86 / P86**: warns that P86 changed in ORCA 7 and energies differ from ORCA 6.
- **ORCA 7 + IRC**: warns that ORCA 7 uses different IRC defaults.
- **ORCA 6 target + ORCA-7-only syntax**: flags the ORCA 7 keywords in the dialog.
- **Running an ORCA 7 input with an ORCA 6 installation**: asks for confirmation before starting.
- **Version mismatch after a run**: shows a note if the output's ORCA version differs from the
  installation's configured version: the job's row turns orange with the note, and the status bar and
  the tray notification say it too; no dialog has to be closed.

### GPU acceleration (ORCA 7)

![GPU switch in Calculation Setup](../screenshots/job_gpu.png)

When targeting ORCA 7, **Calculation Setup** offers **Use GPU (ORCA 7, RI-JK only)** together with
**AuxJK basis** (`def2/JKsmall` by default for `def2-SVP`, `def2/JK` otherwise). Turning it on writes
`RI-JK`, `%basis AUXJK`, and `%method UseGPU true`.

Limits to keep in mind:

- **Not offered** for ORCA 6, for range-separated hybrids (`wB97X-D4`, `wB97M-V`, `CAM-B3LYP`,
  `wB97X-3c` — the ORCA manual states their GPU energies are wrong; on water `wB97X-D4` came out
  6 Eh too low), or for methods without exact (HF) exchange: pure functionals such as `PBE`, `BP86`,
  `r2SCAN`, `TPSS` (ORCA 7.0.0 turns RI-JK off for them and stops), "3c" composite methods, double
  hybrids, correlated methods and xtb. A method typed by hand gets the GPU only if it has been checked
  (`B3PW91`, `M06`, `PW6B95`, `BHandHLYP`, `TPSS0`, `r2SCAN0`): other names are refused, because a
  range-separated functional (for instance `wr2SCAN`, `wB2PLYP`) runs to the end on the GPU with energies
  several Eh off and ORCA gives no warning. Without the GPU, RI-JK for an unknown name only gets a warning.
- **What runs on the GPU**: only RI-J/K integral evaluation runs on the GPU; the rest of the job still
  uses the CPU cores, and GPU memory limits the system size.
- **Needs a GPU-enabled ORCA 7 build**: a CPU-only ORCA 7 build ignores `UseGPU true` and runs on the
  CPU; the Info panel then reports `GPU: No`.
- **Checked**: caffeine PBE0/def2-SVP on the GPU gives the same energy as the hand-written reference
  input (within `1e-9 Eh`); water with `HF`, `B3LYP`, `PBE0`, `TPSSh` and `M062X` gives the same energy
  on the GPU as with RI-JK on the CPU (within `1e-11 Eh`); open shells were tried once only (OH radical,
  B3LYP: `7e-8 Eh`, within the default SCF convergence).
- **Cluster job scripts**: when the input contains `UseGPU true`, Orcanvas requests one GPU automatically
  — Slurm `--gres=gpu:1`, PBS Pro `ngpus=1`, Torque `gpus=1`, LSF `-gpu "num=1"`. For Tianhe the GPU
  directive is not known; add it yourself under **Extra directives**.

## 7. When something goes wrong

- **The 3-D view is black, or a file opens but no molecule appears**: usually the OpenGL of the graphics driver;
  also common on remote desktops and in virtual machines. Open **Help → Graphics and Diagnostics**, check
  **Draw the 3-D view with software rendering** and restart. The picture is the same; large systems turn more
  slowly. Orcanvas also offers this by itself when the first structure is not drawn. If the menus cannot be used,
  start it with `Orcanvas.exe --software-gl`.
- **An "Unexpected error" window**: copy the report, or click **Report on GitHub…** to open a filled-in page in
  the browser; you decide whether to submit it. Folder and user names are removed from the report.
- **A bar says that a new version is available**: Orcanvas asks GitHub for the latest version number at most once a
  day. No personal data is sent and nothing is downloaded. Switch it off with **Look for a new version at start** in
  the general settings.
- For any other problem, please add the text of **Help → Graphics and Diagnostics**.

## 8. Letting an AI assistant use Orcanvas

**Help → Connect an AI Assistant** shows the texts to copy, with the right path for your computer:

- **Claude Desktop, Cursor** and other programs with an MCP configuration file: add the entry to that file and restart
  the program. In Claude Desktop the file opens from *Settings → Developer → Edit Config*. If it already has an
  `mcpServers` part, add only the `"orcanvas": {…}` entry to it.
- **Claude Code**: run the command once in a terminal.
- Then ask in plain words, for example "read this output and tell me whether the optimisation converged". The assistant
  can also show pictures of the molecule. Details: [docs/MCP.md](../MCP.md).

An assistant that can run commands on your computer but has no MCP can use `orcanvas-cli.exe`, next to `Orcanvas.exe`,
directly. Give it the path once, for example:

> Use `D:\Programs\Orcanvas\orcanvas-cli.exe` for ORCA files. Run it with `commands` first to see what it can do.

It answers in JSON, opens no window, never replaces an existing file unless told to, and uses the ORCA paths from
your Orcanvas settings. `run` starts real calculations: tell the assistant how many cores it may use. Details:
[docs/CLI.md](../CLI.md).

## 9. Where to go next

- [Tutorial 2](tutorial2.md): a reaction barrier, from transition states to supporting information
- Examples and what each shows: [examples/README.md](../../examples/README.md)
- Problems and ideas: [Issues](https://github.com/TDChouQ/Orcanvas/issues)
