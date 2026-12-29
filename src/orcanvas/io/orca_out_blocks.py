"""Block-level helpers for the ORCA 6.1 output parser (each consumes lines from an iterator)."""

from __future__ import annotations

import re
from typing import Iterator

import numpy as np

from orcanvas.core.molecule import Molecule
from orcanvas.io.orca_types import ExcitedState, OptCycle, OrbitalSet

_INPUT_LINE_RE = re.compile(r"^\|\s*\d+>\s?(.*)$")
_FREQ_LINE_RE = re.compile(r"^\s*(\d+):\s*([+-]?\d+(?:\.\d+)?)\s*cm\*\*-1")
_POP_LINE_RE = re.compile(
    r"^\s*(\d+)\s+\S+\s*:\s*([+-]?\d+(?:\.\d+)?)(?:\s+([+-]?\d+(?:\.\d+)?))?"
)
_TDDFT_ORCA6_RE = re.compile(
    r"^\s*(\S+)\s*->\s*(\S+)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)"
)
_STATE_LABEL_RE = re.compile(r"^\d+-(\d+)")
_FLOAT_RE = re.compile(r"[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eEdD][+-]?\d+)?")
_ORB_LINE_RE = re.compile(r"^\s*(\d+)\s+([0-9.]+)\s+([+-]?\d+\.\d+)\s+([+-]?\d+\.\d+)\s*$")
_CONV_ITEMS = {
    "energy change": "energy_change",
    "rms gradient": "rms_gradient",
    "max gradient": "max_gradient",
    "rms step": "rms_step",
    "max step": "max_step",
}


class PushbackIter:
    """Line iterator that lets a block reader hand back one line it should not consume."""

    def __init__(self, lines) -> None:
        self._it = iter(lines)
        self._stack: list[str] = []
        #: lines handed out so far
        self.count = 0

    def __iter__(self) -> "PushbackIter":
        return self

    def __next__(self) -> str:
        if self._stack:
            line = self._stack.pop()
        else:
            line = next(self._it)
        self.count += 1
        return line

    def push(self, line: str) -> None:
        self._stack.append(line)
        self.count -= 1


def first_float(text: str) -> float | None:
    """Return the first floating-point number in ``text`` (Fortran ``D`` exponents allowed)."""
    m = _FLOAT_RE.search(text)
    if not m:
        return None
    try:
        return float(m.group(0).replace("D", "E").replace("d", "e"))
    except ValueError:
        return None


def _state_multiplicity(label: str) -> int | None:
    """``"1-3A"`` -> 3, ``"2-1A"`` -> 1 (ORCA 6 target-state labels)."""
    m = _STATE_LABEL_RE.match(label.strip())
    return int(m.group(1)) if m else None


def _parse_cartesian_block(it: Iterator[str]) -> Molecule | None:
    """Read lines following ``CARTESIAN COORDINATES (ANGSTROEM)``."""
    symbols: list[str] = []
    coords: list[list[float]] = []
    for raw in it:
        s = raw.strip()
        if not s:
            if symbols:
                break
            continue
        if s.startswith("---"):
            continue
        parts = s.split()
        if len(parts) < 4:
            if symbols:
                break
            continue
        try:
            x, y, z = float(parts[1]), float(parts[2]), float(parts[3])
        except ValueError:
            if symbols:
                break
            continue
        symbols.append(parts[0])
        coords.append([x, y, z])

    if not symbols:
        return None
    return Molecule(symbols=symbols, coords=np.asarray(coords, dtype=np.float64))


def _parse_au_masses(it: Iterator[str]) -> list[float] | None:
    """Masses (amu) from the ``CARTESIAN COORDINATES (A.U.)`` block: ``NO LB ZA FRAG MASS X Y Z``.
    These include masses set in the input (``M 2.0141`` for deuterium)."""
    masses: list[float] = []
    seen_header = False
    for raw in it:
        s = raw.strip()
        if not s:
            if masses or seen_header:
                break
            continue
        if s.startswith("---"):
            continue
        parts = s.split()
        if parts[0] == "NO":
            seen_header = True
            continue
        if len(parts) < 8:
            break
        try:
            masses.append(float(parts[4]))
        except ValueError:
            break
    return masses or None


