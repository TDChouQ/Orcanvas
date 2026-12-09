"""Reaction paths from ORCA 6.1 and 7.0: IRC (``IRC PATH SUMMARY`` + ``_IRC_Full_trj.xyz``) and
NEB / NEB-CI / NEB-TS (``PATH SUMMARY`` + ``_MEP_trj.xyz`` + ``.final.interp`` / ``.interp``).

A path is a list of *points* (x, E) — every IRC step or NEB image — plus the frames that have a
geometry. For an IRC whose ``_trj.xyz`` files were deleted only the transition state and the two
end points (``_IRC_B.xyz`` / ``_IRC_F.xyz``) have structures, but the energy profile is complete.

Qt-free.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from orcanvas.core.molecule import Frame, Molecule
from orcanvas.core.units import BOHR_TO_ANGSTROM
from orcanvas.io.textenc import read_text
from orcanvas.io.xyz import read_xyz_ex

_FLOAT = r"[+-]?\d+\.\d+(?:[eE][-+]?\d+)?"
_IRC_ROW = re.compile(
    rf"^\s*(\d+)\s+({_FLOAT})\s+({_FLOAT})\s+({_FLOAT})\s+({_FLOAT})(?:\s+({_FLOAT}))?\s*(<=\s*TS)?\s*$"
)
_NEB_ROW_DIST = re.compile(
    rf"^\s*(\d+)\s+({_FLOAT})\s+({_FLOAT})\s+({_FLOAT})\s+({_FLOAT})\s+({_FLOAT})\s*(<=\s*(?:CI|HEI))?\s*$")
# plain NEB marks the highest-energy image "<= HEI", NEB-CI the climbing image "<= CI"
_NEB_ROW = re.compile(rf"^\s*(\d+|TS)\s+({_FLOAT})\s+({_FLOAT})\s+({_FLOAT})\s+({_FLOAT})\s*(<=\s*(?:CI|TS|HEI))?\s*$")


@dataclass
class ReactionPath:
    """Energy profile along a reaction path and the frames that belong to it."""

    #: ``"irc"`` or ``"neb"``
    kind: str
    #: x of every point: signed IRC step or cumulative displacement (TS = 0, backward < 0),
    #: or NEB path length in Å
    x: np.ndarray
    #: absolute energy (Eh) of every point
    energies: np.ndarray
    #: x of each frame of the document (same order as ``Document.frames``)
    frame_x: np.ndarray
    #: index (into ``x``) of the transition state / climbing image, if known
    ts_point: int | None = None
    #: NEB-TS: refined TS (x, E) — it is not one of the images
    ts_refined: tuple[float, float] | None = None
    #: NEB: smooth interpolated profile (x in Å, absolute E in Eh) from ``.final.interp``
    curve: tuple[np.ndarray, np.ndarray] | None = None
    #: NEB: image profiles of every optimisation iteration (x Å, absolute E) from ``.interp``
    history: list[tuple[np.ndarray, np.ndarray]] = field(default_factory=list)
    #: frame index → short label ("TS", "CI", "IRC-B", "IRC-F", "reactant", "product")
    frame_labels: dict[int, str] = field(default_factory=dict)
    #: names of the files used (for the status line)
    sources: list[str] = field(default_factory=list)
    #: ``True`` when only some points have a geometry (IRC without its _trj.xyz files)
    sparse: bool = False
    #: IRC: the first steps next to the TS that still lie *above* it — ORCA's initial
    #: displacement along the imaginary mode, before the descent starts (large gradient)
    overshoot: list[int] = field(default_factory=list)
    #: unit of ``x``: ``"step"`` (ORCA 6 IRC), ``"bohr"`` (ORCA 7 ``SDispl.``),
    #: ``"bohr_mw"`` (ORCA 7 ``SMW-Displ.``), or ``"angstrom"`` (NEB)
    x_unit: str = ""

    def __post_init__(self) -> None:
        if not self.x_unit:
            self.x_unit = "step" if self.kind == "irc" else "angstrom"

    def ts_energy(self) -> float | None:
        if self.ts_refined is not None:
            return self.ts_refined[1]
        if self.ts_point is not None:
            return float(self.energies[self.ts_point])
        return None


# ---------------------------------------------------------------------------- helpers
def _last_block(lines: list[str], header: str, exclude_prefix: str | None = None) -> int | None:
    """Index of the last line containing ``header`` (optionally not preceded by a word)."""
    found = None
    for i, line in enumerate(lines):
        if header in line:
            if exclude_prefix and exclude_prefix in line:
                continue
            found = i
    return found


def _read_frames(path: Path) -> list[Frame]:
    frames, _truncated = read_xyz_ex(path)
    return frames


def _single(path: Path) -> Frame | None:
    if not path.is_file():
        return None
    try:
        frames = _read_frames(path)
    except Exception:  # noqa: BLE001 - a damaged side file just means no structure there
        return None
    return frames[-1] if frames else None


def _energies_match(frames: list[Frame], energies: np.ndarray, tol: float = 2e-5) -> bool:
    e = [f.energy for f in frames]
    if len(e) != len(energies) or any(v is None for v in e):
        return False
    return bool(np.max(np.abs(np.asarray(e, dtype=float) - energies)) < tol)


# ---------------------------------------------------------------------------- IRC
@dataclass
class IrcSummary:
    """Parsed ``IRC PATH SUMMARY`` table (ORCA 6 and ORCA 7)."""

    #: absolute energy (Eh) of each row
    energies: np.ndarray
    #: 0-based index of the ``<= TS`` row, or ``None`` when no row is marked
    ts: int | None
    #: signed cumulative displacement (ORCA 7 ``SDispl.`` / ``SMW-Displ.``), or ``None``
    displacement: np.ndarray | None = None
    #: displacement column header (``"SDispl."`` or ``"SMW-Displ."``), or ``None``
    disp_kind: str | None = None


def parse_irc_summary_ex(text: str) -> IrcSummary:
    """Parse the last ``IRC PATH SUMMARY`` table, including ORCA 7's cumulative displacement."""
    lines = text.splitlines()
    start = _last_block(lines, "IRC PATH SUMMARY")
    if start is None:
        return IrcSummary(np.zeros(0), None)
    energies: list[float] = []
    disps: list[float] = []
    ts: int | None = None
    disp_kind: str | None = None
    started = False
    for line in lines[start + 1:]:
        m = _IRC_ROW.match(line)
        if m:
            started = True
            energies.append(float(m.group(2)))
            if m.group(6) is not None:
                disps.append(float(m.group(6)))
            if m.group(7):
                ts = len(energies) - 1
        elif started and line.strip():
            break
        elif not started:
            if "SMW-Displ." in line:
                disp_kind = "SMW-Displ."
            elif "SDispl." in line:
                disp_kind = "SDispl."
    arr_e = np.asarray(energies, dtype=float)
    if len(energies) > 0 and len(disps) == len(energies):
        return IrcSummary(arr_e, ts, np.asarray(disps, dtype=float), disp_kind or "SDispl.")
    return IrcSummary(arr_e, ts)


