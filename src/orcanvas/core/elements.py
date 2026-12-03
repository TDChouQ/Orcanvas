"""Periodic table data for elements 1-118 plus dummy/unknown atoms.

Data sources:
- Standard atomic masses: IUPAC CIAAW.
- Covalent radii: Cordero et al., Dalton Trans. 2008, 2832-2838
  (single-bond / sp3 values for C; low/high spin averages where applicable;
  Pyykko 2009 estimates for superheavy elements Z >= 97).
- van der Waals radii: Bondi (1964) / Mantina et al. (2009) / Alvarez (2013).
- CPK/Jmol colors: Jmol color scheme (RGB floats in [0, 1]).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Element:
    """Chemical element metadata."""

    number: int
    symbol: str
    name: str
    mass: float
    covalent_radius: float
    vdw_radius: float
    color: tuple[float, float, float]


def _rgb(hex_color: str) -> tuple[float, float, float]:
    """Convert a 6-digit hex RGB string to floats in [0, 1]."""
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)


# (Z, symbol, name, mass_amu, r_cov_A, r_vdw_A, jmol_hex)
_RAW_ELEMENTS: tuple[tuple[int, str, str, float, float, float, str], ...] = (
    (1, "H", "Hydrogen", 1.008, 0.31, 1.20, "FFFFFF"),
    (2, "He", "Helium", 4.002602, 0.28, 1.40, "D9FFFF"),
    (3, "Li", "Lithium", 6.94, 1.28, 1.82, "CC80FF"),
    (4, "Be", "Beryllium", 9.0121831, 0.96, 1.53, "C2FF00"),
    (5, "B", "Boron", 10.81, 0.84, 1.92, "FFB5B5"),
    (6, "C", "Carbon", 12.011, 0.76, 1.70, "909090"),
    (7, "N", "Nitrogen", 14.007, 0.71, 1.55, "3050F8"),
    (8, "O", "Oxygen", 15.999, 0.66, 1.52, "FF0D0D"),
    (9, "F", "Fluorine", 18.998403163, 0.57, 1.47, "90E050"),
    (10, "Ne", "Neon", 20.1797, 0.58, 1.54, "B3E3F5"),
    (11, "Na", "Sodium", 22.98976928, 1.66, 2.27, "AB5CF2"),
    (12, "Mg", "Magnesium", 24.305, 1.41, 1.73, "8AFF00"),
    (13, "Al", "Aluminium", 26.9815385, 1.21, 1.84, "BFA6A6"),
    (14, "Si", "Silicon", 28.085, 1.11, 2.10, "F0C8A0"),
    (15, "P", "Phosphorus", 30.973761998, 1.07, 1.80, "FF8000"),
    (16, "S", "Sulfur", 32.06, 1.05, 1.80, "FFFF30"),
    (17, "Cl", "Chlorine", 35.45, 1.02, 1.75, "1FF01F"),
    (18, "Ar", "Argon", 39.948, 1.06, 1.88, "80D1E3"),
    (19, "K", "Potassium", 39.0983, 2.03, 2.75, "8F40D4"),
    (20, "Ca", "Calcium", 40.078, 1.76, 2.31, "3DFF00"),
    (21, "Sc", "Scandium", 44.955908, 1.70, 2.15, "E6E6E6"),
    (22, "Ti", "Titanium", 47.867, 1.60, 2.11, "BFC2C7"),
    (23, "V", "Vanadium", 50.9415, 1.53, 2.07, "A6A6AB"),
    (24, "Cr", "Chromium", 51.9961, 1.39, 2.06, "8A99C7"),
    (25, "Mn", "Manganese", 54.938044, 1.50, 2.05, "9C7AC7"),
    (26, "Fe", "Iron", 55.845, 1.42, 2.04, "E06633"),
    (27, "Co", "Cobalt", 58.933194, 1.38, 2.00, "F090A0"),
    (28, "Ni", "Nickel", 58.6934, 1.24, 1.97, "50D050"),
    (29, "Cu", "Copper", 63.546, 1.32, 1.96, "C88033"),
    (30, "Zn", "Zinc", 65.38, 1.22, 2.01, "7D80B0"),
    (31, "Ga", "Gallium", 69.723, 1.22, 1.87, "C28F8F"),
    (32, "Ge", "Germanium", 72.630, 1.20, 2.11, "668F8F"),
    (33, "As", "Arsenic", 74.921595, 1.19, 1.85, "BD80E3"),
    (34, "Se", "Selenium", 78.971, 1.20, 1.90, "FFA100"),
    (35, "Br", "Bromine", 79.904, 1.20, 1.85, "A62929"),
    (36, "Kr", "Krypton", 83.798, 1.16, 2.02, "5CB8D1"),
    (37, "Rb", "Rubidium", 85.4678, 2.20, 3.03, "702EB0"),
    (38, "Sr", "Strontium", 87.62, 1.95, 2.49, "00FF00"),
    (39, "Y", "Yttrium", 88.90584, 1.90, 2.32, "94FFFF"),
    (40, "Zr", "Zirconium", 91.224, 1.75, 2.23, "94E0E0"),
    (41, "Nb", "Niobium", 92.90637, 1.64, 2.18, "73C2C9"),
    (42, "Mo", "Molybdenum", 95.95, 1.54, 2.17, "54B5B5"),
    (43, "Tc", "Technetium", 98.0, 1.47, 2.16, "3B9E9E"),
    (44, "Ru", "Ruthenium", 101.07, 1.46, 2.13, "248F8F"),
    (45, "Rh", "Rhodium", 102.90550, 1.42, 2.10, "0A7D8C"),
    (46, "Pd", "Palladium", 106.42, 1.39, 2.10, "006985"),
    (47, "Ag", "Silver", 107.8682, 1.45, 2.11, "C0C0C0"),
    (48, "Cd", "Cadmium", 112.414, 1.44, 2.18, "FFD98F"),
    (49, "In", "Indium", 114.818, 1.42, 1.93, "A67573"),
    (50, "Sn", "Tin", 118.710, 1.39, 2.17, "668080"),
    (51, "Sb", "Antimony", 121.760, 1.39, 2.06, "9E63B5"),
    (52, "Te", "Tellurium", 127.60, 1.38, 2.06, "D47A00"),
    (53, "I", "Iodine", 126.90447, 1.39, 1.98, "940094"),
    (54, "Xe", "Xenon", 131.293, 1.40, 2.16, "429EB0"),
    (55, "Cs", "Cesium", 132.90545196, 2.44, 3.43, "57178F"),
    (56, "Ba", "Barium", 137.327, 2.15, 2.68, "00C900"),
    (57, "La", "Lanthanum", 138.90547, 2.07, 2.43, "70D4FF"),
    (58, "Ce", "Cerium", 140.116, 2.04, 2.42, "FFFFC7"),
    (59, "Pr", "Praseodymium", 140.90766, 2.03, 2.40, "D9FFC7"),
    (60, "Nd", "Neodymium", 144.242, 2.01, 2.39, "C7FFC7"),
    (61, "Pm", "Promethium", 145.0, 1.99, 2.38, "A3FFC7"),
    (62, "Sm", "Samarium", 150.36, 1.98, 2.36, "8FFFC7"),
    (63, "Eu", "Europium", 151.964, 1.98, 2.35, "61FFC7"),
    (64, "Gd", "Gadolinium", 157.25, 1.96, 2.34, "45FFC7"),
    (65, "Tb", "Terbium", 158.92535, 1.94, 2.33, "30FFC7"),
    (66, "Dy", "Dysprosium", 162.500, 1.92, 2.31, "1FFFC7"),
    (67, "Ho", "Holmium", 164.93033, 1.92, 2.30, "00FF9C"),
    (68, "Er", "Erbium", 167.259, 1.89, 2.29, "00E675"),
    (69, "Tm", "Thulium", 168.93422, 1.90, 2.27, "00D452"),
    (70, "Yb", "Ytterbium", 173.045, 1.87, 2.26, "00BF38"),
    (71, "Lu", "Lutetium", 174.9668, 1.87, 2.24, "00AB24"),
    (72, "Hf", "Hafnium", 178.49, 1.75, 2.23, "4DC2FF"),
    (73, "Ta", "Tantalum", 180.94788, 1.70, 2.22, "4DA6FF"),
    (74, "W", "Tungsten", 183.84, 1.62, 2.18, "2194D6"),
    (75, "Re", "Rhenium", 186.207, 1.51, 2.16, "267DAB"),
    (76, "Os", "Osmium", 190.23, 1.44, 2.16, "266696"),
    (77, "Ir", "Iridium", 192.217, 1.41, 2.13, "175487"),
    (78, "Pt", "Platinum", 195.084, 1.36, 2.13, "D0D0E0"),
    (79, "Au", "Gold", 196.966569, 1.36, 2.14, "FFD123"),
    (80, "Hg", "Mercury", 200.592, 1.32, 2.23, "B8B8D0"),
    (81, "Tl", "Thallium", 204.38, 1.45, 1.96, "A6544D"),
    (82, "Pb", "Lead", 207.2, 1.46, 2.02, "575961"),
    (83, "Bi", "Bismuth", 208.98040, 1.48, 2.07, "9E4FB5"),
    (84, "Po", "Polonium", 209.0, 1.40, 1.97, "AB5C00"),
    (85, "At", "Astatine", 210.0, 1.50, 2.02, "754F45"),
    (86, "Rn", "Radon", 222.0, 1.50, 2.20, "428296"),
    (87, "Fr", "Francium", 223.0, 2.60, 3.48, "420066"),
    (88, "Ra", "Radium", 226.0, 2.21, 2.83, "007D00"),
    (89, "Ac", "Actinium", 227.0, 2.15, 2.47, "70ABFA"),
    (90, "Th", "Thorium", 232.0377, 2.06, 2.45, "00BAFF"),
    (91, "Pa", "Protactinium", 231.03588, 2.00, 2.43, "00A1FF"),
    (92, "U", "Uranium", 238.02891, 1.96, 2.41, "008FFF"),
    (93, "Np", "Neptunium", 237.0, 1.90, 2.39, "0080FF"),
    (94, "Pu", "Plutonium", 244.0, 1.87, 2.43, "006BFF"),
    (95, "Am", "Americium", 243.0, 1.80, 2.44, "545CF2"),
    (96, "Cm", "Curium", 247.0, 1.69, 2.45, "785CE3"),
    (97, "Bk", "Berkelium", 247.0, 1.68, 2.44, "8A4FE3"),
    (98, "Cf", "Californium", 251.0, 1.68, 2.45, "A136D4"),
    (99, "Es", "Einsteinium", 252.0, 1.65, 2.45, "B31FD4"),
    (100, "Fm", "Fermium", 257.0, 1.67, 2.45, "B31FBA"),
    (101, "Md", "Mendelevium", 258.0, 1.73, 2.46, "B30DA6"),
    (102, "No", "Nobelium", 259.0, 1.76, 2.46, "BD0D87"),
    (103, "Lr", "Lawrencium", 266.0, 1.61, 2.46, "C70066"),
    (104, "Rf", "Rutherfordium", 267.0, 1.57, 2.46, "CC0059"),
    (105, "Db", "Dubnium", 268.0, 1.49, 2.46, "D1004F"),
    (106, "Sg", "Seaborgium", 269.0, 1.43, 2.46, "D90045"),
    (107, "Bh", "Bohrium", 270.0, 1.41, 2.46, "E00038"),
    (108, "Hs", "Hassium", 277.0, 1.34, 2.46, "E6002E"),
    (109, "Mt", "Meitnerium", 278.0, 1.29, 2.46, "EB0026"),
    (110, "Ds", "Darmstadtium", 281.0, 1.28, 2.46, "EB0026"),
    (111, "Rg", "Roentgenium", 282.0, 1.21, 2.46, "EB0026"),
    (112, "Cn", "Copernicium", 285.0, 1.22, 2.46, "EB0026"),
    (113, "Nh", "Nihonium", 286.0, 1.36, 2.46, "EB0026"),
    (114, "Fl", "Flerovium", 289.0, 1.43, 2.46, "EB0026"),
    (115, "Mc", "Moscovium", 290.0, 1.62, 2.46, "EB0026"),
    (116, "Lv", "Livermorium", 293.0, 1.75, 2.46, "EB0026"),
    (117, "Ts", "Tennessine", 294.0, 1.65, 2.46, "EB0026"),
    (118, "Og", "Oganesson", 294.0, 1.57, 2.46, "EB0026"),
)

DUMMY_ELEMENT = Element(
    number=0,
    symbol="X",
    name="Dummy",
    mass=0.0,
    covalent_radius=0.0,
    vdw_radius=1.0,
    color=_rgb("FF1493"),
)

ELEMENTS: tuple[Element, ...] = tuple(
    Element(z, sym, name, mass, rcov, rvdw, _rgb(hex_col))
    for z, sym, name, mass, rcov, rvdw, hex_col in _RAW_ELEMENTS
)

BY_NUMBER: dict[int, Element] = {el.number: el for el in ELEMENTS}
BY_NUMBER[0] = DUMMY_ELEMENT

BY_SYMBOL: dict[str, Element] = {el.symbol.lower(): el for el in ELEMENTS}
_DUMMY_ALIASES: frozenset[str] = frozenset({"x", "xx", "da", "du", "bq", "q", "tv", "gh", "dummy"})


def get_element(key: int | str) -> Element:
    """Look up an element by atomic number (0-118) or symbol (case-insensitive).

    Dummy/unknown symbols (such as ``"X"``, ``"DA"``, ``"Bq"``, or ORCA ghost
    atoms like ``"C:"``) return a dummy :class:`Element` with ``number=0``,
    ``mass=0.0``, and ``covalent_radius=0.0``.
    """
    if isinstance(key, int):
        if key in BY_NUMBER:
            return BY_NUMBER[key]
        return Element(0, f"X{key}", "Unknown", 0.0, 0.0, 1.0, DUMMY_ELEMENT.color)

    raw = str(key).strip()
    if not raw:
        return DUMMY_ELEMENT

    # Numeric string like "6"
    if raw.isdigit():
        return get_element(int(raw))

    # ORCA ghost atom suffix e.g. "C:" -> treat as dummy atom
    if raw.endswith(":"):
        return Element(0, raw, "Ghost", 0.0, 0.0, 1.0, DUMMY_ELEMENT.color)

    low = raw.lower()
    if low in BY_SYMBOL:
        return BY_SYMBOL[low]

    if low in _DUMMY_ALIASES:
        return Element(0, raw.upper(), "Dummy", 0.0, 0.0, 1.0, DUMMY_ELEMENT.color)

    # Try stripping trailing digits (e.g. "C1", "O2a")
    alpha = "".join(ch for ch in raw if ch.isalpha())
    if alpha and alpha.lower() in BY_SYMBOL:
        return BY_SYMBOL[alpha.lower()]

    return Element(0, raw, "Unknown", 0.0, 0.0, 1.0, DUMMY_ELEMENT.color)


def normalize_symbol(symbol: str | int) -> str:
    """Return canonical element symbol (e.g. ``'he'`` -> ``'He'``)."""
    el = get_element(symbol)
    return el.symbol


def atomic_number(key: int | str) -> int:
    """Return atomic number Z (0 for dummy/unknown atoms)."""
    return get_element(key).number


def atomic_mass(key: int | str) -> float:
    """Return standard atomic mass in amu (0.0 for dummy/unknown atoms)."""
    return get_element(key).mass


def covalent_radius(key: int | str) -> float:
    """Return Cordero (2008) covalent radius in Angstrom."""
    return get_element(key).covalent_radius


def vdw_radius(key: int | str) -> float:
    """Return van der Waals radius in Angstrom."""
    return get_element(key).vdw_radius


def cpk_color(key: int | str) -> tuple[float, float, float]:
    """Return CPK/Jmol RGB color tuple with values in [0, 1]."""
    return get_element(key).color
