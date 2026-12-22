"""Results of the NBO program in an ORCA or Gaussian output.

Read are the natural charges (and spins), the natural bond orbitals with occupancy and energy, and the
donor–acceptor table of the second-order perturbation analysis. NBO 3.1 (built into Gaussian) and
NBO 6 / 7 (called by ORCA) print the same tables with small differences in the spacing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

import numpy as np

_ATOMS = r"[A-Z][a-z]?\s*\d+(?:\s*-\s*[A-Z][a-z]?\s*\d+)*"
_NBO = rf"(\d+)\.\s+([A-Z0-9]{{2}}[*n]?)\s*\(\s*(\d+)\)\s*({_ATOMS})"
_X = r"(-?\d+\.\d+)"
_PAIR = re.compile(rf"\s*{_NBO}(?:\s*/\s*|\s+){_NBO}\s+{_X}\s+{_X}\s+{_X}\s*$")
_ORBITAL = re.compile(rf"\s*{_NBO}\s+(\d\.\d+)\s+{_X}(?:\s|$)")
_CHARGE = re.compile(rf"\s*([A-Z][a-z]?)\s*(\d+)\s+((?:-?\d+\.\d+\s*){{5,6}})$")
_BANNER = re.compile(r"N A T U R A L\s+A T O M I C\s+O R B I T A L")
_UNITS = re.compile(r"\s*(?:within unit\s+(\d+)|from unit\s+(\d+)\s+to unit\s+(\d+))\s*$")


@dataclass(frozen=True)
class NboOrbital:
    """A natural bond orbital: ``BD`` bond, ``BD*`` antibond, ``LP`` lone pair, ``CR`` core, ``RY`` Rydberg ..."""

    number: int
    kind: str
    index: int
    symbols: tuple[str, ...]
    atoms: tuple[int, ...]                              # 0-based
    occupancy: float | None = None
    energy: float | None = None                         # Eh
    spin: str = ""                                      # "", "alpha" or "beta"

    def label(self, base: int = 1) -> str:
        atoms = "–".join(f"{s}{a + base}" for s, a in zip(self.symbols, self.atoms))
        return f"{self.kind}({self.index}) {atoms}"


@dataclass(frozen=True)
class NboInteraction:
    """Donor → acceptor stabilisation E(2) of the second-order perturbation analysis."""

    donor: NboOrbital
    acceptor: NboOrbital
    e2: float                                           # kcal/mol
    gap: float                                          # E(acceptor) − E(donor), Eh
    fock: float                                         # Fock matrix element, Eh
    units: tuple[int, int] | None = None                # molecules of donor and acceptor
    spin: str = ""

    @property
    def between_units(self) -> bool:
        return self.units is not None and self.units[0] != self.units[1]


@dataclass
class NboAnalysis:
    charges: np.ndarray | None = None
    spins: np.ndarray | None = None
    orbitals: list[NboOrbital] = field(default_factory=list)
    interactions: list[NboInteraction] = field(default_factory=list)


def has_nbo(line: str) -> bool:
    """True for the line that starts the output of the NBO program."""
    return "N A T U R A L" in line and _BANNER.search(line) is not None


def _orbital(groups: tuple[str, ...], spin: str = "", **more) -> NboOrbital:
    pairs = re.findall(r"([A-Z][a-z]?)\s*(\d+)", groups[3])
    return NboOrbital(int(groups[0]), groups[1], int(groups[2]), tuple(p[0] for p in pairs),
                      tuple(int(p[1]) - 1 for p in pairs), spin=spin, **more)


def parse_nbo(lines: Iterable[str]) -> NboAnalysis | None:
    """The last NBO analysis in the output, or None."""
    out: NboAnalysis | None = None
    tables: list[list[tuple[int, float, float, float | None]]] = []
    section, spin, units = "", "", None
    seen: set[tuple[str, str]] = set()
    for ln in lines:
        s = ln.strip()
        if has_nbo(ln):
            out, tables, section, spin, units = NboAnalysis(), [], "", "", None
            seen = set()
            continue
        if out is None or not s:
            continue
        low = s.lower()
        if "alpha spin orbitals" in low:
            spin, section = "alpha", ""
        elif re.search(r"beta\s+spin orbitals", low):
            spin, section = "beta", ""
        elif low.startswith("summary of natural population analysis"):
            section = "charges"
            tables.append([])
        elif low.startswith("second order perturbation theory analysis"):
            section, units = "pairs", None
        elif low.startswith("natural bond orbitals (summary)"):
            section = "orbitals"
        elif section == "charges":
            m = _CHARGE.match(ln)
            if m:
                v = [float(x) for x in m.group(3).split()]
                tables[-1].append((int(m.group(2)), v[0], v[4], v[5] if len(v) > 5 else None))
            elif s.startswith("* Total *"):
                section = ""
        elif section == "pairs":
            u = _UNITS.match(ln)
            if u:
                units = (int(u.group(1)),) * 2 if u.group(1) else (int(u.group(2)), int(u.group(3)))
                continue
            m = _PAIR.match(ln)
            if m:
                g = m.groups()
                out.interactions.append(NboInteraction(_orbital(g[:4], spin), _orbital(g[4:8], spin), float(g[8]),
                                                       float(g[9]), float(g[10]), units, spin))
        elif section == "orbitals":
            m = _ORBITAL.match(ln)
            if m:
                g = m.groups()
                if (spin, g[0]) not in seen:                # deletion analyses print them again
                    seen.add((spin, g[0]))
                    out.orbitals.append(_orbital(g[:4], spin, occupancy=float(g[4]), energy=float(g[5])))
            elif s.startswith(("$CHOOSE", "NBO analysis completed")):
                section = ""
    if out is None:
        return None
    tables = [t for t in tables if t and [r[0] for r in t] == list(range(1, len(t) + 1))]
    if tables:
        first = tables[0]
        out.charges = np.array([r[1] for r in first])
        if all(r[3] is not None for r in first):
            out.spins = np.array([r[3] for r in first])
        elif len(tables) >= 3 and len({len(t) for t in tables[:3]}) == 1:     # total, alpha, beta
            out.spins = np.array([a[2] - b[2] for a, b in zip(tables[1], tables[2])])
    return out if tables or out.interactions or out.orbitals else None


def attach(result, lines: Iterable[str]) -> None:
    """Put the NBO analysis found in ``lines`` into an ``OrcaResult``."""
    nbo = parse_nbo(lines)
    if nbo is None:
        return
    result.nbo = nbo
    n = result.geometries[-1].natoms if result.geometries else 0
    if nbo.charges is not None and len(nbo.charges) == n:
        result.natural_charges, result.natural_spins = nbo.charges, nbo.spins