def parse_irc_summary(text: str) -> tuple[np.ndarray, int | None]:
    """``(energies Eh, ts row)`` from the last ``IRC PATH SUMMARY`` table of an output."""
    summary = parse_irc_summary_ex(text)
    return summary.energies, summary.ts


def _overshoot(energies: np.ndarray, ts: int) -> list[int]:
    """Points next to the TS that still lie above it, walking outwards on each side."""
    out: list[int] = []
    for step in (-1, 1):
        k = ts + step
        while 0 <= k < len(energies) and energies[k] > energies[ts] + 1e-7:
            out.append(k)
            k += step
    return sorted(out)


def build_irc_path(out_path: Path, text: str, ts_geometry: Molecule | None) -> tuple[ReactionPath, list[Frame]] | None:
    summary = parse_irc_summary_ex(text)
    energies = summary.energies
    if len(energies) == 0:
        return None
    n = len(energies)
    # ORCA 7 "Direction down" starts from a non-TS geometry and goes downhill only:
    # there is no "<= TS" row and energies fall monotonically from the first row.
    # Only ORCA 7 tables (with the displacement column) are read this way; 6.1 keeps argmax.
    downhill = (
        summary.displacement is not None
        and summary.ts is None
        and n >= 2
        and bool(np.all(np.diff(energies) <= 1e-7))
        and float(energies[-1]) < float(energies[0])
    )
    if downhill:
        ref = 0
        ts_point: int | None = None
        ref_label = "start"
        over: list[int] = []
    else:
        ref = summary.ts if summary.ts is not None else int(np.argmax(energies))
        ts_point = ref
        ref_label = "TS"
        over = _overshoot(energies, ref)
    step_x = np.arange(n, dtype=int) - ref
    if summary.displacement is not None:
        x = summary.displacement.copy()
        x_unit = "bohr_mw" if summary.disp_kind == "SMW-Displ." else "bohr"
    else:
        x = step_x.astype(float)
        x_unit = "step"
    base = out_path.with_suffix("")
    full = base.with_name(f"{base.name}_IRC_Full_trj.xyz")
    sources = [out_path.name]
    if full.is_file():
        try:
            frames = _read_frames(full)
        except Exception:  # noqa: BLE001
            frames = []
        if len(frames) == n and _energies_match(frames, energies, tol=5e-6):
            sources.append(full.name)
            labels: dict[int, str] = {}
            if ref > 0:
                labels[0] = "IRC-B"
            if ref < n - 1:
                labels[n - 1] = "IRC-F"
            labels[ref] = ref_label
            for k, f in enumerate(frames):
                f.comment = f"IRC step {int(step_x[k]):+d}"
            return ReactionPath("irc", x, energies, x.copy(), ts_point=ts_point, frame_labels=labels,
                                sources=sources, overshoot=over, x_unit=x_unit), frames
    # no _IRC_Full_trj.xyz (single-direction runs never write one): backward steps (reversed),
    # the TS / start, then the forward steps — ORCA's _IRC_B/_IRC_F_trj.xyz do not contain it
    halves = []
    for tag in ("B", "F"):
        f = base.with_name(f"{base.name}_IRC_{tag}_trj.xyz")
        try:
            halves.append(_read_frames(f) if f.is_file() else [])
        except Exception:  # noqa: BLE001
            halves.append([])
    back, fwd = halves
    if ts_geometry is not None and (back or fwd) and len(back) + 1 + len(fwd) == n:
        frames = (list(reversed(back))
                  + [Frame(molecule=ts_geometry, energy=float(energies[ref]), comment=ref_label)]
                  + fwd)
        if ref == len(back) and _energies_match(frames, energies, tol=5e-6):
            for k, f in enumerate(frames):
                f.comment = f"IRC step {int(step_x[k]):+d}"
            labels = {ref: ref_label}
            if back:
                labels[0] = "IRC-B"
            if fwd:
                labels[n - 1] = "IRC-F"
            sources += [f"{base.name}_IRC_{t}_trj.xyz" for t, h in (("B", back), ("F", fwd)) if h]
            return ReactionPath("irc", x, energies, x.copy(), ts_point=ts_point, frame_labels=labels,
                                sources=sources, overshoot=over, x_unit=x_unit), frames
    # sparse: TS / start + whichever end points still exist
    frames: list[Frame] = []
    fx: list[float] = []
    labels = {}
    end_b = _single(base.with_name(f"{base.name}_IRC_B.xyz"))
    end_f = _single(base.with_name(f"{base.name}_IRC_F.xyz"))
    if end_b is not None:
        labels[len(frames)] = "IRC-B"
        frames.append(Frame(molecule=end_b.molecule, energy=float(energies[0]), comment="IRC-B"))
        fx.append(float(x[0]))
        sources.append(f"{base.name}_IRC_B.xyz")
    if ts_geometry is not None:
        labels[len(frames)] = ref_label
        frames.append(Frame(molecule=ts_geometry, energy=float(energies[ref]), comment=ref_label))
        fx.append(float(x[ref]))
    if end_f is not None:
        labels[len(frames)] = "IRC-F"
        frames.append(Frame(molecule=end_f.molecule, energy=float(energies[-1]), comment="IRC-F"))
        fx.append(float(x[-1]))
        sources.append(f"{base.name}_IRC_F.xyz")
    path = ReactionPath("irc", x, energies, np.asarray(fx, dtype=float), ts_point=ts_point,
                        frame_labels=labels, sources=sources, sparse=True, overshoot=over, x_unit=x_unit)
    return path, frames


