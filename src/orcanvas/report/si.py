"""Supporting information of a reaction project: Word, Excel and one xyz file (no Qt).

Everything printed here is read from the outputs through :func:`orcanvas.analysis.reaction.evaluate`:
coordinates and electronic energies as ORCA printed them, the rest from the same values as the table on screen.
"""

from __future__ import annotations

import io
import os
from dataclasses import dataclass
from pathlib import Path

from orcanvas.analysis.energy_table import EH_TO, EnergyRow, _formula
from orcanvas.analysis.reaction import Evaluation, SpeciesValues

FIGURE_WIDTH_IN = 6.2
QUANTITY_NAME = {"e": "ΔE", "e_zpe": "ΔE(ZPE)", "h": "ΔH", "g": "ΔG"}

TEXT = {
    "en": {
        "si": "Supporting Information", "methods": "Computational details", "refs": "References",
        "rel": "Relative energies", "abs": "Energies of all species", "diagram": "Energy diagram",
        "coords": "Cartesian coordinates",
        "rel_cap": "Table S{n}. Energies relative to {ref} in {unit}.",
        "rel_note": "ΔE: electronic energy; ΔE(ZPE): with the zero-point energy; ΔH, ΔG: enthalpy and Gibbs free energy "
                    "at {cond}.",
        "abs_cap": "Table S{n}. Electronic energies, corrections and total energies in Eh, and imaginary frequencies.",
        "abs_note": "E: electronic energy{sp}. The corrections (ZPE, H − E, G − E) are from the frequency "
                    "calculations{level} at {cond}; H and G are E plus the correction.",
        "sp": " ({m})", "level": " ({m})",
        "species": "Species", "state": "State", "route": "Route", "imag": "ν(imag) / cm⁻¹", "none": "none",
        "fig_cap": "Figure S{n}. {q} profile in {unit}{cond}.",
        "at": " at {cond}", "xyz_note": "Coordinates in Å. The first line gives charge and multiplicity.",
        "energy_line": "E = {e} Eh", "imag_line": "imaginary frequency: {f} cm⁻¹",
        "imag_lines": "imaginary frequencies: {f} cm⁻¹", "no_imag": "no imaginary frequency",
        "no_freq": "no frequency calculation", "charge": "Charge {q}, multiplicity {m}",
        "standard": ", standard state {c} mol/L",
    },
    "zh": {
        "si": "支持信息", "methods": "计算细节", "refs": "参考文献",
        "rel": "相对能量", "abs": "各物种的能量", "diagram": "能量图", "coords": "笛卡尔坐标",
        "rel_cap": "表 S{n}  相对于 {ref} 的能量（{unit}）",
        "rel_note": "ΔE：电子能；ΔE(ZPE)：加零点能；ΔH、ΔG：{cond} 下的焓和吉布斯自由能。",
        "abs_cap": "表 S{n}  电子能、校正值和总能量（Eh）以及虚频",
        "abs_note": "E：电子能{sp}。校正值（ZPE、H − E、G − E）来自 {cond} 下的频率计算{level}；H、G 为 E 加相应校正值。",
        "sp": "（{m}）", "level": "（{m}）",
        "species": "物种", "state": "状态", "route": "路线", "imag": "虚频 / cm⁻¹", "none": "无",
        "fig_cap": "图 S{n}  {q} 能量图（{unit}{cond}）",
        "at": "，{cond}", "xyz_note": "坐标单位为 Å，每个物种第一行为电荷和自旋多重度。",
        "energy_line": "E = {e} Eh", "imag_line": "虚频：{f} cm⁻¹", "imag_lines": "虚频：{f} cm⁻¹",
        "no_imag": "无虚频", "no_freq": "没有频率计算", "charge": "电荷 {q}，自旋多重度 {m}",
        "standard": "，标准态 {c} mol/L",
    },
}


@dataclass
class SIOptions:
    lang: str = "en"                    # "en" | "zh"
    methods: bool = True
    diagram: bool = True
    coordinates: bool = True
    #: relative energies to list, in this order (those without a value for any state are left out)
    quantities: tuple[str, ...] = ("e", "e_zpe", "h", "g")
    decimals: int = 1


