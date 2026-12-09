"""The methods-section generator: facts read from ORCA outputs, the bilingual text and its references."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from orcanvas.report import methods as M
from orcanvas.report.facts import facts_from_file, facts_from_text
from orcanvas.report.methods import build_report
from orcanvas.report.refdata import REFS
from orcanvas.report.references import (Ref, format_acs, format_gbt, ref, ref_from_orca, to_bibtex, to_ris)

DATA = Path(__file__).parent / "data" / "orca611"
METH = DATA / "methods"
DATA7 = Path(__file__).parent / "data" / "orca700"
METH7 = DATA7 / "methods"
GPU7 = DATA7 / "gpu"


def _cited_numbers(text: str) -> set[int]:
    out: set[int] = set()
    for group in re.findall(r"\[([\d,–]+)\]", text):
        for part in group.split(","):
            if "–" in part:
                a, b = part.split("–")
                out.update(range(int(a), int(b) + 1))
            else:
                out.add(int(part))
    return out


def _check_numbering(rep) -> None:
    """Every reference is cited in both texts and every number points to a reference."""
    n = len(rep.refs)
    assert _cited_numbers(rep.en) == set(range(1, n + 1))
    assert _cited_numbers(rep.zh) == set(range(1, n + 1))
    first_en = [int(x) for x in re.findall(r"\[(\d+)", rep.en)]
    assert first_en[0] == 1


# ---------------------------------------------------------------------------------------- facts
def test_facts_of_a_cpcm_opt_freq_run():
    f = facts_from_file(METH / "m1_cpcm_optfreq.out")
    assert f.version == "6.1.1" and f.terminated_normally
    (job,) = f.jobs
    assert (job.method, job.basis, job.solvation, job.solvent, job.scf) == \
        ("B3LYP", "def2-SVP", "CPCM", "water", "TightSCF")
    assert job.tasks == ["opt", "freq"]
    assert f.dispersion == "D3BJ" and f.ri_j and f.cosx and f.aux_reported == ["def2/J"]
    assert f.cpcm and not f.smd and f.solvent_reported == "WATER"
    assert (f.thermo_temperature, f.thermo_pressure, f.qrrho, f.n_imaginary) == (298.15, 1.0, True, 0)
    assert f.citations[0].category == "essential" and f.citations[0].doi == "10.1002/wcms.70019"
    assert {c.category for c in f.citations} >= {"essential", "high", "suggested"}


@pytest.mark.parametrize("name, method, tasks, disp, extra", [
    ("m2_smd_sp", "PBE0", ["sp"], "D4", {"smd": True}),
    ("m3_r2scan3c_optfreq", "r2SCAN-3c", ["opt", "freq"], "D4", {"gcp": True, "cosx": False, "ri_j": True}),
    ("m4_wb97xd4_tda", "wB97X-D4", ["sp", "tddft"], "D4", {"tda": True}),
    ("m5_dlpno", "DLPNO-CCSD(T)", ["sp"], "", {"aux_reported": ["def2-TZVP/C"]}),
    ("m6_m062x_opt", "M062X", ["opt"], "D3ZERO", {}),
    ("m7_pbe_freq", "PBE", ["freq"], "D3BJ", {"cosx": False, "ri_j": True}),
])
def test_facts_of_other_runs(name, method, tasks, disp, extra):
    f = facts_from_file(METH / f"{name}.out")
    assert f.jobs[0].method == method and f.jobs[0].tasks == tasks and f.dispersion == disp
    for k, v in extra.items():
        assert getattr(f, k) == v, k


def test_facts_from_other_fixtures():
    ts = facts_from_file(DATA / "hcn_optts_freq.out")
    assert ts.jobs[0].tasks == ["optts", "freq"] and ts.n_imaginary == 1
    j = facts_from_file(DATA / "nmr" / "ch3f_jcoup.out").jobs[0]
    assert "nmr" in j.tasks
    md = facts_from_file(DATA / "md" / "zundel_md.out").jobs[0]
    assert (md.method, md.md_timestep, md.md_temperature, md.md_thermostat) == ("XTB2", 0.5, 350.0, "CSVR")
    assert facts_from_file(DATA / "goat" / "glycol_goat.out").jobs[0].tasks == ["goat"]


def test_facts_from_minimal_text():
    text = "\n".join([
        "Program Version 6.0.1  -  RELEASE   -",
        "INPUT FILE", "=" * 20, "NAME = x.inp",
        "|  1> ! UKS TPSSh def2-TZVP D3BJ OptTS Freq", "|  2> %geom Calc_Hess true end",
        "|  3> * xyz 0 2", "|  4> C 0 0 0", "|  5> *",
        "|  6> $new_job", "|  7> ! wB97M-V def2-QZVPPD", "|  8> * xyzfile 0 2 x.xyz",
        "                         ****END OF INPUT****",
        " Multiplicity           Mult            ....    2",
    ])
    f = facts_from_text(text)
    assert f.version == "6.0.1" and not f.terminated_normally and f.multiplicity == 2
    assert [j.method for j in f.jobs] == ["TPSSh", "wB97M-V"]
    assert f.jobs[0].tasks == ["optts", "freq"] and f.jobs[0].unrestricted
    assert f.jobs[1].tasks == ["sp"] and f.jobs[1].basis == "def2-QZVPPD"


# ---------------------------------------------------------------------------------------- text
def test_report_of_an_opt_freq_run():
    rep = build_report([facts_from_file(METH / "m1_cpcm_optfreq.out")], "concise")
    _check_numbering(rep)
    assert [r.key for r in rep.refs] == ["orca2012", "orca6", "becke93", "lyp", "d3", "d3bj", "def2", "cosx2009",
                                         "cosx2021", "def2j", "cpcm_barone", "qrrho"]
    assert "ORCA program package (version 6.1.1) [1,2]" in rep.en
    assert "were performed at the B3LYP-D3(BJ)/def2-SVP level of theory" in rep.en
    assert "absence of imaginary frequencies" in rep.en and "298.15 K and 1 atm" in rep.en
    assert "所有计算均使用 ORCA 程序包（6.1.1 版）完成[1,2]。" in rep.zh
    assert "B3LYP-D3(BJ)/def2-SVP 水平下进行" in rep.zh and "溶剂为水" in rep.zh
    assert rep.notes == []


def test_scopes_add_orcas_own_list():
    f = [facts_from_file(METH / "m1_cpcm_optfreq.out")]
    keys = {s: [r.key for r in build_report(f, s).refs] for s in M.SCOPES}
    assert set(keys["concise"]) < set(keys["standard"]) < set(keys["full"])
    assert {"shark", "rij2003", "hess2015", "cpcm_orca", "cpcm_hess"} <= set(keys["standard"])
    assert "orca2020" in keys["full"] and "orca2020" not in keys["standard"]
    for s in M.SCOPES:
        _check_numbering(build_report(f, s))


def test_two_levels_and_the_gibbs_combination():
    rep = build_report([facts_from_file(METH / "m1_cpcm_optfreq.out"), facts_from_file(METH / "m2_smd_sp.out")],
                       "standard")
    _check_numbering(rep)
    assert "Single-point energy calculations were performed at the PBE0-D4/def2-TZVP level" in rep.en
    assert "SMD continuum solvation model" in rep.en
    assert "B3LYP-D3(BJ)/def2-SVP frequency calculations to the PBE0-D4/def2-TZVP single-point" in rep.en
    assert rep.en.count("RIJCOSX approximation") == 1        # the same setting is described once
    assert ("combination_check", {}) in rep.notes
    # dispersion papers follow each level's own correction
    d3 = next(i for i, r in enumerate(rep.refs, 1) if r.key == "d3bj")
    pbe0 = rep.en[rep.en.index("The PBE0"):]
    assert str(d3) not in re.findall(r"\[([^\]]*)\]", pbe0.split(".")[0])[-1]


@pytest.mark.parametrize("name, words_en, words_zh, keys", [
    ("m3_r2scan3c_optfreq", ["composite method", "def2-mTZVPP", "(gCP)", "RI-J"], ["复合方法"], ["r2scan3c"]),
    ("m4_wb97xd4_tda", ["Tamm–Dancoff", "lowest 5 singlet"], ["最低 5 个单重态"], ["wb97x", "wb97xd4", "tda"]),
    ("m5_dlpno", ["DLPNO-CCSD(T)", "TightPNO", "def2-TZVP/C"], ["耦合簇"], ["dlpno2013", "dlpno_t", "def2c"]),
    ("m6_m062x_opt", ["M06-2X-D3(0)/ma-def2-SVP", "zero damping"], ["零阻尼"], ["m062x", "madef2"]),
    ("m7_pbe_freq", ["GGA", "RI-J"], ["GGA"], ["pbe", "rij2003"]),
])
def test_report_wording(name, words_en, words_zh, keys):
    rep = build_report([facts_from_file(METH / f"{name}.out")], "concise")
    _check_numbering(rep)
    for w in words_en:
        assert w in rep.en, w
    for w in words_zh:
        assert w in rep.zh, w
    assert set(keys) <= {r.key for r in rep.refs}


def test_transition_state_and_notes():
    rep = build_report([facts_from_file(DATA / "hcn_optts_freq.out")], "concise")
    assert "exactly one imaginary frequency (1336i cm⁻¹)" in rep.en
    bad = facts_from_file(METH / "m1_cpcm_optfreq.out")
    bad.n_imaginary, bad.imaginary = 1, [-50.0]
    rep = build_report([bad], "concise")
    assert "absence of imaginary" not in rep.en
    assert ("min_has_imag", {"file": "m1_cpcm_optfreq.out", "n": 1}) in rep.notes
    rep = build_report([facts_from_file(DATA / "nmr" / "tms_nmr.out")], "concise")
    assert ("no_dispersion", {"method": "B3LYP"}) in rep.notes
    assert "gauge-including atomic orbitals" in rep.en


def test_unknown_things_become_notes_not_text():
    text = "Program Version 6.1.1\nINPUT FILE\n====\n|  1> ! FancyFunctional2030 weird-basis CPCMX(water)\n" \
           "|  2> * xyz 0 1\n|  3> H 0 0 0\n|  4> *\n****END OF INPUT****\nORCA TERMINATED NORMALLY"
    rep = build_report([facts_from_text(text)], "concise")
    codes = {c for c, _ in rep.notes}
    assert "unknown_method" in codes
    assert "FancyFunctional2030" in rep.en      # named, but no invented description or citation
    assert [r.key for r in rep.refs] == ["orca2012", "orca6"]


def test_every_example_output_builds():
    outs = sorted(DATA.rglob("*.out"))
    assert len(outs) > 30
    for p in outs:
        for scope in M.SCOPES:
            rep = build_report([facts_from_file(p)], scope)
            if rep.refs:
                _check_numbering(rep)


# ---------------------------------------------------------------------------------------- references
def test_reference_library_is_complete():
    dois = [v["doi"].lower() for v in REFS.values()]
    assert len(dois) == len(set(dois))
    for k, v in REFS.items():
        assert v["authors"] and v["title"] and v["abbrev"] and isinstance(v["year"], int), k
        assert re.match(r"^10\.\d{4,5}/", v["doi"]), k
    used = {k for m in M.METHODS.values() for k in m.refs} | {k for d in M.DISP.values() for k in d[3]} | \
        set(M.SLOT) | {"cpcm_barone", "smd", "qrrho", "tda", "def2j", "def2jk", "def2c", "def2ecp", "csvr",
                       "berendsen", "fukui81", "goat", "neb", "gcp", "d4_2017"}
    for b in ("def2-SVP", "def2-TZVPD", "ma-def2-TZVP", "cc-pVTZ", "aug-cc-pVDZ", "6-31G(d)", "6-311+G(d,p)"):
        keys, known = M._basis_refs(b)
        assert known and keys
        used |= set(keys)
    assert used <= set(REFS), used - set(REFS)
    lines = (Path(__file__).parents[1] / "tools" / "refdata_dois.txt").read_text(encoding="utf-8").split("\n")
    listed = dict(ln.split() for ln in lines if ln.strip())
    assert listed == {k: v["doi"] for k, v in REFS.items()}


def test_formats():
    r = Ref(key="x", doi="10.1/x", authors=[("Mewes", "Jan-Michael"), ("Grimme", "Stefan"), ("de Souza", "Bernardo"),
                                            ("Neese", "Frank")],
            title="A title", journal="The Journal of Chemical Physics", abbrev="J. Chem. Phys.", year=2021,
            volume="154", issue="6", pages="064103-064110")
    assert format_acs(r) == ("Mewes, J.-M.; Grimme, S.; de Souza, B.; Neese, F. A title. J. Chem. Phys. 2021, 154 (6), "
                             "064103–064110. DOI: 10.1/x.")
    assert format_gbt(r) == ("MEWES J M, GRIMME S, DE SOUZA B, et al. A title[J]. The Journal of Chemical Physics, "
                             "2021, 154(6): 064103-064110. DOI:10.1/x.")
    bib = to_bibtex([r, r])
    assert "@article{Mewes2021," in bib and "@article{Mewes2021a," in bib and "pages = {064103--064110}" in bib
    ris = to_ris([r])
    assert "AU  - Mewes, Jan-Michael" in ris and "SP  - 064103" in ris and "EP  - 064110" in ris
    assert format_acs(ref("orca6")).startswith("Neese, F. Software Update: The ORCA Program System—Version 6.0. "
                                               "WIREs Comput. Mol. Sci. 2025, 15 (2), e70019.")


def test_unknown_orca_citation_is_parsed():
    r = ref_from_orca("Somebody, A.; Else, B.C.", "A new method", "J. Chem. Phys. 2024 160(3), 034101",
                      "10.9999/new.1")
    assert (r.abbrev, r.year, r.volume, r.issue, r.pages) == ("J. Chem. Phys.", 2024, "160", "3", "034101")
    assert r.authors[1] == ("Else", "B.C.") and not r.checked
    assert ref_from_orca("x", "y", "z", "10.1063/1.3382344").key == "d3"


# ---------------------------------------------------------------------------------------- dialog
def test_methods_dialog(qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from orcanvas.gui.dialogs.methods import MethodsDialog
    from orcanvas.gui.i18n import set_language

    set_language("zh_CN")
    dlg = MethodsDialog()
    try:
        dlg.add_paths([METH / "m1_cpcm_optfreq.out", METH / "m2_smd_sp.out", METH / "m1_cpcm_optfreq.out"])
        assert dlg.files.count() == 2
        assert "B3LYP-D3(BJ)/def2-SVP" in dlg.page_zh.body.toPlainText()
        assert dlg.page_en.refs.toPlainText().startswith("[1] Neese, F. The ORCA program system")
        assert dlg.page_zh.refs.toPlainText().startswith("[1] NEESE F.")
        assert "Gibbs" in dlg.notes.text()
        n_std = len(dlg.report.refs)
        dlg.scope.setCurrentIndex(M.SCOPES.index("concise"))
        assert len(dlg.report.refs) < n_std
        dlg.files.item(1).setCheckState(dlg.files.item(1).checkState().__class__.Unchecked)
        assert "PBE0" not in dlg.page_en.body.toPlainText()
        out = tmp_path / "refs.bib"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
        dlg._export("bib")
        assert out.read_text(encoding="utf-8").count("@article") == len(dlg.report.refs)
        txt = tmp_path / "methods.txt"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(txt), ""))
        dlg._save_txt()
        saved = txt.read_text(encoding="utf-8")
        assert "参考文献" in saved and "References" in saved
        dlg.files.item(0).setCheckState(dlg.files.item(0).checkState().__class__.Unchecked)
        assert not dlg.btn_copy_all.isEnabled()
    finally:
        dlg.close()


def test_tools_menu_opens_it(qtbot, tmp_path):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    w = MainWindow(settings=Settings(), settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(w)
    assert w.act_methods in w.menuBar().actions()[4].menu().actions() or any(
        w.act_methods in a.menu().actions() for a in w.menuBar().actions() if a.menu())
    w.load_document(METH / "m2_smd_sp.out")
    qtbot.waitUntil(lambda: w.document is not None, timeout=10000)
    dlg = w.open_methods()
    try:
        assert dlg.checked_paths() == [str(METH / "m2_smd_sp.out")]
        assert "PBE0-D4/def2-TZVP" in dlg.page_en.body.toPlainText()
    finally:
        dlg.close()


# ---------------------------------------------------------------------------------------- ORCA 7 (E1 / E2 / E3)
def test_e1_orca_citations_6_7_and_older():
    for path, ver in ((METH / "m1_cpcm_optfreq.out", "6.1.1"), (METH7 / "m1_cpcm_optfreq.out", "7.0.0")):
        for scope in M.SCOPES:
            rep = build_report([facts_from_file(path)], scope)
            _check_numbering(rep)
            assert [r.key for r in rep.refs[:2]] == ["orca2012", "orca6"]
            assert f"version {ver}" in rep.en
            assert f"{ver} 版" in rep.zh

    # ORCA 5 and 4 keep their existing single-paper rule
    for ver, expected in (("5.0.4", "orca5"), ("4.2.1", "orca4")):
        text = (
            f"Program Version {ver}\nINPUT FILE\n====\n"
            "|  1> ! B3LYP def2-SVP D3BJ\n|  2> * xyz 0 1\n|  3> H 0 0 0\n|  4> *\n"
            "****END OF INPUT****\nORCA TERMINATED NORMALLY"
        )
        rep = build_report([facts_from_text(text)], "concise")
        assert rep.refs[0].key == expected
        assert "orca2012" not in [r.key for r in rep.refs]


def test_e2_rijk_report_and_rijcosx_unchanged():
    for scope in ("concise", "standard"):
        rep = build_report([facts_from_file(GPU7 / "caf_rijk_cpu.out")], scope)
        _check_numbering(rep)
        keys = [r.key for r in rep.refs]
        assert "rijk2009" in keys and "def2jk" in keys
        assert "RI-JK" in rep.en and "Coulomb and the exchange" in rep.en and "def2/JKsmall" in rep.en
        assert "(RI-J)" not in rep.en
        assert "库仑项和交换项均采用单位分解近似" in rep.zh and "def2/JKsmall" in rep.zh
        assert "（RI-J）" not in rep.zh
        assert "GPU" not in rep.en and "cuEST" not in rep.en
        assert "GPU" not in rep.zh and "cuEST" not in rep.zh
        assert not any(c == "basis_ref_missing" for c, _ in rep.notes)

    rep_cosx = build_report([facts_from_file(GPU7 / "caf_rijcosx.out")], "concise")
    _check_numbering(rep_cosx)
    assert "RIJCOSX approximation" in rep_cosx.en and "def2/J" in rep_cosx.en
    assert "RI-JK" not in rep_cosx.en


def test_e2_auxjk_from_bang_line_and_lanthanide_note():
    base_text = (
        "Program Version 7.0.0\n"
        "Your calculation utilizes the auxiliary basis: def2/JKsmall\n"
        "   H-Ba, Hf-Rn: F. Weigend, J. Comput. Chem. 29, 167 (2008).\n"
        "   La-Lu      : R. Gulde, P. Pollak and F. Weigend, J. Chem. Theory Comput. 8, 406 (2012).\n"
        "INPUT FILE\n====\n"
        "|  1> ! PBE0 def2-SVP RIJK def2/JK\n"
        "|  2> * xyz 0 1\n|  3> {elem} 0 0 0\n|  4> *\n"
        "****END OF INPUT****\n"
        "CARTESIAN COORDINATES (ANGSTROEM)\n---\n"
        "  {elem}  0.0  0.0  0.0\n\n"
        "RI-JK (J+K treated both via RI)      .... on\n"
        "ORCA TERMINATED NORMALLY\n"
    )
    f_c = facts_from_text(base_text.format(elem="C"))
    assert f_c.jobs[0].aux_bases == ["def2/JK"]
    rep_c = build_report([f_c], "concise")
    assert "def2/JK auxiliary basis set" in rep_c.en
    assert "def2jk" in [r.key for r in rep_c.refs]
    assert not any(c == "basis_ref_missing" for c, _ in rep_c.notes)

    # Lanthanide (La-Lu) triggers a note to complete the missing La-Lu reference
    f_la = facts_from_text(base_text.format(elem="Gd").replace("RIJK def2/JK", "RIJK"))
    assert f_la.jobs[0].aux_bases == [] and f_la.aux_reported == ["def2/JKsmall"]
    rep_la = build_report([f_la], "concise")
    assert "def2/JKsmall auxiliary basis set" in rep_la.en
    assert ("basis_ref_missing", {"basis": "def2/JKsmall (La–Lu)"}) in rep_la.notes

    # def2/JKsmall on the ! line is also recognized as a JK aux basis
    f_bang = facts_from_text(base_text.format(elem="C").replace("RIJK def2/JK", "RI-JK def2/JKsmall"))
    assert f_bang.jobs[0].aux_bases == ["def2/JKsmall"]


def test_e3_engrad_and_gpu_sentences():
    f_engrad = facts_from_file(GPU7 / "caf_engrad_gpu.out")
    assert f_engrad.jobs[0].tasks == ["engrad"]
    assert f_engrad.gpu is True and f_engrad.ri_jk is True

    rep = build_report([f_engrad], "concise")
    _check_numbering(rep)
    assert "Energy and gradient calculations were performed at the PBE0/def2-SVP level of theory." in rep.en
    assert "能量和梯度计算在 PBE0/def2-SVP 水平下进行。" in rep.zh
    assert "The RI-JK integrals were evaluated on the GPU (NVIDIA cuEST library, ORCA 7)." in rep.en
    assert "RI-JK 积分在 GPU 上计算（NVIDIA cuEST 库，ORCA 7）。" in rep.zh

    # Opt + EnGrad: only describe Opt, not EnGrad
    opt_engrad_text = (
        "Program Version 7.0.0\nINPUT FILE\n====\n"
        "|  1> ! PBE0 def2-SVP Opt EnGrad\n|  2> * xyz 0 1\n|  3> H 0 0 0\n|  4> *\n"
        "****END OF INPUT****\nORCA TERMINATED NORMALLY"
    )
    rep_opt = build_report([facts_from_text(opt_engrad_text)], "concise")
    assert "Geometry optimizations were performed" in rep_opt.en
    assert "Energy and gradient calculations" not in rep_opt.en

    # GPU sentence present for caf_rijk_gpu.out, absent for caf_rijk_cpu.out, appears once if combined
    rep_gpu = build_report([facts_from_file(GPU7 / "caf_rijk_gpu.out")], "concise")
    assert "The RI-JK integrals were evaluated on the GPU (NVIDIA cuEST library, ORCA 7)." in rep_gpu.en
    assert "RI-JK 积分在 GPU 上计算（NVIDIA cuEST 库，ORCA 7）。" in rep_gpu.zh

    rep_both = build_report([facts_from_file(GPU7 / "caf_rijk_gpu.out"), f_engrad], "concise")
    assert rep_both.en.count("NVIDIA cuEST library, ORCA 7") == 1
    assert rep_both.zh.count("NVIDIA cuEST 库，ORCA 7") == 1


def test_e3_mixed_orca_6_and_7_note(qapp):
    from orcanvas.gui.dialogs.methods import MethodsDialog
    from orcanvas.gui.i18n import TRANSLATIONS, set_language

    for lang in ("zh_CN", "en"):
        assert "meth.note.mixed_6_7" in TRANSLATIONS[lang]

    rep_mix = build_report([facts_from_file(METH / "m1_cpcm_optfreq.out"),
                            facts_from_file(METH7 / "m1_cpcm_optfreq.out")], "concise")
    _check_numbering(rep_mix)
    assert ("several_versions", {"versions": "6.1.1, 7.0.0"}) in rep_mix.notes
    assert ("mixed_6_7", {}) in rep_mix.notes

    rep_same = build_report([facts_from_file(METH / "m1_cpcm_optfreq.out"),
                             facts_from_file(METH / "m2_smd_sp.out")], "concise")
    assert not any(c == "mixed_6_7" for c, _ in rep_same.notes)

    for lang, expected in (("zh_CN", "ORCA 6 和 ORCA 7"), ("en", "ORCA 6 and ORCA 7")):
        set_language(lang)
        dlg = MethodsDialog()
        try:
            dlg.add_paths([METH / "m1_cpcm_optfreq.out", METH7 / "m1_cpcm_optfreq.out"])
            assert expected in dlg.notes.text()
        finally:
            dlg.close()


def test_every_orca7_output_builds():
    outs = sorted(DATA7.rglob("*.out"))
    assert len(outs) >= 10
    for p in outs:
        for scope in M.SCOPES:
            rep = build_report([facts_from_file(p)], scope)
            if rep.refs:
                _check_numbering(rep)
