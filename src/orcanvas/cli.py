"""Command-line interface for Orcanvas (``python -m orcanvas.cli`` / ``orcanvas-cli``).

Outputs exactly one UTF-8 JSON object on stdout for every invocation except ``--help``,
``--version`` and ``mcp``.  PySide6, VTK, PyVista, Matplotlib and RDKit are imported lazily only
inside the commands that need them.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import dataclasses
import datetime
import json
import math
import os
import re
import shutil
import signal
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

from orcanvas import __version__
from orcanvas.io.orca_types import CHARGE_SETS, FATAL_ERRORS
from orcanvas.io.registry import Document, UnsupportedFileError, load_file

#: All supported ``data`` section names.
DATA_SECTIONS: tuple[str, ...] = (
    "structure",
    "energies",
    "optimization",
    "frequencies",
    "orbitals",
    "charges",
    "excited_states",
    "thermo",
    "nmr",
    "scan",
    "path",
    "md",
    "ensemble",
    "nbo",
    "geometry",
    "input",
)

#: Maximum curve points returned inline by ``spectrum`` when no ``--out`` is passed.
MAX_INLINE_CURVE_POINTS = 501

#: Minimum interval between stderr progress lines during ``run``.
_PROGRESS_INTERVAL_S = 30.0

#: Number of tail lines attached when ``run`` fails.
_RUN_FAIL_TAIL_LINES = 20

#: Extensions accepted by ``convert``.
_CONVERT_EXTENSIONS = (
    ".xyz",
    ".allxyz",
    ".mol",
    ".sdf",
    ".sd",
    ".pdb",
    ".ent",
    ".gjf",
    ".com",
    ".cif",
    ".vasp",
    ".poscar",
)
_MULTI_FRAME_EXTS = frozenset({".xyz", ".allxyz", ".pdb", ".ent", ".mol", ".sdf", ".sd"})

_CONVENTIONS: dict[str, str] = {
    "output": "One UTF-8 JSON object on stdout (ensure_ascii=False, allow_nan=False). Stray library stdout goes to stderr.",
    "success_shape": '{"ok": true, "command": "...", "data": {...}, "notes": ["..."]}',
    "error_shape": '{"ok": false, "command": "...", "error": {"code": "...", "message": "..."}}',
    "exit_codes": "0 = ok, 1 = command/file/validation/calculation error, 2 = invalid arguments (code: usage).",
    "atoms": "Atom indices are 0-based everywhere (input and output), matching ORCA.",
    "orbitals": "Orbital numbers match the writing program (OrbitalSet.first_number + index; 0-based for ORCA, 1-based for Gaussian).",
    "units": "Keys carry units: _eh (Hartree), _ev (eV), _cm1 (cm^-1), _angstrom (Å), _deg (°), _debye (D), _km_mol (km/mol), _nm (nm), _ppm (ppm), _hz (Hz), _fs (fs), _s (s), _k (K), _atm (atm).",
    "nan": "NaN and Infinity are serialized as JSON null.",
    "overwrite": "Writing commands refuse existing outputs (code: file_exists) unless --force, and never overwrite their own input files even with --force.",
    "files": "Every written file is reported as an absolute path in data.files.",
}


# --------------------------------------------------------------------------- errors & output


class _CliError(Exception):
    """Structured failure converted to a JSON error envelope."""

    def __init__(self, code: str, message: str, *, exit_code: int = 1, extra: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code
        self.extra = dict(extra) if extra else {}


class _UsageError(_CliError):
    def __init__(self, message: str) -> None:
        super().__init__("usage", message, exit_code=2)


class _Parser(argparse.ArgumentParser):
    """ArgumentParser that raises ``_UsageError`` instead of exiting on bad arguments."""

    def error(self, message: str) -> None:  # type: ignore[override]
        raise _UsageError(message)


def _to_jsonable(value: Any) -> Any:
    """Convert numpy values, Paths, tuples, sets and non-finite floats to strict JSON values."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return None if (math.isnan(value) or math.isinf(value)) else value
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        fv = float(value)
        return None if (math.isnan(fv) or math.isinf(fv)) else fv
    if isinstance(value, np.ndarray):
        return [_to_jsonable(x) for x in value.tolist()]
    if isinstance(value, Path):
        return str(value.absolute())
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(x) for x in value]
    if isinstance(value, dict):
        return {str(k): _to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (set, frozenset)):
        items = [_to_jsonable(x) for x in value]
        try:
            return sorted(items)
        except TypeError:
            return items
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _to_jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    return str(value)


def _write_json(stream: Any, payload: dict[str, Any], *, pretty: bool = False) -> None:
    clean = _to_jsonable(payload)
    text = json.dumps(clean, ensure_ascii=False, allow_nan=False, indent=2 if pretty else None) + "\n"
    buf = getattr(stream, "buffer", None)
    if buf is not None:
        buf.write(text.encode("utf-8"))
        buf.flush()
    else:
        stream.write(text)
        stream.flush()


# --------------------------------------------------------------------------- file helpers


def _same_path(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve()))


def _check_write_targets(targets: Sequence[Path], inputs: Sequence[Path], *, force: bool = False) -> None:
    """Validate that targets can be written safely before writing any file."""
    resolved_inputs = [p.absolute() for p in inputs if p is not None]
    for raw in targets:
        target = raw.absolute()
        for inp in resolved_inputs:
            if _same_path(target, inp):
                raise _CliError("cannot_overwrite_input", f"Refusing to overwrite input file: {target}")
        if not target.parent.exists() or not target.parent.is_dir():
            raise _CliError("no_folder", f"Parent folder does not exist: {target.parent}")
        if target.exists() and not force:
            raise _CliError("file_exists", f"Output file already exists (use --force to replace): {target}")


def _tail_lines(path: Path, n: int) -> list[str]:
    from orcanvas.io.textenc import read_text

    try:
        lines = read_text(path).splitlines()
    except OSError:
        return []
    return lines[-n:] if n > 0 else []


def _ensure_en_i18n() -> None:
    from orcanvas.gui.i18n import set_language

    set_language("en")


def _load_doc(path: str | Path, step: int | None = None) -> Document:
    """``step`` (1-based): one calculation of an output with several; the last by default."""
    p = Path(path)
    if not p.is_file():
        raise _CliError("file_not_found", f"File not found: {p.absolute()}")
    if step is None:
        return load_file(p)
    doc = load_file(p)
    n = len(doc.result.steps) if doc.result is not None else 0
    if not 1 <= step <= max(n, 1):
        raise _CliError("bad_step", f"{p.name} holds {max(n, 1)} calculation(s); there is no --step {step}.")
    return load_file(p, step=step) if n and step != doc.result.step else doc


def _state_set(doc: Document, name: str | None) -> tuple[str, list, list[str]]:
    """``(name, states, names of the other sets)``: one set of excited states of the output.
    Names: ``plain`` or ``soc`` (spin-orbit corrected), ``casscf``, ``nevpt2``, ``casscf+soc`` …"""
    sets = doc.result.state_sets if doc.result is not None else {}
    names = {(key.lower().lstrip("+") or "plain"): key for key in sets}
    current = next((n for n, key in names.items() if key == doc.result.states_kind), "plain") if sets else "plain"
    if name is None or name.lower() == current:
        return current, list(doc.excited_states), [n for n in names if n != current]
    wanted = name.lower()
    if wanted == "soc" and wanted not in names:
        wanted = f"{current}+soc"
    if wanted not in names:
        raise _CliError("no_state_set", f"No {name!r} states in {doc.path.name}; it has: "
                                        f"{', '.join(names) or ('plain' if doc.excited_states else 'none')}.")
    return wanted, list(sets[names[wanted]]), [n for n in names if n != wanted]


def _states_note(name: str, others: list[str]) -> list[str]:
    return [f"States shown: {name}; the output also has {', '.join(others)} (--states)."] if others else []


def _select_frame(doc: Document, frame_idx: int | None):
    """Return ``(molecule, used_frame_index_or_None)`` for ``doc``."""
    if frame_idx is None:
        if doc.molecule is not None:
            return doc.molecule, None
        if doc.frames:
            idx = len(doc.frames) - 1
            return doc.frames[idx].molecule, idx
        raise _CliError("no_structure", f"No molecular structure in {doc.path.name}")
    if not doc.frames:
        raise _CliError("no_frames", f"No trajectory frames in {doc.path.name}")
    n = len(doc.frames)
    idx = frame_idx if frame_idx >= 0 else n + frame_idx
    if not 0 <= idx < n:
        raise _CliError("bad_frame", f"Frame index {frame_idx} out of range for {n} frame(s).")
    return doc.frames[idx].molecule, idx


def _molecule_from_smiles(smiles: str):
    from orcanvas.core.smiles import molecule_from_smiles

    try:
        return molecule_from_smiles(smiles)
    except ImportError as exc:
        raise _CliError("missing_dependency", "RDKit is required for --smiles (pip install rdkit).") from exc
    except ValueError as exc:
        raise _CliError("bad_smiles", f"No structure from SMILES {smiles!r}: {exc}") from exc


def _is_poscar_target(path: Path) -> bool:
    return path.suffix.lower() in (".vasp", ".poscar") or path.name.upper().startswith(("POSCAR", "CONTCAR"))


def _is_supported_convert_target(path: Path) -> bool:
    return path.suffix.lower() in _CONVERT_EXTENSIONS or _is_poscar_target(path)


def _parse_int_list(text: str, label: str) -> list[int]:
    parts = [s.strip() for s in text.split(",") if s.strip() != ""]
    if not parts:
        raise _UsageError(f"Invalid {label}: {text!r}")
    try:
        return [int(p) for p in parts]
    except ValueError as exc:
        raise _UsageError(f"Invalid integer in {label}: {text!r}") from exc


def _parse_scan_arg(text: str) -> tuple[tuple[int, ...], float, float, int]:
    """Parse ``a,b:start:end:steps`` (2–4 atoms, 0-based)."""
    chunks = text.split(":")
    if len(chunks) != 4:
        raise _UsageError(f"Invalid --scan specification {text!r} (expected atoms:start:end:steps).")
    atoms = tuple(_parse_int_list(chunks[0], "--scan atoms"))
    try:
        start = float(chunks[1])
        end = float(chunks[2])
        steps = int(chunks[3])
    except ValueError as exc:
        raise _UsageError(f"Invalid numeric value in --scan {text!r}.") from exc
    return atoms, start, end, steps


# --------------------------------------------------------------------------- info & data helpers


def _freq_summary(doc: Document) -> tuple[int | None, float | None]:
    from orcanvas.analysis.energy_table import IMAG_THRESHOLD_CM1

    vib = doc.vibrations
    if vib is None or vib.frequencies is None or len(vib.frequencies) == 0:
        return None, None
    f = np.asarray(vib.frequencies, dtype=np.float64)
    n_imag = int(np.count_nonzero(f < -IMAG_THRESHOLD_CM1))
    real = f[np.abs(f) >= 1e-6]
    lowest = float(real.min()) if real.size else None
    return n_imag, lowest


def _orbital_summary(res) -> dict[str, Any]:
    from orcanvas.core.units import HARTREE_TO_EV

    out: dict[str, Any] = {
        "homo_number": None,
        "homo_energy_ev": None,
        "lumo_number": None,
        "lumo_energy_ev": None,
        "gap_ev": None,
    }
    if res is None or res.orbitals is None:
        return out
    orbs = res.orbitals
    # unrestricted: the highest HOMO and the lowest LUMO of both spins, as in gap_ev
    homos, lumos = [], []
    for spin, energy in (("alpha", orbs.energy_alpha), ("beta", orbs.energy_beta)):
        if energy is None:
            continue
        h, l = orbs.homo_lumo(spin)
        if h is not None:
            homos.append((float(energy[h]), h, spin))
        if l is not None:
            lumos.append((float(energy[l]), l, spin))
    for spin in ("alpha", "beta"):
        partial = orbs.fractional_orbitals(spin)
        if partial:                               # no HOMO/LUMO then
            occ = orbs.occ_alpha if spin == "alpha" else orbs.occ_beta
            out.setdefault("partly_occupied", []).extend(
                {"number": orbs.first_number + k, "occupation": float(occ[k]), "spin": spin} for k in partial)
    if orbs.fractional:
        return out
    for name, best in (("homo", max(homos, key=lambda t: t[0], default=None)),
                       ("lumo", min(lumos, key=lambda t: t[0], default=None))):
        if best is not None:
            out[f"{name}_number"] = orbs.first_number + best[1]
            out[f"{name}_energy_ev"] = best[0] * HARTREE_TO_EV
            if not orbs.restricted:
                out[f"{name}_spin"] = best[2]
    out["gap_ev"] = orbs.gap_ev()
    return out


