# Getting started with Orcanvas

[中文](README.zh-CN.md) · [Back to the README](../../README.md)

This guide follows the program from the first start to a finished reaction profile. Every file named
here is in the examples folder (**Help → Open the Examples Folder**, or `examples/` in the source tree).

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

The **Test** button runs ORCA once and shows its version. `orca_plot`, `orca_vpot` and `orca_2mkl` are set
the same way (they are next to `orca`); they make orbital and density cubes.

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
structures (`.xyz`, `.allxyz`), cubes (`.cube`, `.cub`), and Gaussian inputs (`.gjf`, `.com`), `.mol`,
`.sdf`, `.mol2`, `.pdb`, `.cif`, POSCAR/CONTCAR (`.vasp`). Large files (long trajectories, big outputs)
are read in the background, so the window never freezes. Opening a file that is already open switches
to its tab and reads it again — handy for following a calculation that is still running.

### Reading an output

Open `02_benzene_optfreq/benzene_optfreq.out`.

![Benzene with its IR spectrum](../screenshots/overview.png)

- **Info**: final energy, HOMO/LUMO, thermochemistry, charges, dipole; for a failed run, the reason
  (SCF not converged, a wrong keyword, a missing program …).
- **Trajectory**: the optimisation steps with their energies and convergence criteria.
- **Vibrations**: every mode; click one to animate it, export a GIF or MP4.
- **Spectra**: IR, Raman, VCD, UV-Vis, ECD and NMR as the output has them; line shape, width, scaling;
  export as PNG, SVG or CSV.
- **Orbitals**: the orbital list and an energy-level diagram; *Make and show the selected orbital* runs `orca_plot` and shows the
  isosurface. Cubes can also be opened directly:

![An orbital isosurface](../screenshots/orbital.png)

Reaction paths (`06_hcn_isomerisation/hcn_irc.out`, NEB outputs) and scans (`04_h2o2_scan`,
`05_water_scan2d`) open with their energy curves:

![IRC of HCN → HNC](../screenshots/irc.png)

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
  same structure (found automatically, shown in blue).
- *Use Selection as Reference*: one row or several (A + B).
- Rows computed with another method are greyed; rows whose atoms differ from the reference are marked
  red with ⚠, and thermochemistry at mixed temperatures is reported above the table.
- *Thermochemistry…* recomputes every frequency run under one set of conditions (temperature, pressure,
  1 mol/L standard state, quasi-RRHO); *Energy diagram…* draws the profile:

![Energy diagram](../screenshots/energy_diagram.png)

## 5. The methods section of a paper

**Tools → Methods Section for a Paper** writes the computational details of the open outputs, in English
and in Chinese, ready to paste into a manuscript.

![Methods section](../screenshots/methods.png)

- It reads the ORCA version, functional, dispersion correction, basis set, RI / RIJCOSX and the auxiliary
  basis, solvation model and solvent, the tasks (optimization, frequencies, transition state, scan, IRC,
  NEB, GOAT, MD, TD-DFT, NMR …), convergence settings, and the temperature, pressure and quasi-RRHO
  treatment of the thermochemistry. It writes only what the outputs confirm.
- Tick several outputs to describe them together, e.g. optimization and frequencies at level A and single
  points at level B, with a sentence on how the Gibbs energies were combined (flagged for you to check).
- The text cites by number; the reference list is in ACS style (English) and GB/T 7714-2015 (Chinese), and
  can be exported as BibTeX or RIS. Every reference was checked against Crossref by its DOI; some come
  straight from the list of suggested citations ORCA 6.1 prints at the end of each output.
- *References*: Concise cites what the methods need (program, functional, basis set, dispersion,
  solvation …); Standard adds the algorithm papers ORCA marks as high priority; Full adds ORCA's suggested
  additional citations.
- *Please check* lists what to complete or confirm by hand: a method missing from the reference library,
  no dispersion correction, a transition state with the wrong number of imaginary frequencies.

## 6. Where to go next

- Examples and what each shows: [examples/README.md](../../examples/README.md)
- Problems and ideas: [Issues](https://github.com/TDChouQ/Orcanvas/issues)
