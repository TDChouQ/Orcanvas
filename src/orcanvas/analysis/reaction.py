"""A reaction as a project: which output belongs to which species, and what follows from them (no Qt).

A :class:`Reaction` is an ordered list of states (reactants, transition states, intermediates, products);
a state is one or more species (``TS + H2O``), and a species has the output of its frequency run and,
optionally, that of a single point at a higher level.  Energies are never stored as results: they are read
from the outputs every time (:func:`evaluate`), so the table, the diagram and the supporting information
always agree with the files.  The project file (``.orcrxn``, JSON) keeps paths relative to itself.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Iterable, Sequence

from orcanvas.analysis.energy_diagram import Level, Series
from orcanvas.analysis.energy_table import (EH_TO, SAME_GEOMETRY_RMSD, EnergyRow, _formula, _rmsd, apply_thermo,
                                            read_row)
from orcanvas.analysis.thermo import ThermoOptions

SUFFIX = ".orcrxn"
FORMAT = 1
#: what can be compared; h, g and e_zpe are E(el) of the single point + the correction of the frequency run
QUANTITIES = ("g", "h", "e_zpe", "e")
#: a transition state's imaginary mode is suspicious below this (cm-1, absolute); a minimum's may be noise
WEAK_MODE_CM1 = 50.0
#: <S**2> further than this from S(S+1) is reported
S2_TOLERANCE = 0.1
#: jobs whose output is a path or an ensemble, not one species
PATH_JOBS = frozenset({"IRC", "NEB", "NEB-CI", "ZOOM-NEB", "ZOOM-NEB-CI", "GOAT", "SCAN", "MD"})


class ReactionFileError(ValueError):
    """The project file cannot be used; ``code`` is "not_json", "not_a_reaction" or "newer"."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


@dataclass
class Species:
    name: str
    kind: str = "min"                       # "min" | "ts"
    count: int = 1                          # how many of it the state has (2 H2O)
    freq: Path | None = None                # optimisation + frequencies
    sp: Path | None = None                  # single point at a higher level on the same structure
    #: size and energy of the files when the project was saved: {"freq": {"size": …, "e": …}, "sp": …}
    seen: dict = field(default_factory=dict, compare=False)

    @property
    def paths(self) -> list[Path]:
        return [p for p in (self.freq, self.sp) if p is not None]


@dataclass
class State:
    name: str
    species: list[Species] = field(default_factory=list)
    route: str = ""                         # "": common to all routes

    @property
    def is_ts(self) -> bool:
        return any(s.kind == "ts" for s in self.species)


@dataclass
class Reaction:
    title: str = ""
    states: list[State] = field(default_factory=list)
    reference: int = 0
    quantity: str = "g"
    unit: str = "kcal/mol"
    #: None: the thermochemistry printed in the outputs; else every frequency run is recomputed
    thermo: ThermoOptions | None = None
    note: str = ""

    def all_species(self) -> list[Species]:
        return [s for st in self.states for s in st.species]

    def routes(self) -> list[str]:
        return list(dict.fromkeys(st.route for st in self.states if st.route))


@dataclass(frozen=True)
class Issue:
    """Something to look at.  ``level``: "error" (the energies are wrong or missing), "warning", "info"."""

    code: str
    level: str
    state: int | None = None
    species: int | None = None
    values: dict = field(default_factory=dict, compare=False, hash=False)

    def english(self) -> str:
        return ISSUE_EN[self.code].format(**self.values)


