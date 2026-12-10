"""ORCA version -> input syntax table (pure data + small helpers, no Qt).

All "ORCA 6 writes it like this, ORCA 7 like that" knowledge lives here and nowhere else.
Every entry records its evidence (ORCA manual printed page and/or test run under Orcanvas_review).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from orcanvas import orca_versions
from orcanvas.inputgen.blocks import Block, split_blocks
from orcanvas.inputgen.catalog import METHODS

#: Default target major version when the configured ORCA version is unknown / empty.
DEFAULT_TARGET_MAJOR = 7

#: Pattern matching ORCA 7 process-group PAL syntax on the ``!`` line (e.g. ``PAL4(2x2)``, ``PAL2(2x1)``).
PAL_GROUPS_RE = re.compile(r"^PAL\d+\(\d+x\d+\)$", re.IGNORECASE)
_SMARTSCF_RE = re.compile(r"^SMARTSCF(?:\([^)]+\))?$", re.IGNORECASE)
_USEGPU_RE = re.compile(r"\bUseGPU\b", re.IGNORECASE)
_IRC_DOWN_RE = re.compile(r"\bDirection\s+down\b", re.IGNORECASE)


@dataclass(frozen=True)
class Feature:
    """One ORCA input syntax feature and the first major version that accepts it."""

    key: str
    since: int
    #: Simple keywords, ``%`` block names/directives, or coordinate formats it covers (upper case).
    words: tuple[str, ...]
    evidence: str


FEATURES: tuple[Feature, ...] = (
    Feature(
        key="useGPU",
        since=7,
        words=("%METHOD USEGPU",),
        evidence=(
            'manual §2.26.2 p.270; C1_keywords usegpu_false: 6.1.1 '
            '"Unknown identifier in METHOD block ... USEGPU", 7.0.0 OK'
        ),
    ),
    Feature(
        key="smartscf",
        since=7,
        words=(
            "SMARTSCF",
            "SMARTSCF(DIIS)",
            "SMARTSCF(AODIIS)",
            "SMARTSCF(MODIIS)",
            "SMARTSCF(KDIIS)",
            "SMARTSCF(BFGS)",
            "SMARTSCF(AH)",
            "SMARTSCF(NR)",
            "SMARTSCF(AUTO)",
            "LEANSCFSTART",
            "LEAN2AH",
            "NOSMARTSCF",
        ),
        evidence="manual §2.8.2 Table 2.21 p.57; C1_keywords smartscf/smartscf_ah: 6.1.1 UNRECOGNIZED, 7.0.0 OK",
    ),
    Feature(
        key="cosx26",
        since=7,
        words=("COSX26",),
        evidence="manual p.111–112; C1_keywords cosx26",
    ),
    Feature(
        key="pno2026",
        since=7,
        words=("NORMALPNO/2026", "TIGHTPNO/2026"),
        evidence="manual §3.12 p.411; C1_keywords normalpno2026, tightpno2026",
    ),
    Feature(
        key="pal_groups",
        since=7,
        words=("PAL<N>(<I>X<J>)",),
        evidence="manual §2.7.3 p.45; C1_keywords pal2x1",
    ),
    Feature(
        key="irc_down",
        since=7,
        words=("%IRC DIRECTION DOWN",),
        evidence="manual §4.6.3 p.763; C1_keywords irc_down: 6.1.1 aborts",
    ),
    Feature(
        key="molfile",
        since=7,
        words=("MOLFILE", "SDFFILE"),
        evidence="manual §3.6.4 p.327",
    ),
    Feature(
        key="dhs",
        since=7,
        words=("DHS", "DHS-TS", "%DHS"),
        evidence="manual §4.5 p.755, p.758; C1_kw2: DHS, DHS-TS unrecognized by 6.1.1, known to 7.0.0",
    ),
    Feature(
        key="moist",
        since=7,
        words=(
            "GSOLV",
            "MOIST",
            "FASTMOIST",
            "VERYFASTMOIST",
            "NOMOIST",
            "SVDW-DROP",
            "ISODENSITY",
            "IEFPCM",
            "SSVPE",
            "LPB",
            "PV",
            "GOSTSHYP",
            "%MOIST",
        ),
        evidence="manual §2.14.3 p.174, p.199; C1_kw2: every word unrecognized by 6.1.1, known to 7.0.0",
    ),
    Feature(
        key="surff",
        since=7,
        # L-Opt itself is not new: ORCA 6.1.1 accepts it (Orcanvas_review C1_kw2 run), so it is not listed
        words=("SURFF", "QM/SURFF", "%SURFF"),
        evidence="manual §3.6 p.324–331; C1_kw2: SURFF, QM/SURFF rejected by 6.1.1, accepted by 7.0.0",
    ),
    Feature(
        key="rijk",
        since=6,
        words=("RIJK", "RI-JK", "%BASIS AUXJK"),
        evidence="C1_keywords rijk, ri-jk, auxjk all OK on both",
    ),
)

FEATURE_BY_KEY: dict[str, Feature] = {f.key: f for f in FEATURES}
_FEATURE_BY_LOWER: dict[str, Feature] = {f.key.lower(): f for f in FEATURES}

#: Functionals using P86 correlation whose underlying LDA correlation changed in ORCA 7.0
#: (PZ81 instead of PW LDA).
P86_FUNCTIONALS: frozenset[str] = frozenset({
    "BP86",
    "B3P86",
    "P86",
    "RI-BP86",
    "MPWP86",
    "G96P86",
    *(m.keyword.upper() for m in METHODS if "P86" in m.keyword.upper()),
})
P86_EVIDENCE: str = (
    r'manual §3.3 p.279; Orcanvas_review\orca7\A1_inputs\method_BP86\job.out: '
    '"WARNING: Since ORCA 7.0, the P86 correlation functional uses the underlying PZ81 LDA correlation functional"'
)

#: IRC defaults changed in ORCA 7.0 (convergence thresholds, initial step ``Init_Displ length``).
IRC_DEFAULTS_CHANGED_IN_7: bool = True
IRC_DEFAULTS_EVIDENCE: str = "manual §4.6 p.760–768; change log A.3"

#: Range-separated hybrid methods in ``catalog.METHODS`` (upper case).
#: ``wB97X-3c`` is built on ωB97X-V and is therefore range-separated as well.
RANGE_SEPARATED: frozenset[str] = frozenset({
    "WB97X-D4",
    "WB97M-V",
    "CAM-B3LYP",
    "WB97X-3C",
})
#: name patterns of range-separated hybrids typed by hand; ORCA 7.0.0 prints "Exchange Range Separation ...
#: Long Range" for wr2SCAN, wB2PLYP, wB2GP-PLYP, wB88PP86, wPBEPP86, RSX-QIDH and RSX-0DH (review E)
_RANGE_SEPARATED_PREFIXES: tuple[str, ...] = ("WB97", "\u03a9B97", "CAM-", "LC-", "LRC-", "WR2SCAN", "WPR2SCAN",
                                              "WB2", "WB88", "WPBE", "RSX-")
RANGE_SEPARATED_EVIDENCE: str = (
    'manual §2.26.2 p.270 "Range-separated hybrid functionals can be configured with UseGPU true, '
    'however the energies are not correct."'
)

#: Evidence for default AuxJK auxiliary basis selection.
AUXJK_EVIDENCE: str = "manual p.91 (def2/JK, def2/JKsmall), p.270 example"

#: Single-token non-method ``!`` keywords covered by :data:`FEATURES` (used when reading inputs back).
FEATURE_SIMPLE_KEYWORDS: frozenset[str] = frozenset(
    w
    for f in FEATURES
    if f.key != "molfile"
    for w in f.words
    if not w.startswith("%") and " " not in w and "/" not in w and "(" not in w and "<" not in w
)

# Precomputed lookup tables for ORCA-7-only syntax detection in needs_orca7().
_ORCA7_SIMPLE_WORDS: frozenset[str] = frozenset(
    w
    for f in FEATURES
    if f.since >= 7 and f.key != "molfile"
    for w in f.words
    if not w.startswith("%") and " " not in w and "<" not in w
)
_ORCA7_BLOCK_NAMES: frozenset[str] = frozenset(
    w[1:].lower()
    for f in FEATURES
    if f.since >= 7
    for w in f.words
    if w.startswith("%") and " " not in w
)
_ORCA7_COORD_FORMATS: frozenset[str] = frozenset(
    w for f in FEATURES if f.since >= 7 and f.key == "molfile" for w in f.words
)
_INLINE_COORD_FORMATS: frozenset[str] = frozenset({"xyz", "int", "gzmt", "internal", "zmat"})


def target_major(orca_version: str | None) -> int:
    """Target ORCA major version for input generation (unknown/empty -> newest supported, 7)."""
    m = orca_versions.major(orca_version)
    return DEFAULT_TARGET_MAJOR if m is None else m


def available(key: str, major: int | None) -> bool:
    """Whether feature ``key`` is accepted by ORCA ``major`` (``None`` -> newest, 7)."""
    feat = FEATURE_BY_KEY.get(key) or _FEATURE_BY_LOWER.get(key.lower())
    if feat is None:
        raise KeyError(f"Unknown ORCA feature key: {key!r}")
    m = DEFAULT_TARGET_MAJOR if major is None else major
    return m >= feat.since


#: range-separated names that no prefix catches (ORCA 7.0.0: "Exchange Range Separation ... Long Range";
#: COACH on the GPU came out 5.95 Eh off, review G)
_RANGE_SEPARATED_NAMES: frozenset[str] = frozenset({"COACH"})
#: spin-component scaling and RI/DLPNO in front of a double hybrid's name (SCS-wB2PLYP, DLPNO-wB2PLYP)
_METHOD_PREFIXES: tuple[str, ...] = ("SCS-", "SOS-", "SCS/SOS-", "RI-", "DLPNO-")


def is_range_separated(method: str) -> bool:
    """True when ``method`` is a range-separated hybrid functional (catalog or user-typed)."""
    up = method.strip().upper()
    stripped = True
    while up and stripped:
        stripped = False
        for p in _METHOD_PREFIXES:
            if up.startswith(p) and len(up) > len(p):
                up, stripped = up[len(p):], True
    if not up:
        return False
    return up in RANGE_SEPARATED or up in _RANGE_SEPARATED_NAMES or up.startswith(_RANGE_SEPARATED_PREFIXES)


def default_auxjk(basis: str) -> str:
    """Default JK auxiliary basis for ``basis`` (for RI-JK / GPU runs).

    cc-pVnZ/JK exists in ORCA, but the program only offers def2 JK bases here.
    """
    low = basis.strip().lower()
    if low in ("def2-svp", "def2-sv(p)", "ma-def2-svp"):
        return "def2/JKsmall"
    return "def2/JK"


def has_pal_groups(keywords: str) -> bool:
    """True when ``keywords`` contains an ORCA 7 ``PAL<n>(<i>x<j>)`` token."""
    return any(PAL_GROUPS_RE.match(tok) for tok in keywords.split())


def _block_body_lines(b: Block) -> list[str]:
    """Body lines of a block (without header name and closing ``end``), comments already stripped."""
    first = b.lines[0].strip()
    rest = first[1 + len(first[1:].split()[0]):].strip() if len(first) > 1 else ""
    body = ([rest] if rest else []) + list(b.lines[1:])
    if body and body[-1].strip().lower() == "end":
        body = body[:-1]
    elif body and body[-1].strip().lower().endswith(" end"):
        last = body[-1].rstrip()
        body[-1] = last[: len(last) - 3].rstrip()
    return [ln.strip() for ln in body if ln.strip()]


def needs_orca7(input_text: str) -> list[str]:
    """Return the ORCA-7-only words/blocks/directives found in ``input_text`` (deduplicated, in order)."""
    found: list[str] = []
    seen: set[str] = set()

    def add(item: str) -> None:
        key = item.upper()
        if key not in seen:
            seen.add(key)
            found.append(item)

    block_lines: list[str] = []
    in_coords = False
    for raw in input_text.splitlines():
        code = raw.split("#", 1)[0].strip()
        if in_coords:
            if code.startswith("*"):
                in_coords = False
            continue
        if not code:
            continue
        if code.startswith("!"):
            for tok in code[1:].split():
                up = tok.upper()
                if up in _ORCA7_SIMPLE_WORDS or _SMARTSCF_RE.match(tok) or PAL_GROUPS_RE.match(tok):
                    add(tok)
            continue
        if code.startswith("*"):
            parts = code.lstrip("*").split()
            if parts:
                fmt = parts[0]
                if fmt.upper() in _ORCA7_COORD_FORMATS:
                    add(fmt)
                if fmt.lower() in _INLINE_COORD_FORMATS:
                    in_coords = True
            continue
        if code.lower().startswith("$new_job"):
            continue
        block_lines.append(code)

    blocks, _ = split_blocks("\n".join(block_lines))
    for b in blocks:
        if b.name in _ORCA7_BLOCK_NAMES:
            header_tok = b.lines[0].strip().split()[0]
            add(header_tok)
        elif b.name == "method":
            for ln in _block_body_lines(b):
                m = _USEGPU_RE.search(ln)
                if m:
                    add(m.group(0))
        elif b.name == "irc":
            for ln in _block_body_lines(b):
                if _IRC_DOWN_RE.search(ln):
                    add("%irc Direction down")
    return found
