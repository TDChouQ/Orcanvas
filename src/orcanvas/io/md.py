"""Molecular-dynamics trajectories: ORCA 6.1 ``%md`` (SANDY) and CP2K AIMD.

ORCA writes the positions to the file named in ``Dump Position ... Filename "x.xyz"`` (comment:
``# ORCA AIMD Position Step 12, t=6.00 fs, E_Pot=-53605.78 kJ mol^-1, Unit is Angstrom``) and
the energies of every step to ``<base>-md-ener.csv`` (``;``-separated, Eh and K).
CP2K writes ``<project>-pos-1.xyz`` (comment ``i = 12, time = 6.000, E = -76.4``) and
``<project>-1.ener`` (step, time fs, kinetic Eh, temperature K, potential Eh, conserved Eh, ...).

Qt-free.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from orcanvas.core.molecule import Frame
from orcanvas.io.textenc import read_text

KJMOL_PER_EH = 2625.4996394799

_ORCA_COMMENT = re.compile(
    r"Step\s+(\d+),\s*t\s*=\s*([-+\d.eE]+)\s*fs,\s*E_Pot\s*=\s*([-+\d.eE]+)\s*kJ", re.IGNORECASE)
_CP2K_COMMENT = re.compile(
    r"i\s*=\s*(\d+),\s*time\s*=\s*([-+\d.eE]+),\s*E\s*=\s*([-+\d.eE]+)", re.IGNORECASE)
_DUMP_RE = re.compile(r'Dump:\s*Will write Position data.*?to\s+"([^"]+)"', re.IGNORECASE)
_DUMP_INPUT_RE = re.compile(r'Dump\s+Position\b.*?Filename\s+"([^"]+)"', re.IGNORECASE)

#: quantity key → column names that may hold it (ORCA csv, CP2K .ener)
_ORCA_COLUMNS = {"step": "Step", "time": "Sim. Time", "temp": "Temp", "e_kin": "E_Kin",
                 "e_pot": "E_Pot", "e_tot": "E_Tot", "cons": "Cons.Qty"}

#: quantities that are energies in Eh (the rest: temperature in K)
ENERGY_KEYS = ("e_pot", "e_kin", "e_tot", "cons")


@dataclass
class MDData:
    """Time axis and thermodynamic data of an MD run."""

    #: simulation time (fs) and step number of every frame of the document
    frame_time: np.ndarray
    frame_step: np.ndarray
    #: every step from the energy file: ``"time"`` (fs) plus any of ``temp`` (K), ``e_pot``,
    #: ``e_kin``, ``e_tot``, ``cons`` (Eh). When there is no energy file this holds the frames'
    #: own potential energies.
    table: dict[str, np.ndarray] = field(default_factory=dict)
    program: str = "orca"
    sources: list[str] = field(default_factory=list)

    def quantities(self) -> list[str]:
        return [k for k in ("e_pot", "e_tot", "temp", "e_kin", "cons")
                if k in self.table and np.isfinite(self.table[k]).any()]


def frame_info(comment: str) -> tuple[int, float, float | None, str] | None:
    """``(step, time fs, potential energy Eh, program)`` from an MD xyz comment line."""
    m = _ORCA_COMMENT.search(comment)
    if m:
        return int(m.group(1)), float(m.group(2)), float(m.group(3)) / KJMOL_PER_EH, "orca"
    m = _CP2K_COMMENT.search(comment)
    if m:
        return int(m.group(1)), float(m.group(2)), float(m.group(3)), "cp2k"
    return None


def is_md_trajectory(frames) -> bool:
    if hasattr(frames, "md"):  # LazyFrames
        return frames.md is not None
    return len(frames) >= 2 and frame_info(frames[0].comment or "") is not None \
        and frame_info(frames[-1].comment or "") is not None


def _num(text: str) -> float:
    text = text.strip()
    if not text:
        return float("nan")
    try:
        return float(text)
    except ValueError:
        return float("nan")


def read_orca_md_csv(path: Path) -> dict[str, np.ndarray]:
    """``<base>-md-ener.csv`` → quantity arrays (time in fs, energies in Eh, temperature in K)."""
    header: list[str] | None = None
    body: list[str] = []
    for raw in read_text(path).splitlines():
        if not raw.strip():
            continue
        if raw.lstrip().startswith("#"):
            header = [c.strip() for c in raw.lstrip()[1:].split(";")]
            continue
        body.append(raw)
    if header is None or not body:
        return {}
    width = len(header)
    # empty cells (first row) become NaN; one vectorised conversion instead of a Python loop
    cells = ";".join(";".join((r.split(";") + [""] * width)[:width]) for r in body).split(";")
    arr = np.asarray([c.strip() or "nan" for c in cells], dtype=object)
    try:
        arr = arr.astype(np.float64).reshape(len(body), width)
    except ValueError:
        arr = np.asarray([_num(c) for c in cells], dtype=np.float64).reshape(len(body), width)
    out: dict[str, np.ndarray] = {}
    for key, name in _ORCA_COLUMNS.items():
        if name in header:
            out[key] = arr[:, header.index(name)]
    return out


def read_cp2k_ener(path: Path) -> dict[str, np.ndarray]:
    """CP2K ``*-1.ener`` → quantity arrays (step, time fs, e_kin, temp, e_pot, cons)."""
    data = []
    for raw in read_text(path).splitlines():
        if raw.lstrip().startswith("#") or not raw.strip():
            continue
        parts = raw.split()
        if len(parts) >= 6:
            data.append([_num(p) for p in parts[:6]])
    if not data:
        return {}
    a = np.asarray(data)
    return {"step": a[:, 0], "time": a[:, 1], "e_kin": a[:, 2], "temp": a[:, 3], "e_pot": a[:, 4],
            "cons": a[:, 5], "e_tot": a[:, 2] + a[:, 4]}


def md_from_frames(frames: list[Frame], energy_file: Path | None = None) -> MDData | None:
    """Time axis from the frames' comments, plus the energy file when there is one."""
    pre = getattr(frames, "md", None)  # LazyFrames: the index already parsed every comment
    if hasattr(frames, "comments") and pre is None:
        return None  # an indexed file whose comments are not MD comments
    if pre is not None:
        first = frame_info(frames.comments[0])
        if first is None:
            return None
        steps, times, program = pre["step"], pre["time"], first[3]
        epot = pre["e_pot"]
    else:
        info = [frame_info(f.comment or "") for f in frames]
        if not info or any(i is None for i in info):
            return None
        steps = np.asarray([i[0] for i in info], dtype=float)
        times = np.asarray([i[1] for i in info], dtype=float)
        program = info[0][3]
        epot = np.asarray([np.nan if i[2] is None else i[2] for i in info], dtype=float)
        for f, i in zip(frames, info):
            if i[2] is not None:
                f.energy = i[2]
    table: dict[str, np.ndarray] = {}
    sources: list[str] = []
    if energy_file is not None and energy_file.is_file():
        try:
            table = read_orca_md_csv(energy_file) if program == "orca" else read_cp2k_ener(energy_file)
            if table:
                sources.append(energy_file.name)
        except Exception:  # noqa: BLE001 - fall back to the frames' own energies
            table = {}
    if "time" not in table:
        table = {"time": times, "step": steps, "e_pot": epot}
    return MDData(frame_time=times, frame_step=steps, table=table, program=program, sources=sources)


