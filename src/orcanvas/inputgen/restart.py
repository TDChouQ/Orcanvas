"""A new input that goes on from an existing ORCA output (no Qt).

The input ORCA echoed in the output is taken as it is; only what the restart is about changes: the
coordinates (last structure, or a structure displaced along a normal mode), the task words when asked for,
and ``! MORead`` with ``%moinp`` for the old orbitals.  Constraints, solvent, basis blocks, … stay as written.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from orcanvas.core.units import BOHR_TO_ANGSTROM
from orcanvas.inputgen.builder import FOLLOWUP_LINK, FOLLOWUP_MARK, followup_name
from orcanvas.io.orca_types import OrcaResult
from orcanvas.io.textenc import read_text

#: "keep": the task of the old input; the others replace the optimisation / frequency words
TASKS = ("keep", "opt_freq", "optts_freq", "freq", "sp")
_TASK_WORDS = {"opt_freq": ("Opt", "Freq"), "optts_freq": ("OptTS", "Freq"), "freq": ("Freq",), "sp": ()}
_OPT_WORDS = frozenset({"OPT", "COPT", "OPTTS", "GDIIS-OPT", "GDIIS-COPT", "L-OPT", "L-OPTH", "OPTH", "SP", "ENERGY"})
_OPT_LEVELS = frozenset({"LOOSEOPT", "NORMALOPT", "TIGHTOPT", "VERYTIGHTOPT", "CRUDEOPT", "SLOPPYOPT"})
_FREQ_WORDS = frozenset({"FREQ", "ANFREQ", "NUMFREQ"})
#: jobs that make many structures: "the last one" is not a point to go on from
_PATH_WORDS = ("NEB", "ZOOM-NEB", "IRC", "GOAT", "MD", "L-MD", "SCAN", "DHS")
#: the default size of the push: the atom that moves most moves this far (Å)
DEFAULT_AMPLITUDE = 0.2
IMAGINARY_BELOW = -10.0                # cm-1

_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eEdD][-+]?\d+)?"
_ATOM_RE = re.compile(rf"^(\s*[A-Za-z]{{1,2}}\S*\s+)({_NUMBER})(\s+)({_NUMBER})(\s+)({_NUMBER})(.*)$")


class RestartError(ValueError):
    """``code``: "not_orca", "no_input", "no_structure", "path_job", "compound", "no_modes", "bad_mode",
    "same_name", "no_orbitals"."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(ERROR_EN[code].format(detail=detail))
        self.code, self.detail = code, detail


ERROR_EN = {
    "not_orca": "Only ORCA outputs can be continued.",
    "no_input": "The output does not contain the input it was run with.",
    "no_structure": "The output does not contain a structure.",
    "path_job": "{detail} makes many structures; there is no single one to go on from.",
    "compound": "The input is a %compound script; write the next step by hand.",
    "no_modes": "The output has no normal modes to displace the structure along.",
    "bad_mode": "There is no vibration number {detail}.",
    "same_name": "The new input needs another name than the old one ({detail}): ORCA would overwrite the files it reads.",
    "no_orbitals": "The orbital file {detail} does not exist.",
}


@dataclass
class Source:
    """What an output offers to go on from."""

    path: Path
    result: OrcaResult
    symbols: list[str]
    coords: np.ndarray
    #: numbers of the imaginary modes, strongest first
    imaginary: list[int] = field(default_factory=list)
    gbw: Path | None = None
    is_ts: bool = False

    @property
    def displace(self) -> int | None:
        """The mode to push along: the imaginary one of a minimum, the second one of a transition state."""
        wrong = self.imaginary[1:] if self.is_ts else self.imaginary
        return wrong[0] if wrong else None

    @property
    def reason(self) -> str:
        """Why one would go on: "imaginary", "not_converged", "stopped" or "finished"."""
        if self.displace is not None:
            return "imaginary"
        if self.result.opt_status == "not_converged":
            return "not_converged"
        return "finished" if self.result.terminated_normally else "stopped"


