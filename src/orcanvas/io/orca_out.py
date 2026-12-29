"""Single-pass streaming parser for ORCA 6 and 7 ``.out`` / ``.log`` files.

The result types live in :mod:`orcanvas.io.orca_types` and the block readers in
:mod:`orcanvas.io.orca_out_blocks`; they are re-exported here for convenience.
"""

from __future__ import annotations

import re
from itertools import islice
from pathlib import Path

import numpy as np

from orcanvas.io.nbo import attach as attach_nbo
from orcanvas.io.nbo import has_nbo
from orcanvas.io.orca_out_blocks import (
    PushbackIter,
    _float_after_colon,
    _parse_au_masses,
    _parse_cartesian_block,
    _parse_hirshfeld,
    _parse_input_echo,
    _parse_ir_spectrum,
    _parse_normal_modes,
    _parse_opt_convergence,
    _parse_orbital_energies,
    _parse_population_block,
    _parse_scan_actual_surface,
    _parse_shielding_summary,
    _parse_tddft_absorption,
    _parse_vib_frequencies,
    attach_rotatory_strengths,
    first_float,
    match_orbital_file,
    parse_cd_table,
    parse_goat_ensemble,
    parse_gsolv_block,
    parse_j_total,
    parse_mode_table,
    parse_nto_block,
    parse_qro_energies,
)
from orcanvas.io.orca_types import (
    FATAL_ERRORS,
    ErrorInfo,
    ExcitedState,
    OptCycle,
    OrbitalSet,
    OrcaResult,
    ScanParameter,
    StepInfo,
    Vibrations,
)
from orcanvas.io.textenc import open_text

__all__ = [
    "ErrorInfo",
    "ExcitedState",
    "OptCycle",
    "OrbitalSet",
    "OrcaResult",
    "ScanParameter",
    "StepInfo",
    "Vibrations",
    "parse_orca_output",
    "parse_orca_steps",
]

_VERSION_RE = re.compile(r"Program Version\s+([0-9][^\s-]*)")
_RUNTIME_RE = re.compile(
    r"TOTAL RUN TIME:\s*(\d+)\s+days\s+(\d+)\s+hours\s+(\d+)\s+minutes\s+(\d+)\s+seconds\s+(\d+)\s+msec"
)
_FLOAT_BEFORE_EH_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*Eh\b")
_ENERGY_TAG_RE = re.compile(r"\s*\(([^)]*)\)")
_TOTAL_ENERGY_TAGS = {"QM/QM2", "QM/MM", "QM/QM2/MM", "QM1/QM2", "QM1/QM2/MM"}
#: the parts of a multiscale energy (anything else in brackets, e.g. "From external program" of
#: ExtOpt, is an ordinary total energy: REVIEW_FABLE_4 S4)
_PART_ENERGY_TAGS = {"L-QM2", "S-QM2", "M-QM2", "MM", "QM", "QM1", "QM2", "L-QM", "S-QM"}
_POINT_GROUP_RE = re.compile(r"Point Group:\s*(\S+?),\s*Symmetry Number:\s*(\d+)")
_THERMO_LABELS = (
    ("Electronic energy", "e_el"),
    ("Thermal vibrational correction", "e_vib"),
    ("Thermal rotational correction", "e_rot"),
    ("Thermal translational correction", "e_trans"),
    ("Thermal Enthalpy correction", "kt"),
    ("Electronic entropy", "ts_el"),
    ("Vibrational entropy", "ts_vib"),
    ("Rotational entropy", "ts_rot"),
    ("Translational entropy", "ts_trans"),
)
_SCAN_DEF_RE = re.compile(
    r"(Bond|Angle|Dihedral)\s*\(([^)]+)\)\s*:\s*range\s*=\s*([+-]?\d+(?:\.\d+)?)\s*\.\.\s*([+-]?\d+(?:\.\d+)?)\s*steps\s*=\s*(\d+)",
    re.IGNORECASE,
)
_JOB_KEYWORDS = {"SP", "ENGRAD", "FREQ", "NUMFREQ", "MD", "SCAN", "TDDFT", "NMR", "EPR", "CASSCF", "L-OPT"}
_ERR_TERM_RE = re.compile(r"ORCA finished by error termination in (\S+)")
_ORCA_ERROR_RE = re.compile(r"Error \(([A-Z_]+)\):\s*(.*)")
_RIJCOSX_ON_RE = re.compile(r"RIJ-COSX\s*\(HFX calculated with COS-X\)\)?\s*\.+\s*on\b")
_BLOCK_ERR_RE = re.compile(r"(?:Unknown identifier|Unrecognized symbol) in (\w+) block", re.IGNORECASE)
_MULT_ERR_RE = re.compile(r"multiplicity \((\d+)\).*number of electrons \((\d+)\)")
_INPUT_CHARGE_RE = re.compile(r"^\s*\*\s*(?:xyz|xyzfile|int|gzmt|molfile|sdffile)\s+([+-]?\d+)\s+(\d+)",
                              re.IGNORECASE | re.MULTILINE)