def _available_sections(doc: Document) -> list[str]:
    res = doc.result
    avail: list[str] = []
    if doc.molecule is not None or doc.frames:
        avail.append("structure")
    if any(f.energy is not None for f in doc.frames) or (res is not None and any(e is not None for e in res.energies)):
        avail.append("energies")
    if res is not None and (res.opt_cycles or res.opt_status is not None):
        avail.append("optimization")
    if doc.vibrations is not None and len(doc.vibrations.frequencies):
        avail.append("frequencies")
    if res is not None and res.orbitals is not None:
        avail.append("orbitals")
    if res is not None and any(getattr(res, attr) is not None for attr in CHARGE_SETS.values()):
        avail.append("charges")
    if doc.excited_states:
        avail.append("excited_states")
    if res is not None and any(
        getattr(res, k) is not None
        for k in ("zpe", "enthalpy", "gibbs_energy", "gibbs_correction", "entropy_correction")
    ):
        avail.append("thermo")
    if res is not None and (res.nmr_shieldings or res.nmr_couplings):
        avail.append("nmr")
    if doc.scan is not None or doc.scan2d is not None or doc.scan_parameters:
        avail.append("scan")
    if doc.reaction_path is not None:
        avail.append("path")
    if doc.md is not None:
        avail.append("md")
    if doc.ensemble or (res is not None and res.goat_ensemble):
        avail.append("ensemble")
    if res is not None and res.nbo is not None:
        avail.append("nbo")
    if doc.molecule is not None or doc.frames:
        avail.append("geometry")
    if (res is not None and res.input_text) or doc.kind == "orca_inp":
        avail.append("input")
    return avail


def _build_info(doc: Document) -> dict[str, Any]:
    res = doc.result
    mol = doc.molecule if doc.molecule is not None else (doc.frames[-1].molecule if doc.frames else None)
    n_imag, lowest_freq = _freq_summary(doc)
    orb = _orbital_summary(res)
    if res is not None:
        terminated = bool(res.terminated_normally) if res.states_end else None
        errors = [{"code": e.code, "detail": e.detail} for e in res.errors]
        charge = res.charge if res.charge is not None else (mol.charge if mol is not None else None)
        mult = res.multiplicity if res.multiplicity is not None else (mol.multiplicity if mol is not None else None)
        final_e = res.final_energy
        if doc.kind == "molden":
            charge = mult = None                 # the format has neither
    else:
        terminated = None
        errors = []
        charge = mol.charge if mol is not None else None
        mult = mol.multiplicity if mol is not None else None
        final_e = doc.frames[-1].energy if doc.frames else None
    return {
        "program": res.program if res is not None else "",
        "version": res.version if res is not None else None,
        "kind": doc.kind,
        "file": str(doc.path.absolute()),
        "formula": mol.formula() if mol is not None else None,
        "natoms": mol.natoms if mol is not None else None,
        "charge": charge,
        "multiplicity": mult,
        "terminated_normally": terminated,
        "errors": errors,
        "final_energy_eh": final_e,
        "opt_status": res.opt_status if res is not None else None,
        "n_frames": len(doc.frames),
        "n_imaginary": n_imag,
        "lowest_frequency_cm1": lowest_freq,
        "zpe_eh": res.zpe if res is not None else None,
        "enthalpy_eh": res.enthalpy if res is not None else None,
        "gibbs_eh": res.gibbs_energy if res is not None else None,
        "temperature_k": res.temperature_k if res is not None else None,
        **orb,
        "dipole_debye": res.dipole_debye if res is not None else None,
        "keywords": list(res.keywords) if res is not None else [],
        "step": res.step if res is not None and res.steps else None,
        "steps": [dataclasses.asdict(s) for s in res.steps] if res is not None else [],
        "state_sets": {(k.lower().lstrip("+") or "plain"): len(v) for k, v in res.state_sets.items()}
        if res is not None else {},
        "not_read": list(res.unread) if res is not None else [],
        "run_time_s": res.run_time_s if res is not None else None,
        "available": _available_sections(doc),
    }