# ---------------------------------------------------------------------------- NEB
def parse_neb_summary(text: str) -> dict | None:
    """Images (distance Å, energy Eh, CI row) and the NEB-TS row from an NEB output."""
    lines = text.splitlines()
    start = _last_block(lines, "PATH SUMMARY", exclude_prefix="IRC")
    if start is None:
        return None
    # the table with a distance column (NEB / NEB-CI part)
    dist_start = None
    for i, line in enumerate(lines):
        if "PATH SUMMARY" in line and "IRC" not in line and "FOR NEB" not in line:
            dist_start = i
    dist, e_img, ci, hei = [], [], None, None
    if dist_start is not None:
        started = False
        for line in lines[dist_start + 1:]:
            m = _NEB_ROW_DIST.match(line)
            if m:
                started = True
                dist.append(float(m.group(2)))
                e_img.append(float(m.group(3)))
                if m.group(7) and "HEI" in m.group(7):
                    hei = len(e_img) - 1
                elif m.group(7):
                    ci = len(e_img) - 1
            elif started and line.strip():
                break
    ts_e = None
    ts_after = None  # image index after which the TS row is printed
    if "FOR NEB-TS" in lines[start]:
        started = False
        last_img = -1
        tmp_e: list[float] = []
        for line in lines[start + 1:]:
            m = _NEB_ROW.match(line)
            if m:
                started = True
                if m.group(1) == "TS":
                    ts_e = float(m.group(2))
                    ts_after = last_img
                else:
                    last_img = int(m.group(1))
                    tmp_e.append(float(m.group(2)))
                    if m.group(6) and "CI" in m.group(6):
                        ci = last_img
            elif started and line.strip():
                break
        if not e_img:
            e_img = tmp_e
    if not e_img:
        return None
    return {"dist": np.asarray(dist, dtype=float) if dist else None,
            "energies": np.asarray(e_img, dtype=float), "ci": ci, "hei": hei, "ts_energy": ts_e,
            "ts_after": ts_after}