_RIJK_ON_RE = re.compile(r"RI-JK\s*\(J\+K treated both via RI\)\s*\.+\s*on\b")


#: headings of results that are not read yet -> key (``unread.<key>`` in the interface)
_UNREAD_HEADINGS = {
    "ELECTRONIC G-MATRIX": "epr_g",
    "ZERO-FIELD-SPLITTING TENSOR": "zfs",
    "LOCAL ENERGY DECOMPOSITION FOR DLPNO-CC METHODS": "led",
}
_JOB_MARK_RE = re.compile(r"\${3,}\s*JOB NUMBER\s+(\d+)")
_COMPOUND_MARK_RE = re.compile(r"^\s*COMPOUND JOB\s+(\S+)\s*$")
_BASENAME_RE = re.compile(r"^\s*(?:Basename:|Integral files\s+IntName\s+\.+)\s*(\S+)\s*$")
_CASSCF_SPECTRA_RE = re.compile(r"^CASSCF(?: \((\S+) diagonal energies\))? UV, CD spectra")
_NEW_JOB_RE = re.compile(r"^\s*\$new_job\b", re.IGNORECASE)


def _add_error(result: OrcaResult, code: str, detail: str = "") -> None:
    detail = detail.strip()
    if not any(e.code == code and e.detail == detail for e in result.errors):
        result.errors.append(ErrorInfo(code=code, detail=detail))


#: a row of an IRC / NEB path-summary table ("  12  -1026.2  …", "  TS  -76.3 …")
_SUMMARY_ROW = re.compile(r"^\s*(\d+|TS)\s+-?\d")
_SUMMARY_MAX_LINES = 5000


def parse_orca_output(path: str | Path, step: int | None = None) -> OrcaResult:
    """Parse an ORCA 6 / 7 ``.out`` / ``.log`` file in a single streaming pass.

    Safe on incomplete, running, or crashed jobs: whatever was written is returned and
    ``terminated_normally`` is False.

    An output can hold several calculations (``$new_job``, ``%compound``, ``GSOLV``). They may
    differ in method, charge or structure, so one result never mixes them: ``step`` (1-based)
    picks the calculation, the last one by default; ``OrcaResult.steps`` lists them.
    """
    results = parse_orca_steps(path)
    if step is None:
        return results[-1]
    if not 1 <= step <= len(results):
        raise ValueError(f"{Path(path).name} has {len(results)} calculation(s); there is no number {step}")
    return results[step - 1]


def parse_orca_steps(path: str | Path) -> list[OrcaResult]:
    """Every calculation of an output, in order (one element for an ordinary output)."""
    p = Path(path)
    # what is printed before a calculation starts: version, echoed input, warnings about the input
    seed = OrcaResult()
    results: list[OrcaResult] = []
    marks: list[tuple[str, str]] = []
    mark: tuple[str, str] | None = None
    with open_text(p) as fh:
        it = PushbackIter(fh)
        while True:
            start = it.count
            res, nxt = _parse_section(it, p, seed, mark, start)
            started = bool(res.geometries or res.final_energy is not None or len(res.errors) > len(seed.errors))
            if nxt is not None and (mark is None or not started):
                seed = res                     # a preamble (also the main input of %compound)
            else:
                results.append(res)
                marks.append(mark or ("", ""))
            if nxt is None:
                break
            mark = nxt
    if len(results) == 1 and not marks[0][0]:
        results[0].file_suffix = ""
        return results
    kinds = []
    # GSOLV runs one input twice (gas phase, solution) and calls that two jobs as well
    one_input = not any(_NEW_JOB_RE.match(ln) for ln in seed.input_text.splitlines())
    for k, (res, (kind, _name)) in enumerate(zip(results, marks), start=1):
        if kind == "new_job" and one_input and any("GSOLV" in kw.upper().split() for kw in res.keywords):
            kind = "gsolv"
        kinds.append(kind)
        res.step = k
        res.n_jobs = len(results)
    steps = [StepInfo(number=k, kind=kind, keywords=" ".join(kw.lstrip("! ") for kw in res.keywords),
                      final_energy=res.final_energy, charge=res.charge, multiplicity=res.multiplicity,
                      has_frequencies=res.vibrations is not None, terminated_normally=res.terminated_normally)
             for k, (res, kind) in enumerate(zip(results, kinds), start=1)]
    _set_file_suffixes(results, kinds, [name for _kind, name in marks])
    for res in results:
        res.steps = steps
    return results