def _parse_population_block(
    it: Iterator[str],
    has_spin: bool,
) -> tuple[np.ndarray | None, np.ndarray | None]:
    """Read Mulliken or Loewdin atomic charges (and optional spin populations)."""
    charges: list[float] = []
    spins: list[float] = []
    for raw in it:
        s = raw.strip()
        if not s:
            if charges:
                break
            continue
        if s.startswith("---"):
            continue
        if s.startswith("Sum of atomic"):
            break
        m = _POP_LINE_RE.match(raw)
        if not m:
            if charges:
                break
            continue
        charges.append(float(m.group(2)))
        if has_spin and m.group(3) is not None:
            spins.append(float(m.group(3)))

    if not charges:
        return None, None
    c_arr = np.asarray(charges, dtype=np.float64)
    s_arr = np.asarray(spins, dtype=np.float64) if (has_spin and len(spins) == len(charges)) else None
    return c_arr, s_arr


def _parse_vib_frequencies(it: Iterator[str]) -> np.ndarray | None:
    """Read the ``VIBRATIONAL FREQUENCIES`` block."""
    freqs: dict[int, float] = {}
    for raw in it:
        s = raw.strip()
        if not s:
            if freqs:
                break
            continue
        if s.startswith("---") or s.startswith("Scaling factor"):
            continue
        m = _FREQ_LINE_RE.match(raw)
        if m:
            freqs[int(m.group(1))] = float(m.group(2))
        elif freqs:
            break

    if not freqs:
        return None
    n = max(freqs) + 1
    arr = np.zeros(n, dtype=np.float64)
    for idx, val in freqs.items():
        arr[idx] = val
    return arr


def _parse_normal_modes(it: Iterator[str], nmodes: int) -> np.ndarray | None:
    """Read the column-blocked ``NORMAL MODES`` matrix and return shape ``(3N, N, 3)``."""
    if nmodes <= 0 or nmodes % 3 != 0:
        return None
    mat = np.zeros((nmodes, nmodes), dtype=np.float64)
    col_indices: list[int] = []
    started = False

    for raw in it:
        s = raw.strip()
        if not s:
            if started:
                break
            continue
        if s.startswith("---"):
            continue

        parts = s.split()
        # Column header line: all tokens are non-negative integers, no decimal point
        if all(tok.isdigit() for tok in parts):
            col_indices = [int(tok) for tok in parts]
            started = True
            continue

        if started and col_indices and parts[0].isdigit():
            row_idx = int(parts[0])
            try:
                vals = [float(tok) for tok in parts[1 : 1 + len(col_indices)]]
            except ValueError:
                break
            if len(vals) == len(col_indices) and 0 <= row_idx < nmodes:
                for c_idx, val in zip(col_indices, vals):
                    if 0 <= c_idx < nmodes:
                        mat[row_idx, c_idx] = val
                continue
        elif started:
            break

    if not started:
        return None
    natoms = nmodes // 3
    return mat.T.reshape(nmodes, natoms, 3)


def _parse_ir_spectrum(it: Iterator[str], nmodes: int) -> np.ndarray:
    """Read the ``IR SPECTRUM`` table and return km/mol intensities (NaN where unlisted)."""
    ir = np.full(nmodes, np.nan, dtype=np.float64)
    saw_table_sep = False
    has_eps_and_int = True  # ORCA 5/6 default: Mode freq eps Int T**2 ...
    header_seen = False

    for raw in it:
        s = raw.strip()
        if not s:
            if saw_table_sep:
                break
            continue
        if s.startswith("---"):
            if header_seen:
                saw_table_sep = True
            continue
        if not saw_table_sep:
            if "Mode" in s and "freq" in s:
                header_seen = True
                has_eps_and_int = ("Int" in s) and ("eps" in s)
            continue

        if s.startswith("*") or s.startswith("The first"):
            break

        parts = s.split()
        if len(parts) < 3 or not parts[0].endswith(":"):
            break
        try:
            mode_idx = int(parts[0][:-1])
            if has_eps_and_int and len(parts) >= 4:
                intensity = float(parts[3])
            else:
                # ORCA 4 fallback (no km/mol column printed directly)
                intensity = float("nan")
        except ValueError:
            break
        if 0 <= mode_idx < nmodes:
            ir[mode_idx] = intensity

    return ir