def orca_md_dump_file(out_path: Path, text: str) -> Path | None:
    """Position file of an ORCA MD run, from the ``Dump`` line of its output."""
    for rx in (_DUMP_RE, _DUMP_INPUT_RE):
        m = rx.search(text)
        if m:
            cand = Path(out_path).with_name(Path(m.group(1)).name)
            if cand.is_file():
                return cand
    return None


def is_orca_md_output(text: str) -> bool:
    return "Scriptable Nuclear Dynamics" in text or "orca_md -orca" in text


def orca_energy_file(out_path: Path) -> Path:
    base = Path(out_path).with_suffix("")
    return base.with_name(f"{base.name}-md-ener.csv")


def sibling_energy_file(traj: Path) -> Path | None:
    """Energy file next to a trajectory opened on its own."""
    name = traj.name
    if name.endswith("-pos-1.xyz"):  # CP2K
        cand = traj.with_name(name[: -len("-pos-1.xyz")] + "-1.ener")
        return cand if cand.is_file() else None
    csvs = sorted(traj.parent.glob("*-md-ener.csv"))
    if len(csvs) == 1:
        return csvs[0]
    stem = traj.stem
    for c in csvs:  # e.g. job_traj.xyz next to job-md-ener.csv
        if stem.startswith(c.name[: -len("-md-ener.csv")]):
            return c
    return None