def read_interp(path: Path) -> list[dict]:
    """Iterations of an ORCA ``.interp`` / ``.final.interp`` file.

    Each item: ``{"images": (x Å, dE Eh), "interp": (x Å, dE Eh)}`` — energies relative to
    image 0 as ORCA writes them.
    """
    out: list[dict] = []
    cur: dict | None = None
    mode = None
    for raw in read_text(path).splitlines():
        line = raw.strip()
        if line.startswith("Iteration"):
            cur = {"images": ([], []), "interp": ([], [])}
            out.append(cur)
            mode = None
            continue
        if line.startswith("Images"):
            mode = "images"
            continue
        if line.startswith("Interp"):
            mode = "interp"
            continue
        if cur is None or mode is None or not line:
            continue
        parts = line.split()
        if len(parts) >= 3:
            try:
                d_bohr, de = float(parts[1]), float(parts[2])
            except ValueError:
                continue
            cur[mode][0].append(d_bohr * BOHR_TO_ANGSTROM)
            cur[mode][1].append(de)
    return [{k: (np.asarray(v[0]), np.asarray(v[1])) for k, v in it.items()} for it in out]


def _position_between(geom: np.ndarray, a: np.ndarray, b: np.ndarray, xa: float, xb: float) -> float:
    da = float(np.linalg.norm(geom - a))
    db = float(np.linalg.norm(geom - b))
    if da + db < 1e-9:
        return xa
    return xa + (xb - xa) * da / (da + db)


def build_neb_path(out_path: Path, text: str) -> tuple[ReactionPath, list[Frame]] | None:
    summary = parse_neb_summary(text)
    if summary is None:
        return None
    base = out_path.with_suffix("")
    sources = [out_path.name]
    energies = summary["energies"]
    n = len(energies)
    images: list[Frame] = []
    mep = base.with_name(f"{base.name}_MEP_trj.xyz")
    if mep.is_file():
        try:
            fr = _read_frames(mep)
            # ORCA writes _MEP_trj.xyz during the iterations, so its geometries can be one step
            # behind the converged table (energies off by up to a few kcal/mol): keep the table's
            # energies for the profile, take the geometries, reject anything clearly unrelated.
            if len(fr) == n and _energies_match(fr, energies, tol=1e-2):
                images = fr
                sources.append(mep.name)
        except Exception:  # noqa: BLE001
            images = []
    # x along the path
    x = summary["dist"]
    curve = None
    history: list[tuple[np.ndarray, np.ndarray]] = []
    final = base.with_name(f"{base.name}.final.interp")
    if final.is_file():
        try:
            it = read_interp(final)[-1]
            xi, dei = it["images"]
            if x is None and len(xi) == n:
                x = xi
            cx, cde = it["interp"]
            if len(cx):
                curve = (cx, energies[0] + cde)
            sources.append(final.name)
        except Exception:  # noqa: BLE001
            pass
    hist_file = base.with_name(f"{base.name}.interp")
    if hist_file.is_file():
        try:
            history = [(it["images"][0], energies[0] + it["images"][1]) for it in read_interp(hist_file)
                       if len(it["images"][0])]
        except Exception:  # noqa: BLE001
            history = []
    if x is None or len(x) != n:
        if images:
            steps = [np.linalg.norm(images[k + 1].molecule.coords - images[k].molecule.coords) for k in range(n - 1)]
            x = np.concatenate([[0.0], np.cumsum(steps)])
        else:
            x = np.arange(n, dtype=float)
    ci = summary["ci"]
    hei = summary.get("hei")
    labels: dict[int, str] = {}
    frames: list[Frame] = []
    fx: list[float] = []
    for k, f in enumerate(images):
        f.comment = f"NEB image {k}"
        frames.append(f)
        fx.append(float(x[k]))
    if images:
        labels[0] = "reactant"
        labels[n - 1] = "product"
        if ci is not None:
            labels[ci] = "CI"
        elif hei is not None:
            labels[hei] = "HEI"
    ts_refined = None
    ts_frame = _single(base.with_name(f"{base.name}_NEB-TS_converged.xyz"))
    ts_e = summary["ts_energy"]
    if ts_frame is not None and ts_frame.energy is not None:
        ts_e = float(ts_frame.energy)
    if ts_e is not None:
        after = summary["ts_after"] if summary["ts_after"] is not None else (ci if ci is not None else 0)
        after = max(0, min(n - 2, after))
        if ts_frame is not None and images:
            ts_x = _position_between(ts_frame.molecule.coords, images[after].molecule.coords,
                                     images[after + 1].molecule.coords, float(x[after]), float(x[after + 1]))
        else:
            ts_x = float(x[ci]) if ci is not None else float(x[after])
        ts_refined = (ts_x, ts_e)
        if ts_frame is not None:
            pos = after + 1 if images else len(frames)
            frames.insert(pos, Frame(molecule=ts_frame.molecule, energy=ts_e, comment="NEB-TS"))
            fx.insert(pos, ts_x)
            labels = {(k + 1 if k >= pos else k): v for k, v in labels.items()}
            labels[pos] = "TS"
            sources.append(f"{base.name}_NEB-TS_converged.xyz")
    path = ReactionPath("neb", np.asarray(x, dtype=float), energies, np.asarray(fx, dtype=float),
                        ts_point=ci if ci is not None else hei, ts_refined=ts_refined, curve=curve, history=history,
                        frame_labels=labels, sources=sources, sparse=not images)
    return path, frames