def _parse_tddft_absorption(it: Iterator[str]) -> list[ExcitedState]:
    """Read ``ABSORPTION SPECTRUM VIA TRANSITION ELECTRIC DIPOLE MOMENTS``."""
    states: list[ExcitedState] = []
    saw_data_sep = False

    for raw in it:
        s = raw.strip()
        if not s:
            if saw_data_sep and states:
                break
            continue
        if s.startswith("---"):
            if saw_data_sep and states:
                break
            continue
        if not saw_data_sep:
            if "(cm-1)" in s or "(nm)" in s or "fosc" in s:
                for raw2 in it:
                    if raw2.strip().startswith("---"):
                        saw_data_sep = True
                        break
            continue

        # ORCA 6 row: 0-1A  ->  1-1A   4.024543  32460.1  308.1  0.000000000 ...
        m6 = _TDDFT_ORCA6_RE.match(raw)
        if m6:
            states.append(
                ExcitedState(
                    energy_ev=float(m6.group(3)),
                    wavelength_nm=float(m6.group(5)),
                    fosc=float(m6.group(6)),
                    label=f"{m6.group(1)} -> {m6.group(2)}",
                    multiplicity=_state_multiplicity(m6.group(2)),
                )
            )
            continue

        if states:
            break

    return states


_MODE_ROW_RE = re.compile(r"^\s*(\d+):?\s+(-?\d+\.\d+)((?:\s+-?\d+\.\d+(?:[eE][+-]?\d+)?)+)\s*$")


def parse_mode_table(it: Iterator[str], nmodes: int, ncols: int) -> list[np.ndarray] | None:
    """A per-mode table ("mode  freq  value …", e.g. RAMAN SPECTRUM or the VCD table): returns
    ``ncols`` arrays of length ``nmodes`` (NaN where a mode is not listed)."""
    out = [np.full(nmodes, np.nan) for _ in range(ncols)]
    seen = False
    for raw in it:
        m = _MODE_ROW_RE.match(raw)
        if m:
            seen = True
            k = int(m.group(1))
            vals = [float(v) for v in m.group(3).split()]
            if 0 <= k < nmodes:
                for c in range(min(ncols, len(vals))):
                    out[c][k] = vals[c]
            continue
        if seen and (not raw.strip() or raw.strip().startswith("---")):
            break
    return out if seen else None


_NTO_SAVED_RE = re.compile(r"Natural Transition Orbitals were saved in\s+(\S+)")
_NTO_E_RE = re.compile(r"^\s*E=\s*(-?\d+\.\d+)\s+au\s+(-?\d+\.\d+)\s+eV")
_NTO_PAIR_RE = re.compile(r"^\s*(\d+)([ab])\s*->\s*(\d+)([ab])\s*:\s*n=\s*(-?\d+\.\d+)")


def parse_nto_block(it: Iterator[str], state: int):
    """Body of ``NATURAL TRANSITION ORBITALS FOR STATE n`` → NtoState (None if unreadable)."""
    from orcanvas.io.orca_types import NtoState

    file, energy, pairs = "", None, []
    for raw in it:
        m = _NTO_SAVED_RE.search(raw)
        if m:
            file = m.group(1).rstrip("*")
            continue
        m = _NTO_E_RE.match(raw)
        if m:
            energy = float(m.group(2))
            continue
        m = _NTO_PAIR_RE.match(raw)
        if m:
            pairs.append((int(m.group(1)), int(m.group(3)), m.group(2), float(m.group(5))))
            continue
        if pairs and (not raw.strip() or raw.startswith("---")):
            break
        if raw.startswith("------") and energy is not None:
            break
    if not file or energy is None:
        return None
    return NtoState(state, energy, file, pairs)


_QRO_RE = re.compile(r"^\s*(\d+)\(\s*(\d)\)\s*:\s*(-?\d+\.\d+)\s+a\.u\.")


def parse_qro_energies(it: Iterator[str]) -> list[tuple[int, int, float]]:
    rows = []
    for raw in it:
        m = _QRO_RE.match(raw)
        if m:
            rows.append((int(m.group(1)), int(m.group(2)), float(m.group(3))))
            continue
        if rows or (raw.strip() and not raw.strip().startswith("-")):
            break
    return rows