def read_source(path: str | Path, step: int | None = None) -> Source:
    from orcanvas.io.outputs import is_gaussian_file, parse_steps

    p = Path(path).absolute()
    if is_gaussian_file(p):
        raise RestartError("not_orca")
    steps = parse_steps(p)
    r = steps[-1 if step is None else max(0, min(step, len(steps)) - 1)]
    if not r.input_text.strip():
        raise RestartError("no_input")
    if re.search(r"(?im)^\s*%compound\b", r.input_text):
        raise RestartError("compound")
    many = [j for j in r.job_types if j.startswith(_PATH_WORDS)] or (["SCAN"] if r.scan_parameters else [])
    if many:
        raise RestartError("path_job", ", ".join(many))
    if not r.geometries:
        raise RestartError("no_structure")
    mol = r.geometries[-1]
    s = Source(p, r, list(mol.symbols), np.asarray(mol.coords, float), is_ts="OPTTS" in r.job_types)
    v = r.vibrations
    if v is not None and v.modes is not None and v.modes.shape[1] == len(s.symbols):
        found = [int(i) for i in np.flatnonzero(np.asarray(v.frequencies) < IMAGINARY_BELOW)]
        s.imaginary = sorted(found, key=lambda i: v.frequencies[i])
    gbw = p.with_name(p.stem + r.file_suffix + ".gbw")
    s.gbw = gbw if gbw.is_file() else None
    return s


def displaced(source: Source, mode: int, amplitude: float = DEFAULT_AMPLITUDE) -> np.ndarray:
    """The structure pushed along a normal mode; the atom that moves most moves ``amplitude`` Å
    (negative: the other way)."""
    v = source.result.vibrations
    if v is None or v.modes is None or v.modes.shape[1] != len(source.symbols):
        raise RestartError("no_modes")
    if not 0 <= mode < len(v.modes) or not np.any(v.modes[mode]):
        raise RestartError("bad_mode", str(mode))
    vec = np.asarray(v.modes[mode], float)
    return source.coords + vec * (amplitude / np.sqrt((vec ** 2).sum(axis=1)).max())


# ---------------------------------------------------------------------- text of the input
def _code(line: str) -> str:
    return line.split("#", 1)[0].strip()


def _coordinate_section(lines: list[str]) -> tuple[int, int, str] | None:
    """(first line, line after the last, kind) of the coordinates; kind: "xyz", "file", "other", "%coords"."""
    for i, raw in enumerate(lines):
        s = _code(raw)
        if s.startswith("*"):
            words = s.lstrip("*").split()
            kind = words[0].lower() if words else ""
            if kind in ("xyzfile", "molfile", "sdffile", "gzmtfile", "pdbfile"):
                return i, i + 1, "file"
            for j in range(i + 1, len(lines)):
                if _code(lines[j]).startswith("*"):
                    return i, j + 1, "xyz" if kind == "xyz" else "other"
            return i, len(lines), "xyz" if kind == "xyz" else "other"
        if s.lower().startswith("%coords"):
            inside = False
            for j in range(i + 1, len(lines)):
                w = _code(lines[j]).lower()
                if w == "coords":
                    inside = True
                elif w == "end":
                    if not inside:
                        return i, j + 1, "%coords"
                    inside = False
            return i, len(lines), "%coords"
    return None


def _charge_multiplicity(lines: list[str], kind: str, result: OrcaResult) -> tuple[int, int]:
    if kind == "%coords":
        text = "\n".join(_code(x) for x in lines).lower()
        q, m = (re.search(rf"\b{k}\s+([-+]?\d+)", text) for k in ("charge", "mult"))
        if q and m:
            return int(q.group(1)), int(m.group(1))
    else:
        words = _code(lines[0]).lstrip("*").split()
        try:
            return int(words[1]), int(words[2])
        except (IndexError, ValueError):
            pass
    return result.charge or 0, result.multiplicity or 1


def _keywords(lines: list[str]) -> set[str]:
    return {w.upper() for x in lines if _code(x).startswith("!") for w in _code(x)[1:].split()}


