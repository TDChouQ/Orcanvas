# Orcanvas CLI (`orcanvas-cli`)

Machine-readable command-line interface for Orcanvas. Every call writes one UTF-8 JSON object to stdout (`--help` and `--version` write plain text).

## Invocation

- From source (editable install): `orcanvas-cli COMMAND ...` or `python -m orcanvas.cli COMMAND ...`
- Packaged Windows build: `orcanvas-cli.exe COMMAND ...` (next to `Orcanvas.exe`)
- Global flag (before or after subcommand): `--pretty` indents JSON.
- Call `orcanvas-cli commands` for the live argparse schema and conventions.

`orcanvas-cli mcp` starts an MCP server with the same commands as tools: see [MCP.md](MCP.md).

## Output Envelope & Exit Codes

Success (exit `0`):

```json
{"ok": true, "command": "info", "data": {...}, "notes": []}
```

Error (exit `1` for runtime/file/validation/calculation errors; exit `2` for bad arguments with `code: "usage"`):

```json
{"ok": false, "command": "info", "error": {"code": "file_not_found", "message": "..."}}
```

## Conventions

- **0-based atoms** everywhere (input and output), matching ORCA.
- **Orbital numbers** match the writing program (`first_number + index`: 0-based for ORCA, 1-based for Gaussian).
- **Units in key names**: `_eh` (Hartree), `_ev` (eV), `_cm1` (cm^-1), `_angstrom` (Å), `_deg` (°), `_debye` (D), `_km_mol` (km/mol), `_nm` (nm), `_ppm` (ppm), `_hz` (Hz), `_fs` (fs), `_s` (s), `_k` (K), `_atm` (atm).
- **Non-finite floats** (`NaN`, `Infinity`) serialize as `null`; stray library stdout is redirected to stderr.
- **Several calculations in one output** (`$new_job`, `%compound`): every result belongs to one of them, the last by default. `info` lists them in `steps`; `--step N` (1-based) picks another. `thermo` without `--step` uses the last one that has frequencies and says so in `notes`.
- **Several sets of excited states**: `info` lists them in `state_sets`; the set without spin-orbit coupling is the default, `--states soc` is the corrected one, `--states casscf` or `nevpt2` picks the method.
- **Partly occupied orbitals** (CASSCF, smearing): `homo_number`, `lumo_number` and `gap_ev` are `null`; the orbitals are in `partly_occupied`.
- **`not_read`** in `info` names results that are in the output but not read by Orcanvas (`epr_g`, `epr_a`, `zfs`, `led`).
- **Overwrite safety**: writing commands refuse existing targets (`file_exists`) unless `--force`, and never overwrite their own input files even with `--force`. Written paths are listed in `data.files` as absolute strings. Missing parent directories return `no_folder`.
- **Settings**: `orca`, `run`, `image` and `cube` (for a `.gbw`) use the ORCA paths set in the Orcanvas window and never change them (`ORCANVAS_CONFIG_DIR` names another settings folder).
- **Negative option values** that are not numbers need an equals sign: `--view=-x`.

## Before you start a calculation

- `run` starts a real calculation and answers only when it has ended. Start it in the background and look at it with `status OUTPUT.out`; do not wrap it in a short time limit.
- If the `orcanvas-cli` process is killed from outside, ORCA may go on running. Use `--timeout SECONDS` or Ctrl+C: both stop ORCA too.
- Set `--nprocs` and `--maxcore` (MB per core) to what the user allows; the defaults are 4 cores and 2000 MB.
- `ok: true` from `info` means that the file was read, not that the calculation is good: look at `terminated_normally`, `errors`, `opt_status` and `n_imaginary`.
- A structure from `--smiles` is a force-field guess; optimise it before using energies.

## Commands