@dataclass(frozen=True)
class SISpecies:
    """One species of the mechanism, listed once however often it takes part."""

    name: str
    values: SpeciesValues

    @property
    def row(self) -> EnergyRow | None:
        return self.values.structure

    @property
    def imaginary(self) -> list[float] | None:
        t = self.values.thermo
        if t is None or t.n_imag is None:
            return None
        return sorted(float(f) for f in t.freqs if f < -10.0) if t.freqs is not None else []


def si_species(ev: Evaluation) -> list[SISpecies]:
    out, names = {}, set()
    for st in ev.states:
        for v in st.species:
            key = (v.species.freq, v.species.sp)
            if key in out or v.structure is None:
                continue
            name, k = v.species.name, 2
            while name in names:
                name, k = f"{v.species.name} ({k})", k + 1
            names.add(name)
            out[key] = SISpecies(name, v)
    return list(out.values())


def conditions(ev: Evaluation, lang: str = "en") -> str:
    """"298.15 K and 1 atm" of the thermochemistry used; "" without any."""
    rows = [v.thermo for s in ev.states for v in s.species if v.thermo is not None]
    if not rows:
        return ""
    o = ev.reaction.thermo
    if o is not None:
        text = f"{o.temperature:g} K" + (" and " if lang == "en" else "、") + f"{o.pressure:g} atm"
        return text + (TEXT[lang]["standard"].format(c=f"{o.concentration:g}") if o.concentration else "")
    t = " / ".join(f"{x:g}" for x in sorted({round(r.temperature_k, 2) for r in rows if r.temperature_k is not None}))
    p = " / ".join(f"{x:g}" for x in sorted({round(r.pressure_atm, 4) for r in rows if r.pressure_atm is not None}))
    return f"{t} K" + ((" and " if lang == "en" else "、") + f"{p} atm" if p else "")


def _methods(rows) -> str:
    names = (" ".join(x for x in (r.level.replace(" ", "/"), r.solvation) if x) or r.method for r in rows if r)
    return "; ".join(dict.fromkeys(n for n in names if n))


def xyz_lines(row: EnergyRow) -> list[str]:
    """Element and coordinates with the six decimals ORCA prints."""
    return [f"{s:<2s} {x:12.6f} {y:12.6f} {z:12.6f}" for s, (x, y, z) in zip(row.symbols, row.geometry)]


def _num(v: float | None, digits: int) -> str:
    return "" if v is None else f"{v:.{digits}f}".replace("-", "−")


def _imag(sp: SISpecies, none: str) -> str:
    f = sp.imaginary
    return "–" if f is None else ", ".join(_num(x, 1) for x in f) or none


def _used(ev: Evaluation, opts: SIOptions) -> list[str]:
    return [q for q in opts.quantities if any(st.value(q) is not None for st in ev.states)]


def diagram_png(ev: Evaluation, *, dpi: int = 300) -> tuple[bytes, float] | None:
    """The figure and its natural width in cm."""
    from orcanvas.analysis.energy_diagram import DiagramStyle, draw

    series = [s for s in ev.series() if s.levels]
    if sum(len(s.levels) for s in series) < 2:
        return None
    n = 1 + max(lv.position or 0 for s in series for lv in s.levels)
    fig = draw(series, DiagramStyle(unit=ev.reaction.unit, quantity=QUANTITY_NAME[ev.reaction.quantity],
                                    width_in=min(FIGURE_WIDTH_IN, max(4.0, 1.7 * n)), height_in=3.2))
    out = io.BytesIO()
    fig.savefig(out, format="png", dpi=dpi, facecolor="white", metadata={"Software": None})
    return out.getvalue(), fig.get_figwidth() * 2.54


def methods_report(ev: Evaluation):
    """The computational details of all outputs in the project (None: nothing that can be described)."""
    from orcanvas.report.facts import facts_from_file
    from orcanvas.report.methods import build_report

    files = dict.fromkeys(p for s in ev.reaction.all_species() for p in s.paths if p.is_file())
    facts = [facts_from_file(p) for p in files]
    report = build_report(facts) if facts else None
    return report if report is not None and report.en.strip() else None