# ---------------------------------------------------------------------------- entry points
def detect_path_kind(text: str) -> str | None:
    if "IRC PATH SUMMARY" in text:
        return "irc"
    if re.search(r"^\s*PATH SUMMARY", text, flags=re.MULTILINE):
        return "neb"
    return None


def load_reaction_path(out_path: Path, ts_geometry: Molecule | None = None, *,
                       summary: str | None = None) -> tuple[ReactionPath, list[Frame]] | None:
    """IRC or NEB path of an ORCA output, or ``None`` when the output is neither.

    ``summary``: the output's path-summary tables as collected by ``parse_orca_output``
    (``OrcaResult.path_summary``); then the output is not read again. Without it the whole
    file is read."""
    text = summary if summary is not None else read_text(out_path)
    if not text:
        return None
    kind = detect_path_kind(text)
    if kind == "irc":
        return build_irc_path(Path(out_path), text, ts_geometry)
    if kind == "neb":
        return build_neb_path(Path(out_path), text)
    return None


def path_from_trajectory(path: Path, frames: list[Frame]) -> ReactionPath | None:
    """A path straight from ``*_IRC_Full_trj.xyz`` or ``*_MEP_trj.xyz`` opened on its own."""
    name = Path(path).name
    if not name.endswith(("_IRC_Full_trj.xyz", "_MEP_trj.xyz")) or len(frames) < 2:
        return None  # decide by name first: touching every frame of a huge MD file would parse it
    lazy_e = getattr(frames, "energies", None)  # indexed file: energies without parsing frames
    if lazy_e is not None:
        e = np.asarray(lazy_e, dtype=float)
        if not np.isfinite(e).all():
            return None
    else:
        if any(f.energy is None for f in frames):
            return None
        e = np.asarray([f.energy for f in frames], dtype=float)
    if name.endswith("_IRC_Full_trj.xyz"):
        ts = int(np.argmax(e))
        x = np.arange(len(e), dtype=float) - ts
        return ReactionPath("irc", x, e, x.copy(), ts_point=ts,
                            frame_labels={0: "IRC-B", ts: "TS", len(e) - 1: "IRC-F"}, sources=[name])
    if name.endswith("_MEP_trj.xyz"):
        steps = [np.linalg.norm(frames[k + 1].molecule.coords - frames[k].molecule.coords)
                 for k in range(len(frames) - 1)]
        x = np.concatenate([[0.0], np.cumsum(steps)])
        ci = int(np.argmax(e))
        return ReactionPath("neb", x, e, x.copy(), ts_point=ci,
                            frame_labels={0: "reactant", ci: "CI", len(e) - 1: "product"}, sources=[name])
    return None
