"""ORCA 6 / 7 version-syntax table, version-aware generation, and ORCA 7 read-back."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from orcanvas.core.molecule import Molecule
from orcanvas.inputgen.blocks import split_blocks
from orcanvas.inputgen.builder import (
    Constraint,
    JobSpec,
    ScanCoordinate,
    _aux_c_basis,
    build_input,
    keyword_line,
)
from orcanvas.inputgen.catalog import BASIS_SETS, METHODS, TASKS
from orcanvas.inputgen.from_input import spec_from_input_text
from orcanvas.inputgen.versions import (
    AUXJK_EVIDENCE,
    FEATURES,
    IRC_DEFAULTS_CHANGED_IN_7,
    IRC_DEFAULTS_EVIDENCE,
    P86_EVIDENCE,
    P86_FUNCTIONALS,
    RANGE_SEPARATED,
    RANGE_SEPARATED_EVIDENCE,
    available,
    default_auxjk,
    is_range_separated,
    needs_orca7,
    target_major,
)
from orcanvas.io.orca_inp import read_orca_input
from orcanvas.io.registry import load_file

WATER = Molecule(
    ["O", "H", "H"],
    np.array([[0.0, 0.0, 0.1173], [0.0, 0.7572, -0.4692], [0.0, -0.7572, -0.4692]]),
)
HCN = Molecule(
    ["C", "N", "H"],
    np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 1.19], [1.13, 0.0, 0.62]]),
)
ORCA611_DATA = Path(__file__).parent / "data" / "orca611"


# ----------------------------------------------------------------- versions.py table
def test_feature_table_structure_and_availability():
    keys = {f.key for f in FEATURES}
    expected_orca7 = {
        "useGPU",
        "smartscf",
        "cosx26",
        "pno2026",
        "pal_groups",
        "irc_down",
        "molfile",
        "dhs",
        "moist",
        "surff",
    }
    assert expected_orca7 | {"rijk"} <= keys
    for feat in FEATURES:
        assert feat.since in (6, 7)
        assert feat.words and all(w == w.upper() for w in feat.words)
        assert feat.evidence.strip()

    for key in expected_orca7:
        assert not available(key, 6), key
        assert available(key, 7), key
        assert available(key, None), key
    assert available("rijk", 6) and available("rijk", 7) and available("rijk", None)
    with pytest.raises(KeyError):
        available("no_such_feature", 7)


def test_target_major():
    assert target_major("7.0.0") == 7
    assert target_major("7") == 7
    assert target_major("6.1.1") == 6
    assert target_major("6") == 6
    assert target_major("") == 7
    assert target_major("   ") == 7
    assert target_major(None) == 7


def test_range_separated_p86_irc_and_auxjk():
    catalog_rsh = {m.keyword for m in METHODS if is_range_separated(m.keyword)}
    assert catalog_rsh == {"wB97X-D4", "wB97M-V", "CAM-B3LYP", "wB97X-3c"}
    assert RANGE_SEPARATED == {k.upper() for k in catalog_rsh}
    assert RANGE_SEPARATED_EVIDENCE.strip()

    for user_rsh in ("wB97X-D3", "wb97x-v", "ωB97X-V", "ΩB97M-V", "CAM-QTP00", "LC-BLYP", "lc-wpbe", "LRC-wPBEh"):
        assert is_range_separated(user_rsh), user_rsh
    for non_rsh in ("B3LYP", "PBE0", "r2SCAN-3c", "BP86", "HF", "RI-MP2", ""):
        assert not is_range_separated(non_rsh), non_rsh

    assert "BP86" in P86_FUNCTIONALS
    for m in METHODS:
        if "P86" in m.keyword.upper():
            assert m.keyword.upper() in P86_FUNCTIONALS
    assert P86_EVIDENCE.strip()
    assert IRC_DEFAULTS_CHANGED_IN_7 is True and IRC_DEFAULTS_EVIDENCE.strip()

    assert default_auxjk("def2-SVP") == "def2/JKsmall"
    assert default_auxjk("def2-SV(P)") == "def2/JKsmall"
    assert default_auxjk("ma-def2-SVP") == "def2/JKsmall"
    assert default_auxjk("DEF2-SVP") == "def2/JKsmall"
    for b in ("def2-TZVP", "def2-TZVPP", "def2-QZVP", "ma-def2-TZVP", "def2-TZVPD", "cc-pVTZ", "6-31G(d)"):
        assert default_auxjk(b) == "def2/JK", b
    assert AUXJK_EVIDENCE.strip()


# ----------------------------------------------------------------- generation targets & aux-C fix
def test_generation_byte_identical_for_orca6_and_orca7():
    prod = HCN.copy()
    prod.coords = prod.coords + 0.1
    specs: list[tuple[JobSpec, Molecule]] = []
    for m in METHODS:
        specs.append((JobSpec(task="sp", method=m.keyword, basis="def2-SVP", nprocs=2, maxcore_mb=1000), WATER))
    for b in BASIS_SETS:
        specs.append((JobSpec(task="sp", method="B3LYP", basis=b, nprocs=2, maxcore_mb=1000), WATER))
    for t in TASKS:
        specs.append((
            JobSpec(
                task=t,
                method="B3LYP" if t not in ("goat", "md", "irc", "neb_ts", "neb_ci") else "XTB",
                basis="def2-SVP",
                nprocs=2,
                maxcore_mb=1000,
                scans=[ScanCoordinate((0, 1), 0.9, 1.1, 3)] if t == "scan" else [],
                constraints=[Constraint((0, 1))] if t in ("opt", "opt_freq") else [],
                neb_product=prod if t in ("neb_ts", "neb_ci") else None,
            ),
            HCN,
        ))
    for spec, mol in specs:
        t6 = build_input(replace(spec, orca_version="6"), mol)
        t611 = build_input(replace(spec, orca_version="6.1.1"), mol)
        t7 = build_input(replace(spec, orca_version="7"), mol)
        t700 = build_input(replace(spec, orca_version="7.0.0"), mol)
        t_unk = build_input(replace(spec, orca_version=""), mol)
        assert t6 == t611 == t7 == t700 == t_unk
        assert keyword_line(replace(spec, orca_version="6")) == keyword_line(replace(spec, orca_version="7"))


def test_aux_c_basis_def2_qzvp_fix():
    assert _aux_c_basis("def2-QZVP") == "def2-QZVPP/C"
    assert _aux_c_basis("ma-def2-QZVP") == "def2-QZVPP/C"
    assert _aux_c_basis("def2-QZVPP") == "def2-QZVPP/C"
    assert _aux_c_basis("def2-TZVP") == "def2-TZVP/C"
    assert _aux_c_basis("ma-def2-SVP") == "def2-SVP/C"

    line = keyword_line(JobSpec(task="sp", method="RI-MP2", basis="def2-QZVP"))
    assert "def2-QZVPP/C" in line.split()
    assert "def2-QZVP/C" not in line

    text = build_input(JobSpec(task="sp", method="RI-MP2", basis="def2-QZVP", nprocs=2, maxcore_mb=1000), WATER)
    rb = spec_from_input_text(text)
    rebuilt = build_input(rb.spec, WATER)
    assert rebuilt == text
    assert rebuilt.count("def2-QZVPP/C") == 1


# ----------------------------------------------------------------- round-trip ORCA 7 inputs
def _bang_words(text: str) -> list[str]:
    words: list[str] = []
    for ln in text.splitlines():
        code = ln.split("#", 1)[0].strip()
        if code.startswith("!"):
            words.extend(code[1:].split())
    return words


def _blocks_by_name(text: str) -> dict[str, list[str]]:
    head_lines: list[str] = []
    in_coords = False
    for ln in text.splitlines():
        code = ln.split("#", 1)[0].strip()
        if in_coords:
            if code.startswith("*"):
                in_coords = False
            continue
        if code.startswith("!"):
            continue
        if code.startswith("*"):
            parts = code.lstrip("*").split()
            if parts and parts[0].lower() in ("xyz", "int", "gzmt", "internal", "zmat"):
                in_coords = True
            continue
        head_lines.append(ln)
    blocks, _ = split_blocks("\n".join(head_lines))
    out: dict[str, list[str]] = {}
    for b in blocks:
        out.setdefault(b.name, []).append(b.text)
    return out


_GEO = "* xyz 0 1\nO 0.0 0.0 0.1173\nH 0.0 0.7572 -0.4692\nH 0.0 -0.7572 -0.4692\n*\n"


@pytest.mark.parametrize(
    "inp, expected_words, expected_blocks, expected_7",
    [
        (
            "! HF def2-SVP def2/JK RIJK\n%maxcore 1000\n" + _GEO,
            ["RIJK", "def2/JK"],
            {},
            [],
        ),
        (
            '! PBE0 def2-SVP RI-JK\n%basis AUXJK "def2/JKsmall" end\n%maxcore 1000\n' + _GEO,
            ["RI-JK"],
            {"basis": ['AUXJK "def2/JKsmall"']},
            [],
        ),
        (
            "! HF def2-SVP SmartSCF\n%maxcore 1000\n" + _GEO,
            ["SmartSCF"],
            {},
            ["SmartSCF"],
        ),
        (
            "! HF def2-SVP SmartSCF(AH) LeanSCFStart\n%maxcore 1000\n" + _GEO,
            ["SmartSCF(AH)", "LeanSCFStart"],
            {},
            ["SmartSCF(AH)", "LeanSCFStart"],
        ),
        (
            "! SmartSCF(DIIS) wB97X-D3 def2-SVP Lean2AH NoSmartSCF\n%maxcore 1000\n" + _GEO,
            ["SmartSCF(DIIS)", "wB97X-D3", "Lean2AH", "NoSmartSCF"],
            {},
            ["SmartSCF(DIIS)", "Lean2AH", "NoSmartSCF"],
        ),
        (
            "! B3LYP def2-SVP def2/J RIJCOSX COSX26\n%maxcore 1000\n" + _GEO,
            ["COSX26"],
            {},
            ["COSX26"],
        ),
        (
            "! DLPNO-CCSD(T) def2-SVP def2-SVP/C TightPNO/2026\n%maxcore 1000\n" + _GEO,
            ["TightPNO/2026"],
            {},
            ["TightPNO/2026"],
        ),
        (
            "! DLPNO-CCSD(T) def2-SVP def2-SVP/C NormalPNO/2026\n%maxcore 1000\n" + _GEO,
            ["NormalPNO/2026"],
            {},
            ["NormalPNO/2026"],
        ),
        (
            "! HF def2-SVP PAL4(2x2)\n%maxcore 1000\n" + _GEO,
            ["PAL4(2x2)"],
            {},
            ["PAL4(2x2)"],
        ),
        (
            '! PBE0 def2-SVP RI-JK\n%basis AUXJK "def2/JKsmall" end\n%method\n  UseGPU true\nend\n%maxcore 1000\n'
            + _GEO,
            ["RI-JK"],
            {"method": ["UseGPU true"], "basis": ['AUXJK "def2/JKsmall"']},
            ["UseGPU"],
        ),
        (
            '! PBE0 def2-SVP RI-JK\n%method UseGPU false end\n%maxcore 1000\n' + _GEO,
            ["RI-JK"],
            {"method": ["UseGPU false"]},
            ["UseGPU"],
        ),
        (
            "! B3LYP def2-SVP GSOLV MOIST\n%moist\n  Solvent \"water\"\nend\n%maxcore 1000\n" + _GEO,
            ["GSOLV", "MOIST"],
            {"moist": ['Solvent "water"']},
            ["GSOLV", "MOIST", "%moist"],
        ),
        (
            "! SURFF L-Opt\n%surff\n  Mode \"standard\"\nend\n%maxcore 1000\n" + _GEO,
            ["SURFF", "L-Opt"],
            {"surff": ['Mode "standard"']},
            ["SURFF", "%surff"],  # L-Opt is accepted by ORCA 6.1.1 too
        ),
        (
            "! QM/SURFF B3LYP def2-SVP\n%qmmm\n  QMAtoms {0:2} end\nend\n%surff\n  Mode \"standard\"\nend\n%maxcore 1000\n"
            + _GEO,
            ["QM/SURFF"],
            {"surff": ['Mode "standard"'], "qmmm": ["QMAtoms {0:2} end"]},
            ["QM/SURFF", "%surff"],
        ),
        (
            "! B3LYP def2-SVP DHS-TS\n%dhs\n  MaxIter 50\nend\n%maxcore 1000\n" + _GEO,
            ["DHS-TS"],
            {"dhs": ["MaxIter 50"]},
            ["DHS-TS", "%dhs"],
        ),
        (
            "! B3LYP def2-SVP DHS\n%maxcore 1000\n" + _GEO,
            ["DHS"],
            {},
            ["DHS"],
        ),
        (
            "! r2SCAN-3c IRC\n%irc\n  MaxIter 20\n  Direction down\n  InitHess calc_anfreq\nend\n%maxcore 1000\n"
            + _GEO,
            ["IRC"],
            {"irc": ["Direction down"]},
            ["%irc Direction down"],
        ),
    ],
)
def test_orca7_round_trip_preserves_syntax(inp, expected_words, expected_blocks, expected_7):
    assert needs_orca7(inp) == expected_7
    rb = spec_from_input_text(inp)
    rebuilt = build_input(rb.spec, WATER)

    words = _bang_words(rebuilt)
    for w in expected_words:
        assert words.count(w) == 1, (w, rebuilt)

    blocks = _blocks_by_name(rebuilt)
    for bname, snippets in expected_blocks.items():
        assert bname in blocks and len(blocks[bname]) == 1, (bname, rebuilt)
        for snip in snippets:
            assert blocks[bname][0].count(snip) == 1, (snip, blocks[bname][0])
    # Direction down must not gain a contradicting Direction both
    if "irc" in expected_blocks:
        assert "Direction both" not in blocks["irc"][0]

    assert needs_orca7(rebuilt) == expected_7


def test_pal_groups_not_turned_into_nprocs():
    inp = "! HF def2-SVP PAL4(2x2)\n%maxcore 1000\n" + _GEO
    rb = spec_from_input_text(inp)
    assert "PAL4(2x2)" in rb.spec.extra_keywords
    assert rb.spec.nprocs != 4
    rebuilt = build_input(rb.spec, WATER)
    assert _bang_words(rebuilt).count("PAL4(2x2)") == 1
    assert "%pal" not in rebuilt.lower()


def test_molfile_and_sdffile_do_not_crash(tmp_path: Path):
    from orcanvas.gui.i18n import set_language, tr

    for fmt, fname in (("MolFile", "ligand.mol"), ("SDFFile", "ligand.sdf")):
        inp_text = (
            f"! B3LYP def2-SVP\n"
            f"%maxcore 1000\n"
            f"* {fmt} -1 2 {fname}\n"
            f"%eprnmr\n"
            f"  Nuclei = all H {{ shift }}\n"
            f"end\n"
        )
        assert needs_orca7(inp_text) == [fmt]

        # 1. Reading into JobSpec must not crash and emits a translatable note
        rb = spec_from_input_text(inp_text)
        assert rb.spec.method == "B3LYP" and rb.spec.basis == "def2-SVP"
        assert rb.spec.charge == -1 and rb.spec.multiplicity == 2
        assert "%eprnmr" in rb.spec.extra_blocks
        ext_notes = [p for code, p in rb.notes if code == "rb.external_coords"]
        assert ext_notes == [{"format": fmt, "file": fname}]
        for lang in ("en", "zh_CN"):
            set_language(lang)
            rendered = tr("rb.external_coords", **ext_notes[0])
            assert fmt in rendered and fname in rendered

        # 2. Opening as a document with missing external file must not raise
        inp_path = tmp_path / f"test_{fmt.lower()}.inp"
        inp_path.write_text(inp_text, encoding="utf-8")
        mol, info = read_orca_input(inp_path)
        assert mol is None
        assert info.coord_format == fmt.lower()
        assert info.charge == -1 and info.multiplicity == 2
        assert any("external file" in n.lower() for n in info.notes)
        doc = load_file(inp_path)
        assert doc.kind == "orca_inp" and doc.molecule is None and doc.notes

    # 3. Opening as a document when the referenced .mol file exists loads the structure
    mol_file = tmp_path / "water.mol"
    mol_file.write_text(
        "water\n"
        "  Orcanvas\n"
        "\n"
        "  3  2  0  0  0  0  0  0  0  0999 V2000\n"
        "    0.0000    0.0000    0.1173 O   0  0  0  0  0  0  0  0  0  0  0  0\n"
        "    0.0000    0.7572   -0.4692 H   0  0  0  0  0  0  0  0  0  0  0  0\n"
        "    0.0000   -0.7572   -0.4692 H   0  0  0  0  0  0  0  0  0  0  0  0\n"
        "  1  2  1  0  0  0  0\n"
        "  1  3  1  0  0  0  0\n"
        "M  END\n",
        encoding="utf-8",
    )
    inp_ok = tmp_path / "with_mol.inp"
    inp_ok.write_text("! HF def2-SVP\n* MolFile 0 1 water.mol\n", encoding="utf-8")
    mol, info = read_orca_input(inp_ok)
    assert mol is not None and mol.symbols == ["O", "H", "H"]
    assert info.coord_format == "molfile"


def test_needs_orca7_ignores_comments_and_all_orca611_fixtures():
    commented = (
        "# SmartSCF COSX26 PAL4(2x2) UseGPU\n"
        "! B3LYP def2-SVP # TightPNO/2026 GSOLV\n"
        "%method\n"
        "  # UseGPU true\n"
        "end\n"
        + _GEO
    )
    assert needs_orca7(commented) == []

    inp_files = sorted(ORCA611_DATA.rglob("*.inp"))
    assert len(inp_files) >= 40
    for p in inp_files:
        text = p.read_text(encoding="utf-8", errors="replace")
        assert needs_orca7(text) == [], p.relative_to(ORCA611_DATA)