_ORB_FILE_RE = re.compile(r"\*\*\*\s*(UHF Natural Spin-Orbitals|UHF Natural Orbitals|Quasi-Restricted Orbitals)"
                          r" were saved in\s+(\S+?)\*")
_ORB_FILE_KIND = {"UHF Natural Spin-Orbitals": "unso", "UHF Natural Orbitals": "uno",
                  "Quasi-Restricted Orbitals": "qro"}


def match_orbital_file(line: str) -> tuple[str, str] | None:
    m = _ORB_FILE_RE.search(line)
    return (_ORB_FILE_KIND[m.group(1)], m.group(2)) if m else None


_GOAT_ROW_RE = re.compile(r"^\s*(\d+)\s+(-?\d+\.\d+)\s+(\d+)\s+(\d+\.\d+)\s+(\d+\.\d+)\s*$")
_GOAT_INFO = (
    ("n_below", re.compile(r"Conformers below\s+([\d.]+)\s+kcal/mol:\s*(\d+)")),
    ("lowest_eh", re.compile(r"Lowest energy conformer\s*:\s*(-?\d+\.\d+)\s*Eh")),
    ("sconf", re.compile(r"Sconf at\s+([\d.]+)\s*K\s*:\s*(-?\d+\.\d+)")),
    ("gconf", re.compile(r"Gconf at\s+([\d.]+)\s*K\s*:\s*(-?\d+\.\d+)")),
    ("file", re.compile(r"Writing final ensemble to\s+(\S+)")),
)


def parse_goat_ensemble(it: Iterator[str]) -> tuple[list[tuple[int, float, int, float, float]], dict]:
    """Body after ``# Final ensemble info #``: the conformer table and the summary lines."""
    rows: list[tuple[int, float, int, float, float]] = []
    info: dict = {}
    blanks = 0
    for raw in it:
        m = _GOAT_ROW_RE.match(raw)
        if m:
            rows.append((int(m.group(1)), float(m.group(2)), int(m.group(3)), float(m.group(4)), float(m.group(5))))
            continue
        for key, rx in _GOAT_INFO:
            m = rx.search(raw)
            if m:
                if key == "n_below":
                    info["window_kcal"] = float(m.group(1))
                    info[key] = int(m.group(2))
                elif key in ("sconf", "gconf"):
                    info["temperature"] = float(m.group(1))
                    info[key] = float(m.group(2))
                elif key == "lowest_eh":
                    info[key] = float(m.group(1))
                else:
                    info[key] = m.group(1)
        if "file" in info:
            break
        # ORCA writes the summary, a blank line, "Writing final ensemble to …"; without that
        # line stop at the second blank line after the summary or at the next section
        if "gconf" in info and not raw.strip():
            blanks += 1
        if rows and (blanks >= 2 or raw.strip().startswith("----")):
            break
    return rows, info


_CD_ROW_RE = re.compile(
    r"^\s*(\S+)\s+->\s+(\S+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)"
    r"\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s*$")


def parse_cd_table(it: Iterator[str]) -> list[tuple[str, float, float]]:
    """Rows ``(label, energy eV, R in 10⁻⁴⁰ cgs)`` of a ``CD SPECTRUM …`` table."""
    rows: list[tuple[str, float, float]] = []
    for raw in it:
        m = _CD_ROW_RE.match(raw)
        if m:
            rows.append((f"{m.group(1)} -> {m.group(2)}", float(m.group(3)), float(m.group(6))))
            continue
        if rows and (not raw.strip() or raw.strip().startswith("---")):
            break
    return rows


def attach_rotatory_strengths(states: list[ExcitedState], rows, *, velocity: bool) -> int:
    """Put the CD rows on the matching excited states (same label, energy within 1 meV)."""
    n = 0
    for label, e_ev, r in rows:
        for st in states:
            if st.label == label and abs(st.energy_ev - e_ev) < 1e-3:
                if velocity:
                    st.rotatory_velocity = r
                else:
                    st.rotatory_strength = r
                n += 1
                break
    return n


