"""Computational-details paragraph for a paper, in English and Chinese, with numbered references.

The paragraph is built from :class:`~orcanvas.report.facts.OutputFacts` of one or more ORCA outputs.
Sentences are planned once (with the papers each one cites) and rendered in both languages, so the
reference numbers agree between the two texts. Nothing is invented: a sentence is written only
for what the outputs show, and whatever could not be described or cited is listed as a note for
the user to fill in by hand.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from orcanvas.report.facts import OutputFacts, JobFacts
from orcanvas.report.references import Ref, key_for_doi, raw_ref, ref, ref_from_orca

SCOPES = ("concise", "standard", "full")


# ------------------------------------------------------------------------------------------ methods
@dataclass(frozen=True)
class MethodInfo:
    name: str                 # display name
    family: str               # hybrid | gga | meta | metahybrid | rsh | double | composite | hf | mp2 | cc | xtb
    refs: tuple[str, ...] = ()
    #: dispersion that is part of the method itself (not described as an extra correction)
    builtin_disp: bool = False
    note: str = ""            # note code when the citation is incomplete


_M = MethodInfo
METHODS: dict[str, MethodInfo] = {
    "B3LYP": _M("B3LYP", "hybrid", ("becke93", "lyp")),
    "B3LYP/G": _M("B3LYP", "hybrid", ("becke93", "lyp")),
    "BLYP": _M("BLYP", "gga", ("becke88", "lyp")),
    "BP86": _M("BP86", "gga", ("becke88", "perdew86")),
    "PBE": _M("PBE", "gga", ("pbe",)),
    "PBE0": _M("PBE0", "hybrid", ("pbe0",)),
    "TPSS": _M("TPSS", "meta", ("tpss",)),
    "TPSSH": _M("TPSSh", "metahybrid", ("tpssh",)),
    "M062X": _M("M06-2X", "metahybrid", ("m062x",)),
    "M06-2X": _M("M06-2X", "metahybrid", ("m062x",)),
    "M06": _M("M06", "metahybrid", ("m062x",)),
    "CAM-B3LYP": _M("CAM-B3LYP", "rsh", ("camb3lyp",)),
    "WB97X": _M("ωB97X", "rsh", ("wb97x",)),
    "WB97X-D4": _M("ωB97X-D4", "rsh", ("wb97x", "wb97xd4"), builtin_disp=True),
    "WB97M-D4": _M("ωB97M-D4", "rsh", ("wb97mv", "wb97xd4"), builtin_disp=True),
    "WB97X-D3": _M("ωB97X-D3", "rsh", ("wb97x",), builtin_disp=True, note="method_ref_partial"),
    "WB97X-V": _M("ωB97X-V", "rsh", (), builtin_disp=True, note="method_ref_missing"),
    "WB97M-V": _M("ωB97M-V", "rsh", ("wb97mv",), builtin_disp=True),
    "R2SCAN": _M("r2SCAN", "meta", ("r2scan",)),
    "B2PLYP": _M("B2PLYP", "double", ("b2plyp",)),
    "R2SCAN-3C": _M("r2SCAN-3c", "composite", ("r2scan3c",), builtin_disp=True),
    "B97-3C": _M("B97-3c", "composite", ("b973c",), builtin_disp=True),
    "PBEH-3C": _M("PBEh-3c", "composite", ("pbeh3c",), builtin_disp=True),
    "HF-3C": _M("HF-3c", "composite", ("hf3c",), builtin_disp=True),
    "WB97X-3C": _M("ωB97X-3c", "composite", ("wb97x3c",), builtin_disp=True),
    "HF": _M("HF", "hf"),
    "RHF": _M("HF", "hf"),
    "UHF": _M("HF", "hf"),
    "RI-MP2": _M("RI-MP2", "mp2", ("rimp2",)),
    "MP2": _M("MP2", "mp2"),
    "DLPNO-CCSD(T)": _M("DLPNO-CCSD(T)", "cc", ("dlpno2013", "dlpno_t", "sparse")),
    "DLPNO-CCSD(T1)": _M("DLPNO-CCSD(T1)", "cc", ("dlpno2013", "dlpno_t", "sparse"), note="method_ref_partial"),
    "DLPNO-CCSD": _M("DLPNO-CCSD", "cc", ("dlpno2013", "sparse")),
    "XTB": _M("GFN2-xTB", "xtb", ("gfn2", "xtbwires"), builtin_disp=True),
    "XTB2": _M("GFN2-xTB", "xtb", ("gfn2", "xtbwires"), builtin_disp=True),
    "GFN2-XTB": _M("GFN2-xTB", "xtb", ("gfn2", "xtbwires"), builtin_disp=True),
    "XTB1": _M("GFN1-xTB", "xtb", ("xtbwires",), builtin_disp=True, note="method_ref_partial"),
    "GFN1-XTB": _M("GFN1-xTB", "xtb", ("xtbwires",), builtin_disp=True, note="method_ref_partial"),
}

FAMILY = {
    "hybrid": ("hybrid density functional", "杂化密度泛函"),
    "gga": ("generalized-gradient-approximation (GGA) functional", "广义梯度近似（GGA）泛函"),
    "meta": ("meta-GGA functional", "meta-GGA 泛函"),
    "metahybrid": ("hybrid meta-GGA functional", "杂化 meta-GGA 泛函"),
    "rsh": ("range-separated hybrid functional", "范围分离杂化泛函"),
    "double": ("double-hybrid functional", "双杂化泛函"),
}

DISP = {  # name in the level string, en, zh, refs
    "D3BJ": ("D3(BJ)", "Grimme's D3 dispersion correction with Becke–Johnson damping",
             "Grimme 的 D3 色散校正（Becke–Johnson 阻尼）", ("d3", "d3bj")),
    "D3ZERO": ("D3(0)", "Grimme's D3 dispersion correction with zero damping",
               "Grimme 的 D3 色散校正（零阻尼）", ("d3",)),
    "D4": ("D4", "the D4 dispersion correction", "D4 色散校正", ("d4",)),
}

SOLVENT_NAMES = {  # ORCA name -> (en, zh)
    "WATER": ("water", "水"), "H2O": ("water", "水"), "METHANOL": ("methanol", "甲醇"),
    "ETHANOL": ("ethanol", "乙醇"), "ACETONITRILE": ("acetonitrile", "乙腈"), "MECN": ("acetonitrile", "乙腈"),
    "ACETONE": ("acetone", "丙酮"), "DMSO": ("dimethyl sulfoxide (DMSO)", "二甲基亚砜（DMSO）"),
    "DMF": ("N,N-dimethylformamide (DMF)", "N,N-二甲基甲酰胺（DMF）"),
    "THF": ("tetrahydrofuran (THF)", "四氢呋喃（THF）"), "DICHLOROMETHANE": ("dichloromethane", "二氯甲烷"),
    "CH2CL2": ("dichloromethane", "二氯甲烷"), "CHLOROFORM": ("chloroform", "氯仿"),
    "TOLUENE": ("toluene", "甲苯"), "BENZENE": ("benzene", "苯"), "HEXANE": ("n-hexane", "正己烷"),
    "N-HEXANE": ("n-hexane", "正己烷"), "DIETHYLETHER": ("diethyl ether", "乙醚"),
    "ETHYLACETATE": ("ethyl acetate", "乙酸乙酯"), "PYRIDINE": ("pyridine", "吡啶"),
    "OCTANOL": ("1-octanol", "正辛醇"), "1-OCTANOL": ("1-octanol", "正辛醇"),
}

#: which sentence an ORCA-listed paper belongs to
SLOT = {
    **{k: "program" for k in ("orca6", "orca5", "orca4", "orca2012", "orca2020", "shark", "libxc", "scf2000")},
    **{k: "ri" for k in ("rij2003", "rijk2009", "cosx2009", "cosx2021", "izsak2011", "izsak2012", "izsak2013",
                         "eichkorn95")},
    **{k: "disp" for k in ("d3", "d3bj", "d4", "d4_2017", "gcp")},
    **{k: "freq" for k in ("hess2015", "cpcm_hess")},
    **{k: "solv" for k in ("cpcm_orca", "cpcm_barone", "smd")},
    **{k: "tddft" for k in ("tddft_ri", "tda")},
    **{k: "nmr" for k in ("giao_orca", "spinspin2017", "ditchfield74", "wolinski90")},
    **{k: "method" for k in ("lpno2009", "lpno_cepa", "dlpno2013", "dlpno_t", "sparse", "bistoni", "gfn2", "xtbwires",
                             "r2scan3c", "b973c", "pbeh3c", "hf3c", "wb97x3c")},
    "neb": "neb", "goat": "goat",
}


def _basis_refs(basis: str) -> tuple[tuple[str, ...], bool]:
    """(reference keys, known) for an orbital basis set name."""
    b = basis.lower()
    if b.startswith("ma-def2-"):
        return ("def2", "madef2"), True
    if b.startswith("def2-"):
        return (("def2", "def2d") if re.search(r"(svp|tzvpp?|qzvpp?)d$", b) else ("def2",)), True
    if b.startswith("aug-cc-p"):
        return ("dunning89", "kendall92"), True
    if b.startswith("cc-p"):
        return ("dunning89",), True
    if b.startswith("6-311"):
        refs = ["krishnan80"]
    elif b.startswith("6-31"):
        refs = ["hehre72"]
    else:
        return (), False
    if "*" in b or "(d" in b or "(2d" in b or "(3d" in b:
        refs.append("hariharan73") if b.startswith("6-31") and not b.startswith("6-311") else None
    if "+" in b:
        refs.append("clark83")
    return tuple(refs), True


def _aux_refs(aux: str) -> tuple[str, ...]:
    a = aux.lower()
    if a == "def2/j":
        return ("def2j",)
    if a in ("def2/jk", "def2/jksmall"):
        return ("def2jk",)
    if a.endswith("/c") and a.startswith("def2"):
        return ("def2c",)
    return ()


# ------------------------------------------------------------------------------------------ plan
@dataclass
class Sentence:
    en: str
    zh: str
    refs: list[str] = field(default_factory=list)      # reference keys, in citation order
    #: where the citation goes: "end" (before the full stop) or a marker "{c}" inside the text
    paragraph: int = 0


@dataclass
class Report:
    en: str = ""
    zh: str = ""
    refs: list[Ref] = field(default_factory=list)
    #: (code, values) for things the user should check or complete by hand
    notes: list[tuple[str, dict]] = field(default_factory=list)


@dataclass
class _Level:
    method: MethodInfo | None
    method_kw: str
    basis: str
    disp: str                 # D3BJ | D3ZERO | D4 | ""
    solvation: str
    solvent: str
    multiscale: str
    facts: list[OutputFacts] = field(default_factory=list)
    jobs: list[JobFacts] = field(default_factory=list)

    @property
    def name(self) -> str:
        m = self.method
        meth = m.name if m else self.method_kw
        if m and m.family in ("composite", "xtb"):
            return meth
        if self.disp and not (m and m.builtin_disp) and self.disp in DISP:
            meth += "-" + DISP[self.disp][0]
        return f"{meth}/{self.basis}" if self.basis else meth

    def tasks(self) -> set[str]:
        return {t for j in self.jobs for t in j.tasks}


def _level_of(f: OutputFacts, j: JobFacts) -> _Level:
    info = METHODS.get(j.method.upper())
    basis = j.basis
    return _Level(info, j.method, basis, f.dispersion, j.solvation or ("SMD" if f.smd else ("CPCM" if f.cpcm else "")),
                  j.solvent or f.solvent_reported, j.multiscale)


def _cite(order: list[str], keys) -> str:
    nums = []
    for k in keys:
        if k not in order:
            order.append(k)
        n = order.index(k) + 1
        if n not in nums:
            nums.append(n)
    if not nums:
        return ""
    nums.sort()
    parts, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        if j - i >= 2:
            parts.append(f"{nums[i]}–{nums[j]}")
        else:
            parts.extend(str(n) for n in nums[i:j + 1])
        i = j + 1
    return "[" + ",".join(parts) + "]"


def _solvent(name: str) -> tuple[str, str]:
    key = name.strip().strip('"').upper()
    if key in SOLVENT_NAMES:
        return SOLVENT_NAMES[key]
    low = name.strip().strip('"').lower()
    return low, low


def _join_en(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return ", ".join(items[:-1]) + ", and " + items[-1]


def _join_zh(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return "、".join(items[:-1]) + "和" + items[-1]


def _fmt_num(x: float) -> str:
    return f"{x:g}"


class _Planner:
    def __init__(self, facts: list[OutputFacts], scope: str) -> None:
        self.facts = [p for f in facts for p in (f.parts or [f])]      # one entry per calculation
        self.scope = scope if scope in SCOPES else "standard"
        self.sents: list[Sentence] = []
        self.notes: list[tuple[str, dict]] = []
        self.extra: dict[str, Ref] = {}      # refs not in REFS (key -> Ref)
        self.done: set[str] = set()          # sentences already written (dedupe)
        #: file path -> slot -> ORCA-listed keys to add (scope dependent)
        self.orca: dict[str, dict[str, list[str]]] = {}
        self._collect_orca()

    # ---------------------------------------------------------------- ORCA's own list
    def _collect_orca(self) -> None:
        cats = {"concise": (), "standard": ("essential", "high"), "full": ("essential", "high", "suggested")}[self.scope]
        for f in self.facts:
            for c in f.citations:
                if c.category not in cats:
                    continue
                key = key_for_doi(c.doi)
                if key is None:
                    r = ref_from_orca(c.authors, c.title, c.source, c.doi)
                    self.extra[r.key] = r
                    key = r.key
                slot = SLOT.get(key, "program")
                lst = self.orca.setdefault(f.path, {}).setdefault(slot, [])
                if key not in lst:
                    lst.append(key)

    def orca_refs(self, slot: str, facts: list[OutputFacts] | None = None) -> list[str]:
        """Papers ORCA lists for ``slot`` in these outputs (all outputs when None)."""
        out: list[str] = []
        for f in (self.facts if facts is None else facts):
            for k in self.orca.get(f.path, {}).get(slot, []):
                if k not in out:
                    out.append(k)
        return out

    def add(self, en: str, zh: str, refs=(), *, once: str | None = None, para: int = 1) -> None:
        if once is not None:
            if once in self.done:
                return
            self.done.add(once)
        uniq: list[str] = []
        for k in refs:
            if k not in uniq:
                uniq.append(k)
        self.sents.append(Sentence(en, zh, uniq, para))

    def note(self, code: str, **values) -> None:
        if (code, values) not in self.notes:
            self.notes.append((code, values))

    # ---------------------------------------------------------------- plan
    def plan(self) -> None:
        facts = [f for f in self.facts if f.jobs]
        if not facts:
            self.note("no_input")
            return
        self._program(facts)
        levels: list[_Level] = []
        for f in facts:
            if not f.terminated_normally:
                self.note("not_normal", file=_name(f.path))
            for j in f.jobs:
                lv = _level_of(f, j)
                same = next((x for x in levels if (x.method_kw.upper(), x.basis.lower(), x.disp, x.solvation,
                                                   x.solvent.lower(), x.multiscale) ==
                             (lv.method_kw.upper(), lv.basis.lower(), lv.disp, lv.solvation, lv.solvent.lower(),
                              lv.multiscale)), None)
                if same is None:
                    levels.append(lv)
                    same = lv
                same.facts.append(f)
                same.jobs.append(j)
        order = {"goat": 0, "md": 1, "opt": 2, "optts": 2, "scan": 2, "neb": 2, "irc": 3, "freq": 3,
                 "engrad": 5, "sp": 5, "tddft": 6, "nmr": 6}
        levels.sort(key=lambda lv: min(order.get(t, 9) for t in lv.tasks()) if lv.tasks() else 9)
        for lv in levels:
            self._level(lv)
        self._combination(levels)

    def _program(self, facts: list[OutputFacts]) -> None:
        versions = sorted({f.version for f in facts if f.version}, key=lambda v: [int(x) for x in v.split(".")])
        majors = {int(v.split(".")[0]) for v in versions}
        major = int(versions[-1].split(".")[0]) if versions else 0
        if major in (6, 7):
            base = ["orca2012", "orca6"]
        elif major == 5:
            base = ["orca5"]
        elif major == 4:
            base = ["orca4"]
        elif major:
            base = ["orca2012"]
        else:
            base = []
        refs = base + [k for k in self.orca_refs("program") if k not in base]
        if not versions:
            self.note("no_version")
            self.add("All calculations were carried out with the ORCA program package.",
                     "所有计算均使用 ORCA 程序包完成。", refs, para=0)
            return
        if len(versions) > 1:
            self.note("several_versions", versions=", ".join(versions))
        if {6, 7} <= majors:
            self.note("mixed_6_7")
        ven = _join_en(versions)
        vzh = "、".join(versions)
        word = "versions" if len(versions) > 1 else "version"
        self.add(f"All calculations were carried out with the ORCA program package ({word} {ven}).",
                 f"所有计算均使用 ORCA 程序包（{vzh} 版）完成。", refs, para=0)

    # ---------------------------------------------------------------- one level of theory
    def _level(self, lv: _Level) -> None:
        tasks = lv.tasks()
        m = lv.method
        if m is None:
            self.note("unknown_method", method=lv.method_kw or "?")
        elif m.note:
            self.note(m.note, method=m.name)
        name = lv.name
        en, zh = self._task_phrase(lv, tasks)
        if en:
            self.add(f"{en} were performed at the {name} level of theory.", f"{zh}在 {name} 水平下进行。", para=1)
        self._method_sentence(lv)
        self._ri_sentence(lv)
        self._solvation_sentence(lv)
        self._settings_sentence(lv)
        if "freq" in tasks:
            self._freq_sentences(lv, tasks)
        if "tddft" in tasks:
            self._tddft_sentence(lv)
        if "nmr" in tasks:
            self._nmr_sentence(lv)
        if "md" in tasks:
            self._md_sentence(lv)
        if lv.multiscale:
            self._multiscale_sentence(lv)
        self._spectra(lv)

    def _task_phrase(self, lv: _Level, tasks: set[str]) -> tuple[str, str]:
        en: list[str] = []
        zh: list[str] = []
        if "goat" in tasks:
            en.append("Conformer searches with the GOAT global optimizer" + _cite_marker("goat"))
            zh.append("使用全局优化算法 GOAT" + _cite_marker("goat") + "进行的构象搜索")
        if "md" in tasks:
            en.append("Born–Oppenheimer molecular dynamics simulations")
            zh.append("Born–Oppenheimer 分子动力学模拟")
        if "opt" in tasks and "freq" in tasks:
            en.append("Geometry optimizations and harmonic vibrational frequency calculations")
            zh.append("几何结构优化及谐振频率计算")
        elif "opt" in tasks:
            en.append("Geometry optimizations")
            zh.append("几何结构优化")
        if "optts" in tasks:
            en.append("Transition-state optimizations" + (" and frequency calculations" if "freq" in tasks else ""))
            zh.append("过渡态优化" + ("及频率计算" if "freq" in tasks else ""))
        if "scan" in tasks:
            en.append("Relaxed potential energy surface scans")
            zh.append("柔性势能面扫描")
        if "neb" in tasks:
            kws = {k.upper() for j in lv.jobs for k in j.keywords}
            if "NEB-CI" in kws:
                en.append("Climbing-image nudged elastic band (NEB-CI) calculations" + _cite_marker("neb"))
                zh.append("爬坡图像弹性带（NEB-CI）计算" + _cite_marker("neb"))
            else:
                en.append("Nudged elastic band calculations with subsequent transition-state optimization (NEB-TS)"
                          + _cite_marker("neb"))
                zh.append("弹性带结合过渡态优化（NEB-TS）计算" + _cite_marker("neb"))
        if "irc" in tasks:
            en.append("Intrinsic reaction coordinate (IRC) calculations" + _cite_marker("fukui81"))
            zh.append("内禀反应坐标（IRC）计算" + _cite_marker("fukui81"))
        if "freq" in tasks and not ({"opt", "optts"} & tasks):
            en.append("Harmonic vibrational frequency calculations")
            zh.append("谐振频率计算")
        if "engrad" in tasks and not (tasks - {"engrad", "sp"}):
            en.append("Energy and gradient calculations")
            zh.append("能量和梯度计算")
        if "sp" in tasks and not (tasks - {"sp"}):
            en.append("Single-point energy calculations")
            zh.append("单点能计算")
        if not en:
            return "", ""
        return _join_en(en), _join_zh(zh)

    def _method_sentence(self, lv: _Level) -> None:
        m = lv.method
        if m is None:
            return
        if m.family == "composite":
            parts_en, parts_zh = [], []
            f0 = lv.facts[0]
            basis = f0.basis_reported[0] if f0.basis_reported else ""
            if basis:
                parts_en.append(f"the {basis} basis set")
                parts_zh.append(f"{basis} 基组")
            if f0.dispersion in DISP:
                parts_en.append(f"the {DISP[f0.dispersion][0]} dispersion correction")
                parts_zh.append(f"{DISP[f0.dispersion][0]} 色散校正")
            if f0.gcp:
                parts_en.append("the geometrical counterpoise correction (gCP)")
                parts_zh.append("几何反平衡校正（gCP）")
            refs = list(m.refs)
            if self.scope != "concise":
                refs += _disp_refs(f0.dispersion, self.scope)
                if f0.gcp:
                    refs.append("gcp")
            tail_en = f", which uses {_join_en(parts_en)}" if parts_en else ""
            tail_zh = f"，该方法包含{_join_zh(parts_zh)}" if parts_zh else ""
            self.add(f"{m.name} is the composite method of Grimme and co-workers{{c}}{tail_en}.",
                     f"{m.name} 是 Grimme 等人提出的复合方法{{c}}{tail_zh}。", refs, once="m:" + m.name)
            return
        if m.family == "xtb":
            self.add(f"{m.name} denotes the semiempirical extended tight-binding method{{c}}.",
                     f"{m.name} 为半经验扩展紧束缚方法{{c}}。", list(m.refs) + self.orca_refs("method", lv.facts),
                     once="m:" + m.name)
            return
        if m.family in ("hf", "mp2", "cc"):
            refs = list(m.refs)
            if m.family == "cc":
                refs += [k for k in self.orca_refs("method", lv.facts) if SLOT.get(k) == "method"]
                pno = next((j.pno for j in lv.jobs if j.pno), "")
                en = f"The domain-based local pair natural orbital coupled-cluster method {m.name}{{c}}"
                zh = f"采用基于域的局域对自然轨道耦合簇方法 {m.name}{{c}}"
                if pno:
                    en += f" was used with {pno} settings"
                    zh += f"（{pno} 设置）"
                else:
                    en += " was used"
                self._basis_clause(lv, en, zh, refs)
                return
            label_en = {"hf": "Hartree–Fock", "mp2": f"second-order Møller–Plesset perturbation theory ({m.name})"}[
                m.family]
            label_zh = {"hf": "Hartree–Fock 方法", "mp2": f"二阶 Møller–Plesset 微扰理论（{m.name}）"}[m.family]
            self._basis_clause(lv, f"{label_en[0].upper()}{label_en[1:]}{{c}} was used", f"采用{label_zh}{{c}}", refs)
            return
        fam_en, fam_zh = FAMILY.get(m.family, ("density functional", "密度泛函"))
        en = f"The {m.name} {fam_en}{{c}}"
        zh = f"采用 {m.name} {fam_zh}{{c}}"
        refs = list(m.refs)
        d = lv.disp
        if d in DISP and not m.builtin_disp:
            dk = _disp_refs(d, self.scope)
            en += f" was combined with {DISP[d][1]}{_cite_marker(*dk)}"
            zh += f"，结合{DISP[d][2]}{_cite_marker(*dk)}"
        elif m.builtin_disp and d in DISP:
            dk = _disp_refs(d, self.scope) if d == "D4" else []
            if dk:
                en += f" (which includes {DISP[d][1]}{_cite_marker(*dk)})"
                zh += f"（含{DISP[d][2]}{_cite_marker(*dk)}）"
        else:
            if m.family not in ("double",) and not m.builtin_disp:
                self.note("no_dispersion", method=m.name)
        en += " was used" if "combined" not in en else ""
        self._basis_clause(lv, en, zh, refs, once="m:" + lv.name)

    def _basis_clause(self, lv: _Level, en: str, zh: str, refs: list[str], once: str | None = None) -> None:
        if lv.basis:
            brefs, known = _basis_refs(lv.basis)
            if not known:
                cited = self._orca_printed_basis(lv.facts, lv.basis)
                brefs = tuple(cited)
                if not cited:
                    self.note("basis_ref_missing", basis=lv.basis)
            en += f", together with the {lv.basis} basis set{_cite_marker(*brefs)}"
            zh += f"，基组为 {lv.basis}{_cite_marker(*brefs)}"
            heavy = sorted({e for f in lv.facts for e in f.elements if _Z.get(e, 0) > 36})
            if heavy and lv.basis.lower().startswith(("def2-", "ma-def2-")):
                en += f"; the def2 effective core potentials were applied to {', '.join(heavy)}"
                zh += f"；{'、'.join(heavy)} 使用 def2 有效核势（ECP）"
                if all(_Z[e] in _ANDRAE for e in heavy):
                    en += _cite_marker("def2ecp")
                    zh += _cite_marker("def2ecp")
                else:
                    self.note("ecp_ref", elements=", ".join(heavy))
        self.add(en + ".", zh + "。", refs, once=once)

    def _orca_printed_basis(self, facts: list[OutputFacts], basis: str) -> list[str]:
        keys = []
        for f in facts:
            for name, lines in f.basis_citation_text.items():
                if name.lower() != basis.lower():
                    continue
                for i, text in enumerate(lines):
                    k = f"basis:{name}:{i}"
                    self.extra.setdefault(k, raw_ref(k, text))
                    keys.append(k)
                    self.note("ref_unchecked", text=text)
        return keys

    def _ri_sentence(self, lv: _Level) -> None:
        m = lv.method
        if m is not None and m.family in ("xtb",):
            return
        f = lv.facts[0]
        aux = [a for j in lv.jobs for a in j.aux_bases] or f.aux_reported
        auxj = next((a for a in aux if a.lower().endswith("/j")), "")
        # the JK fitting set is usually given in %basis AUXJK, not on the ! line: then take ORCA's own report
        auxjk = next((a for a in [*aux, *(r for x in lv.facts for r in x.aux_reported)]
                      if a.lower().endswith(("/jk", "/jksmall"))), "")
        auxc = next((a for a in aux if a.lower().endswith("/c")), "")
        ri_refs = self.orca_refs("ri", lv.facts)
        if f.ri_jk:
            refs = ["rijk2009"] + [k for k in ri_refs if k != "rijk2009"]
            en = "The resolution-of-the-identity approximation was used for both the Coulomb and the exchange " \
                 "terms (RI-JK){c}"
            zh = "库仑项和交换项均采用单位分解近似（RI-JK）{c}"
            fit = auxjk
        elif f.cosx:
            refs = ["cosx2009", "cosx2021"] + [k for k in ri_refs if k not in ("cosx2009", "cosx2021")]
            en = "The RIJCOSX approximation (resolution of the identity for the Coulomb term and the " \
                 "chain-of-spheres algorithm for exchange){c} was employed"
            zh = "计算中采用 RIJCOSX 近似（库仑项使用单位分解（RI），交换项使用 chain-of-spheres 算法）{c}"
            fit = auxj
        elif f.ri_j:
            refs = ["rij2003"] + [k for k in ri_refs if k != "rij2003"]
            en = "The resolution-of-the-identity approximation for the Coulomb term (RI-J){c} was employed"
            zh = "库仑项采用单位分解近似（RI-J）{c}"
            fit = auxj
        else:
            refs = []
            en = zh = fit = ""
        if en and fit and not (m is not None and m.family == "composite"):
            ar = _aux_refs(fit)
            en += f" with the {fit} auxiliary basis set{_cite_marker(*ar)}"
            zh += f"，辅助基组为 {fit}{_cite_marker(*ar)}"
            if fit.lower() in ("def2/jk", "def2/jksmall") and any(
                57 <= _Z.get(e, 0) <= 71 for x in lv.facts for e in x.elements
            ):
                self.note("basis_ref_missing", basis=f"{fit} (La–Lu)")
        if en:
            self.add(en + ".", zh + "。", refs, once=f"ri:{f.ri_jk}:{f.cosx}:{f.ri_j}:{fit}")
        if any(x.gpu for x in lv.facts):
            self.add("The RI-JK integrals were evaluated on the GPU (NVIDIA cuEST library, ORCA 7).",
                     "RI-JK 积分在 GPU 上计算（NVIDIA cuEST 库，ORCA 7）。", once="gpu")
        if auxc:
            ar = _aux_refs(auxc)
            self.add(f"The {auxc} auxiliary basis set{_cite_marker(*ar)} was used for the correlation treatment.",
                     f"相关能计算使用 {auxc} 辅助基组{_cite_marker(*ar)}。", once="auxc:" + auxc)

    def _solvation_sentence(self, lv: _Level) -> None:
        if not lv.solvation:
            return
        s_en, s_zh = _solvent(lv.solvent) if lv.solvent else ("", "")
        orca = self.orca_refs("solv", lv.facts)
        if lv.solvation == "SMD":
            refs = ["smd"] + orca
            en = "Solvent effects were described with the SMD continuum solvation model{c}"
            zh = "溶剂效应采用 SMD 连续介质溶剂模型{c}描述"
        elif lv.solvation == "CPCM":
            refs = ["cpcm_barone"] + orca
            en = "Solvent effects were described with the conductor-like polarizable continuum model (CPCM){c}"
            zh = "溶剂效应采用类导体极化连续介质模型（CPCM）{c}描述"
        else:
            self.note("solvation_ref_missing", model=lv.solvation)
            refs = []
            en = f"Solvent effects were described with the {lv.solvation} implicit solvation model"
            zh = f"溶剂效应采用 {lv.solvation} 隐式溶剂模型描述"
        if s_en:
            en += f" for {s_en}"
            zh = zh.replace("描述", f"描述，溶剂为{s_zh}")
        self.add(en + ".", zh + "。", refs, once=f"solv:{lv.solvation}:{s_en}")

    def _settings_sentence(self, lv: _Level) -> None:
        j0 = lv.jobs[0]
        en, zh = [], []
        if j0.scf:
            word_en, word_zh = _STRICT.get(j0.scf.lower().replace("scf", ""), ("", ""))
            en.append(f"{word_en} SCF convergence criteria ({j0.scf})".strip())
            zh.append(f"{word_zh}自洽场收敛标准（{j0.scf}）")
        if j0.grid:
            en.append(f"the {j0.grid} integration grid")
            zh.append(f"{j0.grid} 积分格点")
        if j0.opt_level:
            word_en, word_zh = _STRICT.get(j0.opt_level.lower().replace("opt", ""), ("", ""))
            en.append(f"{word_en} geometry convergence criteria ({j0.opt_level})".strip())
            zh.append(f"{word_zh}几何收敛标准（{j0.opt_level}）")
        if en:
            self.add(f"{_join_en(en)[0].upper()}{_join_en(en)[1:]} were applied.", f"计算采用{_join_zh(zh)}。",
                     once="set:" + "|".join(en))
        if any(f.multiplicity and f.multiplicity > 1 for f in lv.facts) or any(j.unrestricted for j in lv.jobs):
            m = lv.method
            if m is not None and m.family not in ("xtb", "composite") or m is None:
                self.add("Open-shell species were treated in a spin-unrestricted formalism.",
                         "开壳层体系采用自旋非限制方法处理。", once="unrestricted")

    def _freq_sentences(self, lv: _Level, tasks: set[str]) -> None:
        freq = [f for f in lv.facts if f.n_imaginary is not None]
        mins = [f for f, j in zip(lv.facts, lv.jobs) if "freq" in j.tasks and "opt" in j.tasks]
        tss = [f for f, j in zip(lv.facts, lv.jobs) if "freq" in j.tasks and "optts" in j.tasks]
        bad_min = [f for f in mins if f.n_imaginary]
        bad_ts = [f for f in tss if f.n_imaginary != 1]
        for f in bad_min:
            self.note("min_has_imag", file=_name(f.path), n=f.n_imaginary)
        for f in bad_ts:
            self.note("ts_not_one_imag", file=_name(f.path), n=f.n_imaginary)
        refs = self.orca_refs("freq", lv.facts)
        if mins and not bad_min:
            self.add("The absence of imaginary frequencies confirmed that the optimized structures are local minima"
                     + ("{c}" if refs else "") + ".",
                     "频率分析中无虚频，表明优化得到的结构为势能面上的局域极小点" + ("{c}" if refs else "") + "。", refs)
            refs = []
        if tss and not bad_ts:
            wn = ", ".join(f"{abs(x):.0f}i" for f in tss for x in f.imaginary)
            self.add(f"Each transition state showed exactly one imaginary frequency ({wn} cm⁻¹).",
                     f"每个过渡态均有且仅有一个虚频（{wn} cm⁻¹）。", refs)
            refs = []
        if refs and freq:
            self.add("Vibrational frequencies were obtained from analytic second derivatives{c}.",
                     "振动频率由能量的解析二阶导数求得{c}。", refs)
        temps = sorted({f.thermo_temperature for f in lv.facts if f.thermo_temperature is not None})
        press = sorted({f.thermo_pressure for f in lv.facts if f.thermo_pressure is not None})
        if temps:
            t = "/".join(_fmt_num(x) for x in temps)
            p = "/".join(_fmt_num(x) for x in press) if press else ""
            cond_en = f"{t} K" + (f" and {p} atm" if p else "")
            cond_zh = f"{t} K" + (f"、{p} atm" if p else "")
            en = (f"Thermal corrections to the enthalpy and Gibbs free energy were evaluated at {cond_en} within the "
                  "ideal-gas, rigid-rotor and harmonic-oscillator approximations")
            zh = f"焓和 Gibbs 自由能的热校正在 {cond_zh} 下按理想气体、刚性转子和谐振子近似计算"
            refs = []
            if any(f.qrrho for f in lv.facts):
                en += "; the vibrational entropy was computed with Grimme's quasi-RRHO treatment of low-frequency " \
                      "modes{c}"
                zh += "，振动熵采用 Grimme 的准刚性转子-谐振子（quasi-RRHO）方法处理低频振动{c}"
                refs = ["qrrho"]
            self.add(en + ".", zh + "。", refs, once=f"thermo:{t}:{p}")

    def _tddft_sentence(self, lv: _Level) -> None:
        roots = sorted({j.nroots for j in lv.jobs if j.nroots})
        trip = any(j.triplets for j in lv.jobs)
        tda = [f.tda for f in lv.facts if f.tda is not None]
        n = ("–".join(str(x) for x in (roots[0], roots[-1])) if len(roots) > 1 else str(roots[0])) if roots else ""
        states_en = f"the lowest {n} singlet" + (" and triplet" if trip else "") + " excited states" if n else \
            "the excited states"
        states_zh = f"最低 {n} 个单重态" + ("和三重态" if trip else "") + "激发态" if n else "激发态"
        orca = self.orca_refs("tddft", lv.facts)
        if tda and all(tda):
            refs = ["tda"] + orca
            en = f"Vertical excitation energies of {states_en} were computed with time-dependent density functional " \
                 "theory within the Tamm–Dancoff approximation (TDA){c}"
            zh = f"{states_zh}的垂直激发能采用 Tamm–Dancoff 近似（TDA）下的含时密度泛函理论{{c}}计算"
        else:
            refs = orca
            en = f"Vertical excitation energies of {states_en} were computed with time-dependent density functional " \
                 "theory (TD-DFT)" + ("{c}" if refs else "")
            zh = f"{states_zh}的垂直激发能采用含时密度泛函理论（TD-DFT）" + ("{c}" if refs else "") + "计算"
        self.add(en + f" at the {lv.name} level.", zh + f"，计算水平为 {lv.name}。", refs, once="td:" + lv.name)

    def _nmr_sentence(self, lv: _Level) -> None:
        eprnmr = " ".join(j.blocks.get("eprnmr", "") for j in lv.jobs)
        couplings = bool(re.search(r"\bss(all|fc|sd|pso|dso)\b", eprnmr, re.I))
        shieldings = any("NMR" in (k.upper() for k in j.keywords) for j in lv.jobs) or \
            bool(re.search(r"\bshift\b", eprnmr, re.I))
        refs = ["ditchfield74", "wolinski90", "giao_orca"] + self.orca_refs("nmr", lv.facts)
        if shieldings:
            en = f"NMR shielding constants were computed with gauge-including atomic orbitals (GIAOs){{c}} at the " \
                 f"{lv.name} level"
            zh = f"NMR 屏蔽常数采用规范不变原子轨道（GIAO）方法{{c}}在 {lv.name} 水平下计算"
            if couplings:
                en += ", together with indirect spin–spin coupling constants"
                zh += "，并计算了间接自旋-自旋耦合常数"
        else:
            refs = self.orca_refs("nmr", lv.facts)
            en = f"Indirect NMR spin–spin coupling constants were computed at the {lv.name} level" + \
                 ("{c}" if refs else "")
            zh = f"间接 NMR 自旋-自旋耦合常数在 {lv.name} 水平下计算" + ("{c}" if refs else "")
        self.add(en + ".", zh + "。", refs, once="nmr:" + lv.name)

    def _md_sentence(self, lv: _Level) -> None:
        j = next(j for j in lv.jobs if "md" in j.tasks)
        en, zh, refs = [], [], []
        if j.md_timestep:
            en.append(f"a time step of {_fmt_num(j.md_timestep)} fs")
            zh.append(f"时间步长 {_fmt_num(j.md_timestep)} fs")
        if j.md_temperature:
            en.append(f"a temperature of {_fmt_num(j.md_temperature)} K")
            zh.append(f"温度 {_fmt_num(j.md_temperature)} K")
        thermo = j.md_thermostat.upper()
        if thermo == "CSVR":
            en.append("the canonical sampling through velocity rescaling (CSVR) thermostat{c}")
            zh.append("CSVR（随机速度重标度）恒温器{c}")
            refs = ["csvr"]
        elif thermo == "BERENDSEN":
            en.append("the Berendsen thermostat{c}")
            zh.append("Berendsen 恒温器{c}")
            refs = ["berendsen"]
        if en:
            self.add(f"The molecular dynamics simulations used {_join_en(en)}.", f"分子动力学模拟采用{_join_zh(zh)}。",
                     refs, once="md")

    def _multiscale_sentence(self, lv: _Level) -> None:
        ms = lv.multiscale.upper()
        if ms.startswith("QM/") and ms != "QM/MM":
            low = lv.multiscale[3:]
            info = METHODS.get(low.upper())
            low_name = info.name if info else low
            refs = list(info.refs) if info else []
            self.add(f"A two-layer QM/QM2 scheme was used, with the QM region treated at the {lv.name} level and the "
                     f"rest of the system at the {low_name} level{{c}}.",
                     f"计算采用 QM/QM2 双层方法：QM 区域在 {lv.name} 水平下处理，其余部分在 {low_name} 水平下处理{{c}}。",
                     refs, once="ms:" + ms)
        else:
            self.add(f"A QM/MM scheme was used, with the QM region treated at the {lv.name} level.",
                     f"计算采用 QM/MM 方法，QM 区域在 {lv.name} 水平下处理。", once="ms:" + ms)
            self.note("qmmm_details")

    def _spectra(self, lv: _Level) -> None:
        for j in lv.jobs:
            if re.search(r"\bdovcd\s+true\b", j.blocks.get("freq", ""), re.I):
                self.add("Vibrational circular dichroism (VCD) rotational strengths were computed along with the IR "
                         "intensities.", "在计算红外强度的同时计算了振动圆二色（VCD）转动强度。", once="vcd")
            if re.search(r"\bpolar\s+1\b", j.blocks.get("elprop", ""), re.I) and "freq" in j.tasks:
                self.add("Raman activities were obtained from the polarizability derivatives.",
                         "拉曼活性由极化率导数求得。", once="raman")

    def _combination(self, levels: list[_Level]) -> None:
        freq = [lv for lv in levels if "freq" in lv.tasks()]
        sp = [lv for lv in levels if lv.tasks() == {"sp"}]
        if len(freq) == 1 and len(sp) == 1 and freq[0].name != sp[0].name:
            self.add(f"Gibbs free energies were obtained by adding the thermal corrections from the {freq[0].name} "
                     f"frequency calculations to the {sp[0].name} single-point energies.",
                     f"Gibbs 自由能由 {sp[0].name} 单点能加上 {freq[0].name} 频率计算得到的热校正求得。", para=2)
            self.note("combination_check")


_STRICT = {"loose": ("loose", "宽松的"), "sloppy": ("loose", "宽松的"), "normal": ("normal", "常规"),
           "strong": ("strong", "较严格的"), "tight": ("tight", "严格的"), "verytight": ("very tight", "非常严格的"),
           "extreme": ("extremely tight", "极严格的")}

_Z = {e: i + 1 for i, e in enumerate(
    "H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr "
    "Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu "
    "Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn".split())}
#: Andrae et al. 1990 covers the second- and third-row transition elements (Y–Cd, La, Hf–Hg)
_ANDRAE = set(range(39, 49)) | {57} | set(range(72, 81))


def _disp_refs(d: str, scope: str) -> list[str]:
    if d not in DISP:
        return []
    keys = list(DISP[d][3])
    if d == "D4" and scope != "concise":
        keys.append("d4_2017")
    return keys


def _cite_marker(*keys: str) -> str:
    return "{c:" + ",".join(keys) + "}" if keys else ""


def _name(path: str) -> str:
    return re.split(r"[\\/]", path)[-1] if path else "?"


_MARK = re.compile(r"\{c(?::([^}]*))?\}")


def _render(sents: list[Sentence], lang: str, order: list[str]) -> str:
    paras: dict[int, list[str]] = {}
    for s in sents:
        text = s.en if lang == "en" else s.zh

        def sub(m: re.Match, s=s) -> str:
            keys = m.group(1).split(",") if m.group(1) else s.refs
            c = _cite(order, [k for k in keys if k])
            return (" " + c) if (c and lang == "en") else c

        if "{c}" not in text and s.refs:
            text = text[:-1] + "{c}" + text[-1]
        text = _MARK.sub(sub, text)
        paras.setdefault(s.paragraph, []).append(text)
    sep = " " if lang == "en" else ""
    text = "\n\n".join(sep.join(p) for _, p in sorted(paras.items()) if p)
    return _zh_space(text) if lang == "zh" else text


_CJK = "\u4e00-\u9fff"


def _zh_space(text: str) -> str:
    """One space between Chinese characters and Latin words (not before citation brackets)."""
    text = re.sub(rf"([{_CJK}])([A-Za-zωΔα-ζ])", r"\1 \2", text)
    text = re.sub(rf"([A-Za-z0-9)\]ωζ])([{_CJK}])", r"\1 \2", text)
    text = re.sub(rf"(\]) ([{_CJK}])", r"\1\2", text)          # "[3]描述" stays together
    return text


def build_report(facts: list[OutputFacts], scope: str = "standard") -> Report:
    """The methods text (English and Chinese) for these outputs, with its references."""
    pl = _Planner(facts, scope)
    pl.plan()
    order: list[str] = []
    en = _render(pl.sents, "en", order)
    order_zh: list[str] = []
    zh = _render(pl.sents, "zh", order_zh)
    if order_zh != order:      # both languages cite in the same order by construction; keep English numbering
        zh = _render(pl.sents, "zh", list(order))
    refs = [pl.extra[k] if k in pl.extra else ref(k) for k in order]
    # the English text merges paragraphs 0 and 1 (program + methods), as is usual
    en = _merge_first(en, " ")
    zh = _merge_first(zh, "")
    return Report(en=en, zh=zh, refs=refs, notes=pl.notes)


def _merge_first(text: str, sep: str) -> str:
    parts = text.split("\n\n")
    if len(parts) >= 2:
        parts = [parts[0] + sep + parts[1]] + parts[2:]
    return "\n\n".join(parts)