| Command | Purpose | Key options |
| --- | --- | --- |
| `commands` | JSON schema of all commands and conventions | `--pretty` |
| `info FILE` | Overview, termination, errors, energies, orbitals, `available` sections | `--step` |
| `data FILE SECTION...` | Extract sections (`structure`, `energies`, `optimization`, `frequencies`, `orbitals`, `charges`, `excited_states`, `thermo`, `nmr`, `scan`, `path`, `md`, `ensemble`, `nbo`, `geometry`, `input`, or `all`) | `--step`, `--states`, `--frame`, `--modes`, `--window`, `--min-e2`, `--measure` |
| `convert [FILE] OUT` | Convert structure (or `--smiles`) to `.xyz`, `.mol`, `.sdf`, `.pdb`, `.gjf`, `.cif`, `.vasp`/`POSCAR` | `--smiles`, `--step`, `--frame`, `--all`, `--force` |
| `thermo FILE...` | Recompute thermochemistry for other conditions | `--step`, `--temperature`, `--pressure`, `--scale`, `--no-qrrho-entropy`, `--qrrho-enthalpy`, `--omega0`, `--alpha`, `--raise-low`, `--concentration`, `--symmetry-number` |
| `energies FILE...` | Compare energies of several outputs | `--quantity e\|h\|g\|g_comb`, `--reference 0[,1]`, `--unit`, `--csv`, `--force` |
| `reaction FILE...` | Reaction project from outputs, folders or one `.orcrxn`: relative energies of the states, checks, diagram, supporting information | `--state NAME[@ROUTE]=SPECIES[+2*SPECIES]` (repeatable, in order), `--reference`, `--title`, `--quantity g\|h\|e_zpe\|e`, `--unit`, `--relocate`, `--save`, `--diagram`, `--si BASE`, `--lang en\|zh`, `--force` |
| `spectrum FILE` | Broadened curve and sticks (`ir`, `raman`, `uvvis`, `ecd`, `vcd`); inline curve capped at 501 points | `--kind`, `--step`, `--states`, `--fwhm`, `--shape`, `--scale`, `--xmin`, `--xmax`, `--points`, `--axis`, `--raman-type`, `--laser-nm`, `--gauge`, `--out` (`.csv`/`.png`), `--force` |
| `cube FILE` | Generate orbital or density `.cube` (`.molden`/`.fchk`/`.log`, or ORCA `.out` + `.gbw`) | `--what homo\|lumo\|N\|eldens\|spindens`, `--out`, `--step`, `--spin`, `--grid`, `--force` |
| `input [FILE]` | Build and validate an ORCA input (from file or `--smiles`) | `--out`, `--smiles`, `--task`, `--method`, `--basis`, `--dispersion`, `--solvation`, `--solvent`, `--charge`, `--multiplicity`, `--nprocs`, `--maxcore`, `--scf`, `--grid`, `--opt-convergence`, `--nroots`, `--triplets`, `--constraint`, `--scan`, `--keywords`, `--block`, `--neb-product`, `--orca-version 6\|7`, `--spec`, `--force` |
| `restart OUTPUT.out [NEW.inp]` | Write an input that continues from an output: last structure, pushed along an imaginary mode, old orbitals | `--step`, `--displace`, `--mode`, `--amplitude`, `--task`, `--orbitals`, `--force` |
| `check INPUT.inp` | Parse and validate an existing `.inp` (`ok: true`, `data.valid` flags errors) | `--orca-version 6\|7` |
| `orca` | List configured ORCA installations (read-only) | `--test` |
| `run INPUT.inp` | Run ORCA, wait, follow linked `_sp.inp` when converged; stderr progress every 30 s | `--orca NAME\|ID`, `--timeout`, `--overwrite`, `--no-followup` |
| `status OUTPUT.out` | Read-only check of a running or finished output | `--lines` |
| `methods FILE...` | Methods paragraph and formatted references (ORCA outputs only) | `--lang en\|zh\|both`, `--scope concise\|standard\|full` |
| `image [FILE] OUT.png` | Picture (`.png`, `.tif`) of the structure, a surface (`--plot homo\|lumo\|N\|eldens\|spindens\|esp`) or a vibration (`--mode N`); nothing opens on screen | `--smiles`, `--step`, `--frame`, `--plot`, `--mode`, `--size WxH`, `--background`, `--style`, `--labels`, `--view`, `--window`, `--lang`, `--force` |

## Examples

### 1. Read a calculation result

```sh
orcanvas-cli info tests/data/orca611/h2o_optfreq.out --pretty
```