def _set_file_suffixes(results: list[OrcaResult], kinds: list[str], names: list[str]) -> None:
    """How each calculation's files (.gbw, _trj.xyz …) are called relative to the output: ORCA
    writes ``job``, ``job_job2``, … for $new_job, ``job_Compound_1``, … for %compound and
    ``job_gas``, ``job`` for GSOLV.  Read from the names ORCA prints when they fit that pattern."""
    for k, (res, kind, name) in enumerate(zip(results, kinds, names), start=1):
        if kind == "compound":
            default, pattern = f"_Compound_{name}", r"_Compound_\S+$"
        elif kind == "gsolv":
            default, pattern = ("_gas" if k < len(results) else ""), r"_gas$"
        else:
            default, pattern = ("" if name == "1" else f"_job{name}"), r"_job\d+$"
        m = re.search(pattern, res.file_suffix)       # still the whole base name here
        res.file_suffix = m.group(0) if m else default


def _step_input(seed: OrcaResult, mark: tuple[str, str]) -> str:
    """The part of the echoed input that belongs to a ``$new_job`` step (all of it for GSOLV,
    which runs one input twice)."""
    parts: list[list[str]] = [[]]
    for ln in seed.input_text.splitlines():
        if _NEW_JOB_RE.match(ln):
            parts.append([])
        else:
            parts[-1].append(ln)
    k = int(mark[1]) - 1 if mark[1].isdigit() else 0
    return "\n".join(parts[min(k, len(parts) - 1)]).strip("\n")


