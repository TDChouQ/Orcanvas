"""What an ORCA output says about how the calculation was done (no Qt).

Read from the echoed input (keywords and % blocks) and from what ORCA reports it actually used:
the program version, the dispersion correction, RI / COSX, the auxiliary basis, the solvation
model, the TDA flag, the thermochemistry settings and ORCA's own list of papers to cite.
:mod:`orcanvas.report.methods` turns these facts into the methods paragraph.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from orcanvas.io.textenc import read_text


@dataclass
class OrcaCitation:
    """One entry of ORCA's "SUGGESTED CITATIONS" list."""

    category: str          # essential | high | suggested | optional
    authors: str
    title: str
    source: str            # "J. Chem. Phys. 2010 132 , 154104"
    doi: str


@dataclass
class JobFacts:
    """One job of an output (an output with ``$new_job`` has several)."""

    keywords: list[str] = field(default_factory=list)          # the ! tokens, as written
    blocks: dict[str, str] = field(default_factory=dict)        # lower-case block name -> body text
    tasks: list[str] = field(default_factory=list)              # see TASK_ORDER
    method: str = ""                                            # keyword as written (B3LYP, wB97X-D4 …)
    basis: str = ""
    aux_bases: list[str] = field(default_factory=list)          # def2/J, def2-TZVP/C … (as written)
    solvation: str = ""                                         # "" | CPCM | SMD | ALPB | …
    solvent: str = ""
    scf: str = ""                                               # TightSCF …
    grid: str = ""                                              # DefGrid3 …
    opt_level: str = ""                                         # TightOpt …
    pno: str = ""                                               # TightPNO …
    unrestricted: bool = False
    multiscale: str = ""                                        # QM/XTB, QMMM, QM/HF-3C …
    nroots: int | None = None
    triplets: bool = False
    md_temperature: float | None = None
    md_timestep: float | None = None
    md_thermostat: str = ""


@dataclass
class OutputFacts:
    path: str = ""
    version: str = ""                       # "6.1.1"
    terminated_normally: bool = False
    jobs: list[JobFacts] = field(default_factory=list)
    charge: int | None = None
    multiplicity: int | None = None
    elements: list[str] = field(default_factory=list)
    dispersion: str = ""                    # D3BJ | D3ZERO | D4 | "" (as ORCA reports it)
    gcp: bool = False
    ri_j: bool = False
    cosx: bool = False
    ri_jk: bool = False
    gpu: bool = False
    aux_reported: list[str] = field(default_factory=list)   # "Your calculation utilizes the auxiliary basis: X"
    basis_reported: list[str] = field(default_factory=list)  # "Your calculation utilizes the basis: X"
    #: citation lines ORCA prints under "Your calculation utilizes the (auxiliary) basis: X"
    basis_citation_text: dict[str, list[str]] = field(default_factory=dict)
    smd: bool = False
    cpcm: bool = False
    solvent_reported: str = ""
    tda: bool | None = None
    thermo_temperature: float | None = None
    thermo_pressure: float | None = None
    qrrho: bool | None = None
    n_imaginary: int | None = None          # in the last frequency block
    imaginary: list[float] = field(default_factory=list)
    citations: list[OrcaCitation] = field(default_factory=list)
    #: an output with several calculations: the facts of each one, with its one job
    parts: list["OutputFacts"] = field(default_factory=list)


TASK_ORDER = ("goat", "opt", "optts", "scan", "neb", "irc", "freq", "md", "engrad", "sp", "tddft", "nmr")

_KW_TASKS = {
    "OPT": "opt", "COPT": "opt", "ZOPT": "opt", "LOOSEOPT": "opt", "NORMALOPT": "opt", "TIGHTOPT": "opt",
    "VERYTIGHTOPT": "opt", "OPTTS": "optts", "SCANTS": "optts", "FREQ": "freq", "NUMFREQ": "freq",
    "ANFREQ": "freq", "NMR": "nmr", "IRC": "irc", "NEB": "neb", "NEB-TS": "neb", "NEB-CI": "neb",
    "ZOOM-NEB": "neb", "ZOOM-NEB-TS": "neb", "GOAT": "goat", "MD": "md", "ENGRAD": "engrad",
}
_OPT_LEVELS = {"LOOSEOPT": "LooseOpt", "TIGHTOPT": "TightOpt", "VERYTIGHTOPT": "VeryTightOpt"}
_SCF = {"LOOSESCF": "LooseSCF", "SLOPPYSCF": "SloppySCF", "NORMALSCF": "NormalSCF", "STRONGSCF": "StrongSCF",
        "TIGHTSCF": "TightSCF", "VERYTIGHTSCF": "VeryTightSCF", "EXTREMESCF": "ExtremeSCF"}