ISSUE_EN = {
    "file_missing": "The file is not where it was: {file}.",
    "no_files": "No output is assigned.",
    "unreadable": "{file} cannot be read: {error}",
    "not_terminated": "{file} did not end normally ({error}).",
    "not_converged": "The optimisation in {file} did not converge.",
    "no_energy": "{file} has no final energy.",
    "energy_elsewhere": "The last energy in {file} is not at the structure of its frequency calculation.",
    "no_freq": "There is no frequency calculation: no free energy, and it is not shown that this is a {kind}.",
    "ts_no_imag": "This transition state has no imaginary frequency: the structure is a minimum.",
    "ts_many_imag": "This transition state has {n} imaginary frequencies ({freqs} cm-1); it should have one.",
    "ts_weak_imag": "The imaginary frequency is only {f} cm-1: look at the mode, it may not be the reaction.",
    "min_imag": "This minimum has {n} imaginary frequencies ({freqs} cm-1): the structure is not a minimum.",
    "min_small_imag": "Small imaginary frequencies ({freqs} cm-1): often numerical noise; optimise with TightOpt and "
                      "DefGrid3 to be sure.",
    "other_structure": "The single point {sp} was not run on the structure of {freq} (RMSD {rmsd} A).",
    "other_molecule": "{sp} and {freq} are not the same molecule (atoms, charge or multiplicity differ).",
    "mixed_energy_level": "The energies are from different methods: {methods}. They cannot be compared.",
    "mixed_freq_level": "The frequency runs used different methods: {methods}.",
    "mixed_solvent": "Solvation differs: {solvents}.",
    "mixed_temperature": "The thermochemistry is for different temperatures: {temps} K.",
    "mixed_pressure": "The thermochemistry is for different pressures: {pressures} atm.",
    "mixed_program": "The outputs are from different programs or versions: {programs}.",
    "unbalanced": "The atoms do not add up with the reference state: {diff}. Add the missing species.",
    "charge_unbalanced": "The total charge is {charge}, but {ref} in the reference state.",
    "ts_below": "The transition state is lower than {neighbour} in this quantity: there is no barrier between them.",
    "same_file": "{file} is used for more than one species: {names}.",
    "file_changed": "{file} has changed since the project was saved (energy {old} -> {new} Eh).",
    "spin_contamination": "<S**2> is {s2}, expected {ideal}: the wave function is spin-contaminated.",
}


# ---------------------------------------------------------------------- energies
@dataclass
class SpeciesValues:
    species: Species
    #: rows of the two files (None: not assigned or not there)
    freq_row: EnergyRow | None = None
    sp_row: EnergyRow | None = None
    #: the calculation the electronic energy is from, and the one the corrections are from
    e_row: EnergyRow | None = None
    thermo: EnergyRow | None = None

    @property
    def e(self) -> float | None:
        return self.e_row.e if self.e_row is not None else None

    @property
    def zpe(self) -> float | None:
        return self.thermo.zpe if self.thermo is not None else None

    @property
    def h_corr(self) -> float | None:
        t = self.thermo
        return None if t is None or t.h is None or t.thermo_e_el is None else t.h - t.thermo_e_el

    @property
    def g_corr(self) -> float | None:
        return self.thermo.g_corr if self.thermo is not None else None

    def value(self, quantity: str) -> float | None:
        if self.e is None:
            return None
        if quantity == "e":
            return self.e
        corr = {"g": self.g_corr, "h": self.h_corr, "e_zpe": self.zpe}[quantity]
        return None if corr is None else self.e + corr

    @property
    def structure(self) -> EnergyRow | None:
        """The calculation whose final structure is this species."""
        return self.thermo or self.freq_row or self.e_row


@dataclass
class StateValues:
    state: State
    species: list[SpeciesValues]

    def value(self, quantity: str) -> float | None:
        vals = [v.value(quantity) for v in self.species]
        if not vals or any(v is None for v in vals):
            return None
        return float(sum(v * s.count for v, s in zip(vals, self.state.species)))

    def atoms(self) -> Counter | None:
        out: Counter = Counter()
        for v in self.species:
            r = v.structure
            if r is None or not r.symbols:
                return None
            for s in r.symbols:
                out[s.capitalize()] += v.species.count
        return out

    def charge(self) -> int | None:
        rows = [v.structure for v in self.species]
        if not rows or any(r is None or r.charge is None for r in rows):
            return None
        return sum(r.charge * v.species.count for r, v in zip(rows, self.species))


