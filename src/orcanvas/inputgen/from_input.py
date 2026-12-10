"""Read the settings of an existing ORCA input back into a :class:`JobSpec` (no Qt).

Rule: nothing is dropped. Keywords and blocks the form understands become form fields;
everything else stays as extra keywords / extra ``%`` blocks, so regenerating the input
gives an equivalent file (keyword order may differ). A task block (``%tddft``, ``%irc``,
``%neb``, ``%md``) is only taken over when every line in it is understood; otherwise it is
kept verbatim and its task keyword is kept as an extra keyword, so the form does not write
a second block for it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

import numpy as np

from orcanvas.core.molecule import Molecule
from orcanvas.inputgen.blocks import Block, split_blocks
from orcanvas.inputgen.builder import (
    FOLLOWUP_LINK,
    FOLLOWUP_MARK,
    FOLLOWUP_TASKS,
    FREQ_TASKS,
    Constraint,
    JobSpec,
    ScanCoordinate,
    _aux_c_basis,
    block_body,
    followup_name,
    is_dlpno_method,
    is_surff_method,
)
from orcanvas.inputgen.catalog import (
    BASIS_SETS,
    INTEGRATION_GRIDS,
    IRC_DIRECTIONS,
    MD_THERMOSTATS,
    METHOD_BY_KEYWORD,
    OPT_CONVERGENCE_TASKS,
    PNO_PRESETS,
    SCF_CONVERGENCE,
    SCF_SOLVERS,
    TASKS,
)
from orcanvas.inputgen.versions import FEATURE_SIMPLE_KEYWORDS
from orcanvas.io.textenc import read_text

_BASIS_RE = re.compile(
    r"^(def2-|ma-def2-|dkh-def2-|zora-def2-|cc-p|aug-cc-p|jun-cc-p|may-cc-p|pc-?s?seg-|aug-pc|pcj-|"
    r"6-31|6-311|3-21|sto-3g|x2c-|sarc|ano-|aug-ano|saug-|minix|mini$|midi)", re.IGNORECASE)
_SOLV_RE = re.compile(r"^(CPCM|SMD)\(([^)]*)\)$", re.IGNORECASE)
_PAL_RE = re.compile(r"^PAL(\d+)$", re.IGNORECASE)
_DISP = {"D3BJ": "D3BJ", "D3": "D3BJ", "D3ZERO": "D3ZERO", "D4": "D4"}
_TASK_WORDS = {w.upper(): k for k, ws in TASKS.items() for w in ws}   # OPT, FREQ, OPTTS, NMR, …
#: keyword sets -> task (checked longest first)
_TASK_SETS: list[tuple[frozenset[str], str]] = sorted(
    ((frozenset(w.upper() for w in ws), k) for k, ws in TASKS.items() if ws and k != "scan"),
    key=lambda t: -len(t[0]))


@dataclass
class ReadBack:
    spec: JobSpec
    #: translation codes of things the user should know (kept as extra text, file not found, …)
    notes: list[tuple[str, dict]] = field(default_factory=list)


def _num(text: str) -> float:
    return float(re.sub(r"_(k|fs|ps)$", "", text.strip(), flags=re.IGNORECASE))


def _lines(b: Block) -> list[str]:
    """Body lines of a block (see :func:`builder.block_body`), stripped, comments removed."""
    out = []
    for ln in block_body(b):
        code = ln.split("#", 1)[0].strip()
        if code:
            out.append(code)
    return out


def _read_tddft(b: Block, spec: JobSpec) -> None:
    for parts in (ln.split() for ln in _lines(b)):
        if len(parts) != 2:
            continue
        key, v = parts[0].lower(), parts[1].lower()
        if key == "nroots" and v.isdigit():
            spec.nroots = int(v)
        elif key in ("tda", "triplets") and v in ("true", "false"):
            setattr(spec, key, v == "true")


def _read_irc(b: Block, spec: JobSpec, base: Path | None) -> None:
    for parts in (ln.split() for ln in _lines(b)):
        key = parts[0].lower()
        if key == "maxiter" and len(parts) == 2 and parts[1].isdigit():
            spec.irc_maxiter = int(parts[1])
        elif key == "direction" and len(parts) == 2 and parts[1].lower() in IRC_DIRECTIONS:
            spec.irc_direction = parts[1].lower()
        elif key == "hess_filename" and len(parts) == 2:
            hess = parts[1].strip('"\'')
            spec.irc_hess_file = str(base / hess) if base is not None else hess


def _read_md(b: Block, spec: JobSpec) -> None:
    thermostat = False
    for parts in (ln.split() for ln in _lines(b)):
        key = parts[0].lower()
        try:
            if key == "initvel" and len(parts) == 2:
                spec.md_temperature_k = _num(parts[1])
            elif key == "timestep" and len(parts) == 2:
                spec.md_timestep_fs = _num(parts[1])
            elif key == "run" and len(parts) == 2:
                spec.md_steps = int(parts[1])
            elif key == "thermostat" and len(parts) == 5 and parts[1] in MD_THERMOSTATS[:2] \
                    and parts[3].lower() == "timecon":
                spec.md_thermostat, thermostat = parts[1], True
                spec.md_temperature_k = _num(parts[2])
                spec.md_timecon_fs = _num(parts[4])
            elif key == "dump" and len(parts) == 6 and [p.lower() for p in parts[1:3]] == ["position", "stride"]:
                spec.md_dump_stride = int(parts[3])
        except ValueError:
            continue
    if not thermostat:
        spec.md_thermostat = "none"


def _load_structure_file(name: str, base: Path | None, read_structure) -> Molecule | None:
    path = Path(name) if base is None else base / name
    if read_structure is None:
        return None
    try:
        return read_structure(path)
    except Exception:  # noqa: BLE001 - reported to the user, not raised
        return None


def _read_neb(b: Block, spec: JobSpec, base: Path | None, read_structure) -> list:
    notes = []
    for parts in (ln.split() for ln in _lines(b)):
        key = parts[0].lower()
        if key == "nimages" and len(parts) == 2 and parts[1].isdigit():
            spec.neb_images = int(parts[1])
        elif key == "preopt_ends" and len(parts) == 2 and parts[1].lower() in ("true", "false"):
            spec.neb_preopt_ends = parts[1].lower() == "true"
        elif key in ("neb_end_xyzfile", "neb_ts_xyzfile") and len(parts) == 2:
            name = parts[1].strip('"\'')
            mol = _load_structure_file(name, base, read_structure)
            if mol is None:
                notes.append(("rb.neb_file_missing", {"file": name}))
            setattr(spec, "neb_product" if key == "neb_end_xyzfile" else "neb_ts_guess", mol)
    return notes


def _read_dhs(b: Block, spec: JobSpec, base: Path | None, read_structure) -> list:
    notes = []
    for parts in (ln.split() for ln in _lines(b)):
        key = parts[0].lower()
        if key == "optimizeinitials" and len(parts) == 2 and parts[1].lower() in ("true", "false"):
            spec.dhs_preopt_ends = parts[1].lower() == "true"
        elif key == "product" and len(parts) == 2:
            name = parts[1].strip('"\'')
            mol = _load_structure_file(name, base, read_structure)
            if mol is None:
                notes.append(("rb.dhs_file_missing", {"file": name}))
            spec.neb_product = mol
    return notes


_SCAN_RE = re.compile(r"^([BAD])\s+((?:\d+\s+){1,3})=\s*([-\d.eE+]+)\s*,\s*([-\d.eE+]+)\s*,\s*(\d+)$",
                      re.IGNORECASE)
_CONS_RE = re.compile(r"^\{\s*([CBAD])\s+((?:\d+\s*){1,4})C\s*\}$", re.IGNORECASE)


def _read_freq(b: Block, spec: JobSpec) -> None:
    """``Temp`` and ``Pressure`` (single values) of a %freq block."""
    for ln in _lines(b):
        parts = ln.split()
        if len(parts) == 2 and parts[0].lower() in ("temp", "pressure"):
            try:
                v = float(parts[1])
            except ValueError:
                continue
            if parts[0].lower() == "temp":
                spec.freq_temperature = v
            else:
                spec.freq_pressure = v


def _read_inhess(b: Block, spec: JobSpec, base: Path | None) -> None:
    """``InHess Read`` + ``InHessName "file"`` of an OptTS %geom block → the Hessian file."""
    lines = [" ".join(ln.split()) for ln in _lines(b)]
    if not any(ln.lower() == "inhess read" for ln in lines):
        return
    for ln in lines:
        m = re.fullmatch(r'inhessname\s+"([^"]+)"', ln, re.IGNORECASE)
        if m:
            spec.irc_hess_file = str(base / m.group(1)) if base is not None else m.group(1)


def _without_cpcm(text: str) -> str:
    """The follow-up input minus a %cpcm block (the form copies the first job's)."""
    return re.sub(r"(?ims)^[ \t]*%cpcm\b.*?^[ \t]*end[ \t]*$\n?", "", text)


def _read_followup(tail: str, spec: JobSpec, stem: str | None) -> str | None:
    """Keywords of a ``$new_job`` single point exactly as the form writes it, else None."""
    lines = [ln.strip() for ln in tail.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if spec.task not in FOLLOWUP_TASKS or len(lines) != 5 or lines[0].lower() != "$new_job":
        return None
    if not lines[1].startswith("!"):
        return None
    words = lines[1][1:].split("#", 1)[0].strip()
    pal = re.fullmatch(r"%pal\s+nprocs\s+(\d+)\s+end", lines[2], re.IGNORECASE)
    core = re.fullmatch(r"%maxcore\s+(\d+)", lines[3], re.IGNORECASE)
    xyz = re.fullmatch(r"\*\s*xyzfile\s+(-?\d+)\s+(\d+)\s+(\S+)", lines[4], re.IGNORECASE)
    if not (words and pal and core and xyz):
        return None
    if int(pal.group(1)) != spec.nprocs or int(core.group(1)) != spec.maxcore_mb:
        return None
    if (int(xyz.group(1)), int(xyz.group(2))) != (spec.charge, spec.multiplicity):
        return None
    if not xyz.group(3).lower().endswith(".xyz") or (stem is not None and xyz.group(3) != f"{stem}.xyz"):
        return None
    if spec.solvation in ("CPCM", "SMD") and not re.search(r"\b(CPCM|SMD|CPCMC|ALPB|DDCOSMO)\b", words, re.I):
        return None            # the form would add the solvent model
    return words


def _read_qmmm(b: Block, spec: JobSpec, base: Path | None) -> None:
    """QMAtoms / ActiveAtoms / Charge_Total / Mult_Total / QM2Custom* / ORCAFFFilename / Embedding."""
    from orcanvas.inputgen.multiscale import parse_ranges

    text = "\n".join(_lines(b))
    for key, attr in (("QMAtoms", "qm_atoms"), ("QM2Atoms", "qm2_atoms"), ("ActiveAtoms", "active_atoms")):
        m = re.search(rf"\b{key}\b\s*((?:\{{[^}}]*\}}\s*)+)end\b", text, re.I)
        if m:
            try:
                setattr(spec, attr, parse_ranges(m.group(1)))
            except ValueError:
                pass
    for key, attr in (("Charge_Total", "charge_total"), ("Mult_Total", "mult_total")):
        m = re.search(rf"\b{key}\s+(-?\d+)", text, re.I)
        if m:
            setattr(spec, attr, int(m.group(1)))
    for key, attr in (("QM2CustomMethod", "qm2_custom_method"), ("QM2CustomBasis", "qm2_custom_basis")):
        m = re.search(rf'\b{key}\s+"([^"]*)"', text, re.I)
        if m:
            setattr(spec, attr, m.group(1))
    m = re.search(r'\bORCAFFFilename\s+"([^"]+)"', text, re.I)
    if m:
        spec.ff_file = str(base / m.group(1)) if base is not None else m.group(1)
    if re.search(r"\bEmbedding\s+Mechanical\b", text, re.I):
        spec.embedding = "mechanical"


_ATOM_LIST_RE = re.compile(r"\b(QMAtoms|QM2Atoms|ActiveAtoms)\b\s*((?:\{[^}]*\}\s*)+)end\b", re.I)
_ATOM_LIST_KEY = {"qmatoms": "QMAtoms", "qm2atoms": "QM2Atoms", "activeatoms": "ActiveAtoms"}


def _stripped_body(b: Block, name: str) -> list[str]:
    """A block's lines, stripped; in %qmmm an atom list written any way ORCA reads it
    (``{0 1 2}``, ``{0:1} {2}``, over two lines …) is put the way the form writes it, so that
    reading it back keeps the task (REVIEW_FABLE_4 S2)."""
    lines = [ln.strip() for ln in block_body(b)]
    if name != "qmmm":
        return lines
    from orcanvas.inputgen.multiscale import format_ranges, parse_ranges

    def canon(m: re.Match) -> str:
        try:
            return f"{_ATOM_LIST_KEY[m.group(1).lower()]} {{{format_ranges(parse_ranges(m.group(2)))}}} end"
        except ValueError:
            return m.group(0)

    return [ln.strip() for ln in _ATOM_LIST_RE.sub(canon, "\n".join(lines)).splitlines()]


_USEGPU_TRUE_RE = re.compile(r"^usegpu\s+(?:true|1)$", re.IGNORECASE)
_AUXJK_RE = re.compile(r'^auxjk\s+(?:"([^"]+)"|\'([^\']+)\')$', re.IGNORECASE)


def _read_rijk_and_gpu(by_name: dict[str, Block], extra: list[str], spec: JobSpec) -> None:
    """``RI-JK``/``RIJK`` + ``%basis AUXJK`` -> ``integral="RI-JK"`` (+ ``auxjk``); with ``UseGPU true`` -> ``use_gpu=True``."""
    if not any(w.upper() in ("RI-JK", "RIJK") for w in extra):
        return
    has_gpu = "method" in by_name and any(
        _USEGPU_TRUE_RE.match(" ".join(ln.split())) for ln in _lines(by_name["method"])
    )
    auxjk = ""
    if "basis" in by_name:
        for ln in _lines(by_name["basis"]):
            m = _AUXJK_RE.match(" ".join(ln.split()))
            if m:
                auxjk = m.group(1) or m.group(2) or ""
                break
    if not has_gpu and not auxjk:
        return
    spec.integral = "RI-JK"
    if auxjk:
        spec.auxjk = auxjk
    if has_gpu:
        spec.use_gpu = True
    extra[:] = [w for w in extra if w.upper() not in ("RI-JK", "RIJK")]


def _read_geom(b: Block, spec: JobSpec) -> None:
    """Scan / Constraints sub-blocks, each taken only when every line in it is understood."""
    lines = _lines(b)
    i = 0
    while i < len(lines):
        low = lines[i].lower()
        if low in ("scan", "constraints"):
            j = i + 1
            while j < len(lines) and lines[j].lower() != "end":
                j += 1
            items = []
            for ln in lines[i + 1:j]:
                m = (_SCAN_RE if low == "scan" else _CONS_RE).match(ln)
                if m is None:
                    items = None
                    break
                atoms = tuple(int(a) for a in m.group(2).split())
                if low == "scan":
                    if len(atoms) != {"B": 2, "A": 3, "D": 4}[m.group(1).upper()]:
                        items = None
                        break
                    items.append(ScanCoordinate(atoms, float(m.group(3)), float(m.group(4)), int(m.group(5))))
                else:
                    if len(atoms) != {"C": 1, "B": 2, "A": 3, "D": 4}[m.group(1).upper()]:
                        items = None
                        break
                    items.append(Constraint(atoms))
            if items:
                if low == "scan":
                    spec.scans = items
                else:
                    spec.constraints = items
            i = j + 1
        else:
            i += 1


#: ! words that modify a calculation but are not a method (used to find an unknown method)
_NOT_METHOD = frozenset(w.upper() for w in (
    "RIJCOSX", "RIJK", "RIJONX", "RI", "NORI", "NOCOSX", "AUTOAUX", "TIGHTSCF", "VERYTIGHTSCF", "LOOSESCF",
    "NORMALSCF", "STRONGSCF", "EXTREMESCF", "SLOWCONV", "VERYSLOWCONV", "KDIIS", "SOSCF", "NOSOSCF", "NOTRAH",
    "UKS", "RKS", "UHF", "RHF", "ROHF", "ROKS", "LARGEPRINT", "MINIPRINT", "NORMALPRINT", "NOPOP", "KEEPDENS",
    "MOREAD", "NOAUTOSTART", "NUMFREQ", "ANFREQ", "NUMGRAD", "DEFGRID1", "DEFGRID2", "DEFGRID3", "XYZFILE",
    "PMODEL", "HUECKEL", "PATOM", "NOITER", "CHELPG", "HIRSHFELD", "MBIS", "LOEWDIN", "MULLIKEN", "NBO",
    "PRINTBASIS", "PRINTMOS", "UCO", "UNO", "SMALLPRINT", "TIGHTOPT", "LOOSEOPT", "VERYTIGHTOPT", "COPT",
    "ZOPT", "GDIIS-OPT", "D2", "NL", "SCNL", "ABC", "GCP", "FROZENCORE", "NOFROZENCORE", "CPCMC",
    "LOOSEPNO", "NORMALPNO", "TIGHTPNO",
)) | FEATURE_SIMPLE_KEYWORDS
_OPT_LEVELS = {"LOOSEOPT": "LooseOpt", "TIGHTOPT": "TightOpt", "VERYTIGHTOPT": "VeryTightOpt", "NORMALOPT": "default"}
_SPLIT = re.compile(r"[\s,=]+")


def _key(line: str) -> tuple[str, ...]:
    """A line for comparison: case, spacing, commas, file names and number format ignored."""
    out = []
    for tok in _SPLIT.split(_QUOTED.sub(" <file> ", line.split("#", 1)[0]).strip()):
        if not tok:
            continue
        t = tok.lower()
        try:
            t = repr(float(re.sub(r"_(k|fs)$", "", t)))
        except ValueError:
            pass
        out.append(t)
    return tuple(out)


_QUOTED = re.compile(r'"[^"]*"|\'[^\']*\'')


def _generated_bodies(spec: JobSpec) -> dict[str, list[str]]:
    """Body lines of the blocks the form writes for ``spec`` (without %pal / %maxcore)."""
    from orcanvas.inputgen.builder import build_input

    probe = replace(spec, extra_blocks="")
    text = build_input(probe, Molecule(["H"], np.zeros((1, 3))), stem="x")
    head = re.split(r"(?m)^\*\s", text, maxsplit=1)[0]
    body = [ln for ln in head.splitlines() if not ln.startswith(("!", "#"))]
    return {b.name: [ln.strip() for ln in block_body(b)] for b in split_blocks("\n".join(body))[0]
            if b.name not in ("pal", "maxcore")}


def _subtract(original: list[str], generated: list[str]) -> list[str] | None:
    """``original`` minus ``generated`` (by :func:`_key`, order kept), or None when a
    generated line is not in ``original``."""
    left = list(original)
    keys = [_key(ln) for ln in left]
    for g in generated:
        k = _key(g)
        try:
            i = keys.index(k)
        except ValueError:
            # skip an implicit ORCA default only when the input did not set that same key
            # to another value (e.g. ORCA 7's %irc Direction down)
            if k in _ORCA_DEFAULTS and not any(x and x[0] == k[0] for x in keys):
                continue
            return None
        del left[i], keys[i]
    return left


#: block lines that only state ORCA 6.1's default (the input may omit them)
_ORCA_DEFAULTS = {("direction", "both"), ("preopt_ends", "false")}


def spec_from_input_text(text: str, *, base_dir: str | Path | None = None,
                         read_structure: Callable[[Path], Molecule | None] | None = None,
                         stem: str | None = None) -> ReadBack:
    """Settings of an ORCA input (its text) as a :class:`JobSpec` plus notes for the user.

    ``base_dir`` resolves file names the input refers to (Hessian, NEB end points);
    ``read_structure`` loads such a structure file (NEB) and may return None; ``stem`` is the
    input's name without ``.inp`` (a follow-up job must read ``<stem>.xyz`` to be taken over).
    """
    base = Path(base_dir) if base_dir is not None else None
    # a second job ($new_job): taken over as the follow-up single point when it is exactly what
    # the form writes, otherwise kept verbatim
    tail = ""
    m_job = re.search(r"(?im)^[ \t]*\$new_job\b", text)
    if m_job:
        text, tail = text[:m_job.start()], text[m_job.start():]
    spec = JobSpec(task="sp", method="", basis="", dispersion="none", extra_keywords="", extra_blocks="", nprocs=1)
    notes: list[tuple[str, dict]] = []
    title: list[str] = []
    linked = False                 # the form's pointer to <stem>_sp.inp
    words: list[str] = []
    block_lines: list[str] = []
    after: list[str] = []          # text after the coordinates (%eprnmr …)
    in_coords = False
    seen_coords = False
    ext_coord: tuple[str, str] | None = None
    for raw in text.splitlines():
        line = raw.rstrip()
        s = line.strip()
        if in_coords:
            if s.startswith("*"):
                in_coords = False
            continue
        if not seen_coords and s.startswith(FOLLOWUP_LINK):
            linked = True
            continue
        if not seen_coords and s.startswith("#") and not words and not block_lines:
            title.append(s.lstrip("#").strip())
            continue
        if s.startswith("!"):
            words.extend(s[1:].split("#", 1)[0].split())
            continue
        if s.startswith("*"):
            parts = s.lstrip("*").split()
            if len(parts) >= 3:
                try:
                    spec.charge, spec.multiplicity = int(parts[1]), int(parts[2])
                except ValueError:
                    pass
            if parts and parts[0].lower() in ("xyz", "int", "gzmt", "internal", "zmat"):
                in_coords = True
            elif parts and parts[0].lower() in ("molfile", "sdffile"):
                fname = " ".join(parts[3:]).strip().strip("\"'") if len(parts) >= 4 else ""
                ext_coord = (parts[0], fname)
            seen_coords = True
            continue
        (after if seen_coords else block_lines).append(line)
    spec.title = "\n".join(t for t in title if t)

    # ---- the ! line
    extra: list[str] = []
    task_words: list[str] = []
    spelled: dict[str, str] = {}       # task word -> as written
    opt_levels: list[str] = []         # LooseOpt / TightOpt / VeryTightOpt / NormalOpt as written
    method_info = None
    ms_word = ""
    for w in words:
        up = w.upper()
        if not ms_word and (up == "QMMM" or (up.startswith("QM/") and up != "QM/SURFF")):
            ms_word = w
            if up == "QMMM":
                spec.multiscale = "qmmm"
            else:
                low = up[3:]
                if low.endswith("/MM"):
                    low = low[:-3]
                spec.multiscale = "qm2"
                spec.qm2_method = "CUSTOM" if low == "QM2" else low
            continue
        if not spec.method and up in METHOD_BY_KEYWORD:
            spec.method = METHOD_BY_KEYWORD[up].keyword
            method_info = METHOD_BY_KEYWORD[up]
        elif not spec.basis and _BASIS_RE.match(w) and "/" not in w:
            spec.basis = next((b for b in BASIS_SETS if b.upper() == up), w)
        elif up in _DISP and spec.dispersion == "none":
            spec.dispersion = _DISP[up]
        elif _SOLV_RE.match(w) and spec.solvation == "none":
            m = _SOLV_RE.match(w)
            spec.solvation, spec.solvent = m.group(1).upper(), m.group(2).strip()
        elif up in _OPT_LEVELS and not opt_levels:
            opt_levels.append(w)
        elif up in _TASK_WORDS and up not in task_words:
            task_words.append(up)
            spelled[up] = w
        elif _PAL_RE.match(w):
            spec.nprocs = int(_PAL_RE.match(w).group(1))
        elif any(up == x.upper() for x in SCF_CONVERGENCE[1:]) and spec.scf == "default":
            spec.scf = next(x for x in SCF_CONVERGENCE if x.upper() == up)
        elif any(up == x.upper() for x in SCF_SOLVERS[1:]) and not spec.scf_solver:
            spec.scf_solver = next(x for x in SCF_SOLVERS[1:] if x.upper() == up)
        elif any(up == x.upper() for x in INTEGRATION_GRIDS[1:]) and spec.grid == "default":
            spec.grid = next(x for x in INTEGRATION_GRIDS if x.upper() == up)
        else:
            extra.append(w)
    if not spec.method:
        # a method the catalogue does not know (wB97X-D3, XTB2, …): the first plain word
        cand = next((w for w in extra if "/" not in w and "(" not in w and w.upper() not in _NOT_METHOD
                     and not _BASIS_RE.match(w)), None)
        if cand is not None:
            spec.method = cand
            extra.remove(cand)
        else:
            notes.append(("rb.no_method", {}))
    if method_info is not None and method_info.composite:
        spec.basis = spec.basis or JobSpec().basis       # not written for composite methods
    if method_info is not None and method_info.family in ("wavefunction", "dft_double_hybrid") and spec.basis:
        aux = _aux_c_basis(spec.basis).upper()
        if aux in (w.upper() for w in extra):
            extra = [w for w in extra if w.upper() != aux]
    if is_dlpno_method(spec.method):
        for i, w in enumerate(extra):
            match = next((p for p in PNO_PRESETS[1:] if p.upper() == w.upper()), None)
            if match is not None:
                spec.pno_preset = match
                del extra[i]
                break
    if spec.solvation == "CPCM" and any(w.upper() == "GSOLV" for w in extra):
        spec.gsolv = True
        extra = [w for w in extra if w.upper() != "GSOLV"]
    if is_surff_method(spec.method) and not task_words:
        l_opt = next((w for w in extra if w.upper() == "L-OPT"), None)
        if l_opt is not None:
            task_words.append("OPT")
            spelled["OPT"] = l_opt
            extra = [w for w in extra if w.upper() != "L-OPT"]
    if ext_coord is not None:
        fmt, fname = ext_coord
        if fmt.lower() == "molfile" and is_surff_method(spec.method):
            spec.topology_from_mol = True
        else:
            notes.append(("rb.external_coords", {"format": fmt, "file": fname or "?"}))
    if spec.dispersion == "none" and not (method_info and method_info.default_dispersion):
        spec.dispersion = "auto"                          # same output, nicer in the form

    # ---- blocks before the coordinates
    blocks, stray = split_blocks("\n".join(block_lines))
    if stray:
        notes.append(("rb.stray_lines", {"n": len(stray)}))
    by_name: dict[str, Block] = {}
    raw_blocks: list[str] = []
    saw_maxcore = False
    for b in blocks:
        if b.name == "pal":
            m = re.fullmatch(r"%pal\s+nprocs\s+(\d+)\s+end", " ".join(b.text.split()), re.IGNORECASE)
            if m and "pal" not in by_name:
                spec.nprocs = int(m.group(1))
                by_name["pal"] = b
                continue
        elif b.name == "maxcore":
            m = re.fullmatch(r"%maxcore\s+(\d+)", b.text.strip(), re.IGNORECASE)
            if m and not saw_maxcore:
                spec.maxcore_mb, saw_maxcore = int(m.group(1)), True
                continue
        elif b.name in ("tddft", "irc", "md", "neb", "dhs", "geom", "freq", "qmmm", "basis", "method") and b.name not in by_name:
            by_name[b.name] = b
            continue
        raw_blocks.append(b.text)
    if not saw_maxcore:
        notes.append(("rb.maxcore_default", {"mb": spec.maxcore_mb}))

    # ---- task (TightOpt & co. stand for Opt when no other optimisation keyword is there)
    words_set = set(task_words)
    level_as_opt = bool(opt_levels) and not ({"OPT", "OPTTS"} & words_set) and not is_surff_method(spec.method)
    if level_as_opt:
        words_set.add("OPT")
    if not words_set and "tddft" in by_name:
        spec.task = "tddft"
    else:
        for ws, key in _TASK_SETS:
            if ws == words_set:
                spec.task = key
                break
        else:
            spec.task = "sp"
    if spec.task == "sp" and words_set:                   # unusual combination: kept verbatim
        extra += [spelled[w] for w in task_words] + opt_levels
        task_words, opt_levels = [], []
    elif opt_levels:
        if level_as_opt and spec.task in OPT_CONVERGENCE_TASKS:
            spec.opt_convergence = _OPT_LEVELS[opt_levels[0].upper()]
            task_words.append("OPT")
            spelled["OPT"] = opt_levels[0]
        else:
            extra += opt_levels

    if spec.multiscale and "qmmm" in by_name:
        _read_qmmm(by_name["qmmm"], spec, base)
    if spec.multiscale and not spec.qm_atoms:         # no QM region the form can show: kept as written
        extra.insert(0, ms_word)
        spec.multiscale, spec.qm2_method = "", "XTB"
        spec.charge_total = spec.mult_total = None
        spec.qm2_custom_method = spec.qm2_custom_basis = spec.ff_file = spec.embedding = ""
        spec.active_atoms, spec.qm2_atoms = [], []
    elif spec.multiscale:
        notes.append(("rb.multiscale", {"word": ms_word, "n": len(spec.qm_atoms)}))
    if "tddft" in by_name:
        _read_tddft(by_name["tddft"], spec)
    if "irc" in by_name:
        _read_irc(by_name["irc"], spec, base)
    if "md" in by_name:
        _read_md(by_name["md"], spec)
    if "neb" in by_name and spec.task in ("neb_ts", "neb_ci"):
        notes.extend(_read_neb(by_name["neb"], spec, base, read_structure))
    if "dhs" in by_name and spec.task == "dhs_ts":
        notes.extend(_read_dhs(by_name["dhs"], spec, base, read_structure))
    if "freq" in by_name and spec.task in FREQ_TASKS:
        _read_freq(by_name["freq"], spec)
    if "geom" in by_name and spec.task == "optts_freq":
        _read_inhess(by_name["geom"], spec, base)
    if "geom" in by_name:
        _read_geom(by_name["geom"], spec)
        if spec.scans and spec.task in ("opt",):
            spec.task = "scan"
    _read_rijk_and_gpu(by_name, extra, spec)

    def demote_task() -> None:
        nonlocal extra, task_words
        extra += [spelled[w] for w in task_words]
        task_words = []
        spec.task, spec.opt_convergence = "sp", "default"
        spec.scans, spec.constraints = [], []
        spec.dhs_preopt_ends = False

    # ---- the form may only write what the input already has: otherwise give that part up
    for _ in range(6):
        gen = _generated_bodies(spec)
        bad = next((n for n, lines in gen.items()
                    if not (spec.use_gpu and n == "basis" and not spec.auxjk)
                    and _subtract(_stripped_body(by_name[n], n) if n in by_name else [], lines) is None),
                   None)
        if bad is None:
            break
        if bad == "geom" and (spec.scans or spec.constraints):
            if spec.task == "scan" and spec.scans:
                spec.task = "opt"
            spec.scans, spec.constraints = [], []
        else:
            demote_task()

    gen = _generated_bodies(spec)
    leftovers: list[str] = []
    for name, b in by_name.items():
        if name == "pal":
            continue
        if name in gen:
            rest = _subtract(_stripped_body(b, name), gen[name])
            if rest is None:
                leftovers.append(b.text)
            elif rest:
                leftovers.append("\n".join([f"%{b.lines[0].strip()[1:].split()[0]}", *("  " + r for r in rest), "end"]))
        else:
            leftovers.append(b.text)
    raw_blocks = leftovers + raw_blocks
    after_blocks, _ = split_blocks("\n".join(after))
    raw_blocks += [b.text for b in after_blocks]
    spec.extra_keywords = " ".join(extra)
    spec.extra_blocks = "\n".join(raw_blocks)
    if tail.strip():
        words_fu = _read_followup(tail, spec, stem)
        if words_fu is not None:          # written by an older Orcanvas: saved again as <stem>_sp.inp
            spec.followup = words_fu
            notes.append(("rb.followup_split", {"name": followup_name(stem or "job")}))
        else:
            spec.trailing = tail.strip("\n")
            notes.append(("rb.kept_trailing", {}))
    elif linked and base is not None and stem:
        fu = base / followup_name(stem)
        try:
            fu_text = read_text(fu)
        except OSError:
            fu_text = ""
        words_fu = None
        if fu_text.lstrip().startswith(FOLLOWUP_MARK):
            words_fu = _read_followup("$new_job\n" + _without_cpcm(fu_text), spec, stem)
        if words_fu is not None:
            spec.followup = words_fu
            notes.append(("rb.followup_read", {"name": fu.name}))
        else:            # edited by hand or missing: left alone, no longer managed by the form
            notes.append(("rb.followup_custom", {"name": fu.name}))
    if extra:
        notes.append(("rb.kept_keywords", {"words": " ".join(extra)}))
    if raw_blocks:
        names = sorted({t.split()[0] for t in raw_blocks})
        notes.append(("rb.kept_blocks", {"names": ", ".join(names)}))
    return ReadBack(spec, notes)