def _parse_section(it: PushbackIter, p: Path, seed: OrcaResult, mark: tuple[str, str] | None,
                   first_line: int) -> tuple[OrcaResult, tuple[str, str] | None]:
    """Read one calculation: up to the end of the output or the line that starts the next one.
    Returns its result and what the next one is (``("new_job", "2")``, ``("compound", "1")``)."""
    result = OrcaResult(version=seed.version, warnings=list(seed.warnings), errors=list(seed.errors))
    main_input = seed.input_text
    if mark is not None and mark[0] == "new_job":
        result.input_text = _step_input(seed, mark)
        result.keywords = [ln.strip() for ln in result.input_text.splitlines() if ln.lstrip().startswith("!")]
    following: tuple[str, str] | None = None
    states: list[ExcitedState] = []             # the absorption table read last
    states_kind = ""

    is_opt = False
    opt_converged_flag = False
    opt_gave_up = False
    pending_energy_idx: int | None = None

    vib_freqs: np.ndarray | None = None
    vib_modes: np.ndarray | None = None
    vib_ir: np.ndarray | None = None
    vib_raman: list[np.ndarray] | None = None
    vib_vcd: np.ndarray | None = None

    in_scan_header = False
    in_thermo = False
    last_energy_idx: int | None = None
    all_step_energies: list[float] = []
    # IRC / NEB "PATH SUMMARY" tables are kept as text, so the reaction-path loader does not
    # have to read the whole output a second time
    summary: list[str] = []
    cap_left = 0                 # lines still to capture (0: not capturing)
    cap_rows = False

    saw_nbo = False
    for line in it:
        if has_nbo(line):
            saw_nbo = True
        if "PATH SUMMARY" in line:
            summary.append(line.rstrip("\n"))
            cap_left, cap_rows = _SUMMARY_MAX_LINES, False
            continue
        if cap_left:
            row = bool(_SUMMARY_ROW.match(line))
            if cap_rows and not row and line.strip():
                cap_left = 0                    # first non-table line after the rows
            else:
                summary.append(line.rstrip("\n"))
                cap_rows = cap_rows or row
                cap_left -= 1
        if result.version is None and "Program Version" in line:
            m = _VERSION_RE.search(line)
            if m:
                result.version = m.group(1)
            continue

        if "WARNING" in line:
            s = line.strip()
            if s not in ("WARNINGS",):
                result.warnings.append(s)

        if "JOB" in line:
            m_job = _JOB_MARK_RE.search(line)
            if m_job:
                following = ("new_job", m_job.group(1))
                break
            m_job = _COMPOUND_MARK_RE.match(line)
            if m_job:
                following = ("compound", m_job.group(1))
                break
        if "Name" in line or "name:" in line:
            m_base = _BASENAME_RE.match(line)
            if m_base:
                result.file_suffix = m_base.group(1)      # cut to the suffix when all is read
                continue

        if "INPUT FILE" in line and line.strip() == "INPUT FILE":
            result.input_text, result.keywords = _parse_input_echo(it)
            continue

        # ---------------------------------------------------------------- errors
        if "INPUT ERROR" in line:
            detail = next(it, "").strip()
            offending = next(it, "").strip()
            _add_error(result, "input_error", f"{detail} {offending}".strip())
            continue
        if "nknown identifier" in line or "Unrecognized symbol" in line:
            if "Unknown identifier %" in line:
                _add_error(result, "unknown_block", line.split("%", 1)[1].strip())
                continue
            m_blk = _BLOCK_ERR_RE.search(line)
            if m_blk:
                token = next(it, "").split(":", 1)[-1].strip()
                # a block that is not closed runs into the "*" of the coordinates or the next "%" / "!"
                code = "missing_end" if token[:1] in ("*", "%", "!", "$") else "unknown_option"
                _add_error(result, code, f"%{m_blk.group(1).lower()}: {token}" if code == "unknown_option"
                           else f"%{m_blk.group(1).lower()}")
            continue
        if "but no coordinates have been read" in line:
            m_blk = re.search(r"Error in \[(\w+)\] block", line)
            _add_error(result, "block_order", f"%{m_blk.group(1).lower()}" if m_blk else "")
            continue
        if "Error : multiplicity" in line:
            m_mult = _MULT_ERR_RE.search(line)
            _add_error(result, "bad_multiplicity",
                       f"{m_mult.group(1)} / {m_mult.group(2)}" if m_mult else line.split(":", 1)[-1])
            continue
        if "Cannot open GBW file:" in line:
            _add_error(result, "file_missing", line.split(":", 1)[1])
            continue
        if "CANNOT OPEN FILE" in line and "!!!" in line:
            nxt = next(it, "")
            if "Filename:" in nxt:
                _add_error(result, "file_missing", nxt.split("Filename:", 1)[1].strip(" !\n"))
            continue
        if line.startswith("Zero distance between atoms"):
            m_at = re.search(r"atoms\s+(\d+)\s+and\s+(\d+)", line)
            _add_error(result, "atoms_overlap", " / ".join(sorted(m_at.groups(), key=int)) if m_at else "")
            continue
        if "There are no" in line and "basis functions on atom number" in line:
            m_bas = re.search(r"no\s+(\S+)\s+basis functions on atom number\s+\d+\s*\((\w+)\)", line)
            _add_error(result, "no_basis", m_bas.group(2) if m_bas else line.strip(" *\n"))
            continue
        if "not enough memory" in line and "Error (" in line:
            _add_error(result, "not_enough_memory", line.split("):", 1)[-1])
            continue
        if "SCF NOT CONVERGED" in line:
            _add_error(result, "scf_not_converged", line.strip(" *\n"))
            continue
        if "Please set the XTBEXE" in line:
            _add_error(result, "xtb_missing", line.strip(" =>:\n"))
            continue
        if "error termination" in line:
            m_et = _ERR_TERM_RE.search(line)
            _add_error(result, "error_termination", m_et.group(1) if m_et else line.strip())
            continue
        if "]: ERROR:" in line:
            text = line.split("]: ERROR:", 1)[1]
            m_aux = re.search(r"needs an (Aux\w+) basis but none was defined", text)
            _add_error(result, "no_aux_basis" if m_aux else "orca_error", m_aux.group(1) if m_aux else text)
            continue
        if "Error (" in line:
            m_err = _ORCA_ERROR_RE.search(line)
            if m_err:
                msg = m_err.group(2).strip()
                if msg not in ("", "... aborting the run"):
                    _add_error(result, "orca_error", f"{m_err.group(1)}: {msg}")
                elif msg == "... aborting the run" and not result.errors:
                    warn = re.sub(r"^WARNING\s*:\s*", "", result.warnings[-1]).strip() if result.warnings else ""
                    _add_error(result, "orca_error", f"{m_err.group(1)}: {warn}" if warn else m_err.group(1))
            continue

        # ---------------------------------------------------------------- SCF settings / GPU
        if line.strip() == "SCF SETTINGS":
            result.integral_approx = ""
            continue
        if "RI-approximation to the Coulomb term is turned on" in line:
            if not result.integral_approx:
                result.integral_approx = "RI-J"
            continue
        if "RIJ-COSX" in line and _RIJCOSX_ON_RE.search(line):
            result.integral_approx = "RIJCOSX"
            continue
        if "RI-JK" in line and _RIJK_ON_RE.search(line):
            result.integral_approx = "RI-JK"
            continue
        if "SETTING UP GPU DATA" in line:
            result.uses_gpu = True
            continue

        # ---------------------------------------------------------------- optimisation
        if "GEOMETRY OPTIMIZATION CYCLE" in line or "Geometry Optimization Run" in line:
            is_opt = True
            continue
        if "THE OPTIMIZATION HAS CONVERGED" in line:
            is_opt = True
            opt_converged_flag = True
            continue
        if "The optimization did not converge" in line or "OPTIMIZATION DID NOT CONVERGE" in line:
            is_opt = True
            opt_converged_flag = False
            opt_gave_up = True
            continue
        if "|Geometry convergence|" in line:
            result.opt_cycles.append(_parse_opt_convergence(it))
            continue

        # ---------------------------------------------------------------- scans
        if "Relaxed Surface Scan" in line and "*" in line:
            in_scan_header = True
            continue
        if in_scan_header:
            m_scan = _SCAN_DEF_RE.search(line)
            if m_scan:
                atoms = tuple(int(tok.strip()) for tok in m_scan.group(2).split(","))
                result.scan_parameters.append(
                    ScanParameter(
                        kind=m_scan.group(1),
                        atoms=atoms,
                        start=float(m_scan.group(3)),
                        end=float(m_scan.group(4)),
                        steps=int(m_scan.group(5)),
                    )
                )
                continue
            if "RELAXED SURFACE SCAN STEP" in line or "There is" in line:
                in_scan_header = False
        if "The Calculated Surface using the 'Actual Energy'" in line:
            surf = _parse_scan_actual_surface(it)
            if surf is not None:
                xs, es = surf
                if not result.scan_parameters:
                    result.scan_parameters.append(
                        ScanParameter(kind="Unknown", atoms=(), start=float(np.min(xs)),
                                      end=float(np.max(xs)), steps=len(es))
                    )
                if xs.ndim == 1:
                    result.scan_parameters[0].values = xs
                    result.scan_parameters[0].energies = es
                else:
                    for k, sp in enumerate(result.scan_parameters[: xs.shape[1]]):
                        sp.values = xs[:, k]
                        sp.energies = es
            continue

        # ---------------------------------------------------------------- geometry / energy
        if line.strip() == "CARTESIAN COORDINATES (A.U.)":
            m_au = _parse_au_masses(it)
            if m_au:
                result.masses = m_au
            continue
        if "CARTESIAN COORDINATES (ANGSTROEM)" in line and line.strip() == "CARTESIAN COORDINATES (ANGSTROEM)":
            mol = _parse_cartesian_block(it)
            if mol is not None:
                result.geometries.append(mol)
                result.energies.append(None)
                pending_energy_idx = len(result.energies) - 1
            continue
        if "FINAL SINGLE POINT ENERGY" in line:
            rest = line.split("ENERGY", 1)[1]
            tag = ""
            m_tag = _ENERGY_TAG_RE.match(rest)
            if m_tag:                    # multiscale: (L-QM2) (S-QM2) (MM) parts, (QM/QM2) (QM/MM) total
                tag, rest = m_tag.group(1).strip().upper(), rest[m_tag.end():]
            val = first_float(rest)
            if val is None:
                continue
            if tag and tag not in _TOTAL_ENERGY_TAGS and tag not in _PART_ENERGY_TAGS:
                tag = ""                 # "(From external program)" and the like: a plain total
            if tag and tag not in _TOTAL_ENERGY_TAGS:
                result.multiscale_parts[tag] = val
                continue
            if tag:                      # the whole system's energy replaces the QM part's
                result.multiscale = tag
                result.multiscale_parts["QM"] = result.final_energy if result.final_energy is not None else val
                result.final_energy = val
                if last_energy_idx is not None:
                    result.energies[last_energy_idx] = val
                continue
            result.final_energy = val
            all_step_energies.append(val)
            if pending_energy_idx is not None and result.energies[pending_energy_idx] is None:
                result.energies[pending_energy_idx] = val
                last_energy_idx = pending_energy_idx
                pending_energy_idx = None
            continue

        if line.startswith("Size of QMMM System") and "..." in line:
            v = first_float(line.split("...", 1)[1])
            if v is not None:
                result.multiscale_parts["natoms"] = v
            continue
        if line.startswith(("QM1 Subsystem", "QM Subsystem ")) and "..." in line and result.qm_atoms is None:
            try:
                result.qm_atoms = [int(t) for t in line.split("...", 1)[1].split()]
            except ValueError:
                pass
            continue
        if line.startswith("Charge of total system") and "..." in line:
            v = first_float(line.split("...", 1)[1])
            if v is not None:
                result.multiscale_parts["charge_total"] = v
            continue
        if "Total Charge" in line and "Charge" in line:
            try:
                result.charge = int(line.split()[-1])
            except (ValueError, IndexError):
                pass
            continue
        if "Multiplicity" in line and "Mult" in line and "...." in line:
            try:
                result.multiplicity = int(line.split()[-1])
            except (ValueError, IndexError):
                pass
            continue
        if "Expectation value of <S**2>" in line:
            val = _float_after_colon(line)
            if val is not None:
                result.s2 = val
            continue

        # ---------------------------------------------------------------- orbitals / charges
        if line.strip() == "ORBITAL ENERGIES":
            orbs = _parse_orbital_energies(it)
            if orbs is not None:
                result.orbitals = orbs
            continue
        if "MULLIKEN ATOMIC CHARGES" in line:
            s = line.strip()
            if s in ("MULLIKEN ATOMIC CHARGES", "MULLIKEN ATOMIC CHARGES AND SPIN POPULATIONS"):
                c, sp = _parse_population_block(it, has_spin="SPIN" in s)
                if c is not None:
                    result.mulliken_charges, result.mulliken_spins = c, sp
                continue
        if "LOEWDIN ATOMIC CHARGES" in line:
            s = line.strip()
            if s in ("LOEWDIN ATOMIC CHARGES", "LOEWDIN ATOMIC CHARGES AND SPIN POPULATIONS"):
                c, sp = _parse_population_block(it, has_spin="SPIN" in s)
                if c is not None:
                    result.loewdin_charges, result.loewdin_spins = c, sp
                continue
        if line.strip() == "CHELPG Charges":
            c, _sp = _parse_population_block(it, has_spin=False)
            if c is not None:
                result.chelpg_charges = c
            continue
        if line.strip() == "MBIS ANALYSIS":
            c, sp = _parse_hirshfeld(it, spin_column=4)
            if c is not None:
                result.mbis_charges = c
                result.mbis_spins = sp if result.multiplicity not in (None, 1) else None
            continue
        if line.strip() == "HIRSHFELD ANALYSIS":
            c, sp = _parse_hirshfeld(it)
            if c is not None:
                result.hirshfeld_charges = c
                result.hirshfeld_spins = sp if result.multiplicity not in (None, 1) else None
            continue
        if line.startswith("Total Dipole Moment"):
            vals = line.split(":", 1)[-1].split()
            try:
                result.dipole_vector_au = np.asarray([float(v) for v in vals[:3]])
            except ValueError:
                pass
            continue
        if "Magnitude (Debye)" in line:
            val = _float_after_colon(line)
            if val is not None:
                result.dipole_debye = val
            continue
        if line.startswith("CPCM Dielectric"):
            val = _float_after_colon(line)
            if val is not None:
                result.solvation_energy = val
            continue
        if line.strip() == "SOLVATION FREE ENERGY (GSOLV)":
            gsolv = parse_gsolv_block(it)
            if "gas_eh" in gsolv:
                result.gsolv_gas_eh = gsolv["gas_eh"]
            if "solution_eh" in gsolv:
                result.gsolv_solution_eh = gsolv["solution_eh"]
            if "gsolv_eh" in gsolv:
                result.gsolv_eh = gsolv["gsolv_eh"]
            if "thermal_eh" in gsolv:
                result.gsolv_thermal_eh = gsolv["thermal_eh"]
            continue

        # ---------------------------------------------------------------- vibrations
        if "VIBRATIONAL FREQUENCIES" in line and line.strip() == "VIBRATIONAL FREQUENCIES":
            freqs = _parse_vib_frequencies(it)
            if freqs is not None:
                vib_freqs = freqs
                vib_modes = None
                vib_ir = np.full(len(freqs), np.nan, dtype=np.float64)
                vib_raman, vib_vcd = None, None
                result.n_vibration_blocks += 1
            continue
        if "NORMAL MODES" in line and line.strip() == "NORMAL MODES":
            if vib_freqs is not None:
                modes = _parse_normal_modes(it, len(vib_freqs))
                if modes is not None:
                    vib_modes = modes
            continue
        if "IR SPECTRUM" in line and line.strip() == "IR SPECTRUM":
            if vib_freqs is not None:
                vib_ir = _parse_ir_spectrum(it, len(vib_freqs))
            continue
        if line.strip() == "RAMAN SPECTRUM" and vib_freqs is not None:
            vib_raman = parse_mode_table(it, len(vib_freqs), 2)      # activity, depolarisation
            continue
        if line.strip() == "VCD SPECTRUM CALCULATION" and vib_freqs is not None:
            cols = parse_mode_table(it, len(vib_freqs), 1)
            vib_vcd = cols[0] if cols else None
            continue

        # ---------------------------------------------------------------- thermochemistry
        if line.startswith("THERMOCHEMISTRY AT"):
            in_thermo = True
            result.thermo_terms = {}
            continue
        if in_thermo:
            if line.startswith("Point Group:") and "Symmetry Number" in line:
                m = _POINT_GROUP_RE.search(line)
                if m:
                    result.point_group = m.group(1)
                    result.symmetry_number = int(m.group(2))
                continue
            if line.startswith("Quasi RRHO") and "..." in line:
                result.thermo_terms["qrrho"] = 1.0 if "true" in line.lower() else 0.0
                continue
            if line.startswith("Cut-Off Frequency") and "..." in line:
                v = first_float(line.split("...", 1)[1])
                if v is not None:
                    result.thermo_terms["cutoff"] = v
                continue
            key = next((k for lab, k in _THERMO_LABELS if line.startswith(lab)), None)
            if key and "..." in line:
                m = _FLOAT_BEFORE_EH_RE.search(line)
                if m:
                    result.thermo_terms[key] = float(m.group(1))
                continue
            if line.startswith("G-E(el)"):
                in_thermo = False               # the section's last line
        if line.startswith("Temperature") and "..." in line and " K" in line:
            result.temperature_k = first_float(line.split("...", 1)[1])
            if result.temperature_k is not None:
                result.thermo_temperatures.append(result.temperature_k)
            continue
        if line.startswith("Pressure") and "..." in line and "atm" in line:
            result.pressure_atm = first_float(line.split("...", 1)[1])
            continue
        if "Zero point energy" in line and "Eh" in line:
            m = _FLOAT_BEFORE_EH_RE.search(line)
            if m:
                result.zpe = float(m.group(1))
            continue
        if "Total Enthalpy" in line or "Total enthalpy" in line:
            m = _FLOAT_BEFORE_EH_RE.search(line)
            if m:
                result.enthalpy = float(m.group(1))
            continue
        if "Total entropy correction" in line:
            m = _FLOAT_BEFORE_EH_RE.search(line)
            if m:
                result.entropy_correction = float(m.group(1))
            continue
        if line.startswith("G-E(el)"):
            m = _FLOAT_BEFORE_EH_RE.search(line)
            if m:
                result.gibbs_correction = float(m.group(1))
            continue
        if "Final Gibbs free energy" in line or "Final Gibbs free enthalpy" in line:
            m = _FLOAT_BEFORE_EH_RE.search(line)
            if m:
                result.gibbs_energy = float(m.group(1))
            continue

        # ---------------------------------------------------------------- excited states
        if "CASSCF" in line and "UV, CD spectra" in line:
            m_cas = _CASSCF_SPECTRA_RE.match(line)
            if m_cas:
                states_kind = m_cas.group(1) or "CASSCF"
            continue
        if "ABSORPTION SPECTRUM VIA TRANSITION ELECTRIC DIPOLE MOMENTS" in line:
            states = _parse_tddft_absorption(it)
            if states and "SOC CORRECTED" in line:
                result.state_sets[f"{states_kind}+SOC"] = states
            elif states and "SOC" not in line:
                result.excited_states, result.states_kind = states, states_kind
                result.state_sets[states_kind] = states
                result.state_sets.pop(f"{states_kind}+SOC", None)      # of an earlier geometry
            continue
        if "Tamm-Dancoff approximation" in line and "..." in line:
            result.tddft_tda = "operative" in line
            continue
        if line.startswith("NATURAL TRANSITION ORBITALS FOR STATE"):
            try:
                nto = parse_nto_block(it, int(line.split()[-1]))
            except ValueError:
                nto = None
            if nto is not None:
                result.nto_states = [n for n in result.nto_states if n.state != nto.state] + [nto]
            continue
        if "were saved in" in line and "***" in line:
            hit = match_orbital_file(line)
            if hit:
                result.orbital_files[hit[0]] = hit[1]
            continue
        if "# Final ensemble info #" in line:
            result.goat_ensemble, result.goat_info = parse_goat_ensemble(it)
            continue
        if line.startswith("Orbital Energies of Quasi-Restricted MO"):
            result.qro_orbitals = parse_qro_energies(it)
            continue
        if "CD SPECTRUM VIA TRANSITION" in line and states:
            attach_rotatory_strengths(states, parse_cd_table(it),
                                      velocity="VELOCITY" in line)
            continue

        # ---------------------------------------------------------------- NMR
        if "CHEMICAL SHIELDING SUMMARY" in line:
            rows = _parse_shielding_summary(it)
            if rows:
                result.nmr_shieldings = rows   # a later job's table replaces an earlier one
            continue
        if line.lstrip().startswith("J[") and "(Total)" in line:
            jt = parse_j_total(line)
            if jt is not None:
                a, b, j = jt
                result.nmr_couplings[(min(a, b), max(a, b))] = j
            continue

        key = _UNREAD_HEADINGS.get(line.strip())
        if key is None and "HYPERFINE STRUCTURE" in line and line.startswith("ELECTRIC AND MAGNETIC"):
            key = "epr_a"
        if key is not None:
            if key not in result.unread:
                result.unread.append(key)
            continue

        if "ORCA TERMINATED NORMALLY" in line:
            result.terminated_normally = True
            continue
        if "TOTAL RUN TIME:" in line:
            m = _RUNTIME_RE.search(line)
            if m:
                d, h, mn, sec, ms = (int(g) for g in m.groups())
                result.run_time_s = d * 86400.0 + h * 3600.0 + mn * 60.0 + sec + ms / 1000.0
            continue

    if following is not None:
        # ORCA went on to the next calculation; "TERMINATED NORMALLY" is printed once, at the end
        result.terminated_normally = not any(e.code in FATAL_ERRORS for e in result.errors)
    if not result.input_text:                    # ORCA stopped before echoing this step's input
        result.input_text, result.keywords = main_input, list(seed.keywords)
    if result.scan_parameters:
        result.scan_parameter = result.scan_parameters[0]

    tokens = {t.upper() for kw in result.keywords for t in kw.lstrip("!").split()}
    result.job_types = sorted(
        t for t in tokens
        if t in _JOB_KEYWORDS or t.startswith(("NEB", "GOAT", "OPT", "IRC"))
    )
    # GOAT and NEB run many internal optimisations whose individual (non-)convergence
    # messages say nothing about the job as a whole.
    if any(t.startswith(("GOAT", "NEB")) for t in tokens):
        is_opt = False

    if is_opt:
        result.opt_converged = opt_converged_flag
        if opt_converged_flag:
            result.opt_status = "converged"
        elif opt_gave_up or result.terminated_normally:
            result.opt_status = "not_converged"
            _add_error(result, "opt_not_converged")
        else:
            result.opt_status = "incomplete"

    # Fallback charge/multiplicity from echoed input if the file ends before SCF setup
    # (a %compound step has no coordinates of its own: they are in the main input)
    if (result.charge is None or result.multiplicity is None) and result.input_text:
        m_cm = _INPUT_CHARGE_RE.search(result.input_text) or _INPUT_CHARGE_RE.search(main_input)
        if m_cm:
            if result.charge is None:
                result.charge = int(m_cm.group(1))
            if result.multiplicity is None:
                result.multiplicity = int(m_cm.group(2))

    if result.multiscale and result.geometries:
        _keep_whole_system(result, p)
    elif not result.geometries and all_step_energies:
        result.step_energies = all_step_energies
    c_val = result.charge if result.charge is not None else 0
    if result.multiscale and result.multiscale_parts.get("charge_total") is not None:
        c_val = int(result.multiscale_parts["charge_total"])
    m_val = result.multiplicity if result.multiplicity is not None else 1
    for geom in result.geometries:
        geom.charge = c_val
        geom.multiplicity = m_val

    if vib_freqs is not None:
        nmodes = len(vib_freqs)
        natoms = nmodes // 3
        if vib_modes is None:
            vib_modes = np.zeros((nmodes, natoms, 3), dtype=np.float64)
        if vib_ir is None:
            vib_ir = np.full(nmodes, np.nan, dtype=np.float64)
        result.vibrations = Vibrations(frequencies=vib_freqs, modes=vib_modes, ir_intensity=vib_ir,
                                       raman_activity=vib_raman[0] if vib_raman else None,
                                       raman_depolarization=vib_raman[1] if vib_raman else None,
                                       vcd=vib_vcd)
        if result.masses and len(result.masses) == natoms:
            result.vibrations.masses = np.asarray(result.masses, dtype=np.float64)

    if saw_nbo:
        with open_text(p) as fh:
            attach_nbo(result, islice(fh, first_line, None if following is None else it.count))

    result.path_summary = "\n".join(summary)
    if result.goat_ensemble and result.goat_info.get("lowest_eh") is not None:
        # GOAT's result is its lowest conformer; the last single point printed belongs to the
        # optimisation of the starting structure before the search (kept as start_eh)
        result.goat_info["start_eh"] = result.final_energy
        result.final_energy = float(result.goat_info["lowest_eh"])
    return result, following