@dataclass
class Evaluation:
    reaction: Reaction
    states: list[StateValues]
    issues: list[Issue] = field(default_factory=list)

    def same_atoms(self, state: int) -> bool:
        """Whether the state has the atoms and the charge of the reference (unknown counts as yes)."""
        a, b = self.states[state], self.states[self.reaction.reference]
        return all(x is None or y is None or x == y for x, y in ((a.atoms(), b.atoms()), (a.charge(), b.charge())))

    def relative(self, quantity: str | None = None, unit: str | None = None) -> list[float | None]:
        """Every state minus the reference state; None where a value is missing or the atoms do not add up
        (such a difference is not a reaction energy)."""
        q, k = quantity or self.reaction.quantity, EH_TO[unit or self.reaction.unit]
        ref = self.states[self.reaction.reference].value(q) if self.states else None
        return [None if ref is None or (v := s.value(q)) is None or not self.same_atoms(i) else (v - ref) * k
                for i, s in enumerate(self.states)]

    def series(self, quantity: str | None = None, unit: str | None = None) -> list[Series]:
        """The energy diagram: one series per route, the common states at the same place in all of them."""
        rel = self.relative(quantity, unit)
        slots = positions(self.reaction.states)
        out = []
        for route in self.reaction.routes() or [""]:
            levels = [Level(st.name, rel[i], slots[i], "ts" if st.is_ts else "")
                      for i, st in enumerate(self.reaction.states) if st.route in ("", route) and rel[i] is not None]
            out.append(Series(route, levels))
        return out

    def level_of(self, state: int, species: int | None = None) -> str:
        """The worst issue of a state or species: "error", "warning" or ""."""
        found = {i.level for i in self.issues if i.state == state and (species is None or i.species == species)}
        return "error" if "error" in found else "warning" if "warning" in found else ""


def positions(states: Sequence[State]) -> list[int]:
    """The place of every state along the reaction: routes run side by side and meet at the common states."""
    out: list[int] = []
    start, used = 0, {}                              # first free place, and how many each route took since
    for st in states:
        if st.route:
            out.append(start + used.get(st.route, 0))
            used[st.route] = used.get(st.route, 0) + 1
        else:
            start += max(used.values(), default=0)
            out.append(start)
            start, used = start + 1, {}
    return out


class RowCache:
    """Outputs read once; a file is read again when its size or time has changed."""

    def __init__(self) -> None:
        self._rows: dict[Path, tuple[tuple[int, int], EnergyRow]] = {}

    def get(self, path: Path) -> EnergyRow | None:
        try:
            st = path.stat()
        except OSError:
            return None
        key = (st.st_size, st.st_mtime_ns)
        old = self._rows.get(path)
        if old is None or old[0] != key:
            old = self._rows[path] = (key, read_row(path))
        return old[1]


def _calculations(row: EnergyRow | None) -> list[EnergyRow]:
    return [] if row is None else [*row.steps, row]


def _same_molecule(a: EnergyRow, b: EnergyRow) -> bool:
    return a.symbols == b.symbols and a.charge == b.charge and a.multiplicity == b.multiplicity


def _distance(a: EnergyRow, b: EnergyRow) -> float | None:
    if a.geometry is None or b.geometry is None or a.symbols != b.symbols:
        return None
    return 0.0 if len(a.symbols) == 1 else _rmsd(a.geometry, b.geometry)


def _species_values(s: Species, cache: RowCache) -> SpeciesValues:
    v = SpeciesValues(s, cache.get(s.freq) if s.freq else None, cache.get(s.sp) if s.sp else None)
    v.thermo = next((r for r in reversed(_calculations(v.freq_row)) if r.g_corr is not None), None)
    if s.sp is not None:
        # a missing or failed single point must not be replaced silently by the lower level
        v.e_row = v.sp_row if v.sp_row is not None and v.sp_row.e is not None else None
    elif v.freq_row is not None:
        # optimisation, frequencies and single point in one output: the energy of the last one on this structure
        for r in reversed(_calculations(v.freq_row)):
            d = _distance(r, v.thermo) if v.thermo is not None else 0.0
            if r.e is not None and (v.thermo is None or (_same_molecule(r, v.thermo) and d is not None
                                                         and d < SAME_GEOMETRY_RMSD)):
                v.e_row = r
                break
    return v