def replace_structure(text: str, symbols, coords, result: OrcaResult) -> str:
    """The input with other coordinates.  In an ``* xyz`` block of the same atoms only the numbers change, so
    that isotopes, fragments and basis sets written on the atoms' lines stay."""
    lines = text.splitlines()
    found = _coordinate_section(lines)
    if found is None:
        raise RestartError("no_input")
    a, b, kind = found
    unit = 1.0 / BOHR_TO_ANGSTROM if "BOHRS" in _keywords(lines) else 1.0
    xyz = np.asarray(coords, float) * unit
    if kind == "xyz":
        at = [i for i in range(a + 1, b) if _ATOM_RE.match(lines[i])]
        names = [re.match(r"\s*([A-Za-z]{1,2})", lines[i]).group(1).capitalize() for i in at]
        if names == [s.capitalize() for s in symbols]:
            out = list(lines)
            for i, (x, y, z) in zip(at, xyz):
                m = _ATOM_RE.match(lines[i])
                out[i] = f"{m.group(1).rstrip():<4s} {x:14.8f} {y:14.8f} {z:14.8f}{m.group(7).rstrip()}"
            return "\n".join(out) + "\n"
    q, m = _charge_multiplicity(lines[a:b], kind, result)
    block = [f"* xyz {q} {m}", *(f"  {s:<2s} {x:14.8f} {y:14.8f} {z:14.8f}" for s, (x, y, z) in zip(symbols, xyz)), "*"]
    return "\n".join(lines[:a] + block + lines[b:]) + "\n"


def _first_keyword_line(lines: list[str]) -> int:
    return next((i for i, x in enumerate(lines) if _code(x).startswith("!")), -1)


def _drop_words(lines: list[str], words) -> list[str]:
    out = []
    for x in lines:
        if _code(x).startswith("!"):
            head, sep, comment = x.partition("#")
            kept = [w for w in head.strip()[1:].split() if w.upper() not in words]
            x = "! " + " ".join(kept) + (f"  {sep}{comment}" if sep else "")
            if not kept and not sep:
                continue
        out.append(x)
    return out


#: %geom settings that only help a transition state search; in the optimisation of a minimum they cost a full
#: Hessian every few steps (Recalc_Hess) or follow the wrong mode (TS_Mode)
_TS_SETTINGS = re.compile(
    r"(?i)[ \t]*\b(?:(?:Calc_Hess|NumHess)[ \t]+\w+|Recalc_Hess[ \t]+\d+"
    r"|(?:TS_Mode|TS_Active_Atoms|Hybrid_Hess)\s*\{[^}]*\}(?:[ \t]*end\b)?)[ \t]*")


def _drop_ts_settings(text: str) -> str:
    kept = []
    for line in text.splitlines():
        code, sep, comment = line.partition("#")
        new = _TS_SETTINGS.sub(" ", code)
        if new != code and not (new + comment).strip():
            continue
        kept.append((new.rstrip() if new != code else code) + sep + comment)
    return re.sub(r"(?im)^[ \t]*%geom\s+end[ \t]*\n", "", "\n".join(kept) + "\n")


def set_task(text: str, task: str) -> str:
    """Another task on the ``!`` line; the convergence level of the optimisation stays when there still is one."""
    if task == "keep":
        return text
    lines = text.splitlines()
    have = _keywords(lines)
    new = list(_TASK_WORDS[task])
    if "Freq" in new and "NUMFREQ" in have:
        new[new.index("Freq")] = "NumFreq"
    drop = _OPT_WORDS | _FREQ_WORDS | (frozenset() if task in ("opt_freq", "optts_freq") else _OPT_LEVELS)
    if task == "opt_freq" and "OPTTS" in have:
        lines = _drop_ts_settings("\n".join(lines)).splitlines()
    if task == "opt_freq" and have & _OPT_LEVELS:
        new.remove("Opt")                          # TightOpt says it already
    lines = _drop_words(lines, drop)
    at = _first_keyword_line(lines)
    if new:
        if at < 0:
            lines.insert(0, "! " + " ".join(new))
        else:
            head, sep, comment = lines[at].partition("#")
            lines[at] = f"{head.rstrip()} {' '.join(new)}" + (f"  {sep}{comment}" if sep else "")
    return "\n".join(lines) + "\n"