_GRIDS = {f"DEFGRID{i}": f"DefGrid{i}" for i in (1, 2, 3)}
_PNO = {"LOOSEPNO": "LoosePNO", "NORMALPNO": "NormalPNO", "TIGHTPNO": "TightPNO"}
_SOLV_RE = re.compile(r"^(CPCM|SMD|ALPB|DDCOSMO|CPCMX|COSMORS)\(([^)]*)\)$", re.IGNORECASE)
BASIS_RE = re.compile(
    r"^(def2-|ma-def2-|dkh-def2-|zora-def2-|x2c-|cc-p|aug-cc-p|jun-cc-p|may-cc-p|pc-?s?seg-|aug-pc|pcj-|"
    r"6-31|6-311|3-21|sto-3g|sarc|ano-|aug-ano|saug-|minix$|mini$|midi|vdzp$)", re.IGNORECASE)
#: keywords that never name a method (task, accuracy, output, resources …)
_NOT_METHOD = re.compile(
    r"^(PAL\d+|MINIPRINT|NORMALPRINT|LARGEPRINT|PRINTBASIS|PRINTMOS|KEEPDENS|MOREAD|NOAUTOSTART|AUTOAUX|"
    r"RIJCOSX|RI-?JK|RIJONX|NORI|NOCOSX|RI|UKS|RKS|UHF|RHF|ROHF|ROKS|SLOWCONV|VERYSLOWCONV|KDIIS|SOSCF|NOSOSCF|"
    r"TRAH|NOTRAH|NOITER|LARGEPRINT|NOPOP|ALLPOP|HIRSHFELD|CHELPG|MBIS|NBO|UNO|UCO|D2|D3|D3BJ|D3ZERO|D30|D4|"
    r"NOFROZENCORE|FROZENCORE|NUMGRAD|ANGRAD|XYZFILE|PDBFILE|KEEPINTS|DIRECT|CONV|LARGEINTEGRATION|"
    r"GRIDX\d|FINALGRID\d|DEFGRID\d|GCP\(.*\)|BOHRS|ANGS)$", re.IGNORECASE)


def _block_dict(lines: list[str]) -> dict[str, str]:
    """``%name … end`` blocks (one-line ones too) -> {name: body}."""
    blocks: dict[str, str] = {}
    cur: str | None = None
    body: list[str] = []
    depth = 0
    for raw in lines:
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if cur is None:
            m = re.match(r"^%(\w+)\s*(.*)$", line)
            if not m:
                continue
            name, rest = m.group(1).lower(), m.group(2)
            if name in ("maxcore", "pal", "moinp", "base") or re.search(r"(^|\s)end\s*$", rest, re.I):
                blocks[name] = blocks.get(name, "") + " " + re.sub(r"(^|\s)end\s*$", "", rest, flags=re.I)
                continue
            cur, body, depth = name, [rest], 0
            continue
        low = line.lower()
        if re.match(r"^(scan|constraints|invertconstraints|coords|pardef|subsystems?)\b", low) and \
                not re.search(r"(^|\s)end\s*$", low):
            depth += 1
        if re.search(r"(^|\s)end\s*$", low) or low == "end":
            if depth:
                depth -= 1
                body.append(line)
                continue
            body.append(re.sub(r"(^|\s)end\s*$", "", line, flags=re.I))
            blocks[cur] = blocks.get(cur, "") + "\n" + "\n".join(body)
            cur = None
            continue
        body.append(line)
    if cur is not None:
        blocks[cur] = blocks.get(cur, "") + "\n" + "\n".join(body)
    return blocks


