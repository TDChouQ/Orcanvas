"""Multiscale inputs (ORCA 6.1 manual, chapter 6): QM/QM2 (two-layer ONIOM: QM/XTB, QM/HF-3c,
QM/r2SCAN-3c, a custom QM2 method …), QM/QM2/MM and QM/MM with an ``ORCAFF.prms`` force field.

What the form writes::

    ! QM/XTB B3LYP def2-SVP Opt          (or QM/QM2 + QM2CustomMethod, QM/XTB/MM, QMMM)
    %qmmm
      QMAtoms {0:11 15} end              ORCA counts atoms from 0
      QM2Atoms {16:40} end               (QM/QM2/MM: the middle layer; the rest is MM)
      ActiveAtoms {0:20} end             (optional: the rest are frozen)
      Charge_Total 1                     (optional: the whole system; the * xyz line is the QM part)
      Mult_Total 1
      QM2CustomMethod "PBE D3BJ"         (QM/QM2 with a method of the user's choice)
      QM2CustomBasis "def2-SVP def2/J"
      ORCAFFFilename "system.ORCAFF.prms"  (QM/MM, QM/QM2/MM: made with orca_mm -makeff)
      Embedding Mechanical               (optional; electrostatic is ORCA's default)
    end
"""

from __future__ import annotations

import re
from typing import Iterable, Sequence

#: low-level (QM2) methods ORCA 6.1 offers as a simple keyword, "CUSTOM" = QM2CustomMethod
QM2_METHODS: tuple[str, ...] = ("XTB", "XTB1", "XTB0", "GFN-FF", "HF-3C", "PBEH-3C", "R2SCAN-3C", "PM3", "AM1",
                                "CUSTOM")
#: "" = no multiscale; qm2 = QM/QM2 (+ /MM with a force field file); qmmm = QM/MM
MODES: tuple[str, ...] = ("", "qm2", "qmmm")


def format_ranges(indices: Iterable[int]) -> str:
    """``[0, 1, 2, 5, 7, 8]`` → ``"0:2 5 7:8"`` (ORCA's list syntax, 0-based)."""
    idx = sorted({int(i) for i in indices})
    parts: list[str] = []
    i = 0
    while i < len(idx):
        j = i
        while j + 1 < len(idx) and idx[j + 1] == idx[j] + 1:
            j += 1
        parts.append(str(idx[i]) if j == i else f"{idx[i]}:{idx[j]}")
        i = j + 1
    return " ".join(parts)


def parse_ranges(text: str) -> list[int]:
    """ORCA's ``{0:2 5}`` (braces optional, several brace groups allowed) → ``[0, 1, 2, 5]``."""
    out: set[int] = set()
    for tok in re.split(r"[\s,{}]+", text):
        if not tok:
            continue
        m = re.fullmatch(r"(\d+):(\d+)", tok)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            out.update(range(min(a, b), max(a, b) + 1))
        elif tok.isdigit():
            out.add(int(tok))
        else:
            raise ValueError(tok)
    return sorted(out)


def format_user_ranges(indices: Iterable[int], base: int = 1) -> str:
    """0-based indices as the user sees them (numbered from ``base``, the same as the labels on
    screen): ``[0, 1, 2, 5]`` → ``"1-3, 6"`` with base 1, ``"0-2, 5"`` with base 0."""
    parts = []
    for tok in format_ranges(indices).split():
        if ":" in tok:
            a, b = tok.split(":")
            parts.append(f"{int(a) + base}-{int(b) + base}")
        elif tok:
            parts.append(str(int(tok) + base))
    return ", ".join(parts)


def parse_user_ranges(text: str, base: int = 1) -> list[int]:
    """What the user types (numbered from ``base``; ``1-3, 6`` or ``1:3 6``) → 0-based indices."""
    out: set[int] = set()
    for tok in re.split(r"[\s,;]+", text.strip()):
        if not tok:
            continue
        m = re.fullmatch(r"(\d+)\s*[-:]\s*(\d+)", tok)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if min(a, b) < base:
                raise ValueError(tok)
            out.update(range(min(a, b) - base, max(a, b) - base + 1))
        elif tok.isdigit() and int(tok) >= base:
            out.add(int(tok) - base)
        else:
            raise ValueError(tok)
    return sorted(out)


def keyword(spec) -> str:
    """The multiscale word of the ``!`` line ('' = none)."""
    mode = getattr(spec, "multiscale", "")
    if mode == "qmmm":
        return "QMMM"
    if mode == "qm2":
        low = "QM2" if spec.qm2_method.upper() == "CUSTOM" else spec.qm2_method.upper()
        return f"QM/{low}" + ("/MM" if spec.ff_file.strip() else "")
    return ""


def _file_name(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1]