def evaluate(reaction: Reaction, cache: RowCache | None = None) -> Evaluation:
    """Read the outputs (through ``cache``), put the energies together and check them."""
    cache = cache or RowCache()
    rows = {id(r): r for s in reaction.all_species() for p in s.paths if (r := cache.get(p)) is not None}
    apply_thermo(list(rows.values()), reaction.thermo)
    reaction.reference = min(max(0, reaction.reference), max(0, len(reaction.states) - 1))
    ev = Evaluation(reaction, [StateValues(st, [_species_values(s, cache) for s in st.species])
                               for st in reaction.states])
    ev.issues = _check(ev)
    return ev


# ---------------------------------------------------------------------- checks
def _check(ev: Evaluation) -> list[Issue]:
    out: list[Issue] = []
    for i, sv in enumerate(ev.states):
        if not sv.species:
            out.append(Issue("no_files", "error", i))
        for j, v in enumerate(sv.species):
            out += [Issue(c, lv, i, j, val) for c, lv, val in _check_species(v)]
    out += _check_together(ev)
    order = {"error": 0, "warning": 1, "info": 2}
    return sorted(out, key=lambda x: order[x.level])


def _check_species(v: SpeciesValues):
    s = v.species
    if not s.paths:
        yield "no_files", "error", {}
        return
    for which, path, row in (("freq", s.freq, v.freq_row), ("sp", s.sp, v.sp_row)):
        if path is None:
            continue
        name = {"file": path.name}
        if row is None:
            yield "file_missing", "error", name
            continue
        if row.error and row.e is None and not row.symbols:
            yield "unreadable", "error", {**name, "error": row.error}
            continue
        bad = next((r for r in _calculations(row) if not r.terminated), None)
        if bad is not None:
            yield "not_terminated", "error", {**name, "error": bad.error or "?"}
        if any(r.opt_status == "not_converged" for r in _calculations(row)):
            yield "not_converged", "error", name
        if row.e is None:
            yield "no_energy", "error", name
        elif which == "freq" and s.sp is None and v.e_row is None:
            yield "energy_elsewhere", "error", name
        old = (s.seen.get(which) or {}).get("e")
        if old is not None and row.e is not None and abs(old - row.e) > 1e-8:
            yield "file_changed", "warning", {**name, "old": f"{old:.8f}", "new": f"{row.e:.8f}"}
        if row.s2 is not None and row.multiplicity:
            ideal = (row.multiplicity ** 2 - 1) / 4
            if abs(row.s2 - ideal) > S2_TOLERANCE:
                yield "spin_contamination", "warning", {"s2": f"{row.s2:.3f}", "ideal": f"{ideal:.3f}"}
    t = v.thermo
    if t is None:
        if v.freq_row is not None or v.sp_row is not None:
            yield "no_freq", "warning", {"kind": "transition state" if s.kind == "ts" else "minimum",
                                         "ts": s.kind == "ts"}
    elif t.n_imag is not None:
        imag = [] if t.freqs is None else sorted(f for f in t.freqs if f < -10.0)
        freqs = {"n": t.n_imag, "freqs": ", ".join(f"{f:.0f}" for f in imag[:4])}
        if s.kind == "ts":
            if t.n_imag == 0:
                yield "ts_no_imag", "error", {}
            elif t.n_imag > 1:
                yield "ts_many_imag", "warning" if imag[1] > -WEAK_MODE_CM1 else "error", freqs
            elif imag[0] > -WEAK_MODE_CM1:
                yield "ts_weak_imag", "warning", {"f": f"{imag[0]:.0f}"}
        elif t.n_imag:
            small = imag[0] > -WEAK_MODE_CM1
            yield ("min_small_imag", "warning", freqs) if small else ("min_imag", "error", freqs)
    if v.sp_row is not None and v.structure is not None and v.structure is not v.sp_row \
            and v.sp_row.symbols and v.structure.symbols:
        files = {"sp": v.sp_row.path.name, "freq": v.structure.path.name}
        if not _same_molecule(v.sp_row, v.structure):
            yield "other_molecule", "error", files
        elif (d := _distance(v.sp_row, v.structure)) is not None and d >= SAME_GEOMETRY_RMSD:
            yield "other_structure", "error", {**files, "rmsd": f"{d:.3f}"}


