"""Build ORCA input files from a :class:`JobSpec` (pure Python, no Qt)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from orcanvas.core.molecule import Molecule
from orcanvas.inputgen.blocks import Block, split_blocks
from orcanvas.inputgen.catalog import (
    CONSTRAINT_TASKS,
    GSOLV_TASKS,
    INTEGRAL_APPROXIMATIONS,
    IRC_DIRECTIONS,
    MAX_NROOTS,
    MD_THERMOSTATS,
    GPU_VERIFIED_HYBRIDS,
    METHOD_BY_KEYWORD,
    NO_EXACT_EXCHANGE,
    OPT_CONVERGENCE,
    OPT_CONVERGENCE_TASKS,
    PNO_2026_PRESETS,
    PNO_PRESETS,
    SCF_SOLVERS,
    SURFF_TASKS,
    TASKS,
)
from orcanvas.inputgen.versions import (
    IRC_DEFAULTS_CHANGED_IN_7,
    P86_FUNCTIONALS,
    available,
    default_auxjk,
    has_pal_groups,
    is_range_separated,
    needs_orca7,
    target_major,
)


@dataclass
class ScanCoordinate:
    """One relaxed-scan coordinate. ``atoms`` are 0-based ORCA indices (2 = bond, 3 = angle, 4 = dihedral)."""

    atoms: tuple[int, ...]
    start: float
    end: float
    steps: int

    @property
    def kind(self) -> str:
        return {2: "B", 3: "A", 4: "D"}.get(len(self.atoms), "?")


@dataclass
class Constraint:
    """Fix a bond/angle/dihedral (2/3/4 atoms) or a Cartesian position (1 atom) during optimisation."""

    atoms: tuple[int, ...]


@dataclass
class JobSpec:
    """Everything the generator needs to write an ORCA 6.1 input."""

    task: str = "opt_freq"
    method: str = "r2SCAN-3c"
    basis: str = "def2-TZVP"
    dispersion: str = "auto"  # auto | none | D3BJ | D3ZERO | D4
    solvation: str = "none"  # none | CPCM | SMD
    solvent: str = "water"
    #: ORCA 7 solvation free energy in one run (GSOLV, CPCM + MOIST)
    gsolv: bool = False
    charge: int = 0
    multiplicity: int = 1
    scf: str = "default"  # default | TightSCF | VeryTightSCF
    #: ORCA 7 SCF solver: "" = ORCA's default (LeanSCF) | "SmartSCF" | "SmartSCF(AH)"
    scf_solver: str = ""
    #: Integral approximation: "" = ORCA's default for the method | "RI-JK"
    integral: str = ""
    #: DLPNO accuracy preset: "" = ORCA's default (NormalPNO) | LoosePNO | NormalPNO | TightPNO | NormalPNO/2026 | TightPNO/2026
    pno_preset: str = ""
    grid: str = "default"  # default | DefGrid3
    opt_convergence: str = "default"  # default | LooseOpt | TightOpt | VeryTightOpt
    nprocs: int = 4
    maxcore_mb: int = 2000
    nroots: int = 10
    triplets: bool = False
    tda: bool = True
    scans: list[ScanCoordinate] = field(default_factory=list)
    constraints: list[Constraint] = field(default_factory=list)
    extra_keywords: str = ""
    #: free-form % blocks typed by the user, written after the generated blocks (so their
    #: settings win) — %eprnmr goes after the coordinates, where ORCA requires it
    extra_blocks: str = ""
    title: str = ""
    # --- IRC
    irc_direction: str = "both"          # both | forward | backward
    irc_maxiter: int = 100
    #: initial Hessian: "" = compute it, else the path of a .hess file (e.g. from the OptTS run)
    irc_hess_file: str = ""
    # --- NEB-TS / NEB-CI / DHS-TS (the start is the structure on screen)
    neb_product: Molecule | None = None
    neb_ts_guess: Molecule | None = None
    neb_images: int = 8
    neb_preopt_ends: bool = True
    #: DHS-TS (ORCA 7): optimise reactant and product end points first (%dhs OptimizeInitials true)
    dhs_preopt_ends: bool = False
    # --- molecular dynamics
    md_temperature_k: float = 300.0
    md_timestep_fs: float = 0.5
    md_steps: int = 2000
    md_thermostat: str = "CSVR"          # CSVR | Berendsen | none
    md_timecon_fs: float = 20.0
    md_dump_stride: int = 1
    # --- thermochemistry of frequency runs (written only when not ORCA's defaults)
    freq_temperature: float = 298.15
    freq_pressure: float = 1.0
    #: keywords of a single point run on the optimised structure afterwards ($new_job); ""= none
    followup: str = ""
    #: anything after the first job the form does not understand (kept verbatim at the end)
    trailing: str = ""
    # --- multiscale (see inputgen/multiscale.py): "" | "qm2" | "qmmm"
    multiscale: str = ""
    qm2_method: str = "XTB"
    qm2_custom_method: str = ""
    qm2_custom_basis: str = ""
    qm_atoms: list[int] = field(default_factory=list)       # 0-based
    qm2_atoms: list[int] = field(default_factory=list)      # QM/QM2/MM: the middle layer
    active_atoms: list[int] = field(default_factory=list)   # 0-based; empty = ORCA's default
    #: charge / multiplicity of the whole system (``charge`` / ``multiplicity`` are then the QM part's)
    charge_total: int | None = None
    mult_total: int | None = None
    ff_file: str = ""                     # ORCAFF.prms for QM/MM and QM/QM2/MM
    embedding: str = ""                   # "" (electrostatic, ORCA's default) | mechanical
    #: Target ORCA version (e.g. "7.0.0", "7", "6"); carried for version-aware input generation
    orca_version: str = ""
    #: ORCA 7 GPU acceleration (NVIDIA cuEST, RI-JK only)
    use_gpu: bool = False
    #: JK auxiliary basis for RI-JK / GPU runs ("" = versions.default_auxjk(basis))
    auxjk: str = ""
    #: ORCA 7 SURFF: write perceived bonds to <stem>.mol and use * MolFile instead of inline coordinates
    topology_from_mol: bool = False


@dataclass
class Issue:
    """A validation problem: ``level`` is ``"error"`` (input would fail) or ``"warning"``."""

    level: str
    code: str
    params: dict = field(default_factory=dict)


def _electron_count(mol: Molecule, charge: int) -> int:
    from orcanvas.core.elements import atomic_number

    return sum(atomic_number(s) for s in mol.symbols) - charge


#: warn when ORCA would ask for more than this share of the machine's memory
MEMORY_WARN_FRACTION = 0.6

#: Method families whose SCF can use RI-JK (CPU) or ORCA 7's GPU path; the method must also
#: contain exact exchange (``MethodInfo.exact_exchange``), see :func:`exact_exchange`.
RIJK_FAMILIES: frozenset[str] = frozenset({"hf", "dft_hybrid", "dft_rsh", "dft_meta", "dft_gga"})
#: Hand-typed methods that never use RI-JK for their SCF (composite, correlated, tight binding).
_NO_RIJK_PREFIXES: tuple[str, ...] = (
    "DLPNO", "XTB", "GFN", "RI-MP2", "MP2", "CCSD", "DSD-", "REVDSD-", "B2GP", "B2PLYP", "PWPB95", "SURFF",
)
_RIJK_WORDS: frozenset[str] = frozenset({"RI-JK", "RIJK"})
_RIJK_CONFLICT_RI_WORDS: frozenset[str] = frozenset({
    "RIJCOSX",
    "COSX26",
    "COSX",
    "RIJONX",
    "RI",
    "RIJ",
    "RI-J",
    "SPLIT-RI-J",
    "SPLITRIJ",
    "NORI",
    "NO-RI",
    "NORIJ",
    "NORIJK",
    "NORIJCOSX",
})


def _is_rijk_conflict_ri(word: str) -> bool:
    up = word.upper()
    return up in _RIJK_CONFLICT_RI_WORDS or up.startswith(("NORI", "NO-RI"))


def _rijk_conflicting_keywords(extra_keywords: str) -> list[str]:
    text = extra_keywords.strip().lstrip("!").strip()
    return [tok for tok in text.split() if _is_rijk_conflict_ri(tok)]


def _gpu_active(spec: JobSpec) -> bool:
    return spec.use_gpu and available("useGPU", target_major(spec.orca_version))


def _rijk_active(spec: JobSpec) -> bool:
    """True when the builder writes ``RI-JK`` + ``%basis AUXJK`` (explicit RI-JK or active GPU)."""
    if is_surff_method(spec.method):          # a force field has no SCF
        return False
    return spec.integral == "RI-JK" or _gpu_active(spec)


def _computes_analytic_hessian(spec: JobSpec) -> bool:
    """True when ``spec`` runs an analytic Hessian / frequency calculation."""
    if spec.task in FREQ_TASKS:
        return True
    if spec.task == "irc" and not spec.irc_hess_file:
        return _initial_hessian(spec) == "calc_anfreq"
    return False


def _scf_solver_active(spec: JobSpec) -> bool:
    return (spec.scf_solver in SCF_SOLVERS[1:] and available("smartscf", target_major(spec.orca_version))
            and not is_surff_method(spec.method))


def is_surff_method(method: str) -> bool:
    """True when ``method`` is the ORCA 7 SURFF force field."""
    return method.strip().upper() == "SURFF"


def _molfile_active(spec: JobSpec) -> bool:
    """True when the builder writes ``* MolFile <c> <m> <stem>.mol`` and an auxiliary ``.mol`` file."""
    return is_surff_method(spec.method) and spec.topology_from_mol


def _gsolv_active(spec: JobSpec) -> bool:
    """True when the builder adds ``GSOLV`` to the ``!`` line (ORCA 7 + CPCM)."""
    return (
        spec.gsolv
        and available("moist", target_major(spec.orca_version))
        and spec.solvation == "CPCM"
        and not is_surff_method(spec.method)
    )


def _is_xtb_method(method: str) -> bool:
    """True when ``method`` is an XTB / GFN tight-binding method (incompatible with MOIST/GSOLV)."""
    up = method.strip().upper()
    if not up:
        return False
    info = METHOD_BY_KEYWORD.get(up)
    if info is not None and info.family == "semiempirical":
        return True
    return "XTB" in up or up.startswith("GFN")


def gsolv_errors(
    *,
    orca_version: str,
    solvation: str,
    solvent: str,
    task: str,
    method: str,
    multiscale: str = "",
    extra_blocks: str = "",
) -> list[tuple[str, dict]]:
    """Return ``[(issue_code, params), ...]`` explaining why ``GSOLV`` is not allowed."""
    errs: list[tuple[str, dict]] = []
    if not available("moist", target_major(orca_version)):
        errs.append(("gsolv_needs_orca7", {}))
    if solvation == "SMD":
        errs.append(("gsolv_no_smd", {}))
    elif solvation != "CPCM" or not solvent.strip():
        errs.append(("gsolv_needs_cpcm", {}))
    if extra_blocks.strip():
        blocks, _ = split_blocks(extra_blocks)
        if any(b.name == "cpcm" for b in blocks):
            errs.append(("gsolv_no_cpcm_block", {}))
    if task == "freq":
        errs.append(("gsolv_freq_needs_opt", {}))
    elif task == "tddft":
        errs.append(("gsolv_no_tddft", {}))
    elif task not in GSOLV_TASKS:
        errs.append(("gsolv_unsupported_task", {"task": task}))
    if multiscale:
        errs.append(("gsolv_no_multiscale", {}))
    if _is_xtb_method(method):
        errs.append(("gsolv_no_xtb", {"method": method}))
    if is_surff_method(method):
        errs.append(("gsolv_no_surff", {}))
    return errs


def is_dlpno_method(method: str) -> bool:
    """True when ``method`` is a DLPNO method (name starts with ``DLPNO``, case-insensitive)."""
    return method.strip().upper().startswith("DLPNO")


def is_pno2026_preset(preset: str) -> bool:
    """True when ``preset`` is an ORCA 7 ``*/2026`` DLPNO accuracy preset."""
    return preset in PNO_2026_PRESETS


def _pno_preset_active(spec: JobSpec) -> bool:
    if not spec.pno_preset or spec.pno_preset not in PNO_PRESETS[1:]:
        return False
    if not is_dlpno_method(spec.method):
        return False
    if is_pno2026_preset(spec.pno_preset) and not available("pno2026", target_major(spec.orca_version)):
        return False
    return True


def pno2026_errors(
    orca_version: str,
    multiplicity: int,
    *,
    multiscale: str = "",
    mult_total: int | None = None,
) -> list[tuple[str, dict]]:
    """Return ``[(issue_code, params), ...]`` explaining why ``*/2026`` PNO presets are not allowed."""
    errs: list[tuple[str, dict]] = []
    if not available("pno2026", target_major(orca_version)):
        errs.append(("pno2026_needs_orca7", {}))
    open_shell = multiplicity != 1 or (bool(multiscale) and mult_total is not None and mult_total != 1)
    if open_shell:
        errs.append(("pno2026_closed_shell_only", {}))
    return errs


def _uses_p86(spec: JobSpec) -> bool:
    """True when ``spec`` selects or types a P86 correlation functional (case-insensitive)."""
    method = spec.method.strip()
    if method.upper() in P86_FUNCTIONALS:
        return True
    tokens = method.split() + spec.extra_keywords.strip().lstrip("!").strip().split()
    return any(tok.upper() in P86_FUNCTIONALS for tok in tokens)


def _text_for_version_check(spec: JobSpec, mol: Molecule | None) -> str:
    """Preview text (plus follow-up input, if any) used to check for ORCA-7-only syntax."""
    text = ""
    if mol is not None:
        try:
            text = build_input(spec, mol)
        except Exception:  # noqa: BLE001 - validate() must report problems, never raise on them
            text = ""
    if not text:
        parts = [keyword_line(spec)]
        if spec.extra_blocks.strip():
            parts.append(spec.extra_blocks)
        if spec.trailing.strip():
            parts.append(spec.trailing)
        text = "\n".join(parts)
    try:
        fu = followup_input(spec, "job")
    except Exception:  # noqa: BLE001 - see above
        fu = ""
    return f"{text}\n{fu}" if fu else text


def resolved_auxjk(spec: JobSpec) -> str:
    """JK auxiliary basis for RI-JK / GPU runs (explicit ``spec.auxjk`` or default for ``spec.basis``)."""
    return spec.auxjk.strip() or default_auxjk(spec.basis)


def exact_exchange(method: str) -> bool | None:
    """Whether ``method`` contains exact (HF) exchange: True / False, or None when unknown
    (typed by hand and not in :data:`catalog.NO_EXACT_EXCHANGE`)."""
    up = method.strip().upper()
    info = METHOD_BY_KEYWORD.get(up)
    if info is not None:
        return info.exact_exchange
    if up in NO_EXACT_EXCHANGE:
        return False
    if up in GPU_VERIFIED_HYBRIDS or is_range_separated(method):
        return True
    return None


def _rijk_method_ok(method: str) -> bool:
    """False when RI-JK (CPU or GPU) would not work for ``method``: wrong family or no exact exchange.

    Evidence: ORCA 7.0.0 with ``RI-JK`` for PBE, r2SCAN (CPU) and PBE, TPSS (GPU build) prints
    "RI-JK will be disabled and Split-RI-J is turned on" and stops with
    "no AuxJ basis set in ORCA_GTOInt" (Orcanvas_review, 2026-12-10 audit).
    """
    up = method.strip().upper()
    info = METHOD_BY_KEYWORD.get(up)
    if info is not None:
        return info.family in RIJK_FAMILIES and info.exact_exchange
    if up.endswith("-3C") or up.startswith(_NO_RIJK_PREFIXES):
        return False
    return exact_exchange(method) is not False


def rijk_exchange_unknown(method: str) -> bool:
    """True when ``method`` was typed by hand and Orcanvas cannot tell whether it has exact exchange."""
    return bool(method.strip()) and _rijk_method_ok(method) and exact_exchange(method) is None


def rijk_errors(method: str, orca_version: str, *, computes_hessian: bool = False) -> list[tuple[str, dict]]:
    """Return ``[(issue_code, params), ...]`` explaining why CPU RI-JK is not allowed."""
    errs: list[tuple[str, dict]] = []
    if computes_hessian and target_major(orca_version) < 7:
        errs.append(("rijk_freq_needs_orca7", {}))
    if not _rijk_method_ok(method):
        errs.append(("rijk_unsupported_method", {"method": method}))
    return errs


def gpu_errors(method: str, orca_version: str) -> list[tuple[str, dict]]:
    """Return ``[(issue_code, params), ...]`` explaining why GPU use is not allowed.

    Only checked methods get the GPU: a wrong guess does not fail, it gives wrong energies
    (a range-separated hybrid on ORCA 7.0.0's GPU path ends normally, several Eh off)."""
    errs: list[tuple[str, dict]] = []
    if not available("useGPU", target_major(orca_version)):
        errs.append(("gpu_needs_orca7", {}))
    up = method.strip().upper()
    if is_range_separated(method):
        errs.append(("gpu_range_separated", {"method": method}))
    elif not _rijk_method_ok(method):
        errs.append(("gpu_unsupported_method", {"method": method}))
    elif up not in METHOD_BY_KEYWORD and up not in GPU_VERIFIED_HYBRIDS:
        errs.append(("gpu_unverified_method", {"method": method}))
    return errs


def validate(spec: JobSpec, mol: Molecule | None, *, cores: int | None = None,
             memory_mb: int | None = None, index_base: int = 0) -> list[Issue]:
    """Check a spec before writing it. Errors would make ORCA stop; warnings are advice.

    ``cores`` / ``memory_mb`` describe the machine that will run ORCA; with them the
    parallel settings are checked (ORCA's %maxcore is per process, so the total is
    nprocs × maxcore, and ORCA may briefly exceed it).
    """
    issues: list[Issue] = []
    if memory_mb:
        total = spec.nprocs * spec.maxcore_mb
        if total > MEMORY_WARN_FRACTION * memory_mb:
            issues.append(Issue("warning", "memory_high", {
                "total_gb": round(total / 1024, 1), "machine_gb": round(memory_mb / 1024, 1),
                "suggest": max(500, int(MEMORY_WARN_FRACTION * memory_mb / max(1, spec.nprocs) // 100 * 100))}))
    if cores and spec.nprocs > cores:
        issues.append(Issue("warning", "too_many_cores", {"n": spec.nprocs, "cores": cores}))
    info = METHOD_BY_KEYWORD.get(spec.method.upper())
    if spec.task not in TASKS:
        issues.append(Issue("error", "unknown_task", {"task": spec.task}))
    if not spec.method.strip():
        issues.append(Issue("warning", "no_method"))
    elif info is None:
        issues.append(Issue("warning", "unknown_method", {"method": spec.method}))
    elif not info.composite and not spec.basis.strip():
        issues.append(Issue("warning", "no_basis"))
    if spec.opt_convergence not in OPT_CONVERGENCE:
        issues.append(Issue("error", "bad_opt_convergence", {"value": spec.opt_convergence}))
    if mol is None or mol.natoms == 0:
        issues.append(Issue("error", "no_structure"))
    else:
        # with a multiscale model the * xyz line holds the QM part's charge; check the whole system
        whole_q = spec.charge if not spec.multiscale else (spec.charge_total if spec.charge_total is not None
                                                           else spec.charge)
        whole_m = spec.multiplicity if not spec.multiscale else (spec.mult_total if spec.mult_total is not None
                                                                 else spec.multiplicity)
        n_el = _electron_count(mol, whole_q)
        if spec.multiplicity < 1 or whole_m < 1:
            issues.append(Issue("error", "bad_multiplicity", {"mult": min(spec.multiplicity, whole_m)}))
        elif (n_el % 2) == (whole_m % 2):
            # odd electrons need even multiplicity and vice versa
            issues.append(Issue("error", "charge_mult_mismatch",
                                {"electrons": n_el, "mult": whole_m}))
        for sc in spec.scans:
            if len(sc.atoms) not in (2, 3, 4) or any(a < 0 or a >= mol.natoms for a in sc.atoms):
                issues.append(Issue("error", "bad_scan_atoms", {"atoms": tuple(a + index_base for a in sc.atoms)}))
            if sc.steps < 2:
                issues.append(Issue("error", "bad_scan_steps", {"steps": sc.steps}))
        for c in spec.constraints:
            if len(c.atoms) not in (1, 2, 3, 4) or any(a < 0 or a >= mol.natoms for a in c.atoms):
                issues.append(Issue("error", "bad_constraint_atoms",
                                    {"atoms": tuple(a + index_base for a in c.atoms)}))
    if spec.task == "scan" and not spec.scans:
        issues.append(Issue("error", "scan_without_coordinate"))
    if len(spec.scans) > 3:
        issues.append(Issue("error", "too_many_scan_coordinates"))
    if spec.task == "tddft":
        if info is not None and not info.excited_states:
            issues.append(Issue("error", "method_no_excited_states", {"method": spec.method}))
        if not 1 <= spec.nroots <= MAX_NROOTS:
            issues.append(Issue("error", "bad_nroots", {"nroots": spec.nroots}))
    if spec.task == "goat" or spec.method.upper() == "XTB":
        issues.append(Issue("warning", "needs_xtb"))
    if is_surff_method(spec.method):
        if not available("surff", target_major(spec.orca_version)):
            issues.append(Issue("error", "surff_needs_orca7"))
        if spec.task not in SURFF_TASKS:
            issues.append(Issue("error", "surff_unsupported_task", {"task": spec.task}))
        issues.append(Issue("info", "surff_fixed_topology"))
        # ORCA 7.0.0 L-Opt: "Non Cartesian constraint found - that is not allowed in COPT or L-OPT";
        # fixed atoms ({ C n C }) work (Orcanvas_review, 2026-12-10)
        if spec.task == "opt" and any(len(c.atoms) > 1 for c in spec.constraints):
            issues.append(Issue("error", "surff_internal_constraints"))
        if spec.topology_from_mol:
            issues.append(Issue("info", "surff_mol_bonds_note"))
            if mol is not None and mol.natoms > 999:
                issues.append(Issue("error", "surff_mol_too_large", {"n": mol.natoms}))
    if spec.task in ("neb_ts", "neb_ci", "dhs_ts") and mol is not None and mol.natoms:
        if spec.neb_product is None:
            issues.append(Issue("error", "dhs_no_product" if spec.task == "dhs_ts" else "neb_no_product"))
        else:
            checks = (
                (("product", spec.neb_product),)
                if spec.task == "dhs_ts"
                else (("product", spec.neb_product), ("ts_guess", spec.neb_ts_guess))
            )
            for which, other in checks:
                if other is not None and [s.lower() for s in other.symbols] != [s.lower() for s in mol.symbols]:
                    issues.append(Issue("error", "neb_atoms_differ", {"which": which}))
        if spec.task in ("neb_ts", "neb_ci") and not 3 <= spec.neb_images <= 50:
            issues.append(Issue("error", "bad_neb_images", {"n": spec.neb_images}))
    if spec.task == "dhs_ts":
        if not available("dhs", target_major(spec.orca_version)):
            issues.append(Issue("error", "dhs_needs_orca7"))
        issues.append(Issue("info", "dhs_freq_note"))
    if spec.task == "irc":
        if spec.irc_direction not in IRC_DIRECTIONS:
            issues.append(Issue("error", "bad_irc_direction", {"d": spec.irc_direction}))
        if not spec.irc_hess_file:
            issues.append(Issue("warning", "irc_hessian_computed"))
    if spec.task in FREQ_TASKS and (spec.freq_temperature <= 0 or spec.freq_pressure <= 0):
        issues.append(Issue("error", "bad_thermo", {"t": spec.freq_temperature, "p": spec.freq_pressure}))
    if spec.followup.strip() and spec.task not in FOLLOWUP_TASKS:
        issues.append(Issue("error", "followup_needs_opt"))
    elif spec.followup.strip():
        issues.append(Issue("info", "followup_separate"))
    if spec.task == "md":
        if spec.md_steps < 1 or spec.md_timestep_fs <= 0 or spec.md_dump_stride < 1:
            issues.append(Issue("error", "bad_md_settings"))
        elif spec.md_timestep_fs > 2.0:
            issues.append(Issue("warning", "md_timestep_large", {"dt": spec.md_timestep_fs}))
        if spec.md_thermostat not in MD_THERMOSTATS:
            issues.append(Issue("error", "bad_md_settings"))
    from orcanvas.inputgen.multiscale import cut_bonds as _cut_bonds
    from orcanvas.inputgen.multiscale import issues as _ms_issues

    ms_kw: dict = {}
    if spec.multiscale and mol is not None and mol.natoms and spec.qm_atoms \
            and all(0 <= i < mol.natoms for i in spec.qm_atoms):
        ms_kw = {"symbols": mol.symbols, "cut_bonds": _cut_bonds(mol.copy().ensure_bonds(), spec.qm_atoms)}
    issues.extend(Issue(lv, code, params) for lv, code, params in
                  _ms_issues(spec, mol.natoms if mol is not None else None, base=index_base, **ms_kw))
    issues.extend(_block_issues(spec))
    if spec.gsolv:
        for code, params in gsolv_errors(
            orca_version=spec.orca_version,
            solvation=spec.solvation,
            solvent=spec.solvent,
            task=spec.task,
            method=spec.method,
            multiscale=spec.multiscale,
            extra_blocks=spec.extra_blocks,
        ):
            issues.append(Issue("error", code, params))
        if spec.task == "opt_freq":
            issues.append(Issue("info", "gsolv_opt_freq_numfreq"))
    if spec.scf_solver:
        if spec.scf_solver not in SCF_SOLVERS:
            issues.append(Issue("error", "bad_scf_solver", {"value": spec.scf_solver}))
        else:
            if not available("smartscf", target_major(spec.orca_version)):
                issues.append(Issue("error", "smartscf_needs_orca7"))
            issues.append(Issue("info", "smartscf_note"))
    if spec.pno_preset:
        if spec.pno_preset not in PNO_PRESETS:
            issues.append(Issue("error", "bad_pno_preset", {"value": spec.pno_preset}))
        elif is_dlpno_method(spec.method) and is_pno2026_preset(spec.pno_preset):
            for code, params in pno2026_errors(
                spec.orca_version,
                spec.multiplicity,
                multiscale=spec.multiscale,
                mult_total=spec.mult_total,
            ):
                issues.append(Issue("error", code, params))
            issues.append(Issue("info", "pno2026_note"))
    if spec.integral:
        if spec.integral not in INTEGRAL_APPROXIMATIONS:
            issues.append(Issue("error", "bad_integral", {"value": spec.integral}))
        elif spec.integral == "RI-JK":
            if spec.use_gpu:
                if _computes_analytic_hessian(spec) and target_major(spec.orca_version) < 7:
                    issues.append(Issue("error", "rijk_freq_needs_orca7"))
            else:
                for code, params in rijk_errors(
                    spec.method,
                    spec.orca_version,
                    computes_hessian=_computes_analytic_hessian(spec),
                ):
                    issues.append(Issue("error", code, params))
    if spec.use_gpu:
        for code, params in gpu_errors(spec.method, spec.orca_version):
            issues.append(Issue("error", code, params))
        issues.append(Issue("warning", "gpu_note"))
    if _rijk_active(spec):
        if rijk_exchange_unknown(spec.method):
            issues.append(Issue("warning", "rijk_exchange_unknown", {"method": spec.method.strip()}))
        dropped = _rijk_conflicting_keywords(spec.extra_keywords)
        if dropped:
            issues.append(Issue("warning", "gpu_dropped_ri", {"words": " ".join(dropped)}))
    major = target_major(spec.orca_version)
    if major >= 7:
        # P86 evidence: manual §3.3 p.279 and ORCA 7.0.0 warning in
        # Orcanvas_review\orca7\A1_inputs\method_BP86\job.out:
        # "WARNING: Since ORCA 7.0, the P86 correlation functional uses the underlying PZ81 LDA correlation functional"
        if _uses_p86(spec):
            issues.append(Issue("warning", "orca7_p86_changed"))
        # IRC evidence: manual §4.6 p.760–768 and change log A.3
        # ("default convergence thresholds changed; initial displacement Init_Displ length by default")
        if IRC_DEFAULTS_CHANGED_IN_7 and spec.task == "irc":
            issues.append(Issue("warning", "orca7_irc_defaults"))
    else:
        # Form-originated ORCA 7 features (e.g. use_gpu) already emit an error above and are omitted
        # from the generated preview; any remaining ORCA-7-only syntax comes from extra keywords,
        # free % blocks, or a read-back .inp and is reported as a warning.
        orca7_words = needs_orca7(_text_for_version_check(spec, mol))
        if spec.task == "dhs_ts":
            orca7_words = [w for w in orca7_words if w.upper() not in ("DHS-TS", "%DHS")]
        if is_surff_method(spec.method):
            drop = {"SURFF", "MOLFILE"} if spec.topology_from_mol else {"SURFF"}
            orca7_words = [w for w in orca7_words if w.upper() not in drop]
        if orca7_words:
            issues.append(Issue("warning", "orca7_syntax_on_orca6", {"words": ", ".join(orca7_words)}))
    if spec.nprocs < 1:
        issues.append(Issue("error", "bad_nprocs", {"nprocs": spec.nprocs}))
    if spec.maxcore_mb < 100:
        issues.append(Issue("warning", "small_maxcore", {"maxcore": spec.maxcore_mb}))
    return issues


#: tasks with a frequency calculation (thermochemistry settings apply)
FREQ_TASKS = ("freq", "opt_freq", "optts_freq")
#: tasks that leave an optimised <stem>.xyz for a follow-up single point
FOLLOWUP_TASKS = ("opt", "opt_freq", "optts_freq")
DEFAULT_TEMPERATURE = 298.15
DEFAULT_PRESSURE = 1.0


def _freq_block(spec: JobSpec) -> list[str]:
    if spec.task not in FREQ_TASKS:
        return []
    lines = []
    if abs(spec.freq_temperature - DEFAULT_TEMPERATURE) > 1e-6:
        lines.append(f"  Temp {_num(spec.freq_temperature)}")
    if abs(spec.freq_pressure - DEFAULT_PRESSURE) > 1e-9:
        lines.append(f"  Pressure {_num(spec.freq_pressure)}")
    return ["%freq", *lines, "end"] if lines else []


#: the follow-up single point is a second input next to the first: ``<stem>_sp.inp``.
#: ORCA 6.1 ``$new_job`` jobs inherit the first job's settings (gCP, D3, RI choices,
#: XTB), so after r2SCAN-3c / HF-3c / XTB a ``$new_job`` either stops with an input
#: error or silently runs the old method again; a separate input starts clean.
FOLLOWUP_SUFFIX = "_sp"
FOLLOWUP_MARK = "# Orcanvas follow-up of"
FOLLOWUP_LINK = "# Orcanvas follow-up:"


def followup_name(stem: str) -> str:
    return f"{stem}{FOLLOWUP_SUFFIX}.inp"


def followup_keywords(spec: JobSpec) -> str:
    """Keywords of the follow-up single point ('' = none), with the solvent model of the
    first job unless the keywords name one."""
    words = spec.followup.strip().lstrip("!").strip()
    if not words or spec.task not in FOLLOWUP_TASKS:
        return ""
    if spec.solvation in ("CPCM", "SMD") and not re.search(r"\b(CPCM|SMD|CPCMC|ALPB|DDCOSMO)\b", words, re.I):
        words += f" {spec.solvation}({spec.solvent})"
    return words


def followup_input(spec: JobSpec, stem: str) -> str:
    """Text of ``<stem>_sp.inp``: a single point on ``<stem>.xyz`` (the optimised structure)
    with the same charge, multiplicity and resources; '' when there is no follow-up."""
    words = followup_keywords(spec)
    if not words:
        return ""
    from orcanvas.inputgen.multiscale import keyword as _ms_keyword
    from orcanvas.inputgen.multiscale import qmmm_block

    # a multiscale job's follow-up keeps the same layers (REVIEW_FABLE_4 S1), unless its keywords
    # name a multiscale model themselves
    ms_word = _ms_keyword(spec)
    ms_lines: list[str] = []
    if ms_word:
        if not re.search(r"(^|\s)(QM/\S+|QMMM)(\s|$)", words, re.I):
            words = f"{ms_word} {words}"
        ms_lines = [ln for ln in qmmm_block(spec) if not ln.strip().startswith("ActiveAtoms")]
    lines = [f"{FOLLOWUP_MARK} {stem}.inp: runs after it, on its optimised structure",
             f"! {words}", f"%pal nprocs {max(1, spec.nprocs)} end", f"%maxcore {max(100, spec.maxcore_mb)}"]
    lines += ms_lines
    # a custom solvent (%cpcm: epsilon, refrac …) belongs to the follow-up too, unless it names its own model
    if spec.extra_blocks.strip() and not re.search(r"\b(CPCM|SMD|CPCMC|ALPB|DDCOSMO)\(", spec.followup, re.I):
        blocks, _ = split_blocks(spec.extra_blocks)
        lines += [b.text for b in blocks if b.name == "cpcm"]
    lines += [f"* xyzfile {spec.charge} {spec.multiplicity} {stem}.xyz", ""]
    return "\n".join(lines)


#: blocks the form writes itself, by task (name -> tasks; None = always)
_GENERATED_BLOCKS: dict[str, tuple[str, ...] | None] = {
    "pal": None, "maxcore": None, "tddft": ("tddft",), "irc": ("irc",), "neb": ("neb_ts", "neb_ci"),
    "dhs": ("dhs_ts",), "md": ("md",), "geom": ("scan", "optts_freq", *CONSTRAINT_TASKS), "freq": FREQ_TASKS,
}
_GENERATED_MULTISCALE = ("qmmm",)


def _block_issues(spec: JobSpec) -> list[Issue]:
    issues: list[Issue] = []
    if not spec.extra_blocks.strip():
        return issues
    blocks, stray = split_blocks(spec.extra_blocks)
    if stray:
        issues.append(Issue("error", "blocks_stray_text", {"line": stray[0].strip()}))
    for b in blocks:
        if not b.name:
            issues.append(Issue("error", "blocks_no_name"))
        elif not b.closed:
            issues.append(Issue("error", "blocks_unclosed", {"name": b.name}))
        tasks = _GENERATED_BLOCKS.get(b.name, ())
        if b.name in _GENERATED_MULTISCALE and spec.multiscale:
            issues.append(Issue("info", "blocks_merged", {"name": b.name}))
            continue
        if b.name == "basis" and _rijk_active(spec):
            issues.append(Issue("info", "blocks_merged", {"name": b.name}))
            continue
        if b.name == "method" and _gpu_active(spec):
            issues.append(Issue("info", "blocks_merged", {"name": b.name}))
            continue
        if b.name in ("pal", "maxcore"):
            issues.append(Issue("warning", "blocks_overrides_form", {"name": b.name}))
        elif tasks and spec.task in tasks:
            issues.append(Issue("info", "blocks_merged", {"name": b.name}))
    return issues


def keyword_line(spec: JobSpec) -> str:
    """The ``!`` line for ``spec``."""
    info = METHOD_BY_KEYWORD.get(spec.method.upper())
    composite = info.composite if info is not None else False
    surff = is_surff_method(spec.method)
    # ORCA switches to UHF/UKS by itself when the multiplicity is not 1.
    from orcanvas.inputgen.multiscale import keyword as _ms_keyword

    words: list[str] = [w for w in (_ms_keyword(spec),) if w]
    words += [spec.method] if spec.method.strip() else []
    if not composite and spec.basis.strip():
        words.append(spec.basis)
        if info is not None and info.family in ("wavefunction", "dft_double_hybrid"):
            words.append(_aux_c_basis(spec.basis))
        disp = spec.dispersion
        if disp == "auto":
            disp = info.default_dispersion if info is not None else ""
        if disp and disp != "none":
            words.append(disp)
    if _pno_preset_active(spec):
        words.append(spec.pno_preset)
    rijk_on = _rijk_active(spec)
    if rijk_on:
        words.append("RI-JK")
    if not surff and spec.solvation in ("CPCM", "SMD"):
        words.append(f"{spec.solvation}({spec.solvent})")
    if _gsolv_active(spec):
        words.append("GSOLV")
    task_words = list(TASKS.get(spec.task, ()))
    if surff and spec.task == "opt":
        task_words = ["L-Opt"]
    elif spec.opt_convergence != "default" and spec.task in OPT_CONVERGENCE_TASKS:
        task_words = [spec.opt_convergence if w == "Opt" else w for w in task_words]
    words.extend(task_words)
    if spec.scf != "default" and not surff:       # SURFF is a force field: no SCF, no DFT grid
        words.append(spec.scf)
    if _scf_solver_active(spec):
        words.append(spec.scf_solver)
    if spec.grid != "default" and not surff:
        words.append(spec.grid)
    extra = spec.extra_keywords.strip().lstrip("!").strip()
    if extra:
        if rijk_on:
            kept = [tok for tok in extra.split() if not _is_rijk_conflict_ri(tok) and tok.upper() not in _RIJK_WORDS]
            if kept:
                words.append(" ".join(kept))
        else:
            words.append(extra)
    return "! " + " ".join(words)


def _aux_c_basis(basis: str) -> str:
    """Correlation-fitting basis for RI-MP2 / DLPNO methods."""
    low = basis.lower()
    if low.startswith(("def2-", "ma-def2-")):
        core = basis.split("-", 1)[1] if low.startswith("ma-") else basis
        # ORCA 6 and 7 reject def2-QZVP/C; def2-QZVPP/C is accepted on both.
        if core.lower() == "def2-qzvp":
            return "def2-QZVPP/C"
        return f"{core}/C"
    if "cc-p" in low:
        return f"{basis}/C"
    return "AutoAux"


def _geom_block(spec: JobSpec) -> list[str]:
    lines: list[str] = []
    if spec.task == "scan" and spec.scans:
        lines.append("  Scan")
        for sc in spec.scans:
            atoms = " ".join(str(a) for a in sc.atoms)
            lines.append(f"    {sc.kind} {atoms} = {sc.start:g}, {sc.end:g}, {sc.steps}")
        lines.append("  end")
    if spec.constraints and spec.task in CONSTRAINT_TASKS:
        lines.append("  Constraints")
        for c in spec.constraints:
            kind = {1: "C", 2: "B", 3: "A", 4: "D"}[len(c.atoms)]
            lines.append(f"    {{ {kind} {' '.join(str(a) for a in c.atoms)} C }}")
        lines.append("  end")
    if spec.task == "optts_freq":
        if spec.irc_hess_file:           # start from a Hessian file next to the input
            name = spec.irc_hess_file.replace("\\", "/").rsplit("/", 1)[-1]
            lines += ["  InHess Read", f'  InHessName "{name}"']
        else:
            lines.append("  Calc_Hess true")
    if not lines:
        return []
    return ["%geom", *lines, "end"]


def _num(v: float) -> str:
    """A number as ORCA input: no trailing zeros, up to 10 significant digits (298.1234 stays)."""
    return f"{v:.10g}"


def _initial_hessian(spec: JobSpec) -> str:
    """IRC without a Hessian file: analytic for SCF methods, numerical for xtb (no analytic one)."""
    info = METHOD_BY_KEYWORD.get(spec.method.upper())
    return "calc_numfreq" if info is not None and info.family == "semiempirical" else "calc_anfreq"


def aux_file_names(stem: str) -> dict[str, str]:
    """Names of the extra files an input refers to (written next to the ``.inp``)."""
    # DHS gets its own name: ORCA 7.0.0 removes "<basename>_product.xyz" at the end of a DHS run
    # (the name of its own product sub-job), which would delete the user's end point
    return {"product": f"{stem}_product.xyz", "ts_guess": f"{stem}_ts_guess.xyz",
            "md_traj": f"{stem}_traj.xyz", "dhs_product": f"{stem}_dhs_end.xyz",
            "mol": f"{stem}.mol"}


def _xyz_text(mol: Molecule, comment: str) -> str:
    rows = [f"{mol.natoms}", comment]
    rows += [f"  {s:<3s} {x:14.8f} {y:14.8f} {z:14.8f}" for s, (x, y, z) in zip(mol.symbols, mol.coords)]
    return "\n".join(rows) + "\n"


def _mol_text(mol: Molecule) -> str:
    """``mol`` as an MDL Molfile (V2000), bonds as Orcanvas perceives them."""
    from orcanvas.io.structure_formats import mol_block

    return mol_block(mol)


def auxiliary_files(spec: JobSpec, stem: str, mol: Molecule | None = None) -> dict[str, str]:
    """``{file name: text}`` of the files written next to the input: NEB/DHS structures,
    SURFF ``<stem>.mol`` topology file, and the follow-up single point (``<stem>_sp.inp``)."""
    names = aux_file_names(stem)
    out: dict[str, str] = {}
    fu = followup_input(spec, stem)
    if fu:
        out[followup_name(stem)] = fu
    if _molfile_active(spec) and mol is not None and mol.natoms > 0:
        out[names["mol"]] = _mol_text(mol)
    if spec.task in ("neb_ts", "neb_ci"):
        if spec.neb_product is not None:
            out[names["product"]] = _xyz_text(spec.neb_product, "NEB end point (product), written by Orcanvas")
        if spec.neb_ts_guess is not None:
            out[names["ts_guess"]] = _xyz_text(spec.neb_ts_guess, "NEB TS guess, written by Orcanvas")
    elif spec.task == "dhs_ts":
        if spec.neb_product is not None:
            out[names["dhs_product"]] = _xyz_text(spec.neb_product, "DHS end point (product), written by Orcanvas")
    return out


def _task_blocks(spec: JobSpec, stem: str) -> list[str]:
    names = aux_file_names(stem)
    if spec.task == "irc":
        hess_name = spec.irc_hess_file.replace("\\", "/").rsplit("/", 1)[-1]  # Windows or POSIX path
        hess = (["  InitHess read", f'  Hess_Filename "{hess_name}"'] if spec.irc_hess_file
                else [f"  InitHess {_initial_hessian(spec)}"])
        return ["%irc", f"  MaxIter {max(1, spec.irc_maxiter)}", f"  Direction {spec.irc_direction}", *hess, "end"]
    if spec.task in ("neb_ts", "neb_ci"):
        lines = ["%neb", f'  NEB_End_XYZFile "{names["product"]}"']
        if spec.neb_ts_guess is not None:
            lines.append(f'  NEB_TS_XYZFile "{names["ts_guess"]}"')
        lines += [f"  NImages {spec.neb_images}", f"  PreOpt_Ends {'true' if spec.neb_preopt_ends else 'false'}",
                  "end"]
        return lines
    if spec.task == "dhs_ts":
        lines = ["%dhs", f'  product "{names["dhs_product"]}"']
        if spec.dhs_preopt_ends:
            lines.append("  OptimizeInitials true")
        lines.append("end")
        return lines
    if spec.task == "md":
        lines = ["%md", f"  Initvel {_num(spec.md_temperature_k)}_K", f"  Timestep {_num(spec.md_timestep_fs)}_fs"]
        if spec.md_thermostat != "none":
            lines.append(f"  Thermostat {spec.md_thermostat} {_num(spec.md_temperature_k)}_K "
                         f"Timecon {_num(spec.md_timecon_fs)}_fs")
        lines += [f'  Dump Position Stride {spec.md_dump_stride} Filename "{names["md_traj"]}"',
                  f"  Run {spec.md_steps}", "end"]
        return lines
    return []


def block_body(b: Block) -> list[str]:
    """Lines inside a block: what follows ``%name`` on its first line, then the rest, without
    the closing ``end`` (indented by two spaces when not indented already)."""
    first = b.lines[0].strip()
    rest_of_first = first[1 + len(first[1:].split()[0]):].strip() if len(first) > 1 else ""
    body = ([rest_of_first] if rest_of_first else []) + list(b.lines[1:])
    if body and body[-1].strip().lower() == "end":
        body = body[:-1]
    elif body and body[-1].strip().lower().endswith(" end"):
        last = body[-1].rstrip()
        body[-1] = last[: len(last) - 3].rstrip()
    return [ln if ln.startswith((" ", "\t")) else "  " + ln for ln in body if ln.strip()]


def _integral_blocks(spec: JobSpec) -> list[list[str]]:
    if not _rijk_active(spec):
        return []
    blocks: list[list[str]] = [
        ["%basis", f'  AUXJK "{resolved_auxjk(spec)}"', "end"],
    ]
    if _gpu_active(spec):
        blocks.append(["%method", "  UseGPU true", "end"])
    return blocks


def build_input(spec: JobSpec, mol: Molecule, stem: str = "job") -> str:
    """Return the full text of an ORCA input file for ``spec`` and ``mol``.

    ``stem`` is the name of the input file without ``.inp``: files the input refers to (NEB
    product, MD trajectory, …) are named after it; see :func:`auxiliary_files`.
    """
    out: list[str] = []
    if spec.title.strip():
        out.extend(f"# {line}" for line in spec.title.strip().splitlines())
    if followup_keywords(spec):
        out.append(f"{FOLLOWUP_LINK} {followup_name(stem)} runs when this job ends normally")
    out.append(keyword_line(spec))
    user_blocks, _stray = split_blocks(spec.extra_blocks) if spec.extra_blocks.strip() else ([], [])
    user_names = {b.name for b in user_blocks}
    # a %pal / %maxcore typed by the user (or ORCA 7 PAL<n>(<i>x<j>)) replaces the form's
    if "pal" not in user_names and not has_pal_groups(spec.extra_keywords):
        out.append(f"%pal nprocs {max(1, spec.nprocs)} end")
    if "maxcore" not in user_names:
        out.append(f"%maxcore {max(100, spec.maxcore_mb)}")
    generated: list[list[str]] = list(_integral_blocks(spec))
    if spec.task == "tddft":
        generated.append([
            "%tddft",
            f"  nroots {spec.nroots}",
            f"  tda {'true' if spec.tda else 'false'}",
            *(["  triplets true"] if spec.triplets else []),
            "end",
        ])
    from orcanvas.inputgen.multiscale import qmmm_block

    for lines in (_geom_block(spec), _freq_block(spec), _task_blocks(spec, stem), qmmm_block(spec)):
        if lines:
            generated.append(lines)
    users: dict[str, list[Block]] = {}
    for b in user_blocks:
        if b.name not in ("pal", "maxcore"):
            users.setdefault(b.name, []).append(b)
    merged: set[str] = set()
    for lines in generated:
        name = lines[0][1:].split()[0].lower()
        if name in users:            # the user's lines go inside the form's block, after its own
            extra_lines = [ln for b in users[name] for ln in block_body(b)]
            lines = [*lines[:-1], *extra_lines, "end"]
            merged.add(name)
        out.extend(lines)
    out.extend(b.text for b in user_blocks if not b.after_coords and b.name not in merged)
    if _molfile_active(spec):
        out.append(f"* MolFile {spec.charge} {spec.multiplicity} {aux_file_names(stem)['mol']}")
    else:
        out.append(f"* xyz {spec.charge} {spec.multiplicity}")
        for sym, (x, y, z) in zip(mol.symbols, mol.coords):
            out.append(f"  {sym:<3s} {x:14.8f} {y:14.8f} {z:14.8f}")
        out.append("*")
    out.extend(b.text for b in user_blocks if b.after_coords)
    if spec.trailing.strip():
        out += ["", spec.trailing.strip("\n")]
    return "\n".join(out) + "\n"