def write_docx(path: str | os.PathLike, ev: Evaluation, options: SIOptions | None = None) -> Path:
    from orcanvas.report.ooxml import Docx
    from orcanvas.report.references import format_acs, format_gbt

    o = options or SIOptions()
    t, zh = TEXT[o.lang], o.lang == "zh"
    r = ev.reaction
    title = r.title or t["si"]
    doc = Docx(title=title, lang="zh-CN" if zh else "en-US")
    doc.heading(t["si"], 0)
    if r.title:
        doc.paragraph(r.title)
    cond, k = conditions(ev, o.lang), 0
    species = si_species(ev)

    report = methods_report(ev) if o.methods else None
    if report is not None:
        doc.heading(t["methods"])
        for part in (report.zh if zh else report.en).split("\n\n"):
            if part.strip():
                doc.paragraph(part.strip())

    doc.heading(t["rel"])
    k += 1
    quantities = _used(ev, o)
    rel = {q: ev.relative(q) for q in quantities}
    routes = bool(r.routes())
    rows = [[t["state"], *([t["route"]] if routes else []), *(QUANTITY_NAME[q] for q in quantities)]]
    for i, st in enumerate(r.states):
        rows.append([st.name, *([st.route] if routes else []),
                     *(_num(rel[q][i], o.decimals) for q in quantities)])
    ref = r.states[r.reference].name if r.states else ""
    doc.table(rows, align=["left"] * (1 + routes) + ["right"] * len(quantities),
              caption=t["rel_cap"].format(n=k, ref=ref, unit=r.unit),
              note=t["rel_note"].format(cond=cond) if cond else "")

    figure = diagram_png(ev) if o.diagram else None
    if figure is not None:
        where = t["at"].format(cond=cond) if cond and r.quantity in ("g", "h") else ""
        doc.picture(figure[0], width_cm=figure[1], alt=t["diagram"],
                    caption=t["fig_cap"].format(n=1, q=QUANTITY_NAME[r.quantity], unit=r.unit, cond=where))

    doc.heading(t["abs"])
    k += 1
    head = [t["species"], "E", "ZPE", "H − E", "G − E", "H", "G", t["imag"]]
    rows = [head]
    for s in species:
        v = s.values
        rows.append([s.name, _num(v.e, 6), _num(v.zpe, 6), _num(v.h_corr, 6), _num(v.g_corr, 6),
                     _num(v.value("h"), 6), _num(v.value("g"), 6), _imag(s, t["none"])])
    e_m = _methods(s.values.e_row for s in species)
    c_m = _methods(s.values.thermo for s in species)
    doc.table(rows, align=["left"] + ["right"] * 7, caption=t["abs_cap"].format(n=k), font_pt=8.0,
              widths_cm=(3.0, 2.2, 1.7, 1.7, 1.7, 2.2, 2.2, 2.0),
              note=t["abs_note"].format(sp=t["sp"].format(m=e_m) if e_m else "", cond=cond,
                                        level=t["level"].format(m=c_m) if c_m else "") if cond else "")

    if o.coordinates:
        doc.heading(t["coords"])
        doc.paragraph(t["xyz_note"])
        for s in species:
            row = s.row
            if row.geometry is None or not row.symbols:
                continue
            doc.heading(s.name, 2)
            f = s.imaginary
            freq = t["no_freq"] if f is None else t["no_imag"] if not f else \
                t["imag_line" if len(f) == 1 else "imag_lines"].format(f=_imag(s, ""))
            info = [x for x in (t["energy_line"].format(e=_num(s.values.e, 8)) if s.values.e is not None else "",
                                freq) if x]
            doc.paragraph(("，" if zh else ", ").join(info), keep_next=True)
            doc.mono([f"{row.charge} {row.multiplicity}", *xyz_lines(row)], columns=2 if len(row.symbols) > 40 else 1,
                     keep=len(row.symbols) <= 40)

    if report is not None and report.refs:
        doc.heading(t["refs"])
        for n, ref_ in enumerate(report.refs, 1):
            doc.paragraph(f"[{n}] {(format_gbt if zh else format_acs)(ref_)}")
    doc.save(path)
    return Path(path)