def _whole_from_input(result: OrcaResult, path: Path):
    """The whole system as the echoed input gives it (``* xyz`` lines or ``* xyzfile``)."""
    lines = result.input_text.splitlines() if result.input_text else []
    for k, ln in enumerate(lines):
        m = re.match(r"^\s*\*\s*xyzfile\s+\S+\s+\S+\s+(\S+)", ln, re.I)
        if m:
            from orcanvas.io.xyz import read_xyz

            f = (path.parent / m.group(1).strip('"')).resolve()
            try:
                frames = read_xyz(f)
            except (OSError, ValueError):
                return None
            return frames[0].molecule.copy() if frames else None
        if re.match(r"^\s*\*\s*xyz\s+-?\d+\s+\d+\s*$", ln, re.I):
            sym, xyz = [], []
            for row in lines[k + 1:]:
                t = row.split()
                if not t or t[0] == "*":
                    break
                try:
                    xyz.append([float(t[1]), float(t[2]), float(t[3])])
                except (IndexError, ValueError):
                    return None
                sym.append(re.sub(r"[^A-Za-z]", "", t[0]).capitalize())
            from orcanvas.core.molecule import Molecule

            return Molecule(symbols=sym, coords=np.array(xyz, float)) if sym else None
    return None


def _keep_whole_system(result: OrcaResult, path: Path) -> None:
    """A multiscale run also prints the coordinates of its QM part (once for each level): keep
    the whole system's structures, each with the step's total energy (the last one printed
    before the next whole-system structure).  A single point prints only the QM part: the
    whole system then comes from the echoed input."""
    n_total = int(result.multiscale_parts.get("natoms") or 0)
    if n_total and all(g.natoms < n_total for g in result.geometries):
        whole = _whole_from_input(result, path)
        if whole is not None and whole.natoms == n_total:
            # one QM-part block per step, each followed by the step's total energy (REVIEW_FABLE_4 B2)
            n_qm = max(g.natoms for g in result.geometries)
            steps = [e for g, e in zip(result.geometries, result.energies) if g.natoms == n_qm and e is not None]
            result.step_energies = steps
            result.whole_from_input = True
            # the structure is the starting one: pair it with the starting energy, not the final one
            result.geometries, result.energies = [whole], [steps[0] if steps else result.final_energy]
            return
    n_full = max(g.natoms for g in result.geometries)
    geoms, energies = [], []
    for g, e in zip(result.geometries, result.energies):
        if g.natoms == n_full:
            geoms.append(g)
            energies.append(e)
        elif geoms and e is not None:
            energies[-1] = e
    result.geometries, result.energies = geoms, energies