def _parse_input_echo(it: Iterator[str]) -> tuple[str, list[str]]:
    """Read the echoed ``INPUT FILE`` block."""
    input_lines: list[str] = []
    keywords: list[str] = []
    saw_name = False

    for raw in it:
        s = raw.strip()
        if s.startswith("===="):
            if saw_name and input_lines:
                break
            continue
        if s.startswith("NAME ="):
            saw_name = True
            continue
        if "****END OF INPUT****" in raw:
            break
        m = _INPUT_LINE_RE.match(raw)
        if m:
            saw_name = True
            text = m.group(1).rstrip("\r\n")
            input_lines.append(text)
            if text.lstrip().startswith("!"):
                keywords.append(text.strip())
        elif saw_name and input_lines:
            break

    # Trim trailing empty lines inside the echoed input
    while input_lines and not input_lines[-1].strip():
        input_lines.pop()

    return "\n".join(input_lines), keywords


def _float_after_colon(line: str) -> float | None:
    """Parse the first floating-point token following the last ':' on a line."""
    parts = line.split(":")
    if len(parts) < 2:
        return None
    try:
        return float(parts[-1].strip().split()[0])
    except (ValueError, IndexError):
        return None


def _parse_scan_actual_surface(it: Iterator[str]) -> tuple[np.ndarray, np.ndarray] | None:
    """Read ``The Calculated Surface using the 'Actual Energy'`` table.

    Each row is ``coord_1 [coord_2 ...] energy``: the energy is always the last column.
    Returns ``(coords, energies)`` with ``coords`` of shape ``(n,)`` for a 1-D scan and
    ``(n, k)`` for a k-dimensional scan.
    """
    rows: list[list[float]] = []
    for raw in it:
        parts = raw.split()
        if not parts:
            if rows:
                break
            continue
        try:
            vals = [float(t) for t in parts]
        except ValueError:
            if rows:
                break
            continue
        if len(vals) < 2 or (rows and len(vals) != len(rows[0])):
            break
        rows.append(vals)
    if not rows:
        return None
    arr = np.asarray(rows, dtype=np.float64)
    coords = arr[:, 0] if arr.shape[1] == 2 else arr[:, :-1]
    return coords, arr[:, -1]


def _parse_hirshfeld(it: Iterator[str], spin_column: int = 3) -> tuple[np.ndarray | None, np.ndarray | None]:
    """Read the ``HIRSHFELD ANALYSIS`` table (``ATOM CHARGE SPIN``), or ``MBIS ANALYSIS``
    (``ATOM CHARGE POPULATION SPIN``: ``spin_column`` 4)."""
    charges: list[float] = []
    spins: list[float] = []
    seen_header = False
    for raw in it:
        s = raw.strip()
        if not seen_header:
            if s.startswith("ATOM") and "CHARGE" in s:
                seen_header = True
            continue
        if not s:
            if charges:
                break
            continue
        parts = s.split()
        if parts[0] == "TOTAL" or len(parts) <= spin_column:
            break
        try:
            charge, spin = float(parts[2]), float(parts[spin_column])
            charges.append(charge)
            spins.append(spin)
        except ValueError:
            break
    if not charges:
        return None, None
    return np.asarray(charges), np.asarray(spins)


def _read_orbital_table(it: Iterator[str]) -> tuple[np.ndarray, np.ndarray, str | None]:
    """Read one ``NO OCC E(Eh) E(eV)`` table; return (occ, energies_eh, next_header)."""
    occ: list[float] = []
    en: list[float] = []
    for raw in it:
        s = raw.strip()
        m = _ORB_LINE_RE.match(raw)
        if m:
            occ.append(float(m.group(2)))
            en.append(float(m.group(3)))
            continue
        if s.startswith("NO") and "OCC" in s:
            continue
        if not s:
            if occ:
                # a blank line separates SPIN UP and SPIN DOWN tables: look one line ahead
                for nxt in it:
                    if not nxt.strip():
                        continue
                    if "SPIN DOWN ORBITALS" in nxt:
                        return np.asarray(occ), np.asarray(en), "beta"
                    if hasattr(it, "push"):
                        it.push(nxt)
                    break
                return np.asarray(occ), np.asarray(en), None
            continue
        if "SPIN DOWN ORBITALS" in s:
            return np.asarray(occ), np.asarray(en), "beta"
        if occ:
            return np.asarray(occ), np.asarray(en), None
    return np.asarray(occ), np.asarray(en), None