def _mixed(pairs: Iterable[tuple[str, str]]) -> str:
    """"B3LYP (A, B); PBE0 (C)" when the values differ, else ""."""
    who: dict[str, list[str]] = {}
    for value, name in pairs:
        who.setdefault(value, [])
        if name not in who[value]:
            who[value].append(name)
    if len(who) < 2:
        return ""
    return "; ".join(f"{k or '-'} ({', '.join(n[:3])}{', …' if len(n) > 3 else ''})" for k, n in who.items())


def _check_together(ev: Evaluation) -> list[Issue]:
    out: list[Issue] = []
    named = [(v, v.species.name or st.state.name) for st in ev.states for v in st.species]
    e_rows = [(v.e_row, n) for v, n in named if v.e_row is not None]
    t_rows = [(v.thermo, n) for v, n in named if v.thermo is not None]
    solvents = _mixed((r.solvation, n) for r, n in e_rows)
    if text := _mixed((r.method, n) for r, n in e_rows if r.method):
        # the method's name contains the solvation: say only once what differs
        if len({r.level for r, _n in e_rows if r.method}) > 1:
            out.append(Issue("mixed_energy_level", "error", values={"methods": text}))
    if solvents:
        out.append(Issue("mixed_solvent", "error", values={"solvents": solvents}))
    if text := _mixed((r.method, n) for r, n in t_rows if r.method):
        out.append(Issue("mixed_freq_level", "warning", values={"methods": text}))
    temps = sorted({round(r.temperature_k, 2) for r, _n in t_rows if r.temperature_k is not None})
    if len(temps) > 1:
        out.append(Issue("mixed_temperature", "error", values={"temps": ", ".join(f"{t:g}" for t in temps)}))
    pres = sorted({round(r.pressure_atm, 4) for r, _n in t_rows if r.pressure_atm is not None and not r.recomputed})
    if len(pres) > 1:
        out.append(Issue("mixed_pressure", "error", values={"pressures": ", ".join(f"{p:g}" for p in pres)}))
    if text := _mixed((r.program, n) for r, n in e_rows if r.program):
        out.append(Issue("mixed_program", "warning", values={"programs": text}))

    used: dict[Path, list[str]] = {}
    for v, n in named:
        for p in v.species.paths:
            names = used.setdefault(p, [])
            if n not in names:
                names.append(n)
    out += [Issue("same_file", "warning", values={"file": p.name, "names": ", ".join(n)})
            for p, n in used.items() if len(n) > 1]

    if not ev.states:
        return out
    ref = ev.states[ev.reaction.reference]
    ref_atoms, ref_charge = ref.atoms(), ref.charge()
    for i, sv in enumerate(ev.states):
        atoms, charge = sv.atoms(), sv.charge()
        if atoms is not None and ref_atoms is not None and atoms != ref_atoms:
            more, less = _formula(dict(atoms - ref_atoms)), _formula(dict(ref_atoms - atoms))
            diff = " ".join(x for x in (f"+{more}" if more else "", f"−{less}" if less else "") if x)
            out.append(Issue("unbalanced", "error", i, values={"diff": diff}))
        if charge is not None and ref_charge is not None and charge != ref_charge:
            out.append(Issue("charge_unbalanced", "error", i, values={"charge": charge, "ref": ref_charge}))

    rel = ev.relative()
    for route in ev.reaction.routes() or [""]:
        path = [i for i, st in enumerate(ev.reaction.states) if st.route in ("", route) and rel[i] is not None]
        for k, i in enumerate(path):
            if not ev.reaction.states[i].is_ts:
                continue
            for n in path[max(0, k - 1):k] + path[k + 1:k + 2]:
                issue = Issue("ts_below", "warning", i, values={"neighbour": ev.reaction.states[n].name})
                if not ev.reaction.states[n].is_ts and rel[i] < rel[n] and \
                        not any(x.code == "ts_below" and x.values == issue.values and x.state == i for x in out):
                    out.append(issue)
    return out


# ---------------------------------------------------------------------- from a folder of outputs
_JOB_ENDING = re.compile(r"[-_. ]+(opt[-_]?freq|optts[-_]?freq|optts|opt|freq|sp|singlepoint)$", re.IGNORECASE)


def species_name(path: Path) -> str:
    """The file name without what says which job it is: ``ts1_optts_freq.out`` → ``ts1``."""
    name = path.stem
    while (short := _JOB_ENDING.sub("", name)) != name and short:
        name = short
    return name