def _opt_cycle_dict(cyc, index: int | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if index is not None:
        out["cycle"] = index
    out.update({
        "energy_change_eh": cyc.energy_change,
        "rms_gradient_eh_bohr": cyc.rms_gradient,
        "max_gradient_eh_bohr": cyc.max_gradient,
        "rms_step_bohr": cyc.rms_step,
        "max_step_bohr": cyc.max_step,
        "criteria": {
            k: {"tolerance": tol, "converged": bool(ok)}
            for k, (tol, ok) in cyc.criteria.items()
        },
    })
    return out


def _orbital_window_entries(occ: np.ndarray, en: np.ndarray, first_number: int, window: int) -> list[dict[str, Any]]:
    from orcanvas.core.units import HARTREE_TO_EV
    from orcanvas.io.orca_types import OrbitalSet

    n = len(en)
    if window <= 0:
        indices = range(n)
    else:
        homo, lumo = OrbitalSet._homo_lumo(occ)
        partial = OrbitalSet._fractional(occ)
        if partial:
            homo, lumo = partial[0], partial[-1]
        if homo is None and lumo is None:
            return []
        lo_anchor = homo if homo is not None else 0
        hi_anchor = lumo if lumo is not None else lo_anchor
        lo = max(0, lo_anchor - window)
        hi = min(n, hi_anchor + window + 1)
        indices = range(lo, hi)
    return [
        {
            "number": first_number + i,
            "occupation": float(occ[i]),
            "energy_eh": float(en[i]),
            "energy_ev": float(en[i]) * HARTREE_TO_EV,
        }
        for i in indices
    ]


def _extract_section(
    doc: Document,
    section: str,
    *,
    frame: int | None,
    with_modes: bool,
    window: int,
    min_e2: float,
    states: str | None = None,
) -> tuple[Any, str | None]:
    res = doc.result
    if section == "structure":
        if doc.molecule is None and not doc.frames:
            return None, "No structure in file."
        mol, used = _select_frame(doc, frame)
        return {
            "frame": used,
            "natoms": mol.natoms,
            "formula": mol.formula(),
            "symbols": list(mol.symbols),
            "coords_angstrom": mol.coords,
            "cell_angstrom": mol.cell,
        }, None

    if section == "energies":
        if any(f.energy is not None for f in doc.frames):
            return [f.energy for f in doc.frames], None
        if res is not None and any(e is not None for e in res.energies):
            return list(res.energies), None
        return None, "No energies in file."

    if section == "optimization":
        if res is None or (not res.opt_cycles and res.opt_status is None):
            return None, "No optimization data in file."
        return {
            "opt_status": res.opt_status,
            "opt_converged": res.opt_converged,
            "cycles": [_opt_cycle_dict(c, i + 1) for i, c in enumerate(res.opt_cycles)],
        }, None

    if section == "frequencies":
        vib = doc.vibrations
        if vib is None or vib.frequencies is None or len(vib.frequencies) == 0:
            return None, "No vibrational frequencies in file."
        modes_out: list[dict[str, Any]] = []
        for idx, freq in enumerate(vib.frequencies):
            fv = float(freq)
            if abs(fv) < 1e-6:
                continue
            item: dict[str, Any] = {
                "mode": idx,
                "frequency_cm1": fv,
                "ir_km_mol": float(vib.ir_intensity[idx]) if vib.ir_intensity is not None and idx < len(vib.ir_intensity) else None,
                "raman_activity_a4_amu": (
                    float(vib.raman_activity[idx]) if vib.raman_activity is not None and idx < len(vib.raman_activity) else None
                ),
                "raman_depolarization": (
                    float(vib.raman_depolarization[idx])
                    if vib.raman_depolarization is not None and idx < len(vib.raman_depolarization)
                    else None
                ),
                "vcd_1e44_esu2_cm2": float(vib.vcd[idx]) if vib.vcd is not None and idx < len(vib.vcd) else None,
            }
            if with_modes:
                item["displacements"] = vib.modes[idx]
            modes_out.append(item)
        return {"source": doc.vibrations_source, "modes": modes_out}, None

    if section == "orbitals":
        if res is None or res.orbitals is None:
            return None, "No orbital energies in file."
        orbs = res.orbitals
        ha, la = orbs.homo_lumo("alpha")
        data: dict[str, Any] = {
            "first_number": orbs.first_number,
            "restricted": orbs.restricted,
            "gap_ev": orbs.gap_ev(),
            "fractional_occupations": orbs.fractional,
            "alpha": {
                "homo_number": (orbs.first_number + ha) if ha is not None else None,
                "lumo_number": (orbs.first_number + la) if la is not None else None,
                "orbitals": _orbital_window_entries(orbs.occ_alpha, orbs.energy_alpha, orbs.first_number, window),
            },
        }
        if orbs.energy_beta is not None and orbs.occ_beta is not None:
            hb, lb = orbs.homo_lumo("beta")
            data["beta"] = {
                "homo_number": (orbs.first_number + hb) if hb is not None else None,
                "lumo_number": (orbs.first_number + lb) if lb is not None else None,
                "orbitals": _orbital_window_entries(orbs.occ_beta, orbs.energy_beta, orbs.first_number, window),
            }
        return data, None

    if section == "charges":
        if res is None:
            return None, "No atomic charges in file."
        found: dict[str, Any] = {}
        spins: dict[str, Any] = {}
        for key, attr in CHARGE_SETS.items():
            q = getattr(res, attr)
            if q is not None:
                found[key] = q
            spin_attr = attr.replace("_charges", "_spins")
            if hasattr(res, spin_attr):
                sp = getattr(res, spin_attr)
                if sp is not None:
                    spins[key] = sp
        if not found and not spins:
            return None, "No atomic charges in file."
        return {"charges": found, "spins": spins}, None

    if section == "excited_states":
        if not doc.excited_states:
            return None, "No excited states in file."
        return [
            {
                "state": i + 1,
                "energy_ev": st.energy_ev,
                "wavelength_nm": st.wavelength_nm,
                "fosc": st.fosc,
                "label": st.label,
                "multiplicity": st.multiplicity,
                "rotatory_strength_1e40_cgs": st.rotatory_strength,
                "rotatory_velocity_1e40_cgs": st.rotatory_velocity,
            }
            for i, st in enumerate(_state_set(doc, states)[1])
        ], None

    if section == "thermo":
        if res is None or all(
            getattr(res, k) is None
            for k in ("zpe", "enthalpy", "gibbs_energy", "gibbs_correction", "entropy_correction")
        ):
            return None, "No thermochemistry data in file."
        return {
            "temperature_k": res.temperature_k,
            "pressure_atm": res.pressure_atm,
            "symmetry_number": res.symmetry_number,
            "zpe_eh": res.zpe,
            "enthalpy_eh": res.enthalpy,
            "entropy_correction_eh": res.entropy_correction,
            "gibbs_energy_eh": res.gibbs_energy,
            "gibbs_correction_eh": res.gibbs_correction,
            "terms_eh": dict(res.thermo_terms),
        }, None

    if section == "nmr":
        if res is None or (not res.nmr_shieldings and not res.nmr_couplings):
            return None, "No NMR data in file."
        return {
            "shieldings": [
                {
                    "atom": s.atom,
                    "element": s.element,
                    "isotropic_ppm": s.isotropic,
                    "anisotropy_ppm": s.anisotropy,
                }
                for s in res.nmr_shieldings
            ],
            "couplings": [
                {"atoms": [i, j], "j_hz": float(v)}
                for (i, j), v in sorted(res.nmr_couplings.items())
            ],
        }, None

    if section == "scan":
        if doc.scan is None and doc.scan2d is None and not doc.scan_parameters:
            return None, "No scan data in file."
        params = [
            {
                "kind": sp.kind,
                "atoms": list(sp.atoms),
                "start": sp.start,
                "end": sp.end,
                "steps": sp.steps,
                "values": sp.values,
                "energies_eh": sp.energies,
            }
            for sp in doc.scan_parameters
        ]
        if doc.scan2d is not None:
            return {"dimension": 2, "parameters": params, "values": doc.scan2d[0], "energies_eh": doc.scan2d[1]}, None
        if doc.scan is not None:
            return {"dimension": 1, "parameters": params, "values": doc.scan[0], "energies_eh": doc.scan[1]}, None
        return {"dimension": len(params), "parameters": params, "values": None, "energies_eh": None}, None

    if section == "path":
        rp = doc.reaction_path
        if rp is None:
            return None, "No reaction path (IRC/NEB) in file."
        return {
            "kind": rp.kind,
            "x": rp.x,
            "x_unit": rp.x_unit,
            "energies_eh": rp.energies,
            "ts_point": rp.ts_point,
            "ts_energy_eh": rp.ts_energy(),
            "ts_refined": list(rp.ts_refined) if rp.ts_refined is not None else None,
            "frame_x": rp.frame_x,
            "frame_labels": {str(k): v for k, v in rp.frame_labels.items()},
            "sources": list(rp.sources),
            "sparse": rp.sparse,
        }, None

    if section == "md":
        md = doc.md
        if md is None:
            return None, "No MD data in file."
        t_arr = np.asarray(md.frame_time, dtype=np.float64)
        temp_arr = md.table.get("temp")
        mean_temp = None
        if temp_arr is not None:
            valid = np.asarray(temp_arr, dtype=np.float64)
            valid = valid[np.isfinite(valid)]
            if valid.size:
                mean_temp = float(valid.mean())
        return {
            "program": md.program,
            "n_frames": len(doc.frames),
            "time_range_fs": [float(t_arr[0]), float(t_arr[-1])] if t_arr.size else None,
            "mean_temperature_k": mean_temp,
            "quantities": md.quantities(),
            "sources": list(md.sources),
        }, None

    if section == "ensemble":
        ens = doc.ensemble if doc.ensemble else (res.goat_ensemble if res is not None else None)
        if not ens:
            return None, "No conformer ensemble in file."
        return {
            "info": dict(res.goat_info) if res is not None else {},
            "conformers": [
                {
                    "conformer": int(c),
                    "delta_e_kcal_mol": float(de),
                    "degeneracy": int(deg),
                    "pct_total": float(pt),
                    "pct_cumulative": float(pc),
                }
                for c, de, deg, pt, pc in ens
            ],
        }, None

    if section == "nbo":
        if res is None or res.nbo is None:
            return None, "No NBO analysis in file."
        nbo = res.nbo

        def _orb_dict(o) -> dict[str, Any]:
            return {
                "number": o.number,
                "kind": o.kind,
                "index": o.index,
                "symbols": list(o.symbols),
                "atoms": list(o.atoms),
                "occupancy": o.occupancy,
                "energy_eh": o.energy,
                "spin": o.spin,
            }

        interactions = [
            {
                "donor": _orb_dict(it.donor),
                "acceptor": _orb_dict(it.acceptor),
                "e2_kcal_mol": it.e2,
                "gap_eh": it.gap,
                "fock_eh": it.fock,
                "units": list(it.units) if it.units is not None else None,
                "between_units": it.between_units,
                "spin": it.spin,
            }
            for it in nbo.interactions
            if it.e2 >= min_e2
        ]
        return {
            "min_e2_kcal_mol": min_e2,
            "interactions": interactions,
            "orbitals": [_orb_dict(o) for o in nbo.orbitals],
        }, None

    if section == "geometry":
        if doc.molecule is None and not doc.frames:
            return None, "No structure in file."
        from orcanvas.core.contacts import ContactFinder
        from orcanvas.core.symmetry import detect_point_group

        mol, used = _select_frame(doc, frame)
        mol_copy = mol.copy()
        bonds = mol_copy.ensure_bonds()
        pg = detect_point_group(mol_copy.symbols, mol_copy.coords)
        finder = ContactFinder(mol_copy.symbols, bonds)
        hbonds = finder.hydrogen_bonds(mol_copy.coords)
        return {
            "frame": used,
            "bonds": [{"atoms": [i, j], "order": o} for i, j, o in bonds],
            "point_group": {
                "name": pg.name,
                "tol_angstrom": pg.tol,
                "elements": [op.label for op in pg.elements],
            },
            "hydrogen_bonds": [
                {
                    "donor": hb.donor,
                    "hydrogen": hb.hydrogen,
                    "acceptor": hb.acceptor,
                    "distance_angstrom": hb.distance,
                    "angle_deg": hb.angle,
                }
                for hb in hbonds
            ],
        }, None

    if section == "input":
        if res is not None and res.input_text:
            return res.input_text, None
        if doc.kind == "orca_inp":
            from orcanvas.io.textenc import read_text

            return read_text(doc.path), None
        return None, "No echoed input text in file."

    raise _CliError("unknown_section", f"Unknown section: {section}")


def _measure(mol, spec: str) -> dict[str, Any]:
    atoms = _parse_int_list(spec, "--measure")
    if len(atoms) not in (2, 3, 4):
        raise _UsageError(f"--measure expects 2, 3 or 4 atom indices, got {len(atoms)} ({spec!r}).")
    for idx in atoms:
        if not 0 <= idx < mol.natoms:
            raise _CliError("bad_atom_index", f"Atom index {idx} out of range for {mol.natoms} atom(s).")
    if len(atoms) == 2:
        return {"atoms": atoms, "kind": "distance", "value": mol.distance(*atoms), "unit": "angstrom"}
    if len(atoms) == 3:
        return {"atoms": atoms, "kind": "angle", "value": mol.angle(*atoms), "unit": "deg"}
    return {"atoms": atoms, "kind": "dihedral", "value": mol.dihedral(*atoms), "unit": "deg"}


# --------------------------------------------------------------------------- input checking helpers


#: messages whose usual text tells the reader to press something in the window
_ISSUE_TEXT = {
    "neb_no_product": "NEB needs a product structure that can be read (input: --neb-product FILE; "
                      "in an existing input: the file named by NEB_End_XYZFile, next to the input)",
    "dhs_no_product": "DHS-TS needs a product structure that can be read (input: --neb-product FILE; "
                      "in an existing input: the product file it names, next to the input)",
}


def _format_issues(issues: Sequence[Any]) -> list[dict[str, str]]:
    from orcanvas.gui.i18n import tr

    _ensure_en_i18n()
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for iss in issues:
        msg = _ISSUE_TEXT.get(iss.code) or tr("iss." + iss.code, **iss.params)
        key = (iss.level, iss.code, msg)
        if key in seen:
            continue
        seen.add(key)
        out.append({"level": iss.level, "code": iss.code, "message": msg})
    return out


def _read_structure_mol(path: Path):
    doc = _load_doc(path)
    if doc.molecule is None:
        raise _CliError("no_structure", f"No molecular structure in {path.name}")
    return doc.molecule


def _check_input_file(path: Path, *, orca_version: str = "") -> tuple[dict[str, Any], list[str]]:
    from orcanvas.gui.i18n import tr
    from orcanvas.inputgen.builder import validate
    from orcanvas.inputgen.from_input import spec_from_input_text
    from orcanvas.inputgen.text_check import manual_text_issues
    from orcanvas.io.orca_inp import read_orca_input
    from orcanvas.io.textenc import read_text

    if not path.is_file():
        raise _CliError("file_not_found", f"File not found: {path.absolute()}")
    _ensure_en_i18n()
    text = read_text(path)
    mol, info = read_orca_input(path)

    def _loader(p: Path):
        return load_file(p).molecule

    rb = spec_from_input_text(text, base_dir=path.parent, stem=path.stem, read_structure=_loader)
    if orca_version:
        rb.spec.orca_version = orca_version
    # "manual_mode" only tells the user of the form that the form is switched off
    raw_issues = [i for i in manual_text_issues(text, orca_version=rb.spec.orca_version) if i.code != "manual_mode"]
    raw_issues.extend(validate(rb.spec, mol))
    issues = _format_issues(raw_issues)
    notes = list(info.notes) + [tr(code, **params) for code, params in rb.notes]
    data = {
        "file": str(path.absolute()),
        "valid": not any(i["level"] == "error" for i in issues),
        "task": rb.spec.task,
        "method": rb.spec.method,
        "basis": rb.spec.basis,
        "charge": rb.spec.charge,
        "multiplicity": rb.spec.multiplicity,
        "natoms": mol.natoms if mol is not None else None,
        "issues": issues,
    }
    return data, notes


# --------------------------------------------------------------------------- commands


def _cmd_commands(args: argparse.Namespace, registry: dict[str, tuple[str, _Parser]]) -> tuple[dict[str, Any], list[str]]:
    cmds: list[dict[str, Any]] = []
    for name, (help_text, subparser) in registry.items():
        arg_list: list[dict[str, Any]] = []
        for act in subparser._actions:
            if isinstance(act, (argparse._HelpAction, argparse._VersionAction)) or act.help is argparse.SUPPRESS:
                continue
            item: dict[str, Any] = {
                "flags": list(act.option_strings) if act.option_strings else [act.dest],
                "dest": act.dest,
                "required": bool(act.required) if act.option_strings else (act.nargs not in ("?", "*")),
                "help": (act.help or "").replace("%%", "%"),
            }
            if act.type is not None:
                item["type"] = getattr(act.type, "__name__", str(act.type))
            elif isinstance(act, (argparse._StoreTrueAction, argparse._StoreFalseAction)):
                item["type"] = "bool"
            if act.choices is not None:
                item["choices"] = list(act.choices)
            if act.default is not argparse.SUPPRESS:
                item["default"] = act.default
            if act.nargs is not None:
                item["nargs"] = act.nargs
            arg_list.append(item)
        cmds.append({"name": name, "help": help_text, "arguments": arg_list})
    return {"version": __version__, "commands": cmds, "conventions": _CONVENTIONS}, []


def _cmd_info(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    doc = _load_doc(args.file, args.step)
    return _build_info(doc), doc.messages


def _cmd_data(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    doc = _load_doc(args.file, args.step)
    requested = list(DATA_SECTIONS) if "all" in args.sections else args.sections
    unknown = [s for s in requested if s not in DATA_SECTIONS]
    if unknown:
        raise _CliError("unknown_section", f"Unknown section(s): {', '.join(unknown)}. Valid: {', '.join(DATA_SECTIONS)}, all.")
    data: dict[str, Any] = {"file": str(doc.path.absolute())}
    notes = list(doc.messages)
    for sec in requested:
        val, note = _extract_section(
            doc,
            sec,
            frame=args.frame,
            with_modes=args.modes,
            window=args.window,
            min_e2=args.min_e2,
            states=args.states,
        )
        if sec == "excited_states" and val is not None:
            name, _states, others = _state_set(doc, args.states)
            notes += _states_note(name, others)
        data[sec] = val
        if note is not None:
            notes.append(f"{sec}: {note}")
    if args.measure:
        mol, used = _select_frame(doc, args.frame)
        data["measurements"] = [_measure(mol, m) for m in args.measure]
        if used is not None:
            data["measurements_frame"] = used
    return data, notes


def _cmd_convert(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    from orcanvas.io.periodic import write_cif, write_poscar
    from orcanvas.io.structure_formats import write_gjf, write_mol, write_pdb
    from orcanvas.io.xyz import write_xyz

    if bool(args.file) == bool(args.smiles):
        raise _UsageError("Provide either FILE or --smiles, not both or neither.")
    out = Path(args.out)
    if not _is_supported_convert_target(out):
        raise _CliError("unsupported_format", f"Unsupported output format: {out.name}")
    inputs: list[Path] = []
    if args.smiles:
        mol = _molecule_from_smiles(args.smiles)
        from orcanvas.core.molecule import Frame

        frames = [Frame(molecule=mol, comment=args.smiles)]
        notes: list[str] = []
    else:
        src = Path(args.file)
        inputs.append(src)
        doc = _load_doc(src, args.step)
        notes = list(doc.messages)
        if args.all:
            if not doc.frames:
                if doc.molecule is None:
                    raise _CliError("no_structure", f"No structure in {src.name}")
                from orcanvas.core.molecule import Frame

                frames = [Frame(molecule=doc.molecule)]
            else:
                frames = list(doc.frames)
            if out.suffix.lower() not in _MULTI_FRAME_EXTS:
                raise _CliError("unsupported_format", f"--all is not supported for {out.suffix or out.name}")
        else:
            mol, _ = _select_frame(doc, args.frame)
            from orcanvas.core.molecule import Frame

            frames = [Frame(molecule=mol)]
    _check_write_targets([out], inputs, force=args.force)
    ext = out.suffix.lower()
    if ext == ".allxyz":
        write_xyz(out, frames, allxyz=True)
    elif ext == ".xyz":
        write_xyz(out, frames)
    elif ext in (".mol", ".sdf", ".sd"):
        write_mol(out, frames)
    elif ext in (".pdb", ".ent"):
        write_pdb(out, frames)
    elif ext in (".gjf", ".com"):
        write_gjf(out, frames[0].molecule)
    elif ext == ".cif":
        write_cif(out, frames[-1].molecule, title=out.stem)
    elif _is_poscar_target(out):
        write_poscar(out, frames[-1].molecule, title=out.stem)
    first = frames[0].molecule
    return {
        "files": [str(out.absolute())],
        "n_frames": len(frames),
        "natoms": first.natoms,
        "formula": first.formula(),
    }, notes


def _cmd_thermo(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    from orcanvas.analysis import thermo

    opts = thermo.ThermoOptions(
        temperature=args.temperature,
        pressure=args.pressure,
        scale=args.scale,
        qrrho_entropy=args.qrrho_entropy,
        qrrho_enthalpy=args.qrrho_enthalpy,
        omega0=args.omega0,
        alpha=args.alpha,
        raise_low=args.raise_low,
        concentration=args.concentration,
        symmetry_number=args.symmetry_number,
    )
    results: list[dict[str, Any]] = []
    notes: list[str] = []
    for raw in args.files:
        doc = _load_doc(raw, args.step)
        res = doc.result
        if args.step is None and res is not None and res.vibrations is None:
            k = next((s.number for s in reversed(res.steps) if s.has_frequencies), None)
            if k is not None:                       # e.g. Opt Freq, then a single point
                doc = _load_doc(raw, k)
                res = doc.result
                notes.append(f"{doc.path.name}: thermochemistry is that of calculation {k} of {len(res.steps)} "
                             f"({res.steps[k - 1].keywords}); electronic energy from the same calculation.")
        if res is None:
            results.append({"file": str(doc.path.absolute()), "recomputed": None, "program": None})
            notes.append(f"{doc.path.name}: no calculation result with frequencies.")
            continue
        t_res = thermo.from_result(res, opts)
        if t_res is None:
            recomputed = None
            notes.append(f"{doc.path.name}: no frequencies for thermochemistry.")
        else:
            recomputed = {
                "temperature_k": t_res.temperature,
                "pressure_atm": t_res.pressure,
                "e_el_eh": t_res.e_el,
                "zpe_eh": t_res.zpe,
                "e_vib_eh": t_res.e_vib,
                "e_rot_eh": t_res.e_rot,
                "e_trans_eh": t_res.e_trans,
                "kt_eh": t_res.kt,
                "ts_el_eh": t_res.ts_el,
                "ts_vib_eh": t_res.ts_vib,
                "ts_rot_eh": t_res.ts_rot,
                "ts_trans_eh": t_res.ts_trans,
                "conc_correction_eh": t_res.conc_correction,
                "u_eh": t_res.u,
                "h_eh": t_res.h,
                "ts_eh": t_res.ts,
                "g_eh": t_res.g,
                "g_corr_eh": t_res.g_corr,
                "h_corr_eh": t_res.h_corr,
                "n_imaginary": t_res.n_imaginary,
                "n_tiny": t_res.n_tiny,
                "symmetry_number": t_res.symmetry_number,
                "linear": t_res.linear,
                "total_mass_amu": t_res.total_mass,
            }
        prog_terms = thermo.orca_terms(res)
        program = {
            "temperature_k": res.temperature_k,
            "pressure_atm": res.pressure_atm,
            "zpe_eh": res.zpe,
            "enthalpy_eh": res.enthalpy,
            "entropy_correction_eh": res.entropy_correction,
            "gibbs_energy_eh": res.gibbs_energy,
            "gibbs_correction_eh": res.gibbs_correction,
            "terms_eh": prog_terms,
        }
        results.append({"file": str(doc.path.absolute()), "recomputed": recomputed, "program": program})
    return {"options": dataclasses.asdict(opts), "results": results}, notes


def _cmd_energies(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    from orcanvas.analysis import energy_table as et

    paths = [Path(f) for f in args.files]
    for p in paths:
        if not p.is_file():
            raise _CliError("file_not_found", f"File not found: {p.absolute()}")
    ref: list[int] = []
    if args.reference is not None:
        ref = _parse_int_list(args.reference, "--reference")
        for idx in ref:
            if not 0 <= idx < len(paths):
                raise _CliError("bad_reference", f"Reference index {idx} out of range for {len(paths)} file(s).")
    if args.csv:
        _check_write_targets([Path(args.csv)], paths, force=args.force)

    rows = et.read_rows(paths)
    rel = et.relative(rows, args.quantity, ref, args.unit) if ref else [None] * len(rows)
    balance = et.atom_balance(rows, ref) if ref else [None] * len(rows)
    temps = et.thermo_temperatures(rows, args.quantity)

    notes: list[str] = []
    for r in rows:
        if r.error:
            notes.append(f"{r.path.name}: {r.error}")
        elif not r.terminated:
            notes.append(f"{r.path.name}: did not terminate normally.")
    for r in rows:
        if r.n_steps > 1:
            notes.append(f"{r.path.name}: holds {r.n_steps} calculations; the row is number {r.step} ({r.method}).")
        if r.thermo_row is not None:
            notes.append(f"{r.label}: G correction from {r.thermo_label} (same structure, charge and multiplicity).")
    methods = sorted({r.method for r in rows if r.method})
    if len(methods) > 1:
        notes.append(f"Different methods in table: {', '.join(methods)}.")
    if temps:
        notes.append(f"Different thermochemistry temperatures (K): {', '.join(f'{t:g}' for t in temps)}.")
    for r, b in zip(rows, balance):
        if b is not None:
            notes.append(f"{r.path.name}: atom balance differs from reference ({b}).")

    unit_key = "delta_" + args.unit.replace("/", "_per_")
    out_rows = []
    for i, (r, d, b) in enumerate(zip(rows, rel, balance)):
        out_rows.append({
            "index": i,
            "file": str(r.path.absolute()),
            "method": r.method,
            "natoms": r.natoms,
            "charge": r.charge,
            "multiplicity": r.multiplicity,
            "terminated_normally": r.terminated,
            "opt_status": r.opt_status,
            "n_imag": r.n_imag,
            "lowest_frequency_cm1": r.lowest_freq,
            "e_eh": r.e,
            "zpe_eh": r.zpe,
            "h_eh": r.h,
            "g_eh": r.g,
            "g_corr_eh": r.g_corr,
            "g_comb_eh": r.g_comb,
            "thermo_from": str(r.thermo_from.absolute()) if r.thermo_from is not None else None,
            "thermo_from_step": r.thermo_row.step if r.thermo_row is not None and r.thermo_row.n_steps > 1 else None,
            "thermo_from_method": r.thermo_row.method if r.thermo_row is not None else None,
            "step": r.step if r.n_steps > 1 else None,
            "n_steps": r.n_steps,
            "temperature_k": r.temperature_k,
            unit_key: d,
            "reference": i in ref,
            "atom_balance": b,
            "error": r.error or None,
        })

    data: dict[str, Any] = {
        "quantity": args.quantity,
        "unit": args.unit,
        "reference": ref,
        "rows": out_rows,
    }
    if args.csv:
        csv_path = Path(args.csv).absolute()
        et.write_csv(csv_path, rows, args.quantity, ref, args.unit)
        data["files"] = [str(csv_path)]
    return data, notes


def _reaction_states(specs: Sequence[str], found: list) -> list:
    """``NAME[@ROUTE]=SPECIES[+2*SPECIES...]`` options -> the states of a reaction project."""
    from dataclasses import replace

    from orcanvas.analysis.reaction import State

    by_name = {s.name: s for s in found}
    states = []
    for spec in specs:
        name, sep, parts = spec.partition("=")
        name, _at, route = name.partition("@")
        if not sep or not name.strip() or not parts.strip():
            raise _UsageError(f"--state needs NAME[@ROUTE]=SPECIES[+SPECIES]: {spec!r}")
        species = []
        for part in parts.split("+"):
            count, star, which = part.partition("*")
            which = (which if star else part).strip()
            if star and not (count.strip().isdigit() and int(count) > 0):
                raise _UsageError(f"--state: {part!r} should look like 2*water.")
            if which not in by_name:
                raise _CliError("no_species", f"No species {which!r}; the files give: {', '.join(by_name)}.")
            species.append(replace(by_name[which], count=int(count) if star else 1, seen={}))
        states.append(State(name.strip(), species, route.strip()))
    return states


def _cmd_reaction(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    from orcanvas.analysis import reaction as rx

    files = [Path(f).absolute() for f in args.files]
    for p in files:
        if not p.exists():
            raise _CliError("file_not_found", f"File not found: {p}")
    cache, notes = rx.RowCache(), []
    if files[0].suffix.lower() == rx.SUFFIX:
        if len(files) > 1 or args.state:
            raise _UsageError("A saved project is read alone, without other files and without --state.")
        try:
            reaction = rx.load(files[0])
        except rx.ReactionFileError as exc:
            raise _CliError("cannot_read", f"{files[0].name}: {exc}") from exc
        if args.relocate:
            n = rx.relocate(reaction, args.relocate)
            notes.append(f"{n} moved file(s) found below {args.relocate}.")
    else:
        outputs: list[Path] = []
        for p in files:
            outputs += sorted(x for x in p.rglob("*") if x.suffix.lower() in (".out", ".log")) if p.is_dir() else [p]
        reaction, skipped = rx.from_files(outputs, cache)
        notes += [f"{s.path.name}: left out ({s.reason}{': ' + s.detail if s.detail else ''})." for s in skipped]
        if args.state:
            reaction.states = _reaction_states(args.state, reaction.all_species())
    if not reaction.states:
        raise _CliError("no_species", "No calculation in these files can be used.")
    reaction.title = args.title if args.title is not None else reaction.title
    reaction.quantity, reaction.unit = args.quantity or reaction.quantity, args.unit or reaction.unit
    if args.reference is not None:
        names = [s.name for s in reaction.states]
        if args.reference not in names:
            raise _CliError("bad_reference", f"No state {args.reference!r}; there are: {', '.join(names)}.")
        reaction.reference = names.index(args.reference)

    from orcanvas.report import si

    targets: dict[str, Path] = {}
    if args.save:
        p = Path(args.save).absolute()
        targets["project"] = p if p.suffix.lower() == rx.SUFFIX else p.with_name(p.name + rx.SUFFIX)
    if args.diagram:
        targets["diagram"] = Path(args.diagram).absolute()
        if targets["diagram"].suffix.lower() != ".png":
            raise _UsageError("--diagram writes a .png file.")
    if args.si:
        base = Path(args.si).absolute()
        base = base.with_suffix("") if base.suffix.lower() in (".docx", ".xlsx", ".xyz") else base
        targets.update({k: base.with_name(f"{base.name}.{k}") for k in ("docx", "xlsx", "xyz")})
    inputs = [p for s in reaction.all_species() for p in s.paths]
    _check_write_targets(list(targets.values()), inputs, force=args.force)

    ev = rx.evaluate(reaction, cache)
    unit_key = "_" + reaction.unit.replace("/", "_per_").lower()
    rel = {q: ev.relative(q) for q in rx.QUANTITIES}
    states = []
    for i, sv in enumerate(ev.states):
        states.append({
            "name": sv.state.name, "route": sv.state.route or None, "reference": i == reaction.reference,
            "transition_state": sv.state.is_ts,
            **{f"delta_{q}{unit_key}": rel[q][i] for q in rx.QUANTITIES},
            **{f"{q}_eh": sv.value(q) for q in rx.QUANTITIES},
            "species": [{
                "name": v.species.name, "kind": v.species.kind, "count": v.species.count,
                "freq_file": str(v.species.freq) if v.species.freq else None,
                "sp_file": str(v.species.sp) if v.species.sp else None,
                "e_eh": v.e, "zpe_eh": v.zpe, "h_corr_eh": v.h_corr, "g_corr_eh": v.g_corr,
                "n_imag": v.thermo.n_imag if v.thermo else None,
                "imaginary_frequencies_cm1": [float(f) for f in v.thermo.freqs if f < -10.0]
                if v.thermo is not None and v.thermo.freqs is not None else None,
            } for v in sv.species]})
    issues = [{"code": x.code, "level": x.level,
               "state": reaction.states[x.state].name if x.state is not None else None,
               "species": reaction.states[x.state].species[x.species].name if x.species is not None else None,
               "message": x.english()} for x in ev.issues]
    data: dict[str, Any] = {"title": reaction.title, "quantity": reaction.quantity, "unit": reaction.unit,
                            "states": states, "issues": issues,
                            "checks_passed": not any(x["level"] == "error" for x in issues)}
    if "project" in targets:
        rx.save(reaction, targets["project"], cache)
    if "diagram" in targets or args.si:
        _prepare_matplotlib()
    if "diagram" in targets:
        figure = si.diagram_png(ev)
        if figure is None:
            raise _CliError("no_data", "A diagram needs at least two states with a value.")
        targets["diagram"].write_bytes(figure[0])
    if args.si:
        si.write_docx(targets["docx"], ev, si.SIOptions(lang=args.lang))
        si.write_xlsx(targets["xlsx"], ev)
        si.write_xyz(targets["xyz"], ev)
    if targets:
        data["files"] = [str(p) for p in targets.values()]
    return data, notes


def _cmd_restart(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    from orcanvas.inputgen import restart as rs

    src = Path(args.file)
    if not src.is_file():
        raise _CliError("file_not_found", f"File not found: {src.absolute()}")
    try:
        source = rs.read_source(src, args.step)
        target = Path(args.out).absolute() if args.out else rs.free_name(source.path)
        if target.suffix.lower() != ".inp":
            raise _UsageError("The new input needs a name ending in .inp.")
        mode = args.mode
        if args.displace and mode is None:
            mode = source.displace if source.displace is not None else next(iter(source.imaginary), None)
            if mode is None:
                raise rs.RestartError("no_modes")
        _check_write_targets([target], [source.path], force=args.force)
        text = rs.build(source, target=target, mode=mode, amplitude=args.amplitude, task=args.task,
                        orbitals=args.orbitals)
        files = rs.write(source, target, text)
    except rs.RestartError as exc:
        raise _CliError(exc.code, str(exc)) from exc
    v = source.result.vibrations
    return {"source": str(source.path), "reason": source.reason,
            "imaginary_modes": [{"mode": i, "frequency_cm1": float(v.frequencies[i])} for i in source.imaginary],
            "displaced_along": mode, "amplitude_angstrom": args.amplitude if mode is not None else None,
            "orbitals_from": str(source.gbw) if args.orbitals else None, "input": text,
            "files": [str(p) for p in files]}, []


def _write_spectrum_csv(
    path: Path,
    kind: str,
    x: np.ndarray,
    y: np.ndarray,
    sticks: list[dict[str, Any]],
    x_label: str,
    y_label: str,
) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow([f"# Curve ({kind})"])
        w.writerow([x_label, y_label])
        for xv, yv in zip(x, y):
            w.writerow([f"{float(xv):.6f}", f"{float(yv):.6e}"])
        w.writerow([])
        w.writerow([f"# Sticks ({kind})"])
        if sticks:
            cols = list(sticks[0].keys())
            w.writerow(cols)
            for s in sticks:
                w.writerow(["" if s[c] is None else s[c] for c in cols])


def _settings_file() -> Path:
    """The settings of the Orcanvas window (or in the folder ``ORCANVAS_CONFIG_DIR`` names)."""
    from orcanvas.gui import paths

    paths.name_program()
    return paths.default_settings_path()


def _prepare_matplotlib() -> None:
    """To be called before Matplotlib is imported: the packaged program keeps its list of fonts."""
    from orcanvas.gui import paths

    paths.name_program()
    paths.keep_matplotlib_cache()


def _write_spectrum_png(
    path: Path,
    kind: str,
    x: np.ndarray,
    y: np.ndarray,
    stick_x: np.ndarray,
    stick_y: np.ndarray,
    x_label: str,
    y_label: str,
    *,
    signed: bool,
    invert_x: bool,
) -> None:
    _prepare_matplotlib()
    try:
        import matplotlib

        matplotlib.use("Agg", force=True)
        import matplotlib.pyplot as plt
    except ImportError as exc:
        raise _CliError("missing_dependency", "Matplotlib is required for PNG output.") from exc

    fig, ax = plt.subplots(figsize=(8, 4.8))
    try:
        ax.plot(x, y, color="#1d4ed8", linewidth=1.6, zorder=3)
        ax.fill_between(x, 0.0, y, color="#3b82f6", alpha=0.12, zorder=2)
        if signed:
            ax.axhline(0.0, color="#94a3b8", linewidth=0.8, zorder=1)
        if stick_x.size:
            ax2 = ax.twinx()
            ax2.vlines(stick_x, 0.0, stick_y, color="#dc2626", linewidth=1.1, alpha=0.75, zorder=2)
            top = float(np.max(np.abs(stick_y))) or 1.0
            ax2.set_ylim(-top * 1.15 if signed else 0.0, top * 1.15)
            ax2.set_ylabel("Stick", fontsize=9)
        if invert_x and x.size:
            ax.set_xlim(float(x.max()), float(x.min()))
        ax.set_xlabel(x_label)
        ax.set_ylabel(y_label)
        ax.set_title(f"{kind.upper()} spectrum")
        fig.tight_layout()
        fig.savefig(str(path), dpi=200, facecolor="white")
    finally:
        plt.close(fig)


def _cmd_spectrum(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    from orcanvas.core import spectra
    from orcanvas.core.units import ev_to_cm1, ev_to_nm

    src = Path(args.file)
    doc = _load_doc(src, args.step)
    kind = args.kind
    state_set = None
    out_paths = [Path(p) for p in (args.out or [])]
    for op in out_paths:
        if op.suffix.lower() not in (".csv", ".png"):
            raise _CliError("unsupported_format", f"Spectrum --out supports .csv and .png, got {op.name}")
    if out_paths:
        _check_write_targets(out_paths, [src], force=args.force)

    notes = list(doc.messages)
    shape = args.shape
    signed = kind in ("vcd", "ecd")
    invert_x = False
    has_out = bool(out_paths)
    npoints = args.points if args.points is not None else (2001 if has_out else MAX_INLINE_CURVE_POINTS)
    if npoints < 2:
        raise _UsageError("--points must be at least 2.")

    if kind in ("ir", "raman", "vcd"):
        vib = doc.vibrations
        if vib is None or vib.frequencies is None or len(vib.frequencies) == 0:
            raise _CliError("no_spectrum_data", f"No vibrational data in {src.name}.")
        freqs = np.asarray(vib.frequencies, dtype=np.float64)
        if kind == "ir":
            vals = np.asarray(vib.ir_intensity, dtype=np.float64)
            default_fwhm, y_label, stick_key = 20.0, "intensity_km_mol_per_cm1", "ir_km_mol"
            build = spectra.build_ir_spectrum
        elif kind == "raman":
            if vib.raman_activity is None or not np.isfinite(vib.raman_activity).any():
                raise _CliError("no_spectrum_data", f"No Raman activities in {src.name}.")
            if args.raman_type == "intensity":
                vals = spectra.raman_intensities(freqs, vib.raman_activity, laser_nm=args.laser_nm)
                y_label, stick_key = "raman_intensity_rel", "raman_intensity_rel"
            else:
                vals = np.asarray(vib.raman_activity, dtype=np.float64)
                y_label, stick_key = "raman_activity_a4_amu_per_cm1", "raman_activity_a4_amu"
            default_fwhm = 20.0
            build = spectra.build_ir_spectrum
        else:
            if vib.vcd is None or not np.isfinite(vib.vcd).any():
                raise _CliError("no_spectrum_data", f"No VCD rotatory strengths in {src.name}.")
            vals = np.asarray(vib.vcd, dtype=np.float64)
            default_fwhm, y_label, stick_key = 10.0, "delta_epsilon_L_mol-1_cm-1", "rotatory_strength_1e44_esu2_cm2"
            build = spectra.build_vcd_spectrum
        fwhm = args.fwhm if args.fwhm is not None else default_fwhm
        shape = shape or "lorentzian"
        xmin = 0.0 if args.xmin is None else args.xmin
        xmax = 4000.0 if args.xmax is None else args.xmax
        x_arr, y_arr = build(freqs, vals, fwhm=fwhm, shape=shape, scale=args.scale, xmin=xmin, xmax=xmax, npoints=npoints)
        x_label = "wavenumber_cm1"
        invert_x = True
        sticks: list[dict[str, Any]] = []
        sx_list, sy_list = [], []
        for idx, (f, v) in enumerate(zip(freqs, vals)):
            if np.isfinite(f) and np.isfinite(v) and f > 1e-2:
                sx_list.append(float(f) * args.scale)
                sy_list.append(float(v))
                sticks.append({"mode": idx, "frequency_cm1": float(f) * args.scale, stick_key: float(v)})
        stick_x = np.asarray(sx_list, dtype=np.float64)
        stick_y = np.asarray(sy_list, dtype=np.float64)
        axis_used = "cm-1"
    else:
        state_set, states, others = _state_set(doc, args.states)
        if not states:
            raise _CliError("no_spectrum_data", f"No excited states in {src.name}.")
        notes += _states_note(state_set, others)
        energies = np.array([s.energy_ev for s in states], dtype=np.float64)
        axis_used = args.axis or "nm"
        if kind == "ecd":
            heights = np.array(
                [
                    (s.rotatory_velocity if args.gauge == "velocity" else s.rotatory_strength)
                    if (s.rotatory_velocity if args.gauge == "velocity" else s.rotatory_strength) is not None
                    else float("nan")
                    for s in states
                ],
                dtype=np.float64,
            )
            if not np.isfinite(heights).any():
                raise _CliError("no_spectrum_data", f"No ECD rotatory strengths ({args.gauge} gauge) in {src.name}.")
            build = spectra.build_ecd_spectrum
            y_label, stick_key = "delta_epsilon_L_mol-1_cm-1", f"rotatory_{args.gauge}_1e40_cgs"
        else:
            heights = np.array([s.fosc for s in states], dtype=np.float64)
            build = spectra.build_uvvis_spectrum
            y_label, stick_key = "epsilon_L_mol-1_cm-1", "fosc"
        fwhm = args.fwhm if args.fwhm is not None else 0.4
        shape = shape or "gaussian"
        x_arr, y_arr = build(
            energies,
            heights,
            fwhm_ev=fwhm,
            shape=shape,
            axis=axis_used,
            xmin=args.xmin,
            xmax=args.xmax,
            npoints=npoints,
        )
        x_label = {"nm": "wavelength_nm", "eV": "energy_ev", "cm-1": "wavenumber_cm1"}[axis_used]
        sticks = []
        sx_list, sy_list = [], []
        for idx, (st, h) in enumerate(zip(states, heights), start=1):
            if st.energy_ev <= 0.0 or not np.isfinite(h):
                continue
            if axis_used == "nm":
                xp = st.wavelength_nm if st.wavelength_nm > 0 else float(ev_to_nm(st.energy_ev))
            elif axis_used == "eV":
                xp = st.energy_ev
            else:
                xp = float(ev_to_cm1(st.energy_ev))
            sx_list.append(xp)
            sy_list.append(float(h))
            sticks.append({
                "state": idx,
                "energy_ev": st.energy_ev,
                "wavelength_nm": st.wavelength_nm,
                stick_key: float(h),
            })
        stick_x = np.asarray(sx_list, dtype=np.float64)
        stick_y = np.asarray(sy_list, dtype=np.float64)

    data: dict[str, Any] = {
        "file": str(src.absolute()),
        "kind": kind,
        "axis": axis_used,
        "fwhm": fwhm,
        "shape": shape,
        "scale": args.scale if kind in ("ir", "raman", "vcd") else None,
        "states": state_set,
        "spin_orbit_coupling": state_set.endswith("soc") if state_set is not None else None,
        "sticks": sticks,
    }
    if out_paths:
        written: list[str] = []
        for op in out_paths:
            resolved = op.absolute()
            if resolved.suffix.lower() == ".csv":
                _write_spectrum_csv(resolved, kind, x_arr, y_arr, sticks, x_label, y_label)
            else:
                _write_spectrum_png(
                    resolved,
                    kind,
                    x_arr,
                    y_arr,
                    stick_x,
                    stick_y,
                    x_label,
                    y_label,
                    signed=signed,
                    invert_x=invert_x,
                )
            written.append(str(resolved))
        data["files"] = written
    else:
        cx, cy = x_arr, y_arr
        if cx.size > MAX_INLINE_CURVE_POINTS:
            pick = np.linspace(0, cx.size - 1, MAX_INLINE_CURVE_POINTS).round().astype(int)
            cx, cy = cx[pick], cy[pick]
            notes.append(f"Curve downsampled to {MAX_INLINE_CURVE_POINTS} points; use --out for full resolution.")
        data["curve"] = {"x_unit": x_label, "y_unit": y_label, "x": cx, "y": cy}
    return data, notes


def _resolve_orbital_target(what: str, spin: str, doc: Document) -> tuple[str, int | None, int | None]:
    """Return ``(kind, zero_based_index, displayed_number)``."""
    low = what.strip().lower()
    if low in ("eldens", "spindens"):
        return low, None, None
    orbs = doc.result.orbitals if doc.result is not None else None
    if low in ("homo", "lumo"):
        if orbs is None:
            raise _CliError("no_orbitals", f"No orbital table in {doc.path.name} to resolve {low}.")
        h, l = orbs.homo_lumo(spin)
        idx = h if low == "homo" else l
        if idx is None and orbs.fractional_orbitals(spin):
            nums = ", ".join(str(orbs.first_number + k) for k in orbs.fractional_orbitals(spin))
            raise _CliError("no_orbitals", f"{doc.path.name} has partly occupied orbitals ({nums}), so there is no "
                                           f"{low}; give an orbital number.")
        if idx is None:
            raise _CliError("no_orbitals", f"No {low} ({spin}) orbital found in {doc.path.name}.")
        return "mo", idx, orbs.first_number + idx
    try:
        shown = int(what)
    except ValueError as exc:
        raise _UsageError(f"Invalid --what {what!r}: expected homo, lumo, an orbital number, eldens or spindens.") from exc
    first = orbs.first_number if orbs is not None else 0
    idx = shown - first
    if idx < 0:
        raise _CliError("bad_orbital", f"Orbital number {shown} is below first orbital number {first}.")
    return "mo", idx, shown


def _cmd_cube(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    from orcanvas.io.cube import read_cube, write_cube

    src = Path(args.file).absolute()          # orca_plot in WSL refuses a relative working folder
    out = Path(args.out).absolute()
    _check_write_targets([out], [src, src.with_suffix(".gbw")], force=args.force)
    if args.grid < 2:
        raise _UsageError("--grid must be at least 2.")

    doc = _load_doc(src, args.step)
    kind, orb_idx, shown_num = _resolve_orbital_target(args.what, args.spin, doc)
    notes = list(doc.messages)

    if doc.wavefunction is not None:
        wf = doc.wavefunction
        if kind == "mo":
            assert orb_idx is not None
            cube = wf.orbital_cube(orb_idx, spin=args.spin, points=args.grid)
        else:
            cube = wf.density_cube(kind, points=args.grid)
        write_cube(out, cube)
    else:
        gbw = doc.sibling(".gbw")
        _check_write_targets([out], [gbw], force=True)
        if doc.kind != "orca_out" or not gbw.is_file():
            raise _CliError("no_wavefunction", f"No wavefunction in {src.name} and no {gbw.name} beside it.")
        from orcanvas.runtime.companion import resolve_plot_tools
        from orcanvas.runtime.orca_plot import plot_density_cube, plot_mo_cube
        from orcanvas.runtime.settings import Settings

        settings = Settings.load(_settings_file())
        plot_tool, _ = resolve_plot_tools(settings, doc.result.version if doc.result is not None else None)
        if not plot_tool.cfg.path.strip():
            raise _CliError(
                "orca_not_configured",
                "No ORCA or orca_plot tool is configured. Configure ORCA in Orcanvas settings "
                "(or set ORCANVAS_CONFIG_DIR to a folder containing settings.json).",
            )
        if kind == "mo":
            assert orb_idx is not None
            generated = plot_mo_cube(plot_tool.cfg, gbw, orb_idx, spin=args.spin, grid=args.grid)
        else:
            generated = plot_density_cube(plot_tool.cfg, gbw, kind, grid=args.grid)
        if not _same_path(generated, out):
            shutil.copyfile(generated, out)
            notes.append(f"orca_plot also left {generated.name} next to the .gbw file; it is reused next time.")
        cube = read_cube(out)

    vol = cube.volumes[0]
    return {
        "files": [str(out.absolute())],
        "what": args.what,
        "spin": args.spin if kind == "mo" else None,
        "orbital_number": shown_num,
        "grid_shape": list(cube.shape),
        "min": float(vol.min()),
        "max": float(vol.max()),
        "suggested_isovalue": cube.suggested_isovalue(0),
    }, notes


def _spec_values(raw: dict[str, Any], inputs: list[Path]) -> dict[str, Any]:
    """``JobSpec`` values from JSON: scans, constraints and structure files become objects."""
    from orcanvas.inputgen.builder import Constraint, JobSpec, ScanCoordinate

    plain = {f.name: getattr(JobSpec(), f.name) for f in dataclasses.fields(JobSpec)}
    out: dict[str, Any] = {}
    for k, v in raw.items():
        if k == "scans":
            out[k] = [ScanCoordinate(tuple(int(a) for a in d["atoms"]), float(d["start"]), float(d["end"]),
                                     int(d["steps"])) for d in v]
        elif k == "constraints":
            out[k] = [Constraint(tuple(int(a) for a in (d["atoms"] if isinstance(d, dict) else d))) for d in v]
        elif k in ("neb_product", "neb_ts_guess"):
            out[k] = None
            if v is not None:
                inputs.append(Path(v))
                out[k] = _read_structure_mol(Path(v))
        else:
            default = plain[k]
            # a text where a number belongs would only fail later, inside the checks
            if isinstance(default, (bool, str)) and not isinstance(v, type(default)):
                raise ValueError(f"{k} must be {'true or false' if isinstance(default, bool) else 'a text'}")
            if isinstance(default, (int, float)) and not isinstance(default, bool) and (
                    isinstance(v, bool) or not isinstance(v, (int, float))):
                raise ValueError(f"{k} must be a number")
            out[k] = v
    return out


def _cmd_input(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    from orcanvas.inputgen.builder import (
        Constraint,
        JobSpec,
        ScanCoordinate,
        auxiliary_files,
        build_input,
        validate,
    )
    from orcanvas.runtime.tools import suggest_safe_basename, validate_input_basename

    if args.file and args.smiles:
        raise _UsageError("Provide either FILE or --smiles, not both.")
    if not args.file and not args.smiles:
        raise _UsageError("Provide a structure FILE or --smiles.")

    spec_fields = {f.name for f in dataclasses.fields(JobSpec)}
    spec_kwargs: dict[str, Any] = {}
    inputs: list[Path] = []
    if args.spec:
        sp_path = Path(args.spec)
        if not sp_path.is_file():
            raise _CliError("file_not_found", f"Spec file not found: {sp_path.absolute()}")
        inputs.append(sp_path)
        try:
            raw_spec = json.loads(sp_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise _CliError("bad_spec", f"Cannot read spec JSON {sp_path.name}: {exc}") from exc
        if not isinstance(raw_spec, dict):
            raise _CliError("bad_spec", "Spec JSON must be an object.")
        unknown = sorted(k for k in raw_spec if k not in spec_fields)
        if unknown:
            raise _CliError("bad_spec", f"Unknown JobSpec field(s): {', '.join(unknown)}")
        try:
            spec_kwargs = _spec_values(raw_spec, inputs)
        except (KeyError, TypeError, ValueError) as exc:
            raise _CliError("bad_spec", f"Wrong value in {sp_path.name}: {type(exc).__name__}: {exc}") from exc

    notes: list[str] = []
    file_charge: int | None = None
    file_mult: int | None = None
    if args.smiles:
        mol = _molecule_from_smiles(args.smiles)
        file_charge, file_mult = mol.charge, mol.multiplicity
    else:
        src = Path(args.file)
        inputs.append(src)
        doc = _load_doc(src)
        notes.extend(doc.messages)
        if doc.molecule is None:
            raise _CliError("no_structure", f"No molecular structure in {src.name}")
        mol = doc.molecule
        if doc.kind == "molden":
            pass                                 # the format has no charge or multiplicity
        elif doc.result is not None:
            file_charge = doc.result.charge
            file_mult = doc.result.multiplicity
        elif doc.kind == "orca_inp":
            from orcanvas.io.orca_inp import read_orca_input

            _, inp_info = read_orca_input(src)
            file_charge, file_mult = inp_info.charge, inp_info.multiplicity
        elif doc.kind in ("gjf", "mol"):
            file_charge, file_mult = mol.charge, mol.multiplicity

    spec = JobSpec(**spec_kwargs)

    # Apply CLI options (always win over --spec).
    if args.task is not None:
        spec.task = args.task
    if args.method is not None:
        spec.method = args.method
    if args.basis is not None:
        spec.basis = args.basis
    if args.dispersion is not None:
        spec.dispersion = args.dispersion
    if args.solvation is not None:
        spec.solvation = args.solvation
    if args.solvent is not None:
        spec.solvent = args.solvent
    if args.nprocs is not None:
        spec.nprocs = args.nprocs
    if args.maxcore is not None:
        spec.maxcore_mb = args.maxcore
    if args.scf is not None:
        spec.scf = args.scf
    if args.grid is not None:
        spec.grid = args.grid
    if args.opt_convergence is not None:
        spec.opt_convergence = args.opt_convergence
    if args.nroots is not None:
        spec.nroots = args.nroots
    if args.triplets:
        spec.triplets = True
    if args.constraint:
        spec.constraints = [Constraint(tuple(_parse_int_list(c, "--constraint"))) for c in args.constraint]
    if args.scan:
        spec.scans = [ScanCoordinate(*_parse_scan_arg(s)) for s in args.scan]
    if args.keywords is not None:
        spec.extra_keywords = args.keywords
    if args.block is not None:
        spec.extra_blocks = "\n".join(args.block)
    if args.neb_product is not None:
        prod_path = Path(args.neb_product)
        inputs.append(prod_path)
        spec.neb_product = _read_structure_mol(prod_path)
    if args.orca_version is not None:
        spec.orca_version = args.orca_version

    if args.charge is not None:
        spec.charge = args.charge
    elif "charge" not in spec_kwargs:
        if file_charge is not None:
            spec.charge = file_charge
        else:
            spec.charge = 0
            notes.append("Charge not specified in file; defaulting to 0.")
    if args.multiplicity is not None:
        spec.multiplicity = args.multiplicity
    elif "multiplicity" not in spec_kwargs:
        if file_mult is not None:
            spec.multiplicity = file_mult
        else:
            spec.multiplicity = 1
            notes.append("Multiplicity not specified in file; defaulting to 1.")

    if args.solvent is not None and spec.solvation == "none":
        raise _UsageError("--solvent needs --solvation CPCM or SMD.")
    issues = _format_issues(validate(spec, mol))
    if any(i["level"] == "error" for i in issues):
        raise _CliError("invalid_input", "Input validation failed.", extra={"issues": issues})

    if not args.out:
        stem = "job"
        aux = auxiliary_files(spec, stem, mol)
        return {
            "text": build_input(spec, mol, stem=stem),
            "issues": issues,
            "auxiliary_files": list(aux.keys()),
            "task": spec.task,
            "method": spec.method,
            "basis": spec.basis,
            "charge": spec.charge,
            "multiplicity": spec.multiplicity,
            "natoms": mol.natoms,
        }, notes

    out = Path(args.out).absolute()
    if out.suffix.lower() != ".inp":
        raise _CliError("unsupported_format", f"An ORCA input is written as .inp, got {out.name}")
    if "unsafe_chars" in validate_input_basename(out.name):
        raise _CliError("unsafe_name", f"ORCA cannot handle the file name {out.name!r}; use {suggest_safe_basename(out.name)!r}")
    copy_pairs: list[tuple[Path, Path]] = []
    if spec.task in ("irc", "optts_freq") and spec.irc_hess_file:
        src_hess = Path(spec.irc_hess_file)
        if not src_hess.is_file():
            raise _CliError("file_not_found", f"Hessian file not found: {src_hess.absolute()}")
        inputs.append(src_hess)
        if not _same_path(src_hess.parent, out.parent):
            dest_hess = out.with_name(f"{out.stem}_init.hess")
            copy_pairs.append((src_hess, dest_hess))
            spec.irc_hess_file = str(dest_hess)
    if spec.multiscale and spec.ff_file:
        src_ff = Path(spec.ff_file)
        if not src_ff.is_file():
            raise _CliError("file_not_found", f"Force-field file not found: {src_ff.absolute()}")
        inputs.append(src_ff)
        dest_ff = out.parent / src_ff.name
        if not _same_path(src_ff, dest_ff):
            copy_pairs.append((src_ff, dest_ff))
            spec.ff_file = str(dest_ff)

    aux = auxiliary_files(spec, out.stem, mol)
    targets = [out] + [out.parent / name for name in aux] + [dst for _, dst in copy_pairs]
    _check_write_targets(targets, inputs, force=args.force)

    written: list[str] = []
    for src_f, dst_f in copy_pairs:
        shutil.copyfile(src_f, dst_f)
        written.append(str(dst_f.absolute()))
    for name, text in aux.items():
        fp = out.parent / name
        fp.write_text(text, encoding="utf-8", newline="\n")
        written.append(str(fp.absolute()))
    out.write_text(build_input(spec, mol, stem=out.stem), encoding="utf-8", newline="\n")
    written.append(str(out.absolute()))

    return {
        "files": written,
        "issues": issues,
        "task": spec.task,
        "method": spec.method,
        "basis": spec.basis,
        "charge": spec.charge,
        "multiplicity": spec.multiplicity,
        "natoms": mol.natoms,
    }, notes


def _cmd_check(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    return _check_input_file(Path(args.file), orca_version=args.orca_version or "")


def _cmd_orca(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    from orcanvas.runtime.settings import Settings

    s_path = _settings_file()
    settings = Settings.load(s_path)
    default_id = settings.default_orca
    installs: list[dict[str, Any]] = []
    for inst in settings.orca_installs:
        entry: dict[str, Any] = {
            "name": inst.name,
            "id": inst.id,
            "mode": inst.tool.mode,
            "path": inst.tool.path,
            "version": inst.version or None,
            "default": inst.id == default_id,
        }
        if args.test:
            from orcanvas.runtime.tools import check_tool, orca_version

            ok, status_msg = check_tool(inst.tool)
            detected = orca_version(inst.tool) if ok else None
            entry["ok"] = ok
            entry["status"] = status_msg
            entry["detected_version"] = detected
        installs.append(entry)
    return {"settings_file": str(s_path.absolute()), "default_id": default_id or None, "installs": installs}, []


def _find_orca_install(settings, selector: str | None):
    if selector:
        target = selector.strip()
        for inst in settings.orca_installs:
            if inst.id == target or inst.name == target:
                return inst
        for inst in settings.orca_installs:
            if inst.name.lower() == target.lower():
                return inst
        raise _CliError("orca_not_found", f"ORCA installation not found: {selector}")
    inst = settings.default_orca_install()
    if inst is None or not inst.tool.path.strip():
        raise _CliError(
            "orca_not_configured",
            "No ORCA installation is configured. Configure ORCA in Orcanvas settings "
            "(or set ORCANVAS_CONFIG_DIR to a folder containing settings.json).",
        )
    return inst


def _wait_for_job(
    job,
    *,
    timeout: float | None,
    cancel_event: threading.Event,
    label: str,
    stop_file: Path | None = None,
) -> str:
    start = time.monotonic()
    last_progress = start
    while True:
        state = job.poll()
        if state != "running":
            return state
        if cancel_event.is_set() or (stop_file is not None and stop_file.exists()):
            job.cancel()
            raise _CliError("cancelled", f"Cancelled ORCA job: {label}")
        now = time.monotonic()
        if timeout is not None and (now - start) >= timeout:
            job.cancel()
            raise _CliError("timeout", f"ORCA job timed out after {timeout:g} s: {label}")
        if (now - last_progress) >= _PROGRESS_INTERVAL_S:
            print(f"[orcanvas] running {label} ({now - start:.0f}s elapsed)", file=sys.stderr, flush=True)
            last_progress = now
        try:
            time.sleep(0.05)
        except KeyboardInterrupt:
            cancel_event.set()
            job.cancel()
            raise _CliError("cancelled", f"Cancelled ORCA job: {label}")


def _job_info(out_path: Path, elapsed_s: float) -> dict[str, Any]:
    if out_path.is_file():
        try:
            info = _build_info(load_file(out_path))
        except Exception:  # noqa: BLE001 - fall back to raw metadata
            info = {"file": str(out_path.absolute()), "terminated_normally": None, "errors": []}
    else:
        info = {"file": str(out_path.absolute()), "terminated_normally": None, "errors": []}
    info["elapsed_s"] = elapsed_s
    return info


def _cmd_run(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    from orcanvas.runtime import jobs as jobs_mod
    from orcanvas.runtime.settings import Settings

    inp = Path(args.file).absolute()
    if not inp.is_file():
        raise _CliError("file_not_found", f"File not found: {inp}")

    settings = Settings.load(_settings_file())
    inst = _find_orca_install(settings, args.orca)

    notes: list[str] = []
    try:
        check_data, check_notes = _check_input_file(inp, orca_version=inst.version)
        for iss in check_data["issues"]:
            if iss["level"] == "warning":
                notes.append(f"warning ({iss['code']}): {iss['message']}")
        notes.extend(check_notes)
    except Exception:  # noqa: BLE001 - pre-flight warnings must not block execution
        pass

    existing = jobs_mod.existing_output(inp)
    if existing is not None:
        if not args.overwrite:
            raise _CliError("output_exists", f"Output file already exists (use --overwrite to back it up): {existing.name}")
        backup = jobs_mod.backup_output(inp)
        if backup is not None:
            notes.append(f"Backed up existing output to {backup.name}.")
    fu_problems: list[str] = []
    followup = None if args.no_followup else jobs_mod.followup_of(inp, fu_problems)
    if "followup_mismatch" in fu_problems:
        notes.append("Marked follow-up input ignored because charge, multiplicity or xyzfile no longer match.")
    moved_dumps = jobs_mod.retire_md_dumps(inp)
    for d in moved_dumps:
        notes.append(f"Backed up existing MD dump to {d.name}.")

    stop_file = Path(args.stop_file) if args.stop_file else None
    cancel_event = threading.Event()
    active_job: list[Any] = []
    prev_int = signal.getsignal(signal.SIGINT)
    prev_term = signal.getsignal(signal.SIGTERM) if hasattr(signal, "SIGTERM") else None

    def _handle_sig(_signum, _frame) -> None:
        cancel_event.set()
        if active_job:
            active_job[0].cancel()

    try:
        signal.signal(signal.SIGINT, _handle_sig)
        if prev_term is not None:
            signal.signal(signal.SIGTERM, _handle_sig)
    except ValueError:
        prev_int = None
        prev_term = None

    try:
        t0 = time.monotonic()
        job = jobs_mod.start_job(
            inp,
            inst.tool,
            low_priority=settings.low_priority_jobs,
            overwrite=True,
            expected_version=inst.version,
            install_name=inst.name,
        )
        active_job.append(job)
        state = _wait_for_job(job, timeout=args.timeout, cancel_event=cancel_event, label=inp.name, stop_file=stop_file)
        total_elapsed = time.monotonic() - t0
        info = _job_info(job.out_path, total_elapsed)

        if state != "finished":
            info["tail"] = _tail_lines(job.out_path, _RUN_FAIL_TAIL_LINES)
            raise _CliError("calculation_failed", f"ORCA calculation failed for {inp.name}.", extra={"data": info})

        if followup is not None:
            if not jobs_mod.optimization_converged(job.out_path):
                notes.append(f"Follow-up {followup.name} skipped because the optimization did not converge.")
            else:
                if cancel_event.is_set() or (stop_file is not None and stop_file.exists()):
                    raise _CliError("cancelled", f"Cancelled ORCA job: {followup.name}")
                if jobs_mod.existing_output(followup) is not None:
                    fu_bak = jobs_mod.backup_output(followup)
                    if fu_bak is not None:
                        notes.append(f"Backed up existing follow-up output to {fu_bak.name}.")
                rem_timeout = None if args.timeout is None else max(0.0, args.timeout - total_elapsed)
                fu_job = jobs_mod.start_job(
                    followup,
                    inst.tool,
                    low_priority=settings.low_priority_jobs,
                    overwrite=True,
                    expected_version=inst.version,
                    install_name=inst.name,
                )
                active_job[0] = fu_job
                fu_state = _wait_for_job(
                    fu_job,
                    timeout=rem_timeout,
                    cancel_event=cancel_event,
                    label=followup.name,
                    stop_file=stop_file,
                )
                total_elapsed = time.monotonic() - t0
                fu_info = _job_info(fu_job.out_path, fu_job.elapsed_s)
                if fu_state != "finished":
                    fu_info["tail"] = _tail_lines(fu_job.out_path, _RUN_FAIL_TAIL_LINES)
                    raise _CliError(
                        "calculation_failed",
                        f"Follow-up calculation failed for {followup.name}.",
                        extra={"data": fu_info},
                    )
                info["followup"] = fu_info
                info["elapsed_s"] = total_elapsed
        return info, notes
    finally:
        if prev_int is not None:
            try:
                signal.signal(signal.SIGINT, prev_int)
            except ValueError:
                pass
        if prev_term is not None:
            try:
                signal.signal(signal.SIGTERM, prev_term)
            except ValueError:
                pass


def _cmd_status(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    from orcanvas.io.outputs import parse_output

    p = Path(args.file)
    if not p.is_file():
        raise _CliError("file_not_found", f"File not found: {p.absolute()}")
    st = p.stat()
    modified = datetime.datetime.fromtimestamp(st.st_mtime, tz=datetime.timezone.utc).isoformat()
    age_s = max(0.0, time.time() - st.st_mtime)
    tail = _tail_lines(p, args.lines)
    notes: list[str] = []
    res = None
    try:
        res = parse_output(p)
    except Exception as exc:  # noqa: BLE001 - truncated or active file
        notes.append(f"Could not parse output completely: {exc}")
    tail_text = "\n".join(_tail_lines(p, 50))
    error_ended = any(
        marker in tail_text
        for marker in ("ORCA finished by error termination", "Error termination", "aborting the run")
    )
    terminated = bool(res.terminated_normally) if (res is not None and res.states_end) else None
    finished = bool(terminated is True or error_ended or (res is not None and any(e.code in FATAL_ERRORS for e in res.errors)))
    last_conv = _opt_cycle_dict(res.opt_cycles[-1]) if (res is not None and res.opt_cycles) else None
    return {
        "file": str(p.absolute()),
        "size_bytes": st.st_size,
        "modified": modified,
        "seconds_since_change": age_s,
        "finished": finished,
        # while ORCA is running (or was killed) the file does not say how it ended
        "terminated_normally": terminated if finished else None,
        "last_energy_eh": res.final_energy if res is not None else None,
        "n_opt_cycles": len(res.opt_cycles) if res is not None else 0,
        "last_convergence": last_conv,
        "tail": tail,
    }, notes


def _cmd_methods(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    from orcanvas.gui.i18n import tr
    from orcanvas.io.outputs import is_gaussian_file
    from orcanvas.io.registry import _is_orca_output
    from orcanvas.report.facts import facts_from_file
    from orcanvas.report.methods import build_report
    from orcanvas.report.references import format_acs, format_gbt

    _ensure_en_i18n()
    facts = []
    for raw in args.files:
        p = Path(raw)
        if not p.is_file():
            raise _CliError("file_not_found", f"File not found: {p.absolute()}")
        if is_gaussian_file(p) or not _is_orca_output(p):
            raise _CliError("unsupported_file", f"Only ORCA output files are supported: {p.name}")
        facts.append(facts_from_file(p))
    report = build_report(facts, scope=args.scope)
    notes = [tr("meth.note." + code, **params) for code, params in report.notes]
    data: dict[str, Any] = {"lang": args.lang, "scope": args.scope}
    if args.lang == "en":
        data["text"] = report.en
        data["references"] = [f"[{i}] {format_acs(r)}" for i, r in enumerate(report.refs, 1)]
    elif args.lang == "zh":
        data["text"] = report.zh
        data["references"] = [f"[{i}] {format_gbt(r)}" for i, r in enumerate(report.refs, 1)]
    else:
        data["en"] = report.en
        data["zh"] = report.zh
        data["references_en"] = [f"[{i}] {format_acs(r)}" for i, r in enumerate(report.refs, 1)]
        data["references_zh"] = [f"[{i}] {format_gbt(r)}" for i, r in enumerate(report.refs, 1)]
    return data, notes


def _parse_size(text: str) -> tuple[int, int]:
    m = re.fullmatch(r"(\d+)[xX](\d+)", text.strip())
    if not m:
        raise _UsageError(f"Invalid --size {text!r} (expected WxH, e.g. 1600x1200).")
    w, h = int(m.group(1)), int(m.group(2))
    if w <= 0 or h <= 0:
        raise _UsageError("--size dimensions must be positive.")
    return w, h


def _cmd_image(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    if bool(args.file) == bool(args.smiles):
        raise _UsageError("Provide either FILE or --smiles, not both or neither.")
    size = _parse_size(args.size)
    out = Path(args.out)
    if args.file and not Path(args.file).is_file():
        raise _CliError("file_not_found", f"File not found: {Path(args.file).absolute()}")
    inputs = [Path(args.file)] if args.file else []
    _check_write_targets([out], inputs, force=args.force)
    try:
        from orcanvas import cli_image
    except ImportError as exc:
        raise _CliError("missing_dependency", f"Image rendering module is not available: {exc}") from exc
    try:
        result = cli_image.render(
            args.file,
            str(out.absolute()),
            smiles=args.smiles,
            frame=args.frame,
            plot=args.plot,
            mode=args.mode,
            size=size,
            background=args.background,
            style=args.style,
            labels=args.labels,
            view=args.view,
            window=args.window,
            step=args.step,
            lang={"zh": "zh_CN"}.get(args.lang, args.lang),
        )
    except cli_image.ImageError as exc:
        raise _CliError(exc.code, str(exc)) from exc
    data = dict(result) if isinstance(result, dict) else {"result": result}
    data.setdefault("files", [str(out.absolute())])
    return data, []


# --------------------------------------------------------------------------- parser construction


def _build_parser() -> tuple[_Parser, dict[str, tuple[str, _Parser]]]:
    from orcanvas.inputgen.catalog import (DISPERSION, INTEGRATION_GRIDS, OPT_CONVERGENCE, SCF_CONVERGENCE,
                                           SOLVATION_MODELS, TASKS)

    common = _Parser(add_help=False)
    common.add_argument("--pretty", action="store_true", default=argparse.SUPPRESS, help="Indent JSON output.")

    parser = _Parser(prog="orcanvas-cli", description="JSON command-line interface for Orcanvas.")
    parser.add_argument("--version", action="version", version=f"orcanvas {__version__}")
    parser.add_argument("--pretty", action="store_true", default=False, help="Indent JSON output.")

    sub = parser.add_subparsers(dest="command", required=True)
    registry: dict[str, tuple[str, _Parser]] = {}

    def add_cmd(name: str, help_text: str) -> _Parser:
        p = sub.add_parser(name, help=help_text, parents=[common])
        registry[name] = (help_text, p)
        return p

    # 1. commands
    add_cmd("commands", "Describe all CLI commands and conventions as JSON.")

    # 2. info
    p = add_cmd("info", "Summary overview of a calculation or structure file.")
    p.add_argument("file", help="Path to the input/output file.")
    step_help = ("Which calculation of an output with several ($new_job, %%compound; 1-based, default the last). "
                 "'info' lists them.")
    states_help = ("Which excited states: plain, soc (spin-orbit corrected), casscf, nevpt2, casscf+soc ... "
                   "'info' lists them.")
    p.add_argument("--step", type=int, default=None, help=step_help)

    # 3. data
    p = add_cmd("data", "Extract named data sections from a file.")
    p.add_argument("file", help="Path to the file.")
    p.add_argument("sections", nargs="+", help=f"One or more of: {', '.join(DATA_SECTIONS)}, all.")
    p.add_argument("--step", type=int, default=None, help=step_help)
    p.add_argument("--states", default=None, help=states_help)
    p.add_argument("--frame", type=int, default=None, help="Frame index (0-based; negative counts from the end).")
    p.add_argument("--modes", action="store_true", help="Include normal-mode displacement vectors.")
    p.add_argument("--window", type=int, default=10, help="Orbitals around HOMO/LUMO (0 = all).")
    p.add_argument("--min-e2", type=float, default=1.0, help="Minimum NBO E(2) energy in kcal/mol.")
    p.add_argument("--measure", action="append", default=[], help="Measure distance/angle/dihedral (e.g. 0,1 or 0,1,2,3).")

    # 4. convert
    p = add_cmd("convert", "Convert a structure (or SMILES) to another format.")
    p.add_argument("file", nargs="?", default=None, help="Source structure file (omit with --smiles).")
    p.add_argument("out", help="Output path (.xyz, .mol, .sdf, .pdb, .gjf, .cif, .vasp/POSCAR).")
    p.add_argument("--smiles", default=None, help="Build starting 3-D structure from SMILES (needs RDKit).")
    p.add_argument("--step", type=int, default=None, help=step_help)
    p.add_argument("--frame", type=int, default=None, help="Frame index to export (0-based; negative from end).")
    p.add_argument("--all", action="store_true", help="Export all frames (multi-frame formats only).")
    p.add_argument("--force", action="store_true", help="Allow overwriting an existing output file.")

    # 5. thermo
    p = add_cmd("thermo", "Recompute thermochemistry from frequencies.")
    p.add_argument("files", nargs="+", help="One or more output files with frequencies.")
    p.add_argument("--step", type=int, default=None, help=step_help)
    p.add_argument("--temperature", type=float, default=298.15, help="Temperature in K.")
    p.add_argument("--pressure", type=float, default=1.0, help="Pressure in atm.")
    p.add_argument("--scale", type=float, default=1.0, help="Frequency scaling factor.")
    p.add_argument("--no-qrrho-entropy", action="store_false", dest="qrrho_entropy", default=True, help="Disable Grimme qRRHO entropy.")
    p.add_argument("--qrrho-enthalpy", action="store_true", default=False, help="Enable Head-Gordon qRRHO enthalpy.")
    p.add_argument("--omega0", type=float, default=100.0, help="qRRHO reference frequency in cm^-1.")
    p.add_argument("--alpha", type=float, default=4.0, help="qRRHO damping exponent.")
    p.add_argument("--raise-low", type=float, default=None, help="Raise frequencies below this floor (cm^-1).")
    p.add_argument("--concentration", type=float, default=None, help="Standard-state concentration in mol/L.")
    p.add_argument("--symmetry-number", type=int, default=None, help="Override rotational symmetry number.")

    # 6. energies
    p = add_cmd("energies", "Tabulate and compare energies across outputs.")
    p.add_argument("files", nargs="+", help="Calculation output files.")
    p.add_argument("--quantity", choices=("e", "h", "g", "g_comb"), default="g_comb", help="Energy quantity to compare.")
    p.add_argument("--reference", default=None, help="0-based reference index or comma-separated sum (e.g. 0 or 0,1).")
    p.add_argument("--unit", choices=("kcal/mol", "kJ/mol", "eV", "Eh"), default="kcal/mol", help="Relative energy unit.")
    p.add_argument("--csv", default=None, help="Optional CSV output path.")
    p.add_argument("--force", action="store_true", help="Allow overwriting an existing CSV file.")

    p = add_cmd("reaction", "Reaction project: species of a mechanism, energies, checks, diagram, supporting information.")
    p.add_argument("files", nargs="+", help="Output files or folders of the mechanism, or one saved .orcrxn project.")
    p.add_argument("--state", action="append", default=[], metavar="NAME[@ROUTE]=SPECIES[+SPECIES]",
                   help="A state in order, made of species named after their files (repeatable; 2*water for two). "
                        "Default: every species is a state.")
    p.add_argument("--reference", default=None, help="Name of the state that is zero (default the first).")
    p.add_argument("--title", default=None, help="Name of the reaction.")
    p.add_argument("--quantity", choices=("g", "h", "e_zpe", "e"), default=None, help="Quantity of the diagram (default g).")
    p.add_argument("--unit", choices=("kcal/mol", "kJ/mol", "eV", "Eh"), default=None, help="Relative energy unit.")
    p.add_argument("--relocate", default=None, help="Folder to look in for files of the project that were moved.")
    p.add_argument("--save", default=None, help="Write the project (.orcrxn).")
    p.add_argument("--diagram", default=None, help="Write the energy diagram (.png).")
    p.add_argument("--si", default=None, metavar="BASE", help="Write BASE.docx, BASE.xlsx and BASE.xyz.")
    p.add_argument("--lang", choices=("en", "zh"), default="en", help="Language of the Word file.")
    p.add_argument("--force", action="store_true", help="Allow overwriting existing files.")

    p = add_cmd("restart", "Write an input that continues from an ORCA output.")
    p.add_argument("file", help="ORCA output to go on from.")
    p.add_argument("out", nargs="?", default=None, help="New .inp (default <name>_restart.inp next to the output).")
    p.add_argument("--step", type=int, default=None, help=step_help)
    p.add_argument("--displace", action="store_true", help="Push the structure along its imaginary mode.")
    p.add_argument("--mode", type=int, default=None, help="Push along this mode instead (ORCA mode number).")
    p.add_argument("--amplitude", type=float, default=0.2,
                   help="How far the atom moves that moves most, in Angstrom; write the other way as --amplitude=-0.2.")
    p.add_argument("--task", choices=("keep", "opt_freq", "optts_freq", "freq", "sp"), default="keep",
                   help="Task of the new input (default: as in the old one).")
    p.add_argument("--orbitals", action="store_true", help="Read the old .gbw (MORead).")
    p.add_argument("--force", action="store_true", help="Allow overwriting an existing input.")

    # 7. spectrum
    p = add_cmd("spectrum", "Compute sticks and broadened curve for IR/Raman/UV-Vis/ECD/VCD.")
    p.add_argument("file", help="Calculation output or Hessian file.")
    p.add_argument("--kind", required=True, choices=("ir", "raman", "uvvis", "ecd", "vcd"), help="Spectrum type.")
    p.add_argument("--step", type=int, default=None, help=step_help)
    p.add_argument("--states", default=None, help=states_help)
    p.add_argument("--fwhm", type=float, default=None, help="FWHM (cm^-1 for vib, eV for electronic).")
    p.add_argument("--shape", choices=("lorentzian", "gaussian"), default=None, help="Line shape.")
    p.add_argument("--scale", type=float, default=1.0, help="Frequency scale factor (vib only).")
    p.add_argument("--xmin", type=float, default=None, help="Minimum x value.")
    p.add_argument("--xmax", type=float, default=None, help="Maximum x value.")
    p.add_argument("--points", type=int, default=None, help="Number of grid points.")
    p.add_argument("--axis", choices=("nm", "eV", "cm-1"), default="nm", help="X axis for UV-Vis/ECD.")
    p.add_argument("--raman-type", choices=("activity", "intensity"), default="activity", help="Raman y quantity.")
    p.add_argument("--laser-nm", type=float, default=532.0, help="Laser wavelength (nm) for Raman intensity.")
    p.add_argument("--gauge", choices=("length", "velocity"), default="length", help="ECD rotatory strength gauge.")
    p.add_argument("--out", action="append", default=[], help="Output .csv or .png path (repeatable).")
    p.add_argument("--force", action="store_true", help="Allow overwriting existing output files.")

    # 8. cube
    p = add_cmd("cube", "Generate an orbital or density cube file.")
    p.add_argument("file", help="Wavefunction (.molden/.fchk/.log) or ORCA output with sibling .gbw.")
    p.add_argument("--what", required=True, help="homo, lumo, orbital number, eldens, or spindens.")
    p.add_argument("--out", required=True, help="Output .cube file path.")
    p.add_argument("--step", type=int, default=None, help=step_help)
    p.add_argument("--spin", choices=("alpha", "beta"), default="alpha", help="Spin channel for orbitals.")
    p.add_argument("--grid", type=int, default=80, help="Grid points per axis.")
    p.add_argument("--force", action="store_true", help="Allow overwriting an existing output file.")

    # 9. input
    p = add_cmd("input", "Generate and validate an ORCA input file.")
    p.add_argument("file", nargs="?", default=None, help="Structure file (omit with --smiles).")
    p.add_argument("--out", default=None, help="Output .inp file path (omit to return text only).")
    p.add_argument("--smiles", default=None, help="Build starting structure from SMILES (needs RDKit).")
    p.add_argument("--task", choices=tuple(TASKS), default=None, help="Job task.")
    p.add_argument("--method", default=None, help="Method / functional keyword.")
    p.add_argument("--basis", default=None, help="Basis set keyword.")
    p.add_argument("--dispersion", choices=tuple(DISPERSION), default=None, help="Dispersion correction (auto: what suits the method).")
    p.add_argument("--solvation", choices=tuple(SOLVATION_MODELS), default=None, help="Solvation model.")
    p.add_argument("--solvent", default=None, help="Solvent name.")
    p.add_argument("--charge", type=int, default=None, help="Molecular charge.")
    p.add_argument("--multiplicity", type=int, default=None, help="Spin multiplicity.")
    p.add_argument("--nprocs", type=int, default=None, help="Number of CPU cores.")
    p.add_argument("--maxcore", type=int, default=None, help="Memory per core in MB.")
    p.add_argument("--scf", choices=tuple(SCF_CONVERGENCE), default=None, help="SCF convergence.")
    p.add_argument("--grid", choices=tuple(INTEGRATION_GRIDS), default=None, help="DFT integration grid.")
    p.add_argument("--opt-convergence", choices=OPT_CONVERGENCE, default=None, help="Geometry convergence level.")
    p.add_argument("--nroots", type=int, default=None, help="Number of TD-DFT roots.")
    p.add_argument("--triplets", action="store_true", default=False, help="Include triplet excited states.")
    p.add_argument("--constraint", action="append", default=[], help="Fix atoms (e.g. 0,1; repeatable).")
    p.add_argument("--scan", action="append", default=[], help="Relaxed scan atoms:start:end:steps (repeatable).")
    p.add_argument("--keywords", default=None, help="Extra ! keywords.")
    p.add_argument("--block", action="append", default=None, help="Extra %% block text (repeatable).")
    p.add_argument("--neb-product", default=None, help="Product structure file for NEB/DHS.")
    p.add_argument("--orca-version", choices=("6", "7"), default=None, help="Target ORCA major version.")
    p.add_argument("--spec", default=None, help="JSON file with additional JobSpec fields.")
    p.add_argument("--force", action="store_true", help="Allow overwriting existing output files.")

    # 10. check
    p = add_cmd("check", "Validate an existing ORCA .inp file.")
    p.add_argument("file", help="Path to the .inp file.")
    p.add_argument("--orca-version", choices=("6", "7"), default=None, help="Target ORCA major version.")

    # 11. orca
    p = add_cmd("orca", "List configured ORCA installations from settings.")
    p.add_argument("--test", action="store_true", help="Run version detection for each installation.")

    # 12. run
    p = add_cmd("run", "Run an ORCA input file and wait for completion.")
    p.add_argument("file", help="Path to the .inp file.")
    p.add_argument("--orca", default=None, help="Configured ORCA installation name or id.")
    p.add_argument("--timeout", type=float, default=None, help="Cancel the job after this many seconds.")
    p.add_argument("--overwrite", action="store_true", help="Back up existing output before running.")
    p.add_argument("--no-followup", action="store_true", help="Do not run a linked follow-up input.")
    p.add_argument("--stop-file", default=None, help=argparse.SUPPRESS)

    # 13. status
    p = add_cmd("status", "Inspect a running or finished ORCA output.")
    p.add_argument("file", help="Path to the .out file.")
    p.add_argument("--lines", type=int, default=15, help="Number of tail lines.")

    # 14. methods
    p = add_cmd("methods", "Generate computational-details text and references.")
    p.add_argument("files", nargs="+", help="ORCA output files.")
    p.add_argument("--lang", choices=("en", "zh", "both"), default="en", help="Output language.")
    p.add_argument("--scope", choices=("concise", "standard", "full"), default="standard", help="Citation scope.")

    # 15. image
    p = add_cmd("image", "Draw a picture of the structure, an orbital, a density or a vibration.")
    p.add_argument("file", nargs="?", default=None, help="Input file (omit with --smiles).")
    p.add_argument("out", help="Output path (.png or .tif).")
    p.add_argument("--smiles", default=None, help="Build starting structure from SMILES.")
    p.add_argument("--step", type=int, default=None, help=step_help)
    p.add_argument("--frame", type=int, default=None, help="Frame index (0-based; negative from end).")
    p.add_argument("--plot", default=None, help="Surface: homo, lumo, N, eldens, spindens, or esp.")
    p.add_argument("--mode", type=int, default=None, help="Vibrational mode (ORCA mode number) drawn as arrows.")
    p.add_argument("--size", default="1600x1200", help="Image size WxH.")
    p.add_argument("--background", choices=("white", "transparent"), default="white", help="Background.")
    p.add_argument("--style", choices=("ball_and_stick", "stick", "spacefill", "wireframe"), default=None, help="Display style.")
    p.add_argument("--labels", choices=("off", "element_index", "index", "charge"), default=None, help="Atom labels.")
    p.add_argument("--view", choices=("x", "y", "z", "-x", "-y", "-z"), default=None, help="Look along this axis; write negative ones as --view=-x. Default: the flat side of the molecule.")
    p.add_argument("--window", action="store_true", help="Picture of the whole program window with its panels instead of the 3-D view only (.png).")
    p.add_argument("--lang", choices=("en", "zh"), default="en", help="Language of the panels with --window.")
    p.add_argument("--force", action="store_true", help="Allow overwriting an existing output file.")

    # 16. mcp
    p = add_cmd("mcp", "Start an MCP server on stdio, so that AI programs can use Orcanvas.")
    p.add_argument("--prefix", default="", help="Put this before the name of every tool, e.g. orcanvas_.")

    return parser, registry


# --------------------------------------------------------------------------- entry point


def _dispatch(args: argparse.Namespace, registry: dict[str, tuple[str, _Parser]]) -> tuple[dict[str, Any], list[str]]:
    cmd = args.command
    if cmd == "commands":
        return _cmd_commands(args, registry)
    handlers: dict[str, Callable[[argparse.Namespace], tuple[dict[str, Any], list[str]]]] = {
        "info": _cmd_info,
        "data": _cmd_data,
        "convert": _cmd_convert,
        "thermo": _cmd_thermo,
        "energies": _cmd_energies,
        "reaction": _cmd_reaction,
        "restart": _cmd_restart,
        "spectrum": _cmd_spectrum,
        "cube": _cmd_cube,
        "input": _cmd_input,
        "check": _cmd_check,
        "orca": _cmd_orca,
        "run": _cmd_run,
        "status": _cmd_status,
        "methods": _cmd_methods,
        "image": _cmd_image,
    }
    return handlers[cmd](args)


def _error_from_exception(exc: Exception) -> _CliError:
    if isinstance(exc, _CliError):
        return exc
    if isinstance(exc, FileNotFoundError):
        return _CliError("file_not_found", str(exc))
    if isinstance(exc, UnsupportedFileError):
        return _CliError("unsupported_file", str(exc))
    from orcanvas.core.gto import BasisError
    from orcanvas.io.cube import CubeFormatError

    if isinstance(exc, (BasisError, CubeFormatError)):
        return _CliError("cannot_read", str(exc))
    # Runtime tool / job errors imported without Qt
    code = getattr(exc, "code", None)
    if isinstance(code, str) and exc.__class__.__name__ in ("OrcaPlotError", "JobError"):
        return _CliError(code, str(exc))
    if isinstance(exc, ValueError):
        return _CliError("cannot_read", str(exc))
    if isinstance(exc, OSError):
        return _CliError("io_error", str(exc))
    traceback.print_exc(file=sys.stderr)
    return _CliError("internal_error", f"{type(exc).__name__}: {exc}")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return the exit code (0 ok, 1 error, 2 usage)."""
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    pretty = "--pretty" in raw_argv
    out_stream = sys.stdout
    cmd_name: str | None = None
    if sys.platform == "win32":
        os.environ.setdefault("WSL_UTF8", "1")      # wsl.exe writes its own messages in UTF-16 otherwise
    parser, registry = _build_parser()
    try:
        args = parser.parse_args(raw_argv)
        cmd_name = args.command
        if cmd_name == "mcp":
            from orcanvas import mcp_server

            return mcp_server.serve(prefix=args.prefix)
        pretty = bool(getattr(args, "pretty", pretty))
        with contextlib.redirect_stdout(sys.stderr):
            data, notes = _dispatch(args, registry)
        _write_json(out_stream, {"ok": True, "command": cmd_name, "data": data, "notes": notes}, pretty=pretty)
        return 0
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - single JSON error envelope on stdout
        err = _error_from_exception(exc)
        if cmd_name is None and isinstance(err, _UsageError):
            cmd_name = next((a for a in raw_argv if a in registry), None)
        error_obj: dict[str, Any] = {"code": err.code, "message": err.message, **err.extra}
        _write_json(out_stream, {"ok": False, "command": cmd_name, "error": error_obj}, pretty=pretty)
        return err.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