def _parse_orbital_energies(it: Iterator[str]) -> OrbitalSet | None:
    """Read an ``ORBITAL ENERGIES`` block (restricted, or ``SPIN UP``/``SPIN DOWN``)."""
    occ_a, en_a, nxt = _read_orbital_table(it)
    if occ_a.size == 0:
        return None
    occ_b = en_b = None
    if nxt == "beta":
        occ_b, en_b, _ = _read_orbital_table(it)
        if occ_b.size == 0:
            occ_b = en_b = None
    return OrbitalSet(occ_alpha=occ_a, energy_alpha=en_a, occ_beta=occ_b, energy_beta=en_b)


def _parse_opt_convergence(it: Iterator[str]) -> OptCycle:
    """Read the rows of a ``|Geometry convergence|`` table."""
    cyc = OptCycle()
    started = False
    for raw in it:
        s = raw.strip()
        if s.startswith("Item"):
            continue
        if s.startswith("---"):
            if started:
                break
            continue
        low = s.lower()
        key = next((v for k, v in _CONV_ITEMS.items() if low.startswith(k)), None)
        if key is None:
            if started:
                break
            continue
        started = True
        parts = s.split()
        try:
            value, tol = float(parts[-3]), float(parts[-2])
        except (ValueError, IndexError):
            continue
        setattr(cyc, key, value)
        cyc.criteria[key] = (tol, parts[-1].upper() == "YES")
    return cyc


_SHIELD_ROW_RE = re.compile(r"^\s*(\d+)\s+([A-Za-z]{1,2})\s+([+-]?\d+\.\d+)\s+([+-]?\d+\.\d+)\s*$")
_J_TOTAL_RE = re.compile(r"^\s*J\[(\d+),(\d+)\]\(Total\).*iso=\s*([+-]?\d+\.\d+)")


def _parse_shielding_summary(it: Iterator[str]) -> list:
    """Rows after ``CHEMICAL SHIELDING SUMMARY (ppm)``: nucleus, element, isotropic, anisotropy."""
    from orcanvas.io.orca_types import NmrShielding

    rows = []
    started = False
    for line in it:
        m = _SHIELD_ROW_RE.match(line)
        if m:
            started = True
            rows.append(NmrShielding(int(m.group(1)), m.group(2), float(m.group(3)), float(m.group(4))))
            continue
        if started and not line.strip():
            break
        if started:
            break
    return rows


def parse_j_total(line: str) -> tuple[int, int, float] | None:
    """``J[0,2](Total) … iso= -1251.863`` → (0, 2, -1251.863)."""
    m = _J_TOTAL_RE.match(line)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), float(m.group(3))


_GSOLV_GAS_RE = re.compile(r"^E\(gas\)\s+([+-]?\d+\.\d+)")
_GSOLV_SOL_RE = re.compile(r"^E\(solution\)\s+([+-]?\d+\.\d+)")
_GSOLV_DG_RE = re.compile(r"^dGsolv(?!\s*\()(?:[^=]*=.*?)?\s+([+-]?\d+\.\d+)(?:\s+[+-]?\d+\.\d+)?\s*$")
_GSOLV_DGT_RE = re.compile(r"^dGsolv\s*\([^)]*\)(?:[^=]*=.*?)?\s+([+-]?\d+\.\d+)(?:\s+[+-]?\d+\.\d+)?\s*$")


def parse_gsolv_block(it: Iterator[str]) -> dict[str, float]:
    """Parse ORCA 7's ``SOLVATION FREE ENERGY (GSOLV)`` summary block (values in Eh)."""
    out: dict[str, float] = {}
    saw_body = False
    for line in it:
        s = line.strip()
        if not s:
            continue
        if s.startswith("---"):
            if saw_body:
                break
            continue
        saw_body = True
        m = _GSOLV_GAS_RE.match(s)
        if m:
            out["gas_eh"] = float(m.group(1))
            continue
        m = _GSOLV_SOL_RE.match(s)
        if m:
            out["solution_eh"] = float(m.group(1))
            continue
        m = _GSOLV_DGT_RE.match(s)
        if m:
            out["thermal_eh"] = float(m.group(1))
            continue
        m = _GSOLV_DG_RE.match(s)
        if m:
            out["gsolv_eh"] = float(m.group(1))
            continue
    return out
