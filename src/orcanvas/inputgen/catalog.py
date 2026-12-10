"""Catalogue of ORCA 6.1 choices offered by the input generator.

Kept as data (not code) so it can be reviewed against the ORCA 6.1 manual and extended
without touching the generator. Every entry here is written to the ``!`` line verbatim.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MethodInfo:
    keyword: str
    #: "dft_hybrid", "dft_gga", "dft_meta", "dft_rsh", "dft_double_hybrid", "composite",
    #: "hf", "wavefunction", "semiempirical", "ff"
    family: str
    #: Composite methods bring their own basis set and dispersion correction.
    composite: bool = False
    #: Dispersion keyword recommended when the user picks "auto".
    default_dispersion: str = ""
    #: Supports analytic TD-DFT / CIS excited states.
    excited_states: bool = True
    #: Contains exact (Hartree-Fock) exchange. RI-JK and ORCA 7's GPU path only help such methods:
    #: for a pure functional ORCA 7.0.0 drops RI-JK ("no HF exchange needed"), turns on Split-RI-J
    #: without an AuxJ basis and stops ("no AuxJ basis set in ORCA_GTOInt").
    exact_exchange: bool = False


METHODS: tuple[MethodInfo, ...] = (
    # composite "3c" methods: fast, robust defaults for organic chemistry
    MethodInfo("r2SCAN-3c", "composite", composite=True),
    MethodInfo("B97-3c", "composite", composite=True),
    MethodInfo("PBEh-3c", "composite", composite=True, exact_exchange=True),
    MethodInfo("HF-3c", "composite", composite=True, excited_states=False, exact_exchange=True),
    MethodInfo("wB97X-3c", "composite", composite=True, exact_exchange=True),
    # hybrid / range-separated / meta-GGA DFT
    MethodInfo("B3LYP", "dft_hybrid", default_dispersion="D3BJ", exact_exchange=True),
    MethodInfo("PBE0", "dft_hybrid", default_dispersion="D3BJ", exact_exchange=True),
    MethodInfo("TPSSh", "dft_hybrid", default_dispersion="D3BJ", exact_exchange=True),
    MethodInfo("M062X", "dft_meta", default_dispersion="D3ZERO", exact_exchange=True),  # ORCA spells it M062X
    MethodInfo("wB97X-D4", "dft_rsh", exact_exchange=True),
    MethodInfo("wB97M-V", "dft_rsh", exact_exchange=True),
    MethodInfo("CAM-B3LYP", "dft_rsh", default_dispersion="D3BJ", exact_exchange=True),
    MethodInfo("r2SCAN", "dft_meta", default_dispersion="D4"),
    MethodInfo("TPSS", "dft_meta", default_dispersion="D3BJ"),
    MethodInfo("PBE", "dft_gga", default_dispersion="D3BJ"),
    MethodInfo("BP86", "dft_gga", default_dispersion="D3BJ"),
    MethodInfo("B2PLYP", "dft_double_hybrid", default_dispersion="D3BJ", exact_exchange=True),
    # wavefunction
    MethodInfo("HF", "hf", default_dispersion="", exact_exchange=True),
    MethodInfo("RI-MP2", "wavefunction", excited_states=False),
    MethodInfo("DLPNO-CCSD(T)", "wavefunction", excited_states=False),
    # semiempirical tight binding (needs xtb, see manual)
    MethodInfo("XTB", "semiempirical", composite=True, excited_states=False),
    # force field (ORCA 7 only, fixed topology)
    MethodInfo("SURFF", "ff", composite=True, excited_states=False),
)

METHOD_BY_KEYWORD: dict[str, MethodInfo] = {m.keyword.upper(): m for m in METHODS}

#: Functionals without exact exchange that users often type by hand (upper case). Used to refuse
#: RI-JK / GPU for methods outside :data:`METHODS`; anything else typed by hand only gets a warning.
NO_EXACT_EXCHANGE: frozenset[str] = frozenset({
    "PBE", "BP86", "BLYP", "OLYP", "PW91", "RPBE", "REVPBE", "PBESOL", "BPW91", "MPWPW", "XLYP",
    "B97-D", "B97-D3", "B97-D4", "HCTH", "LDA", "LSD", "VWN", "VWN5", "SVWN", "PWLDA",
    "TPSS", "REVTPSS", "SCAN", "RSCAN", "R2SCAN", "M06L", "M06-L", "MN15L", "MN15-L",
    "B97M-V", "B97M-D3BJ", "B97M-D4", "RI-BP86", "RI-PBE",
    # accepted by ORCA 7.0.0 without exact exchange (review E, should-fix 5); BP is BP86's other name
    "BP", "HFS", "VWN3", "GLYP", "MPWLYP", "RPW86PBE", "PWP", "SCANFUNC",
    # also accepted by ORCA 7.0.0 without exact exchange (review G; OPBE + RI-JK: "no AuxJ basis set")
    "BNULL", "BVWN", "GP", "PW86PBE", "BPBE", "BPW", "OPBE", "LB94", "XHF",
})

#: Hybrid functionals outside :data:`METHODS` that were checked on ORCA 7.0.0's GPU path (upper case):
#: water/def2-SVP, RI-JK on the GPU and on the CPU agree to 5e-12 Eh, ORCA prints
#: "Exchange Range Separation ... NOT USED" (Orcanvas_review, 2026-12-10). The GPU is offered for these
#: and for the hybrids in METHODS only: a range-separated hybrid runs to the end on the GPU with energies
#: several Eh off (wB97X-D4, wr2SCAN, wB2PLYP), so an unchecked name must not get it.
GPU_VERIFIED_HYBRIDS: frozenset[str] = frozenset({"B3PW91", "M06", "PW6B95", "BHANDHLYP", "TPSS0", "R2SCAN0"})

BASIS_SETS: tuple[str, ...] = (
    "def2-SVP",
    "def2-TZVP",
    "def2-TZVPP",
    "def2-QZVP",
    "ma-def2-SVP",
    "ma-def2-TZVP",
    "def2-TZVPD",
    "cc-pVDZ",
    "cc-pVTZ",
    "aug-cc-pVDZ",
    "aug-cc-pVTZ",
    "6-31G(d)",
    "6-31+G(d,p)",
    "6-311+G(d,p)",
)

DISPERSION: tuple[str, ...] = ("auto", "none", "D3BJ", "D3ZERO", "D4")

#: Implicit solvents accepted by ORCA's CPCM/SMD (subset; names as ORCA spells them).
SOLVENTS: tuple[str, ...] = (
    "water",
    "methanol",
    "ethanol",
    "acetonitrile",
    "acetone",
    "dmso",
    "dmf",
    "thf",
    "dichloromethane",
    "chloroform",
    "toluene",
    "benzene",
    "hexane",
    "diethylether",
    "ethylacetate",
    "pyridine",
    "octanol",
)

SOLVATION_MODELS: tuple[str, ...] = ("none", "CPCM", "SMD")

SCF_CONVERGENCE: tuple[str, ...] = ("default", "TightSCF", "VeryTightSCF")
#: SCF solver choice: "" = ORCA's default (LeanSCF); SmartSCF / SmartSCF(AH) are ORCA 7 only
SCF_SOLVERS: tuple[str, ...] = ("", "SmartSCF", "SmartSCF(AH)")
#: Integral approximation choice: "" = ORCA's default for the method; "RI-JK" = RI-J + RI-K
INTEGRAL_APPROXIMATIONS: tuple[str, ...] = ("", "RI-JK")
#: DLPNO accuracy preset: "" = ORCA's default (NormalPNO); */2026 presets are ORCA 7 closed-shell only
PNO_PRESETS: tuple[str, ...] = (
    "",
    "LoosePNO",
    "NormalPNO",
    "TightPNO",
    "NormalPNO/2026",
    "TightPNO/2026",
)
PNO_2026_PRESETS: tuple[str, ...] = ("NormalPNO/2026", "TightPNO/2026")
INTEGRATION_GRIDS: tuple[str, ...] = ("default", "DefGrid3")
#: geometry-optimisation convergence: the keyword replaces "Opt" (ORCA: LooseOpt/TightOpt/VeryTightOpt)
OPT_CONVERGENCE: tuple[str, ...] = ("default", "LooseOpt", "TightOpt", "VeryTightOpt")
#: tasks whose "Opt" keyword takes the convergence level
OPT_CONVERGENCE_TASKS = ("opt", "opt_freq", "scan")

#: Task types the generator knows. Each maps to the job keywords it adds.
TASKS: dict[str, tuple[str, ...]] = {
    "sp": (),
    "opt": ("Opt",),
    "opt_freq": ("Opt", "Freq"),
    "freq": ("Freq",),
    "optts_freq": ("OptTS", "Freq"),
    "scan": ("Opt",),
    "tddft": (),
    "nmr": ("NMR",),
    "goat": ("GOAT",),
    "irc": ("IRC",),
    "neb_ts": ("NEB-TS",),
    "neb_ci": ("NEB-CI",),
    "dhs_ts": ("DHS-TS",),
    "md": ("MD",),
}

#: tasks whose geometry optimiser honours %geom Constraints
CONSTRAINT_TASKS = ("opt", "opt_freq", "optts_freq", "scan")
#: tasks supported by ORCA 7 GSOLV solvation free energy (sp, opt, opt_freq; freq requires opt)
GSOLV_TASKS = ("sp", "opt", "opt_freq")
#: tasks supported by ORCA 7 SURFF force field (sp and opt via L-Opt)
SURFF_TASKS = ("sp", "opt")

#: IRC: which way(s) to follow the path from the transition state
IRC_DIRECTIONS: tuple[str, ...] = ("both", "forward", "backward")
#: MD thermostats offered ("none" = NVE)
MD_THERMOSTATS: tuple[str, ...] = ("CSVR", "Berendsen", "none")

MAX_NROOTS = 100