def write_xlsx(path: str | os.PathLike, ev: Evaluation) -> Path:
    """Relative energies, energies, frequencies, coordinates and the checks: numbers with full precision."""
    from orcanvas.report.ooxml import Cell, Xlsx

    r = ev.reaction
    book = Xlsx(title=r.title or "Supporting Information")
    unit, cond = r.unit, conditions(ev)
    sh = book.sheet("Relative energies")
    quantities = _used(ev, SIOptions())
    sh.header(["State", "Route", "Species", *(f"{QUANTITY_NAME[q]} / {unit}" for q in quantities),
               *(f"{q} / Eh" for q in ("E", "E+ZPE", "H", "G"))])
    rel = {q: ev.relative(q) for q in quantities}
    for i, sv in enumerate(ev.states):
        sh.row([sv.state.name, sv.state.route,
                " + ".join((f"{s.count} " if s.count > 1 else "") + s.name for s in sv.state.species),
                *(Cell(rel[q][i], "0.00") for q in quantities),
                *(Cell(sv.value(q), "0.00000000") for q in ("e", "e_zpe", "h", "g"))])
    sh.row([])
    if r.states:
        sh.row([f"Reference: {r.states[r.reference].name}" + (f"; {cond}" if cond else "")])
        sh.row([f"1 Eh = {EH_TO[unit]!r} {unit}"])
    sh.freeze_rows = 1

    species = si_species(ev)
    sh = book.sheet("Energies")
    sh.header(["Species", "Formula", "Charge", "Multiplicity", "E / Eh", "ZPE / Eh", "H − E / Eh", "G − E / Eh",
               "H / Eh", "G / Eh", "Imaginary frequencies / cm⁻¹", "T / K", "Method of E", "Method of corrections",
               "Program", "File of E", "File of corrections"])
    for s in species:
        v, row, th = s.values, s.row, s.values.thermo
        atoms = {}
        for x in row.symbols:
            atoms[x] = atoms.get(x, 0) + 1
        imag = s.imaginary
        sh.row([s.name, _formula(atoms), row.charge, row.multiplicity,
                *(Cell(x, "0.00000000") for x in (v.e, v.zpe, v.h_corr, v.g_corr, v.value("h"), v.value("g"))),
                "" if imag is None else imag[0] if len(imag) == 1 else ", ".join(f"{f:.2f}" for f in imag) or "none",
                th.temperature_k if th else None, v.e_row.method if v.e_row else "", th.method if th else "",
                (v.e_row or row).program, v.e_row.path.name if v.e_row else "", th.path.name if th else ""])
    sh.freeze_rows = 1

    sh = book.sheet("Frequencies")
    table = [(s.name, [float(f) for f in s.values.thermo.freqs]) for s in species
             if s.values.thermo is not None and s.values.thermo.freqs is not None]
    sh.header(["Mode", *(f"{n} / cm⁻¹" for n, _f in table)])
    for i in range(max((len(f) for _n, f in table), default=0)):
        sh.row([i + 1, *(Cell(f[i], "0.00") if i < len(f) else None for _n, f in table)])
    sh.freeze_rows = 1

    sh = book.sheet("Coordinates")
    sh.header(["Species", "Atom", "Element", "x / Å", "y / Å", "z / Å"])
    for s in species:
        if s.row.geometry is not None:
            for i, (el, xyz) in enumerate(zip(s.row.symbols, s.row.geometry), 1):
                sh.row([s.name, i, el, *(Cell(round(float(c), 6), "0.000000") for c in xyz)])
    sh.freeze_rows = 1

    sh = book.sheet("Checks")
    sh.header(["Level", "State", "Species", "What to look at"])
    for x in ev.issues:
        st = r.states[x.state] if x.state is not None else None
        sh.row([x.level, st.name if st else "", st.species[x.species].name if st and x.species is not None else "",
                x.english()])
    if not ev.issues:
        sh.row(["", "", "", "No problems found"])
    book.save(path)
    return Path(path)


def write_xyz(path: str | os.PathLike, ev: Evaluation) -> Path:
    """All structures in one file: name, energy, charge and multiplicity in the comment line."""
    out = []
    for s in si_species(ev):
        row = s.row
        if row.geometry is None or not row.symbols:
            continue
        e = f" E={s.values.e:.8f} Eh" if s.values.e is not None else ""
        out += [str(len(row.symbols)), f"{s.name}{e} charge={row.charge} multiplicity={row.multiplicity}",
                *xyz_lines(row)]
    Path(path).write_text("\n".join(out) + "\n", encoding="utf-8")
    return Path(path)