def _echoed_input(text: str) -> list[list[str]]:
    """The input ORCA echoes, split into calculations (``$new_job``, ``%compound``)."""
    echoes = re.findall(r"INPUT FILE\s*\n=+\s*\n(.*?)\*{4}END OF INPUT\*{4}", text, re.S)
    # %compound: the first is the script itself, then every calculation echoes its own input
    echoes = echoes[1:] if len(echoes) > 1 and re.search(r"^\s*COMPOUND JOB\s+\S+\s*$", text, re.M) else echoes[:1]
    jobs: list[list[str]] = []
    for echo in echoes:
        jobs.append([])
        for ln in echo.splitlines():
            mm = re.match(r"^\|\s*\d+>\s?(.*)$", ln)
            if mm and mm.group(1).strip().lower().startswith("$new_job"):
                jobs.append([])
            elif mm:
                jobs[-1].append(mm.group(1))
    return [j for j in jobs if any(x.strip() for x in j)]


def _strip_coords(lines: list[str]) -> list[str]:
    out, inside = [], False
    for ln in lines:
        s = ln.strip()
        if not inside and re.match(r"^\*\s*(xyz|int|gzmt)\b", s, re.I):
            inside = True
            continue
        if inside:
            if s.startswith("*"):
                inside = False
            continue
        out.append(ln)
    return out


def _num(text: str) -> float | None:
    m = re.match(r"\s*([-+]?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?)", text)
    return float(m.group(1)) if m else None


def parse_job(lines: list[str]) -> JobFacts:
    job = JobFacts()
    lines = _strip_coords(lines)
    for ln in lines:
        s = ln.split("#", 1)[0].strip()
        if s.startswith("!"):
            job.keywords.extend(s[1:].split())
    job.blocks = _block_dict(lines)
    tasks: set[str] = set()
    for kw in job.keywords:
        up = kw.upper()
        if up in _KW_TASKS:
            tasks.add(_KW_TASKS[up])
        if up in _OPT_LEVELS:
            job.opt_level = _OPT_LEVELS[up]
        elif up in _SCF:
            job.scf = _SCF[up]
        elif up in _GRIDS:
            job.grid = _GRIDS[up]
        elif up in _PNO:
            job.pno = _PNO[up]
        elif up in ("UKS", "UHF"):
            job.unrestricted = True
        elif up.startswith("QM/") or up in ("QMMM", "QM/MM", "MM"):
            job.multiscale = kw
        m = _SOLV_RE.match(kw)
        if m:
            job.solvation, job.solvent = m.group(1).upper(), m.group(2).strip().strip('"')
        elif up in ("CPCM", "SMD") and not job.solvation:
            job.solvation = up
        elif "/" in kw and not up.startswith("QM/") and re.search(r"/(J|JK|JKsmall|C|JKFIT|CFIT)$", kw, re.I):
            job.aux_bases.append(kw)
        elif BASIS_RE.match(kw) and not job.basis:
            job.basis = kw
    for kw in job.keywords:
        up = kw.upper()
        if job.method or up in _KW_TASKS or up in _OPT_LEVELS or up in _SCF or up in _GRIDS or up in _PNO:
            continue
        if _NOT_METHOD.match(kw) or _SOLV_RE.match(kw) or BASIS_RE.match(kw) or kw == job.multiscale or \
                ("/" in kw and not re.match(r"^(B3LYP|BLYP|B3PW91)/G$", kw, re.I)):
            continue
        job.method = kw
    b = job.blocks
    if "method" in b:
        m = re.search(r"\bfunctional\s+(\S+)", b["method"], re.I)
        if m:
            job.method = m.group(1).strip('"')
    if "basis" in b:
        m = re.search(r"\bbasis\s+\"?([^\"\s]+)", b["basis"], re.I)
        if m:
            job.basis = m.group(1)
        for m in re.finditer(r"\baux(?:j|jk|c)\s+\"?([^\"\s]+)", b["basis"], re.I):
            job.aux_bases.append(m.group(1))
    if "cpcm" in b:
        body = b["cpcm"]
        if re.search(r"\bsmd\s+true\b", body, re.I):
            job.solvation = "SMD"
        elif not job.solvation:
            job.solvation = "CPCM"
        m = re.search(r"\b(?:smdsolvent|solvent)\s+\"?([^\"\n]+?)\"?\s*$", body, re.I | re.M)
        if m:
            job.solvent = m.group(1).strip()
    for name in ("tddft", "cis"):
        if name in b:
            m = re.search(r"\bnroots\s+(\d+)", b[name], re.I)
            if m and int(m.group(1)) > 0:
                tasks.add("tddft")
                job.nroots = int(m.group(1))
            if re.search(r"\btriplets\s+true\b", b[name], re.I):
                job.triplets = True
    if "geom" in b and re.search(r"^\s*scan\b", b["geom"], re.I | re.M):
        tasks.add("scan")
        tasks.discard("opt")
    if "md" in b:
        tasks.add("md")
        body = b["md"]
        m = re.search(r"\btimestep\s+([\d.]+)", body, re.I)
        job.md_timestep = float(m.group(1)) if m else None
        m = re.search(r"\binitvel\s+([\d.]+)", body, re.I) or re.search(r"\bthermostat\s+\w+\s+([\d.]+)", body, re.I)
        job.md_temperature = float(m.group(1)) if m else None
        m = re.search(r"\bthermostat\s+(\w+)", body, re.I)
        job.md_thermostat = m.group(1) if m else ""
    if "goat" in b:
        tasks.add("goat")
    if re.search(r"\{[^}]*\b(shift|ssall|ssfc|sssd|sspso|ssdso)\b", b.get("eprnmr", ""), re.I):
        tasks.add("nmr")
    if "optts" in tasks:
        tasks.discard("opt")
    if not tasks - {"tddft", "nmr"}:
        tasks.add("sp")
    job.tasks = [t for t in TASK_ORDER if t in tasks]
    return job


