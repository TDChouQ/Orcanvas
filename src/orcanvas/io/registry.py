"""Unified file dispatcher and :class:`Document` container."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from orcanvas import orca_versions
from orcanvas.core.gto import Wavefunction
from orcanvas.core.molecule import Frame, Molecule
from orcanvas.io.cube import CubeData, read_cube
from orcanvas.io.gaussian_fchk import read_fchk
from orcanvas.io.gaussian_log import parse_gaussian_log
from orcanvas.io.md import (
    MDData,
    is_md_trajectory,
    is_orca_md_output,
    md_from_frames,
    orca_energy_file,
    orca_md_dump_file,
    sibling_energy_file,
)
from orcanvas.io.molden import read_molden
from orcanvas.io.orca_hess import parse_hess
from orcanvas.io.orca_inp import read_orca_input
from orcanvas.io.orca_out import (
    ExcitedState,
    OrcaResult,
    ScanParameter,
    Vibrations,
    parse_orca_output,
)
from orcanvas.io.outputs import is_gaussian_file
from orcanvas.io.periodic import (
    _cell_note,
    is_poscar_name,
    lattice_from_comment,
    read_cif,
    read_poscar,
)
from orcanvas.io.reaction_path import (
    ReactionPath,
    load_reaction_path,
    path_from_trajectory,
)
from orcanvas.io.scan import read_relaxscan_dat
from orcanvas.io.structure_formats import read_gjf, read_mol, read_mol2, read_pdb
from orcanvas.io.textenc import decode_head, encoding_of, read_text
from orcanvas.io.xyz import read_xyz_ex
from orcanvas.io.xyz_index import LoadCancelled, read_trajectory

#: Bytes read from the start of a file to recognise ORCA output.
SNIFF_BYTES = 64 * 1024

_NOTE_TEXT_EN = {
    "not_terminated": "Job did not terminate normally (output may be incomplete or still running).",
    "opt_not_converged": "Geometry optimisation did not converge.",
    "opt_incomplete": "Geometry optimisation had not finished when the output ended.",
    "scan_multi_d": "{n}-parameter relaxed scan: the energy curve is shown against the step number.",
    "sibling_unreadable": "Could not read {file}: {error}",
    "sibling_mismatch": "Ignored {file}: it does not belong to this output ({reason}).",
    "sibling_used": "Using {file} for {what}.",
    "xyz_truncated": "The last frame of {file} is incomplete and was skipped.",
    "vib_multiple_blocks": "{n} frequency calculations found; showing the last one.",
    "multi_job": "The output contains {n} calculations; everything shown is from number {k} ({what}).",
    "soc_states": "The output also has the spin-orbit corrected spectrum ({n} states); the states shown are "
                  "without spin-orbit coupling.",
    "states_from": "The excited states shown are the {kind} ones; the output also has: {others}.",
    "fractional_occupations": "Fractional orbital occupations (a multi-reference or smeared calculation): "
                              "no HOMO, LUMO or gap is given.",
    "unread_results": "The output also has results Orcanvas does not show yet: {items}. Read them in the output file.",
    "link1_jobs": "Output contains {n} calculations; results shown are from the last one.",
    "no_basis": "{file}: orbitals cannot be drawn from the basis set in this file ({reason}).",
    "orbitals_not_normalised": "{file}: the occupied orbitals are not normalised; the pictures may be wrong.",
    "inp_note": "{text}",
    "zmatrix_converted": "Z-matrix in {file} converted to Cartesian coordinates.",
    "structure_2d": "{file} is a 2-D drawing (all z = 0); clean up the geometry before calculating.",
    "multi_structure": "{file} holds {n} structures; they are shown as frames.",
    "reaction_path": "{kind} path: {n} points from {files}.",
    "goat_ensemble": "GOAT ensemble: {n} conformers from {file}.",
    "goat_no_ensemble": "GOAT ensemble table found, but {file} is missing or does not match ({reason}).",
    "irc_sparse": "{trj} is missing: the energy profile is complete, but only the TS and the end points "
                  "have structures.",
    "neb_no_images": "{trj} is missing: the energy profile is shown without the image structures.",
    "md_loaded": "MD trajectory: {n} frames, {t} fs, from {files}.",
    "md_no_traj": "MD run: the position file named in the output was not found.",
    "orca_version_untested": "Written by ORCA {v}; Orcanvas is tested with ORCA {tested}. Most results should read, "
                             "but check the numbers against the output.",
    "multiscale_out": "Multiscale run ({tag}): the energy is the whole system's; {n} atoms at the high level.",
    "thermo_multi_t": "The output has thermochemistry at {temps} K; the values shown are for {shown} K "
                      "(Thermochemistry recomputes any other temperature).",
    "multiscale_start_only": "This output prints only the QM part's coordinates and no _trj.xyz / .xyz "
                             "belonging to it was found: the structure shown is the STARTING structure, "
                             "not the optimised one.",
    "periodic_loaded": "{file}: periodic cell a = {a}, b = {b}, c = {c} Å, α = {alpha}, β = {beta}, γ = {gamma}°.",
    "poscar_selective": "{file}: selective dynamics flags were not kept.",
    "cif_symmetry": "{unique} atoms in the asymmetric unit, {n} symmetry operations: {atoms} atoms in the cell.",
    "cif_no_position": "{n} atoms have no position in the CIF (? or .) and were left out.",
    "cif_disorder": "{n} sites are partly occupied (a disordered structure): all are drawn, so some atoms overlap.",
    "gjf_tv_partial": "{file} has {n} Tv lines (one- or two-dimensional periodicity); the cell was not read.",
    "utf16_output": "{file} was saved as UTF-16 (PowerShell redirection); it was read as such.",
}


#: English names of results that are found but not read (``OrcaResult.unread``)
UNREAD_TEXT_EN = {
    "chelpg": "CHELPG charges", "mbis": "MBIS charges", "epr_g": "EPR g-tensor", "epr_a": "EPR hyperfine couplings",
    "zfs": "zero-field splitting", "led": "local energy decomposition (LED)",
}


class UnsupportedFileError(ValueError):
    """Raised when a file extension or content is not recognized by Orcanvas."""


@dataclass
class Note:
    """A message for the user: stable ``code`` plus parameters (the GUI translates it)."""

    code: str
    params: dict[str, Any] = field(default_factory=dict)

    def english(self) -> str:
        template = _NOTE_TEXT_EN.get(self.code, self.code)
        try:
            return template.format(**self.params)
        except (KeyError, IndexError):
            return template


@dataclass
class Document:
    """Unified high-level representation of any loaded quantum chemistry file."""

    path: Path
    kind: str
    molecule: Molecule | None
    frames: list[Frame] = field(default_factory=list)
    result: OrcaResult | None = None
    vibrations: Vibrations | None = None
    #: 1-D scan only: (coordinate values, energies in Eh).
    scan: tuple[np.ndarray, np.ndarray] | None = None
    #: Scanned parameters (any dimension), with values filled in when known.
    scan_parameters: list[ScanParameter] = field(default_factory=list)
    excited_states: list[ExcitedState] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    vibrations_source: str | None = None
    frames_source: str | None = None
    #: 2-D relaxed surface scan: ``(coords (n, 2), energies (n,))`` in scan order
    scan2d: tuple[np.ndarray, np.ndarray] | None = None
    #: volumetric data (opened .cube file)
    cube: CubeData | None = None
    #: basis set and orbital coefficients (.molden, .fchk): orbitals are drawn without orca_plot
    wavefunction: Wavefunction | None = None
    #: IRC / NEB energy profile; ``frames`` are the structures along it (see ``frame_x``)
    reaction_path: ReactionPath | None = None
    #: molecular dynamics: time axis and energies / temperature (``frames`` are the snapshots)
    md: MDData | None = None
    #: GOAT conformer ensemble (``frames`` are the conformers, lowest first): the output's table
    #: ``(conformer, ΔE kcal/mol, degeneracy, % total, % cumulative)``
    ensemble: list | None = None

    @property
    def file_base(self) -> Path:
        """Path, without extension, of the files ORCA wrote for the calculation shown: the output's
        own name, or for one calculation of several ``job_job2``, ``job_Compound_1`` …"""
        base = self.path.with_suffix("")
        return base.with_name(base.name + (self.result.file_suffix if self.result is not None else ""))

    def sibling(self, ext: str) -> Path:
        """The file with extension ``ext`` (".gbw") that belongs to the calculation shown."""
        base = self.file_base
        return base.with_name(base.name + ext)

    @property
    def messages(self) -> list[str]:
        """English rendering of :attr:`notes` (kept for scripts and logs)."""
        return [n.english() for n in self.notes]


def _sniff_text(path: Path) -> str:
    with path.open("rb") as fh:
        return decode_head(fh.read(SNIFF_BYTES))


def _is_orca_output(path: Path) -> bool:
    """Sniff the start of a file for the ORCA banner or typical ORCA output markers."""
    head = _sniff_text(path)
    markers = (
        "O   R   C   A",
        "An Ab Initio, DFT and Semiempirical electronic structure package",
        "Program Version",
        "ORCA TERMINATED NORMALLY",
        "CARTESIAN COORDINATES (ANGSTROEM)",
    )
    return any(m in head for m in markers)


def _distance_matrix(coords: np.ndarray) -> np.ndarray:
    c = np.asarray(coords, dtype=np.float64)
    return np.linalg.norm(c[:, None, :] - c[None, :, :], axis=-1)


def _same_structure(a: Molecule, symbols: list[str], coords: np.ndarray, tol: float = 2e-3) -> bool:
    """Same atoms in the same order and the same internal geometry (frame-independent)."""
    if [s.lower() for s in a.symbols] != [s.lower() for s in symbols]:
        return False
    return bool(np.max(np.abs(_distance_matrix(a.coords) - _distance_matrix(coords))) < tol)


def _frames_match_output(frames: list[Frame], result: OrcaResult) -> tuple[bool, str]:
    """Check a sibling trajectory belongs to this output (atom order and energies)."""
    if not frames:
        return False, "empty"
    if result.geometries:
        ref = result.geometries[0]
        if [s.lower() for s in frames[0].molecule.symbols] != [s.lower() for s in ref.symbols]:
            return False, "different atoms"
    out_e = [e for e in [*result.energies, *result.step_energies] if e is not None]
    if not out_e and result.final_energy is not None:
        out_e = [result.final_energy]
    trj_e = [f.energy for f in frames if f.energy is not None]
    if out_e and trj_e:
        n = min(len(out_e), len(trj_e))
        # every energy in the trajectory should also appear in the output
        out_set = np.asarray(out_e)
        for e in trj_e[:n]:
            if np.min(np.abs(out_set - e)) > 1e-6:
                return False, "energies differ"
    return True, ""


def _load_orca_output_document(p: Path, progress=None, cancel=None, step: int | None = None) -> Document:
    """Load an ORCA output file and attach sibling files that provably belong to it."""
    result = parse_orca_output(p, step)
    notes: list[Note] = []

    if orca_versions.major(result.version) is not None and not orca_versions.is_tested(result.version):
        notes.append(Note("orca_version_untested", {"v": result.version, "tested": orca_versions.TESTED_LABEL}))
    temps = sorted({round(t, 2) for t in result.thermo_temperatures})
    if len(temps) > 1:
        notes.append(Note("thermo_multi_t", {"temps": " / ".join(f"{t:g}" for t in temps),
                                             "shown": f"{result.temperature_k:g}"}))
    if result.multiscale:
        notes.append(Note("multiscale_out", {"tag": result.multiscale, "n": len(result.qm_atoms or [])}))
    if encoding_of(p).startswith("utf-16"):
        notes.append(Note("utf16_output", {"file": p.name}))
    if not result.terminated_normally:
        notes.append(Note("not_terminated"))
    if result.opt_status == "not_converged":
        notes.append(Note("opt_not_converged"))
    elif result.opt_status == "incomplete":
        notes.append(Note("opt_incomplete"))
    if result.n_jobs > 1:
        notes.append(Note("multi_job", {"n": result.n_jobs, "k": result.step,
                                        "what": result.steps[result.step - 1].keywords or "?"}))
    if result.orbitals is not None and result.orbitals.fractional:
        notes.append(Note("fractional_occupations"))
    kind = result.states_kind
    if f"{kind}+SOC" in result.state_sets:
        notes.append(Note("soc_states", {"n": len(result.state_sets[f"{kind}+SOC"])}))
    others = [k for k in result.state_sets if k != kind and not k.endswith("+SOC")]
    if kind and others:
        notes.append(Note("states_from", {"kind": kind, "others": ", ".join(others)}))
    if result.unread:
        notes.append(Note("unread_results", {"items": ", ".join(UNREAD_TEXT_EN[k] for k in result.unread),
                                             "keys": list(result.unread)}))
    if result.n_vibration_blocks > 1:
        notes.append(Note("vib_multiple_blocks", {"n": result.n_vibration_blocks}))

    base = p.with_suffix("")
    base = base.with_name(base.name + result.file_suffix)     # this calculation's own files
    final_geom = result.geometries[-1] if result.geometries else None

    # ---------------------------------------------------------------- scan
    scan: tuple[np.ndarray, np.ndarray] | None = None
    scan_params = list(result.scan_parameters)
    scan_dat = base.with_name(f"{base.name}.relaxscanact.dat")
    xs = es = None
    if scan_params and scan_params[0].values is not None and scan_params[0].energies is not None:
        if len(scan_params) == 1:
            xs, es = scan_params[0].values, scan_params[0].energies
    elif scan_dat.is_file():
        try:
            x_dat, e_dat = read_relaxscan_dat(scan_dat)
            if x_dat.ndim == 1:
                xs, es = x_dat, e_dat
            notes.append(Note("sibling_used", {"file": scan_dat.name, "what": "scan"}))
        except Exception as exc:  # noqa: BLE001 - report and continue
            notes.append(Note("sibling_unreadable", {"file": scan_dat.name, "error": str(exc)}))
    if xs is not None and es is not None:
        scan = (xs, es)
    scan2d = None
    if len(scan_params) == 2 and all(sp.values is not None and sp.energies is not None for sp in scan_params) \
            and len(scan_params[0].values) == len(scan_params[1].values) == len(scan_params[0].energies):
        scan2d = (np.column_stack([scan_params[0].values, scan_params[1].values]).astype(float),
                  np.asarray(scan_params[0].energies, dtype=float))
    elif len(scan_params) == 2 and scan_dat.is_file():
        try:
            x_dat, e_dat = read_relaxscan_dat(scan_dat)
            if x_dat.ndim == 2 and x_dat.shape[1] == 2:
                scan2d = (x_dat, e_dat)
        except Exception:  # noqa: BLE001 - already reported above when unreadable
            pass
    if len(scan_params) > 2:
        notes.append(Note("scan_multi_d", {"n": len(scan_params)}))

    # ---------------------------------------------------------------- frames
    frames: list[Frame] = []
    frames_source: str | None = None
    out_frames = [
        Frame(molecule=geom, energy=en, comment=f"Step {idx + 1}")
        for idx, (geom, en) in enumerate(zip(result.geometries, result.energies))
    ]
    # A relaxed scan keeps one converged geometry per point in .allxyz; other jobs keep every
    # optimisation step in _trj.xyz. When the output has no coordinate block (e.g. ORCA 7 SURFF
    # L-Opt), also fall back to <stem>.xyz if _trj.xyz is missing.
    candidates = (
        [(base.with_name(f"{base.name}.allxyz"), "allxyz")]
        if scan_params
        else [(base.with_name(f"{base.name}_trj.xyz"), "trj")]
    )
    if not result.geometries and not scan_params:
        candidates.append((base.with_name(f"{base.name}.xyz"), "xyz"))
    for sib, what in candidates:
        if not sib.is_file():
            continue
        try:
            sib_frames, truncated = read_xyz_ex(sib)
        except Exception as exc:  # noqa: BLE001
            notes.append(Note("sibling_unreadable", {"file": sib.name, "error": str(exc)}))
            continue
        ok, reason = _frames_match_output(sib_frames, result)
        if not ok:
            notes.append(Note("sibling_mismatch", {"file": sib.name, "reason": reason}))
            continue
        if truncated:
            notes.append(Note("xyz_truncated", {"file": sib.name}))
        frames, frames_source = sib_frames, what
        break
    if not frames and out_frames:
        frames, frames_source = out_frames, "out"
    if scan is not None and frames_source == "allxyz" and len(frames) != len(scan[0]):
        notes.append(Note("sibling_mismatch", {"file": f"{base.name}.allxyz", "reason": "point count differs"}))
        frames, frames_source = out_frames, "out"
    if result.whole_from_input and frames_source != "trj":
        # the output has only the QM part's coordinates: the final whole system is in <base>.xyz
        final_xyz = base.with_name(f"{base.name}.xyz")
        start = out_frames[0].molecule if out_frames else None
        used = False
        if start is not None and final_xyz.is_file() and len(result.step_energies) > 1:
            try:
                fin = read_xyz_ex(final_xyz)[0][-1].molecule
                if [x.lower() for x in fin.symbols] == [x.lower() for x in start.symbols]:
                    frames = [out_frames[0], Frame(molecule=fin, energy=result.final_energy,
                                                   comment=final_xyz.name)]
                    frames_source, used = "xyz", True
                    notes.append(Note("sibling_used", {"file": final_xyz.name, "what": "final structure"}))
            except Exception:  # noqa: BLE001 - fall back to the starting structure, said below
                pass
        if not used and len(result.step_energies) > 1:
            notes.append(Note("multiscale_start_only", {}))

    if final_geom is None and not scan_params and frames_source != "xyz":
        # Output had no coordinate block: prefer the full-precision final structure in <stem>.xyz
        final_xyz = base.with_name(f"{base.name}.xyz")
        if final_xyz.is_file():
            try:
                xyz_frames, _trunc = read_xyz_ex(final_xyz)
            except Exception as exc:  # noqa: BLE001
                notes.append(Note("sibling_unreadable", {"file": final_xyz.name, "error": str(exc)}))
                xyz_frames = []
            if xyz_frames:
                ok, reason = _frames_match_output(xyz_frames, result)
                if ok and (
                    not frames
                    or [s.lower() for s in xyz_frames[-1].molecule.symbols]
                    == [s.lower() for s in frames[-1].molecule.symbols]
                ):
                    final_geom = xyz_frames[-1].molecule
                elif not ok:
                    notes.append(Note("sibling_mismatch", {"file": final_xyz.name, "reason": reason}))
    if not result.geometries:
        c_val = result.charge if result.charge is not None else 0
        m_val = result.multiplicity if result.multiplicity is not None else 1
        if final_geom is not None:
            final_geom.charge, final_geom.multiplicity = c_val, m_val
        for fr in frames:
            fr.molecule.charge, fr.molecule.multiplicity = c_val, m_val

    # ---------------------------------------------------------------- vibrations
    vibrations = result.vibrations
    vibrations_source: str | None = "out" if vibrations is not None else None
    hess_path = base.with_name(f"{base.name}.hess")
    if vibrations is None and hess_path.is_file():
        try:
            h = parse_hess(hess_path)
            if final_geom is not None and _same_structure(final_geom, h.symbols, h.coords):
                vibrations = Vibrations(frequencies=h.frequencies, modes=h.modes, ir_intensity=h.ir_intensity,
                                        masses=h.masses)
                vibrations_source = "hess"
                notes.append(Note("sibling_used", {"file": hess_path.name, "what": "vibrations"}))
            else:
                notes.append(Note("sibling_mismatch", {"file": hess_path.name, "reason": "different geometry"}))
        except Exception as exc:  # noqa: BLE001
            notes.append(Note("sibling_unreadable", {"file": hess_path.name, "error": str(exc)}))

    molecule = final_geom if final_geom is not None else (frames[-1].molecule if frames else None)

    # ---------------------------------------------------------------- GOAT ensemble
    ensemble = None
    if result.goat_ensemble:
        name = Path(str(result.goat_info.get("file") or f"{base.name}.finalensemble.xyz")).name
        ens_path = p.parent / name
        if not ens_path.is_file():                       # the output was renamed after the run
            ens_path = p.parent / f"{p.stem}.finalensemble.xyz"
            name = ens_path.name if ens_path.is_file() else name
        reason = "missing"
        if ens_path.is_file():
            try:
                ens_frames, _trunc = read_xyz_ex(ens_path)
            except Exception as exc:  # noqa: BLE001
                ens_frames, reason = [], str(exc)
            if ens_frames and len(ens_frames) == len(result.goat_ensemble):
                for fr in ens_frames:
                    if fr.energy is None and fr.comment:
                        try:
                            fr.energy = float(fr.comment.split()[0])
                        except (ValueError, IndexError):
                            pass
                frames, frames_source = ens_frames, "goat"
                ensemble = list(result.goat_ensemble)
                molecule = ens_frames[0].molecule
                notes.append(Note("goat_ensemble", {"n": len(ens_frames), "file": ens_path.name}))
            elif ens_frames:
                reason = f"{len(ens_frames)} structures, table has {len(result.goat_ensemble)}"
        if ensemble is None:
            notes.append(Note("goat_no_ensemble", {"file": name, "reason": reason}))

    # ---------------------------------------------------------------- IRC / NEB
    reaction_path = None
    loaded = None
    if result.path_summary:          # only IRC / NEB outputs; the summary was kept by the parser
        start_geom = result.geometries[0] if result.geometries else None
        if start_geom is None and base.with_suffix(".inp").is_file():
            # some runs (xtb) print no coordinate block: take the starting structure from the input
            try:
                start_geom = read_orca_input(base.with_suffix(".inp"))[0]
            except Exception:  # noqa: BLE001
                start_geom = None
        try:
            loaded = load_reaction_path(base.with_name(base.name + p.suffix), start_geom, summary=result.path_summary)
        except Exception as exc:  # noqa: BLE001 - the rest of the output is still useful
            loaded = None
            notes.append(Note("sibling_unreadable", {"file": p.name, "error": str(exc)}))
    if loaded is not None:
        reaction_path, path_frames = loaded
        reaction_path.sources = [p.name if s == base.name + p.suffix else s for s in reaction_path.sources]
        kind_up = reaction_path.kind.upper()
        notes.append(Note("reaction_path", {"kind": kind_up, "n": len(reaction_path.x),
                                            "files": ", ".join(reaction_path.sources)}))
        if path_frames:
            frames, frames_source = path_frames, reaction_path.kind
            ts = [k for k, v in reaction_path.frame_labels.items() if v == "TS"]
            molecule = frames[ts[0]].molecule if ts else frames[-1].molecule
        else:
            reaction_path.frame_x = np.zeros(0)
        if reaction_path.kind == "irc" and reaction_path.sparse:
            notes.append(Note("irc_sparse", {"trj": f"{base.name}_IRC_Full_trj.xyz"}))
        elif reaction_path.kind == "neb" and reaction_path.sparse:
            notes.append(Note("neb_no_images", {"trj": f"{base.name}_MEP_trj.xyz"}))

    # ---------------------------------------------------------------- MD
    md = None
    text_head = _sniff_text(p)
    if len(result.steps) > 1:                 # the start of the file is not this calculation's
        is_md = "%md" in result.input_text.lower()
    else:
        is_md = is_orca_md_output(text_head) or (reaction_path is None and "%md" in text_head.lower())
    if is_md:
        full_text = read_text(p)
        dump = orca_md_dump_file(p, full_text)
        if dump is None:
            notes.append(Note("md_no_traj"))
        else:
            try:
                md_frames, truncated = read_trajectory(dump, progress=progress, cancel=cancel)
                md = md_from_frames(md_frames, orca_energy_file(p))
            except LoadCancelled:
                raise
            except Exception as exc:  # noqa: BLE001
                notes.append(Note("sibling_unreadable", {"file": dump.name, "error": str(exc)}))
                md = None
            if md is not None:
                if truncated:
                    notes.append(Note("xyz_truncated", {"file": dump.name}))
                md.sources.insert(0, dump.name)
                frames, frames_source = md_frames, "md"
                molecule = frames[-1].molecule
                notes.append(Note("md_loaded", {"n": len(frames), "t": f"{md.frame_time[-1]:.1f}",
                                                "files": ", ".join(md.sources)}))

    return Document(
        path=p,
        kind="orca_out",
        molecule=molecule,
        frames=frames,
        result=result,
        vibrations=vibrations,
        scan=scan,
        scan_parameters=scan_params,
        scan2d=scan2d,
        excited_states=list(result.excited_states),
        notes=notes,
        vibrations_source=vibrations_source,
        frames_source=frames_source,
        reaction_path=reaction_path,
        md=md,
        ensemble=ensemble,
    )


def _gaussian_irc(result: OrcaResult, name: str) -> tuple[ReactionPath, list[Frame]] | None:
    """The IRC of a Gaussian output: transition state in the middle, forward to the right."""
    pts = [q for q in result.irc_points if q[3] is not None and result.energies[q[3]] is not None]
    if len(pts) < 2:
        return None
    # point 0 is the transition state; path 1 runs forward, path 2 in reverse
    rows = sorted({(q[2] if q[1] == 1 else -q[2]): q[3] for q in pts}.items())
    x = np.array([r[0] for r in rows])
    e = np.array([result.energies[r[1]] for r in rows], dtype=float)
    ts = int(np.argmin(np.abs(x)))
    frames = [Frame(molecule=result.geometries[k], energy=result.energies[k], comment=f"IRC {v:.3f}") for v, k in rows]
    labels = {ts: "TS"} if abs(x[ts]) < 1e-9 else {}
    return ReactionPath("irc", x, e, x.copy(), ts_point=ts if labels else None, frame_labels=labels, sources=[name],
                        x_unit="bohr_mw"), frames


def _load_gaussian_document(p: Path) -> Document:
    result = parse_gaussian_log(p)
    notes: list[Note] = []
    if encoding_of(p).startswith("utf-16"):
        notes.append(Note("utf16_output", {"file": p.name}))
    if not result.terminated_normally:
        notes.append(Note("not_terminated"))
    if result.opt_status == "not_converged":
        notes.append(Note("opt_not_converged"))
    elif result.opt_status == "incomplete":
        notes.append(Note("opt_incomplete"))
    if result.n_jobs > 1:
        notes.append(Note("link1_jobs", {"n": result.n_jobs}))
    frames = [Frame(molecule=g, energy=e, comment=f"Step {k + 1}")
              for k, (g, e) in enumerate(zip(result.geometries, result.energies))]
    molecule = frames[-1].molecule if frames else None
    frames_source = "out" if frames else None
    scan = scan2d = None
    sp = result.scan_parameters
    if len(sp) == 1:
        scan = (sp[0].values, sp[0].energies)
        frames = [frames[k] for k in result.scan_steps]
    elif len(sp) == 2:
        scan2d = (np.column_stack([sp[0].values, sp[1].values]), np.asarray(sp[0].energies, dtype=float))
        frames = [frames[k] for k in result.scan_steps]
    elif len(sp) > 2:
        notes.append(Note("scan_multi_d", {"n": len(sp)}))
    path = None
    irc = _gaussian_irc(result, p.name)
    if irc is not None:
        path, frames = irc
        frames_source = "irc"
        molecule = frames[path.ts_point if path.ts_point is not None else -1].molecule
        notes.append(Note("reaction_path", {"kind": "IRC", "n": len(path.x), "files": p.name}))
    # orbitals and densities can be drawn from the formatted checkpoint file next to the output
    wavefunction = None
    for ext in (".fchk", ".fch"):
        side = p.with_suffix(ext)
        if side.is_file() and molecule is not None and irc is None:
            try:
                fmol, fres, wf, _why = read_fchk(side)
            except Exception as exc:  # noqa: BLE001 - the output itself is fine
                notes.append(Note("sibling_unreadable", {"file": side.name, "error": str(exc)}))
                break
            # the isosurface belongs to the checkpoint file's orientation
            same = fmol.symbols == molecule.symbols and np.allclose(fmol.coords, molecule.coords, atol=2e-3)
            if wf is not None and same and result.orbitals is not None:
                wavefunction, result.orbitals = wf, fres.orbitals
                notes.append(Note("sibling_used", {"file": side.name, "what": "orbitals"}))
            elif not same:
                notes.append(Note("sibling_mismatch", {"file": side.name, "reason": "different geometry"}))
            break
    return Document(path=p, kind="gaussian_log", molecule=molecule, frames=frames, result=result,
                    vibrations=result.vibrations, scan=scan, scan2d=scan2d, scan_parameters=sp,
                    excited_states=list(result.excited_states), notes=notes,
                    vibrations_source="out" if result.vibrations is not None else None,
                    frames_source=frames_source, reaction_path=path, wavefunction=wavefunction)


def _load_fchk_document(p: Path) -> Document:
    mol, result, wf, why = read_fchk(p)
    notes = []
    if wf is None and result.orbitals is not None:
        notes.append(Note("no_basis", {"file": p.name, "reason": why}))
    elif wf is not None:
        err = wf.norm_error()
        if err is not None and err > 1e-3:
            notes.append(Note("orbitals_not_normalised", {"file": p.name}))
    return Document(path=p, kind="gaussian_fchk", molecule=mol, result=result,
                    frames=[Frame(molecule=mol, energy=result.final_energy, comment=p.name)], notes=notes,
                    vibrations=result.vibrations, wavefunction=wf)


def _load_molden_document(p: Path) -> Document:
    data = read_molden(p)
    notes = []
    result = None
    if data.orbitals is not None:
        # a molden file says nothing about how the calculation ended
        result = OrcaResult(program="", states_end=False, orbitals=data.orbitals, terminated_normally=True,
                            geometries=[data.molecule], vibrations=data.vibrations)
        if data.norm_ok is False:
            notes.append(Note("orbitals_not_normalised", {"file": p.name}))
    return Document(path=p, kind="molden", molecule=data.molecule, result=result,
                    frames=[Frame(molecule=data.molecule, comment=p.name)], notes=notes,
                    vibrations=data.vibrations, wavefunction=data.wavefunction)


#: extension → (document kind, reader returning (frames, notes))
STRUCTURE_READERS = {
    ".gjf": ("gjf", read_gjf), ".com": ("gjf", read_gjf), ".gau": ("gjf", read_gjf),
    ".mol": ("mol", read_mol), ".sdf": ("mol", read_mol), ".sd": ("mol", read_mol),
    ".mol2": ("mol2", read_mol2),
    ".pdb": ("pdb", read_pdb), ".ent": ("pdb", read_pdb),
    ".cif": ("cif", read_cif), ".vasp": ("poscar", read_poscar), ".poscar": ("poscar", read_poscar),
}

#: Extensions accepted by :func:`load_file` (for file dialogs).
SUPPORTED_EXTENSIONS = (".out", ".log", ".hess", ".xyz", ".allxyz", ".inp", ".cube", ".cub", ".molden",
                        ".fchk", ".fch",
                        *STRUCTURE_READERS)


def load_file(path: str | Path, *, progress=None, cancel=None, step: int | None = None) -> Document:
    """Load a supported file and return a :class:`Document`.

    - ORCA output (``.out``, ``.log``, or any other extension whose content looks like ORCA
      output); sibling ``_trj.xyz`` / ``.allxyz`` / ``.relaxscanact.dat`` / ``.hess`` are
      attached only when they are consistent with the output
    - Gaussian output (``.log``, ``.out``) and formatted checkpoint files (``.fchk``, ``.fch``)
    - ``.hess``, ``.xyz`` (incl. ``_trj.xyz``), ``.allxyz``, ``.inp``
    - Gaussian cube files ``.cube``/``.cub`` (orbitals, densities; shown as isosurfaces)
    - Molden files ``.molden``/``.molden.input`` (orbitals drawn from the basis set in the file)
    - other structure formats: Gaussian ``.gjf``/``.com``, ``.mol``/``.sdf``, ``.mol2``, ``.pdb``

    Raises :class:`UnsupportedFileError` for anything else. Big trajectories are indexed, not read
    whole (see :mod:`orcanvas.io.xyz_index`); ``progress(fraction)`` / ``cancel()`` follow that
    work, and :class:`~orcanvas.io.xyz_index.LoadCancelled` is raised when cancelled.

    ``step`` (1-based) picks one calculation of an ORCA output that holds several (``$new_job``,
    ``%compound``); the last one by default.  ``ValueError`` when there is no such calculation.
    """
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"File not found: {p}")

    ext = p.suffix.lower()

    if ext in (".fchk", ".fch"):
        return _load_fchk_document(p)

    if ext in (".out", ".log"):
        if is_gaussian_file(p):
            return _load_gaussian_document(p)
        if not _is_orca_output(p):
            raise UnsupportedFileError(f"{p.name} does not appear to be an ORCA or Gaussian output file.")
        return _load_orca_output_document(p, progress, cancel, step)

    if ext == ".hess":
        h = parse_hess(p)
        mol = Molecule(symbols=h.symbols, coords=h.coords)
        vib = Vibrations(frequencies=h.frequencies, modes=h.modes, ir_intensity=h.ir_intensity, masses=h.masses)
        return Document(
            path=p, kind="orca_hess", molecule=mol,
            frames=[Frame(molecule=mol, comment=p.name)], vibrations=vib, vibrations_source="hess",
        )

    if ext in (".xyz", ".allxyz"):
        frames, truncated = read_trajectory(p, progress=progress, cancel=cancel) if ext == ".xyz" \
            else read_xyz_ex(p)
        notes = [Note("xyz_truncated", {"file": p.name})] if truncated else []
        rpath = path_from_trajectory(p, frames) if ext == ".xyz" else None
        md = None
        if rpath is None and is_md_trajectory(frames):
            md = md_from_frames(frames, sibling_energy_file(p))
            if md is not None:
                md.sources.insert(0, p.name)
                notes.append(Note("md_loaded", {"n": len(frames), "t": f"{md.frame_time[-1]:.1f}",
                                                "files": ", ".join(md.sources)}))
        cell = lattice_from_comment(frames[0].comment) if frames else None
        if cell is not None:                    # extended XYZ with a cell: every frame its own (or the last one seen)
            if isinstance(frames, list):
                current = cell
                for fr in frames:
                    own = lattice_from_comment(fr.comment)
                    current = own if own is not None else current
                    fr.molecule.cell = np.array(current, dtype=np.float64)
            else:
                frames.default_cell = np.asarray(cell, dtype=np.float64)
            notes.append(Note("periodic_loaded", {"file": p.name, **_cell_note(cell)}))
        return Document(
            path=p, kind="allxyz" if ext == ".allxyz" else "xyz",
            molecule=frames[-1].molecule, frames=frames, notes=notes,
            frames_source="md" if md is not None else "xyz", reaction_path=rpath, md=md,
        )

    if ext == ".inp":
        mol, info = read_orca_input(p)
        frames = [Frame(molecule=mol, comment=p.name)] if mol is not None else []
        return Document(
            path=p, kind="orca_inp", molecule=mol, frames=frames,
            notes=[Note("inp_note", {"text": t}) for t in info.notes],
        )

    if ext == ".molden" or p.name.lower().endswith(".molden.input"):
        return _load_molden_document(p)

    if ext in (".cube", ".cub"):
        cube = read_cube(p)
        return Document(path=p, kind="cube", molecule=cube.molecule,
                        frames=[Frame(molecule=cube.molecule, comment=cube.title)], cube=cube)

    reader = STRUCTURE_READERS.get(ext)
    if reader is None and is_poscar_name(p):          # POSCAR, CONTCAR, POSCAR_relaxed …
        reader = ("poscar", read_poscar)
    if reader is not None:
        kind, func = reader
        frames, raw_notes = func(p)
        notes = [Note(code, params) for code, params in raw_notes]
        if len(frames) > 1:
            notes.append(Note("multi_structure", {"file": p.name, "n": len(frames)}))
        return Document(path=p, kind=kind, molecule=frames[-1].molecule,
                        frames=frames, notes=notes, frames_source=kind)

    # Unknown extension: accept it if the content is an ORCA output (e.g. job.txt, slurm-123.out.txt)
    try:
        if is_gaussian_file(p):
            return _load_gaussian_document(p)
        if _is_orca_output(p):
            return _load_orca_output_document(p, progress, cancel, step)
    except OSError:
        pass
    raise UnsupportedFileError(
        f"Unsupported file format: {p.name} (extension {ext or '<none>'} is not supported)."
    )