def set_moread(text: str, orbitals: str) -> str:
    """``! MORead`` and ``%moinp "orbitals"``, in place of any other guess."""
    lines = [x for x in _drop_words(text.splitlines(), {"MOREAD", "AUTOSTART", "NOAUTOSTART", "PMODEL", "PATOM",
                                                        "HUECKEL", "HCORE"})
             if not _code(x).lower().startswith("%moinp")]
    lines = [re.sub(r"(?i)\bguess\s+\w+", "Guess MORead", x) if re.match(r"(?i)\s*(%scf\b.*\s)?guess\s+\w+", x)
             else x for x in lines]
    at = _first_keyword_line(lines)
    lines[at + 1:at + 1] = ["! MORead", f'%moinp "{orbitals}"']
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------- the whole restart
def free_name(path: Path, tail: str = "_restart") -> Path:
    """``job_restart.inp``, or ``job_restart2.inp``, … next to the output: nothing of that name exists."""
    stem = re.sub(rf"{re.escape(tail)}\d*$", "", path.stem)
    k = 1
    while True:
        p = path.with_name(f"{stem}{tail}{k if k > 1 else ''}.inp")
        if not any(p.with_suffix(x).exists() for x in (".inp", ".out", ".gbw")):
            return p
        k += 1


def build(source: Source, *, target: str | Path, mode: int | None = None, amplitude: float = DEFAULT_AMPLITUDE,
          task: str = "keep", orbitals: bool = False) -> str:
    """The text of the new input ``target`` (used for the names in it; nothing is written)."""
    target = Path(target).absolute()
    old = source.path.stem + source.result.file_suffix
    if target.parent == source.path.parent and target.stem.lower() in (source.path.stem.lower(), old.lower()):
        raise RestartError("same_name", target.stem)
    coords = source.coords if mode is None else displaced(source, mode, amplitude)
    text = replace_structure(source.result.input_text, source.symbols, coords, source.result)
    text = set_task(text, task)
    if orbitals:
        if source.gbw is None:
            raise RestartError("no_orbitals", old + ".gbw")
        try:
            name = Path(os.path.relpath(source.gbw, target.parent)).as_posix()
        except ValueError:                          # another drive
            name = source.gbw.as_posix()
        text = set_moread(text, name)
    if _followup_text(source, target):
        text = text.replace(followup_name(source.path.stem), followup_name(target.stem))
    else:
        text = "\n".join(x for x in text.splitlines() if not x.strip().startswith(FOLLOWUP_LINK)) + "\n"
    note = "last structure" if mode is None else \
        f"displaced {amplitude:+g} A along mode {mode} ({source.result.vibrations.frequencies[mode]:.1f} cm-1)"
    text = re.sub(r"\A(?:# continues [^\n]*\n)+", "", text)            # what the old input said about its own start
    return f"# continues {source.path.name}: {note}\n{text}"


def _followup_text(source: Source, target: Path) -> str:
    """The single point the calculation setup chained to the old input, for the new one ("" without)."""
    old = source.path.with_name(followup_name(source.path.stem))
    linked = any(x.strip().startswith(FOLLOWUP_LINK) and old.name in x for x in source.result.input_text.splitlines())
    if not linked or not old.is_file():
        return ""
    text = read_text(old)
    if not text.startswith(FOLLOWUP_MARK):
        return ""
    stem = re.escape(source.path.stem)
    return re.sub(rf"(?<![\w-]){stem}(?=\.(inp|xyz)\b)", lambda _m: target.stem, text)


def write(source: Source, target: str | Path, text: str) -> list[Path]:
    """Write the new input, and the follow-up single point when the old one had one."""
    target = Path(target).absolute()
    if target == source.path.with_suffix(".inp"):
        raise RestartError("same_name", target.stem)
    target.write_text(text, encoding="utf-8", newline="\n")
    out = [target]
    follow = _followup_text(source, target)
    if follow and FOLLOWUP_LINK in text:
        p = target.with_name(followup_name(target.stem))
        p.write_text(follow, encoding="utf-8", newline="\n")
        out.append(p)
    return out