def _citations(text: str) -> list[OrcaCitation]:
    i = text.find("List of essential papers")
    if i < 0:
        return []
    end = text.find("Timings for individual modules", i)
    blk = text[i:end if end > 0 else len(text)]
    heads = [("essential", "List of essential papers"), ("high", "List of papers to cite with high priority"),
             ("suggested", "List of suggested additional citations"), ("optional", "List of optional additional")]
    pos = sorted((blk.find(h), cat) for cat, h in heads if blk.find(h) >= 0)
    out: list[OrcaCitation] = []
    entry = re.compile(r"^\s+\d+\.\s+(.+?)\n\s+(.+?)\n\s+(.+?)\n\s+doi\.org/(\S+)", re.M)
    for k, (start, cat) in enumerate(pos):
        stop = pos[k + 1][0] if k + 1 < len(pos) else len(blk)
        for m in entry.finditer(blk[start:stop]):
            out.append(OrcaCitation(cat, m.group(1).strip(), m.group(2).strip(), m.group(3).strip(),
                                    m.group(4).strip().rstrip(".").lower()))
    return out


def _elements(text: str) -> list[str]:
    m = re.search(r"CARTESIAN COORDINATES \(ANGSTROEM\)\s*\n-+\s*\n(.*?)\n\s*\n", text, re.S)
    if not m:
        return []
    out: list[str] = []
    for ln in m.group(1).splitlines():
        parts = ln.split()
        if len(parts) == 4:
            el = re.sub(r"[^A-Za-z]", "", parts[0]).capitalize()
            if el and el not in out:
                out.append(el)
    return out


_STEP_MARK = re.compile(r"^\s*(?:\${3,}\s*JOB NUMBER\s+\d+.*|COMPOUND JOB\s+(?!MainJOB)\S+\s*)$", re.M)


def facts_from_text(text: str, path: str | Path = "") -> OutputFacts:
    inputs = _echoed_input(text)
    f = _facts(text, inputs, path)
    if len(inputs) > 1:
        # RI, dispersion, solvent … may differ from one calculation to the next
        cuts = [m.start() for m in _STEP_MARK.finditer(text)]
        if len(cuts) == len(inputs):
            head = text[:cuts[0]]
            for job, a, b in zip(inputs, cuts, [*cuts[1:], len(text)]):
                part = _facts(head + text[a:b], [job], path)
                part.terminated_normally, part.citations = f.terminated_normally, f.citations
                f.parts.append(part)
    return f