```json
{
  "ok": true,
  "command": "info",
  "data": {
    "program": "ORCA",
    "version": "6.1.1",
    "formula": "H2O",
    "natoms": 3,
    "terminated_normally": true,
    "final_energy_eh": -76.321842966722,
    "opt_status": "converged",
    "n_imaginary": 0,
    "lowest_frequency_cm1": 1637.68,
    "gibbs_eh": -76.31830552,
    "homo_number": 4,
    "lumo_number": 5,
    "gap_ev": 9.139188973191283,
    "available": ["structure", "energies", "optimization", "frequencies", "orbitals", "charges", "thermo", "geometry", "input"]
  },
  "notes": []
}
```

### 2. Build and check an input

```sh
orcanvas-cli input tests/data/orca611/h2o_optfreq.xyz --task opt_freq --method B3LYP --basis def2-SVP --out job.inp
orcanvas-cli check job.inp
```

```json
{"ok": true, "command": "input", "data": {"files": [".../job.inp"], "issues": [], "task": "opt_freq", "method": "B3LYP", "basis": "def2-SVP", "charge": 0, "multiplicity": 1, "natoms": 3}, "notes": ["Charge not specified in file; defaulting to 0.", "Multiplicity not specified in file; defaulting to 1."]}
{"ok": true, "command": "check", "data": {"file": ".../job.inp", "valid": true, "task": "opt_freq", "method": "B3LYP", "basis": "def2-SVP", "charge": 0, "multiplicity": 1, "natoms": 3, "issues": []}, "notes": []}
```

### 3. Run and inspect a job

```sh
orcanvas-cli run job.inp --overwrite --timeout 3600
orcanvas-cli status tests/data/orca611/h2o_optfreq.out --lines 5
```

```json
{"ok": true, "command": "status", "data": {"file": ".../h2o_optfreq.out", "size_bytes": 178740, "modified": "2026-12-13T10:23:59+00:00", "seconds_since_change": 875390.96, "finished": true, "terminated_normally": true, "last_energy_eh": -76.321842966722, "n_opt_cycles": 4, "tail": ["..."]}, "notes": []}
```

If `run` fails, it exits `1` with `error.code: "calculation_failed"` and `error.data` containing the `info` object plus the last 20 lines in `tail`.

### 4. Spectrum, cube and picture

```sh
orcanvas-cli spectrum tests/data/orca611/ch2o_tddft.out --kind uvvis --out uv.csv --out uv.png
orcanvas-cli cube tests/data/formats/h2o.molden --what homo --grid 20 --out h2o_homo.cube
orcanvas-cli image tests/data/orca611/h2o_optfreq.xyz h2o.png --size 1600x1200
```

```json
{"ok": true, "command": "spectrum", "data": {"kind": "uvvis", "axis": "nm", "sticks": [{"state": 1, "energy_ev": 4.024543, "wavelength_nm": 308.1, "fosc": 0.0}], "files": [".../uv.csv", ".../uv.png"]}, "notes": []}
{"ok": true, "command": "cube", "data": {"files": [".../h2o_homo.cube"], "what": "homo", "spin": "alpha", "orbital_number": 4, "grid_shape": [20, 20, 20], "min": -0.3839, "max": 0.3839, "suggested_isovalue": 0.05}, "notes": []}
{"ok": true, "command": "image", "data": {"files": [".../h2o.png"], "width": 1600, "height": 1200, "natoms": 3}, "notes": []}
```

### 5. A reaction, and the next input

Run without `--state` first: it lists the species found (named after the files). Every state needs the same atoms.

```sh
orcanvas-cli reaction examples/15_tutorial_reaction \
  --state "enol=vinyl_alcohol_syn+water" --state "TS@direct=ts_direct+water" \
  --state "TS_water@one water=ts_water" --state "acetaldehyde=acetaldehyde+water" \
  --save tautomerisation.orcrxn --diagram diagram.png --si si
orcanvas-cli restart tests/data/orca611/nh3_planar_freq.out nh3_minus.inp --displace --amplitude=-0.2 --task opt_freq
```

`data.issues` holds what the checks found (`level` is `error`, `warning` or `info`). A state whose atoms or charge differ
from the reference has no relative energy.