def qmmm_block(spec) -> list[str]:
    """The ``%qmmm`` block for ``spec`` ([] without multiscale)."""
    if not getattr(spec, "multiscale", ""):
        return []
    lines = ["%qmmm", f"  QMAtoms {{{format_ranges(spec.qm_atoms)}}} end"]
    if spec.multiscale == "qm2" and spec.ff_file.strip() and spec.qm2_atoms:
        lines.append(f"  QM2Atoms {{{format_ranges(spec.qm2_atoms)}}} end")
    if spec.active_atoms:
        lines.append(f"  ActiveAtoms {{{format_ranges(spec.active_atoms)}}} end")
    if spec.charge_total is not None:
        lines.append(f"  Charge_Total {spec.charge_total}")
    if spec.mult_total is not None:
        lines.append(f"  Mult_Total {spec.mult_total}")
    if spec.multiscale == "qm2" and spec.qm2_method.upper() == "CUSTOM":
        lines.append(f'  QM2CustomMethod "{spec.qm2_custom_method.strip()}"')
        if spec.qm2_custom_basis.strip():
            lines.append(f'  QM2CustomBasis "{spec.qm2_custom_basis.strip()}"')
    if spec.ff_file.strip():
        lines.append(f'  ORCAFFFilename "{_file_name(spec.ff_file.strip())}"')
    if spec.embedding == "mechanical":
        lines.append("  Embedding Mechanical")
    lines.append("end")
    return lines


def qm_electrons(symbols: Sequence[str], qm_atoms: Iterable[int], charge: int) -> int | None:
    """Electrons of the QM part as ORCA counts them when no covalent bond is cut (None when an
    atom number is out of range or an element is unknown)."""
    from orcanvas.core.elements import atomic_number

    try:
        return sum(atomic_number(symbols[i]) for i in set(qm_atoms)) - charge
    except (IndexError, KeyError, ValueError):
        return None


def cut_bonds(bonds: Iterable[tuple[int, int, float]], qm_atoms: Iterable[int]) -> int:
    """Covalent bonds between the QM part and the rest (ORCA caps each with a hydrogen)."""
    qm = set(qm_atoms)
    return sum(1 for i, j, *_ in bonds if (i in qm) != (j in qm))


def issues(spec, natoms: int | None, *, base: int = 0,
           symbols: Sequence[str] | None = None, cut_bonds: int = 0) -> list[tuple[str, str, dict]]:
    """``(level, code, params)`` of the multiscale settings. ``base`` is the number of the first
    atom as the user sees it (for messages); ``symbols`` and ``cut_bonds`` (covalent bonds between
    the QM part and the rest, each capped by ORCA with a hydrogen) allow the electron-count check."""
    mode = getattr(spec, "multiscale", "")
    out: list[tuple[str, str, dict]] = []
    if not mode:
        return out
    if mode not in MODES:
        out.append(("error", "ms_bad_mode", {"mode": mode}))
        return out
    if not spec.qm_atoms:
        out.append(("error", "ms_no_qm_atoms", {}))
    if natoms:
        bad = [i + base for i in [*spec.qm_atoms, *spec.qm2_atoms, *spec.active_atoms] if not 0 <= i < natoms]
        if bad:
            out.append(("error", "ms_atoms_out_of_range", {"atoms": ", ".join(map(str, bad[:8])), "n": natoms}))
        elif spec.qm_atoms and len(set(spec.qm_atoms)) == natoms:
            out.append(("warning", "ms_all_qm", {}))
    if spec.active_atoms and spec.qm_atoms and not set(spec.qm_atoms) <= set(spec.active_atoms) \
            and spec.task in ("opt", "opt_freq", "optts_freq", "scan", "irc", "neb_ts", "neb_ci", "dhs_ts", "md"):
        out.append(("warning", "ms_qm_not_active", {}))
    if mode == "qm2" and spec.ff_file.strip() and not spec.qm2_atoms:
        out.append(("error", "ms_needs_qm2_atoms", {}))
    if spec.qm2_atoms and set(spec.qm2_atoms) & set(spec.qm_atoms):
        out.append(("error", "ms_layers_overlap", {}))
    if mode == "qmmm" and not spec.ff_file.strip():
        out.append(("error", "ms_needs_ff", {}))
    if mode == "qm2" and spec.qm2_method.upper() == "CUSTOM" and not spec.qm2_custom_method.strip():
        out.append(("error", "ms_custom_empty", {}))
    if mode == "qm2" and spec.qm2_method.upper() not in QM2_METHODS:
        out.append(("warning", "ms_unknown_qm2", {"m": spec.qm2_method}))
    if mode == "qm2" and spec.qm2_method.upper() in ("XTB", "XTB1", "XTB0", "GFN-FF"):
        out.append(("warning", "needs_xtb", {}))
    if symbols is not None and spec.qm_atoms and not any(c == "ms_atoms_out_of_range" for _l, c, _p in out):
        ne = qm_electrons(symbols, spec.qm_atoms, spec.charge)
        if ne is not None:
            ne += cut_bonds                           # one link hydrogen per cut bond
            if ne <= 0 or (ne - (spec.multiplicity - 1)) % 2 or spec.multiplicity - 1 > ne:
                out.append(("error", "ms_qm_parity", {"ne": ne, "m": spec.multiplicity, "q": spec.charge,
                                                      "links": cut_bonds}))
    if spec.task in ("tddft", "nmr", "goat"):
        out.append(("warning", "ms_task_check", {"task": spec.task}))
    out.append(("info", "ms_charge_note", {"q": spec.charge, "m": spec.multiplicity}))
    return out