@dataclass(frozen=True)
class Skipped:
    """A file left out of the project; ``reason``: "path_job", "same_level", "other_sp", "unreadable"."""

    path: Path
    reason: str
    detail: str = ""


def _is_ts(row: EnergyRow, thermo: EnergyRow | None) -> bool:
    jobs = {j for r in _calculations(row) for j in r.job_types}
    if any(j.endswith("TS") for j in jobs):
        return True
    return not any(j.endswith("OPT") for j in jobs) and thermo is not None and thermo.n_imag == 1


def group_files(paths: Iterable[str | Path], cache: RowCache | None = None) -> tuple[list[Species], list[Skipped]]:
    """Outputs → species: every frequency run is one, and a single point on the same structure belongs to it."""
    cache = cache or RowCache()
    species: list[tuple[Species, EnergyRow]] = []
    skipped: list[Skipped] = []
    rest: list[EnergyRow] = []
    for p in dict.fromkeys(Path(x) for x in paths):
        row = cache.get(p)
        if row is None or (row.e is None and not row.symbols):
            skipped.append(Skipped(p, "unreadable", row.error if row is not None else ""))
            continue
        thermo = next((r for r in reversed(_calculations(row)) if r.g_corr is not None), None)
        jobs = {j for r in _calculations(row) for j in r.job_types}
        if jobs & PATH_JOBS and (thermo is None or PATH_JOBS & set(thermo.job_types)):
            skipped.append(Skipped(p, "path_job", ", ".join(sorted(jobs & PATH_JOBS))))
        elif thermo is not None:
            species.append((Species(species_name(p), "ts" if _is_ts(row, thermo) else "min", freq=p), thermo))
        else:
            rest.append(row)

    singles: dict[int, list[EnergyRow]] = {}
    for row in rest:
        near = [(d, k) for k, (_s, t) in enumerate(species)
                if _same_molecule(row, t) and (d := _distance(row, t)) is not None and d < SAME_GEOMETRY_RMSD]
        if not near:
            opt = any(j.endswith(("OPT", "TS")) for j in row.job_types)
            s = Species(species_name(row.path), "ts" if _is_ts(row, None) else "min")
            s.freq, s.sp = (row.path, None) if opt else (None, row.path)
            species.append((s, row))
        elif row.method and row.method == species[min(near)[1]][1].method:
            skipped.append(Skipped(row.path, "same_level", species[min(near)[1]][0].name))
        else:
            singles.setdefault(min(near)[1], []).append(row)
    # single points at several levels: the level that most species have
    wide = Counter(m for rows in singles.values() for m in {r.method for r in rows})
    for k, rows in singles.items():
        rows.sort(key=lambda r: (-wide[r.method], r.method, r.path.name))
        species[k][0].sp = rows[0].path
        skipped += [Skipped(r.path, "other_sp", r.method) for r in rows[1:]]
    out = [s for s, _r in species]
    names = Counter(s.name for s in out)
    for s in out:
        if names[s.name] > 1:                       # hcn_optfreq and hcn_optts_freq
            s.name = s.paths[0].stem
    return out, skipped


def from_files(paths: Iterable[str | Path], cache: RowCache | None = None) -> tuple[Reaction, list[Skipped]]:
    """A first project from outputs, one state per species; which ones belong together is left to the user.

    The first minimum comes first, and a single transition state between the first two minima."""
    found, skipped = group_files(paths, cache)
    minima, ts = [s for s in found if s.kind != "ts"], [s for s in found if s.kind == "ts"]
    order = minima[:1] + ts + minima[1:] if len(ts) == 1 else minima[:1] + [s for s in found if s is not minima[0]] \
        if minima else found
    return Reaction(states=[State(s.name, [s]) for s in order]), skipped


# ---------------------------------------------------------------------- project file
def _store_path(p: Path | None, folder: Path) -> str | None:
    if p is None:
        return None
    try:
        return Path(os.path.relpath(p, folder)).as_posix()
    except ValueError:                              # another drive
        return Path(p).as_posix()