def _facts(text: str, inputs: list[list[str]], path: str | Path) -> OutputFacts:
    f = OutputFacts(path=str(path))
    m = re.search(r"Program Version\s+(\d+(?:\.\d+)*)", text)
    f.version = m.group(1) if m else ""
    f.terminated_normally = "ORCA TERMINATED NORMALLY" in text
    f.jobs = [parse_job(j) for j in inputs]
    m = re.search(r"Total Charge\s+Charge\s+\.+\s+(-?\d+)", text)
    f.charge = int(m.group(1)) if m else None
    m = re.search(r"Multiplicity\s+Mult\s+\.+\s+(\d+)", text)
    f.multiplicity = int(m.group(1)) if m else None
    if re.search(r"HFTyp\s+\.+\s+U(HF|KS)", text):
        for j in f.jobs:
            j.unrestricted = True
    f.elements = _elements(text)
    if "Becke-Johnson damping scheme (D3BJ)" in text:
        f.dispersion = "D3BJ"
    elif "zero-damping scheme (D30)" in text:
        f.dispersion = "D3ZERO"
    elif "(D4)" in text and "dispersion correction" in text:
        f.dispersion = "D4"
    f.gcp = "geometrical counterpoise correction gCP" in text
    f.ri_jk = bool(re.search(r"RI-JK\s*\(J\+K treated both via RI\)\s*\.+\s*on\b", text))
    if f.ri_jk:
        f.ri_j = False
        f.cosx = False
    else:
        f.ri_j = "RI-approximation to the Coulomb term is turned on" in text
        f.cosx = bool(re.search(r"RIJ-COSX \(HFX calculated with COS-X\)\)?\s*\.+\s*on\b", text))
    f.gpu = (
        "SETTING UP GPU DATA" in text
        or any(re.search(r"\busegpu\s+(?:true|1)\b", j.blocks.get("method", ""), re.I) for j in f.jobs)
    )
    for m in re.finditer(r"Your calculation utilizes the (auxiliary )?basis: ([^\s,]+),?\n((?:\s{2,}\S.*\n)*)", text):
        name = m.group(2)
        lst = f.aux_reported if (m.group(1) or "/" in name) else f.basis_reported
        if name not in lst:
            lst.append(name)
        cites = [ln.strip() for ln in m.group(3).splitlines() if ln.strip()]
        if cites:
            f.basis_citation_text.setdefault(name, cites)
    f.smd = "Your calculation utilizes the SMD solvation module" in text
    f.cpcm = "CPCM SOLVATION MODEL" in text or f.smd
    m = re.search(r"^Solvent:\s+\.+\s+(.+?)\s*$", text, re.M)
    f.solvent_reported = m.group(1).strip() if m else ""
    m = re.findall(r"Tamm-Dancoff approximation\s+\.+\s+(\w+)", text)
    if m:
        f.tda = m[-1].lower() == "operative"
    m = re.findall(r"THERMOCHEMISTRY AT [\d.]+\s*K.*?Temperature\s+\.+\s+([\d.]+)\s*K\s*\n\s*Pressure\s+\.+\s+([\d.]+)",
                   text, re.S)
    if m:
        f.thermo_temperature, f.thermo_pressure = float(m[-1][0]), float(m[-1][1])
    m = re.findall(r"Quasi RRHO\s+\.+\s+(\w+)", text)
    if m:
        f.qrrho = m[-1].lower() == "true"
    vib = text.rfind("VIBRATIONAL FREQUENCIES")
    if vib >= 0:
        end = text.find("NORMAL MODES", vib)
        blk = text[vib:end if end > 0 else vib + 200000]
        f.imaginary = [float(x) for x in re.findall(r"^\s*\d+:\s+(-[\d.]+)\s+cm\*\*-1\s+\*+imaginary mode", blk, re.M)]
        f.n_imaginary = len(f.imaginary)
    f.citations = _citations(text)
    return f


def facts_from_file(path: str | Path) -> OutputFacts:
    return facts_from_text(read_text(Path(path)), path)
