"""Result data classes produced by the ORCA output parser."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from orcanvas.core.molecule import Molecule
from orcanvas.core.units import HARTREE_TO_EV


@dataclass
class Vibrations:
    """Harmonic vibrational frequencies, normal modes, and IR intensities."""

    frequencies: np.ndarray  # (3N,) cm^-1, negative = imaginary
    modes: np.ndarray  # (3N, N, 3) Cartesian normal-mode displacements
    ir_intensity: np.ndarray  # (3N,) km/mol, NaN where not printed
    #: Raman activity (Å⁴/amu) and depolarisation ratio per mode; None when not computed
    raman_activity: np.ndarray | None = None
    raman_depolarization: np.ndarray | None = None
    #: VCD rotatory strength per mode (10⁻⁴⁴ esu² cm²); None when not computed
    vcd: np.ndarray | None = None
    #: atomic masses (amu) the frequencies were computed with, isotopes included (None: not known)
    masses: np.ndarray | None = None


@dataclass
class NtoState:
    """Natural transition orbitals of one excited state (``%tddft DoNTO true``)."""

    state: int
    energy_ev: float
    #: file with the NTOs (gbw format, next to the output), e.g. ``job.s1.nto``
    file: str
    #: ``(hole orbital, particle orbital, spin "a"/"b", weight n)`` in the NTO file's numbering
    pairs: list[tuple[int, int, str, float]] = field(default_factory=list)


@dataclass
class ExcitedState:
    """Single electronic excitation from a TD-DFT / CIS absorption table."""

    energy_ev: float
    wavelength_nm: float
    fosc: float
    label: str = ""
    #: Spin multiplicity of the target state (1 singlet, 3 triplet, ...); None if unknown.
    multiplicity: int | None = None
    #: Rotatory strength R (10⁻⁴⁰ cgs) from the CD table, length gauge; None if not printed
    rotatory_strength: float | None = None
    #: … velocity gauge (origin independent)
    rotatory_velocity: float | None = None


@dataclass
class NmrShielding:
    """Isotropic shielding σ (ppm) and anisotropy of one nucleus from ``CHEMICAL SHIELDING SUMMARY``."""

    atom: int
    element: str
    isotropic: float
    anisotropy: float


@dataclass
class ScanParameter:
    """One scanned coordinate of a relaxed surface scan."""

    kind: str
    atoms: tuple[int, ...]
    start: float
    end: float
    steps: int
    values: np.ndarray | None = None
    energies: np.ndarray | None = None


@dataclass
class OptCycle:
    """Convergence table of one geometry-optimisation cycle (``Geometry convergence``).

    Values are in ORCA's units (Eh, Eh/Bohr, Bohr). ``None`` where ORCA did not print
    the item (cycle 1 has no energy change).
    """

    energy_change: float | None = None
    rms_gradient: float | None = None
    max_gradient: float | None = None
    rms_step: float | None = None
    max_step: float | None = None
    #: item name (``"rms_gradient"`` …) -> (tolerance, converged?)
    criteria: dict[str, tuple[float, bool]] = field(default_factory=dict)


@dataclass
class OrbitalSet:
    """Canonical orbital energies (Eh) and occupations from the last ``ORBITAL ENERGIES`` block."""

    occ_alpha: np.ndarray
    energy_alpha: np.ndarray
    occ_beta: np.ndarray | None = None
    energy_beta: np.ndarray | None = None

    @property
    def restricted(self) -> bool:
        return self.energy_beta is None

    @staticmethod
    def _homo_lumo(occ: np.ndarray) -> tuple[int | None, int | None]:
        occupied = np.nonzero(occ > 1e-6)[0]
        homo = int(occupied[-1]) if occupied.size else None
        lumo = homo + 1 if homo is not None and homo + 1 < occ.size else (0 if homo is None and occ.size else None)
        return homo, lumo

    def homo_lumo(self, spin: str = "alpha") -> tuple[int | None, int | None]:
        """Return 0-based (HOMO, LUMO) indices for ``spin`` (``"alpha"`` or ``"beta"``)."""
        occ = self.occ_alpha if spin == "alpha" else self.occ_beta
        if occ is None:
            return None, None
        return self._homo_lumo(occ)

    def gap_ev(self) -> float | None:
        """HOMO–LUMO gap in eV. For unrestricted sets: lowest LUMO minus highest HOMO over both spins."""
        homos: list[float] = []
        lumos: list[float] = []
        for occ, en in ((self.occ_alpha, self.energy_alpha), (self.occ_beta, self.energy_beta)):
            if occ is None or en is None:
                continue
            h, l = self._homo_lumo(occ)
            if h is not None:
                homos.append(float(en[h]))
            if l is not None:
                lumos.append(float(en[l]))
        if not homos or not lumos:
            return None
        return (min(lumos) - max(homos)) * HARTREE_TO_EV


@dataclass
class ErrorInfo:
    """A failure reason found in the output.

    ``code`` is a stable identifier for the GUI to translate:
    ``scf_not_converged``, ``input_error``, ``error_termination``, ``orca_error``,
    ``xtb_missing``, ``opt_not_converged``.
    ``detail`` is the relevant ORCA text (already stripped), for display as-is.
    """

    code: str
    detail: str = ""


@dataclass
class OrcaResult:
    """Structured result parsed from an ORCA output file."""

    version: str | None = None
    charge: int | None = None
    multiplicity: int | None = None
    terminated_normally: bool = False
    opt_converged: bool | None = None
    #: ``"converged"``, ``"not_converged"`` (ORCA gave up), ``"incomplete"`` (job ended or is
    #: still running before the optimisation finished), or None if no optimisation.
    opt_status: str | None = None
    final_energy: float | None = None
    energies: list[float | None] = field(default_factory=list)
    geometries: list[Molecule] = field(default_factory=list)
    opt_cycles: list[OptCycle] = field(default_factory=list)
    vibrations: Vibrations | None = None
    #: Number of vibrational blocks found (e.g. 2 for OptTS with Calc_Hess + Freq); the last is used.
    n_vibration_blocks: int = 0
    orbitals: OrbitalSet | None = None
    mulliken_charges: np.ndarray | None = None
    mulliken_spins: np.ndarray | None = None
    loewdin_charges: np.ndarray | None = None
    loewdin_spins: np.ndarray | None = None
    hirshfeld_charges: np.ndarray | None = None
    hirshfeld_spins: np.ndarray | None = None
    dipole_debye: float | None = None
    dipole_vector_au: np.ndarray | None = None
    temperature_k: float | None = None
    pressure_atm: float | None = None
    zpe: float | None = None
    enthalpy: float | None = None
    entropy_correction: float | None = None  # -T*S in Eh as printed ("Total entropy correction")
    gibbs_energy: float | None = None
    gibbs_correction: float | None = None  # "G-E(el)" in Eh
    #: the THERMOCHEMISTRY section's terms (Eh): e_el, e_vib, e_rot, e_trans, kt, ts_el, ts_vib,
    #: ts_rot, ts_trans; plus "qrrho" (1/0) and "cutoff" (cm⁻¹).  The last section wins.
    thermo_terms: dict[str, float] = field(default_factory=dict)
    point_group: str | None = None
    #: multiscale run: the tag of its total energy ("QM/QM2", "QM/MM", …; "" otherwise) and the
    #: last values of its parts ("L-QM2", "S-QM2", "MM", and "QM" = the QM region alone), in Eh
    multiscale: str = ""
    multiscale_parts: dict[str, float] = field(default_factory=dict)
    #: QM atoms (0-based) of a multiscale run, as ORCA lists them ("QM1 Subsystem")
    qm_atoms: list[int] | None = None
    #: multiscale run whose output prints only the QM part's coordinates: the whole system shown
    #: is the starting structure from the echoed input, and these are the total energies of the
    #: steps (an optimisation's whole-system structures are in its _trj.xyz / .xyz)
    #: the temperature of every thermochemistry section (%freq Temp 280, 300, 320 prints three;
    #: the values shown are the last section's)
    thermo_temperatures: list[float] = field(default_factory=list)
    whole_from_input: bool = False
    #: masses (amu) of the last "CARTESIAN COORDINATES (A.U.)" block, isotopes included
    masses: list[float] | None = None
    step_energies: list[float] = field(default_factory=list)
    symmetry_number: int | None = None
    solvation_energy: float | None = None  # "CPCM Dielectric" in Eh
    #: ORCA 7 GSOLV block (Eh): dGsolv = E(solution) - E(gas), E(gas), E(solution), and dGsolv(T) with Freq
    gsolv_eh: float | None = None
    gsolv_gas_eh: float | None = None
    gsolv_solution_eh: float | None = None
    gsolv_thermal_eh: float | None = None
    s2: float | None = None
    excited_states: list[ExcitedState] = field(default_factory=list)
    #: NMR shieldings: one per nucleus computed, 0-based atom index (ppm)
    nmr_shieldings: list["NmrShielding"] = field(default_factory=list)
    #: NMR spin-spin couplings: ``{(i, j): J iso in Hz}`` with ``i < j`` (0-based)
    nmr_couplings: dict[tuple[int, int], float] = field(default_factory=dict)
    #: the IRC / NEB "PATH SUMMARY" tables, verbatim (empty when the output has none)
    path_summary: str = ""
    #: TD-DFT: True with the Tamm-Dancoff approximation, False for full TD-DFT, None if no TD-DFT
    tddft_tda: bool | None = None
    #: natural transition orbitals per state (``DoNTO``)
    nto_states: list[NtoState] = field(default_factory=list)
    #: extra orbital files ORCA saved next to the output: {"uno": "job.uno", "unso": …, "qro": …}
    orbital_files: dict[str, str] = field(default_factory=dict)
    #: GOAT final ensemble table: ``(conformer, ΔE kcal/mol, degeneracy, % total, % cumulative)``
    goat_ensemble: list[tuple[int, float, int, float, float]] = field(default_factory=list)
    #: GOAT summary: lowest energy (Eh), Sconf (cal/mol/K), Gconf (kcal/mol), n below 3 kcal/mol, file
    goat_info: dict = field(default_factory=dict)
    #: quasi-restricted orbitals: ``(index, occupation, energy in Eh)``
    qro_orbitals: list[tuple[int, int, float]] = field(default_factory=list)
    input_text: str = ""
    keywords: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[ErrorInfo] = field(default_factory=list)
    run_time_s: float | None = None
    scan_parameter: ScanParameter | None = None
    scan_parameters: list[ScanParameter] = field(default_factory=list)
    n_jobs: int = 1
    #: Job-type keywords found on the ``!`` lines, upper-case (e.g. ``["FREQ", "OPT"]``, ``["GOAT"]``).
    job_types: list[str] = field(default_factory=list)
    #: Integral approximation from the last SCF settings block: ``"RIJCOSX"``, ``"RI-JK"``, ``"RI-J"``, or ``""``.
    integral_approx: str = ""
    #: True when the output ran on a GPU (``"SETTING UP GPU DATA"`` section present).
    uses_gpu: bool = False