def _load_path(text: str | None, folder: Path) -> Path | None:
    if not text:
        return None
    p = Path(text)
    return p if p.is_absolute() else Path(os.path.normpath(folder / p))


def save(reaction: Reaction, path: str | Path, cache: RowCache | None = None) -> Path:
    path = Path(path)
    folder = path.resolve().parent
    cache = cache or RowCache()

    def species(s: Species) -> dict:
        seen = {}
        for which, p in (("freq", s.freq), ("sp", s.sp)):
            row = cache.get(p) if p is not None else None
            if row is not None:
                seen[which] = {"size": p.stat().st_size, "e": row.e}
            elif which in s.seen and p is not None:
                seen[which] = s.seen[which]                      # still missing: keep what is known about it
        s.seen = seen
        return {"name": s.name, "kind": s.kind, "count": s.count,
                "freq": _store_path(s.freq and s.freq.resolve(), folder),
                "sp": _store_path(s.sp and s.sp.resolve(), folder), "seen": seen}

    data = {"orcanvas_reaction": FORMAT, "title": reaction.title, "note": reaction.note,
            "quantity": reaction.quantity, "unit": reaction.unit, "reference": reaction.reference,
            "thermo": asdict(reaction.thermo) if reaction.thermo is not None else None,
            "states": [{"name": st.name, "route": st.route, "species": [species(s) for s in st.species]}
                       for st in reaction.states]}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return path


def load(path: str | Path) -> Reaction:
    path = Path(path)
    folder = path.resolve().parent
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ReactionFileError("not_json", str(exc)) from exc
    if not isinstance(data, dict) or not isinstance(data.get("orcanvas_reaction"), int):
        raise ReactionFileError("not_a_reaction")
    if data["orcanvas_reaction"] > FORMAT:
        raise ReactionFileError("newer", str(data["orcanvas_reaction"]))
    known = {f.name for f in fields(ThermoOptions)}
    try:
        thermo = data.get("thermo")
        r = Reaction(title=str(data.get("title", "")), note=str(data.get("note", "")),
                     thermo=ThermoOptions(**{k: v for k, v in thermo.items() if k in known}) if thermo else None)
        if data.get("quantity") in QUANTITIES:
            r.quantity = data["quantity"]
        if data.get("unit") in EH_TO:
            r.unit = data["unit"]
        for st in data.get("states", []):
            r.states.append(State(str(st.get("name", "")), route=str(st.get("route", "") or ""), species=[
                Species(str(s.get("name", "")), "ts" if s.get("kind") == "ts" else "min",
                        max(1, int(s.get("count", 1))), _load_path(s.get("freq"), folder),
                        _load_path(s.get("sp"), folder), dict(s.get("seen") or {}))
                for s in st.get("species", [])]))
        r.reference = min(max(0, int(data.get("reference", 0))), max(0, len(r.states) - 1))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ReactionFileError("not_a_reaction", str(exc)) from exc
    return r


def missing_files(reaction: Reaction) -> list[Path]:
    return list(dict.fromkeys(p for s in reaction.all_species() for p in s.paths if not p.is_file()))


def relocate(reaction: Reaction, folder: str | Path) -> int:
    """Look for the missing files by name below ``folder`` (after the outputs were moved); returns how many
    were found.  Of several with the same name: the one with the size it had, then the most similar path."""
    missing = set(missing_files(reaction))
    if not missing:
        return 0
    names = {p.name.lower() for p in missing}
    found: dict[str, list[Path]] = {}
    for p in Path(folder).rglob("*"):
        if p.name.lower() in names and p.is_file():
            found.setdefault(p.name.lower(), []).append(p)
    done = set()
    for s in reaction.all_species():
        for which in ("freq", "sp"):
            old = getattr(s, which)
            if old not in missing or old.name.lower() not in found:
                continue
            size = (s.seen.get(which) or {}).get("size")

            def key(p: Path, old=old, size=size):
                same = 0
                for a, b in zip(reversed(p.parts), reversed(old.parts)):
                    if a.lower() != b.lower():
                        break
                    same += 1
                return (p.stat().st_size != size, -same, str(p))
            setattr(s, which, min(found[old.name.lower()], key=key))
            done.add(old)
    return len(done)
