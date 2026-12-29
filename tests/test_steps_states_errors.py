"""One result never mixes calculations, and things that need care are said: outputs with several
calculations, fractional occupations, spin-orbit spectra, failure hints, results not shown yet.

The numbers were read from the outputs by hand (``FINAL SINGLE POINT ENERGY``, ``G-E(el)``, the tables)."""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from orcanvas.analysis.energy_table import apply_thermo, read_row, read_rows, thermo_temperatures, write_csv
from orcanvas.io.orca_out import parse_orca_output, parse_orca_steps
from orcanvas.io.registry import load_file

DATA = Path(__file__).parent / "data"
VERSIONS = ("orca611", "orca700")
FAILURES = {
    "badkey": ("input_error", "B3LYPP"), "badbasis": ("input_error", "DEF2-SVPP-X"),
    "badblock": ("unknown_block", "SCFF"), "badopt": ("unknown_option", "MAXITERR"),
    "noend": ("missing_end", "%scf"), "eprnmr_first": ("block_order", "%eprnmr"),
    "badmult": ("bad_multiplicity", "2 / 10"), "noxyz": ("file_missing", "nothere.xyz"),
    "nogbw": ("file_missing", "old.gbw"), "close": ("atoms_overlap", "1 / 2"),
    "nobasiselem": ("no_basis", "Au"), "noaux": ("no_aux_basis", "AuxC"),
    "mem": ("not_enough_memory", "triples"), "scfmax": ("scf_not_converged", "CYCLES"),
}


@pytest.fixture
def lang():
    from orcanvas.gui.i18n import get_language, set_language

    before = get_language()
    yield set_language
    set_language(before)


def _win(qtbot):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    win = MainWindow(settings=Settings(), settings_path=Path("unused.json"), restore_state=False)
    qtbot.addWidget(win)
    return win


# ------------------------------------------------------------------ several calculations in one output
@pytest.mark.parametrize("ver, e1, e2, gcorr", [
    ("orca611", -74.965901192190, -75.868610231254, 0.00663844),
    ("orca700", -74.965901192191, -75.868610231201, 0.00663857)])
def test_new_job_steps_are_kept_apart(ver, e1, e2, gcorr):
    f = DATA / ver / "steps" / "newjob.out"
    a, b = parse_orca_steps(f)
    # HF Opt Freq of water, then B3LYP of its cation
    assert (a.final_energy, a.charge, a.multiplicity) == (pytest.approx(e1, abs=1e-11), 0, 1)
    assert a.gibbs_correction == pytest.approx(gcorr) and a.vibrations is not None and a.opt_status == "converged"
    assert a.keywords == ["! HF STO-3G Opt Freq"] and a.file_suffix == "" and len(a.energies) == 5
    assert (b.final_energy, b.charge, b.multiplicity) == (pytest.approx(e2, abs=1e-11), 1, 2)
    assert b.gibbs_correction is None and b.zpe is None and b.vibrations is None and b.opt_status is None
    assert b.keywords == ["! B3LYP def2-SVP"] and b.file_suffix == "_job2" and len(b.energies) == 1
    assert not b.orbitals.restricted and a.orbitals.restricted
    assert a.terminated_normally and b.terminated_normally
    assert [(s.number, s.kind, s.keywords, s.charge, s.has_frequencies) for s in b.steps] == [
        (1, "new_job", "HF STO-3G Opt Freq", 0, True), (2, "new_job", "B3LYP def2-SVP", 1, False)]
    # the last one unless another is asked for
    assert parse_orca_output(f).step == 2 and parse_orca_output(f, 1).final_energy == a.final_energy
    with pytest.raises(ValueError):
        parse_orca_output(f, 3)


@pytest.mark.parametrize("ver, e2", [("orca611", -76.320233413349), ("orca700", -76.320233413260)])
def test_compound_steps_are_kept_apart(ver, e2):
    a, b = parse_orca_steps(DATA / ver / "steps" / "compound.out")
    assert a.final_energy == pytest.approx(-74.96590119219, abs=1e-10) and a.opt_status == "converged"
    assert b.final_energy == pytest.approx(e2, abs=1e-11) and b.opt_status is None and len(b.geometries) == 1
    assert [s.kind for s in b.steps] == ["compound"] * 2
    assert (a.file_suffix, b.file_suffix) == ("_Compound_1", "_Compound_2")
    assert (a.keywords, b.keywords) == (["! HF STO-3G Opt"], ["! B3LYP def2-SVP"])


def test_gsolv_shows_the_solution():
    a, b = parse_orca_steps(DATA / "orca700" / "methods" / "water_gsolv.out")
    assert [s.kind for s in b.steps] == ["gsolv"] * 2
    assert (a.file_suffix, b.file_suffix) == ("_gas", "")
    assert b.gsolv_eh is not None


def test_ordinary_outputs_have_no_steps():
    r = parse_orca_output(DATA / "orca611" / "h2o_optfreq.out")
    assert r.steps == [] and r.step == 1 and r.file_suffix == "" and r.n_jobs == 1
    assert len(parse_orca_steps(DATA / "orca611" / "h2o_optfreq.out")) == 1


def test_a_run_cut_off_in_its_second_calculation(tmp_path):
    text = (DATA / "orca611" / "steps" / "newjob.out").read_text(encoding="utf-8")
    cut = tmp_path / "cut.out"
    cut.write_text(text[:text.index("JOB NUMBER  2") + 14000], encoding="utf-8")
    a, b = parse_orca_steps(cut)
    assert a.terminated_normally and a.final_energy == pytest.approx(-74.96590119219)
    assert not b.terminated_normally and b.final_energy is None


@pytest.mark.parametrize("name, suffix", [("orca611", "_job2"), ("orca700", "_Compound_2")])
def test_files_of_the_calculation_shown(tmp_path, name, suffix):
    """Trajectory, Hessian and .gbw are those of the same calculation, never the first one's."""
    for p in (DATA / name / "steps").glob("optfreq_sp*"):
        shutil.copy(p, tmp_path)
    first = "" if name == "orca611" else "_Compound_1"
    out = tmp_path / "optfreq_sp.out"
    d2, d1 = load_file(out), load_file(out, step=1)
    assert d2.sibling(".gbw").name == f"optfreq_sp{suffix}.gbw" and d1.sibling(".gbw").name == f"optfreq_sp{first}.gbw"
    assert len(d1.frames) == 5 and d1.frames_source == "trj" and d1.vibrations is not None
    assert len(d2.frames) == 1 and d2.vibrations is None
    assert [n.code for n in d2.notes] == ["multi_job"]
    assert "2 calculations" in d2.messages[0] and "number 2 (B3LYP def2-SVP)" in d2.messages[0]


@pytest.mark.parametrize("ver, e, gcorr", [("orca611", -76.320279284443, 0.00663844),
                                           ("orca700", -76.320233413260, 0.00663857)])
def test_thermal_correction_of_another_calculation_in_the_file(ver, e, gcorr, tmp_path):
    f = DATA / ver / "steps" / "optfreq_sp.out"
    row = read_rows([f])[0]
    assert row.e == pytest.approx(e, abs=1e-11) and row.g_corr is None and row.method == "B3LYP def2-SVP"
    assert row.g_comb == pytest.approx(e + gcorr, abs=1e-8)
    assert row.label == "optfreq_sp.out [2/2]" and row.thermo_label == "optfreq_sp.out [1/2], HF STO-3G"
    out = tmp_path / "e.csv"
    write_csv(out, [row], "g_comb", [0])
    head, line = list(csv.reader(out.open(encoding="utf-8-sig")))
    d = dict(zip(head, line))
    assert (d["calculation"], d["G_corr_calculation"], d["G_corr_method"]) == ("2 of 2", "1 of 2", "HF STO-3G")
    # recomputed for another temperature: the borrowed correction follows
    from orcanvas.analysis.thermo import ThermoOptions

    assert apply_thermo([row], ThermoOptions(temperature=400.0)) == 1
    assert row.g_comb < e + gcorr and row.thermo_row.temperature_k == 400.0
    assert thermo_temperatures([row, read_row(DATA / ver / "h2o_optfreq.out")], "g_comb") == [298.15, 400.0]


@pytest.mark.parametrize("ver", VERSIONS)
def test_no_correction_from_another_charge(ver):
    row = read_rows([DATA / ver / "steps" / "newjob.out"])[0]       # same atoms, but a cation
    assert row.charge == 1 and row.g_comb is None and row.thermo_row is None


@pytest.mark.parametrize("ver", VERSIONS)
def test_methods_text_describes_each_calculation(ver):
    from orcanvas.report.facts import facts_from_file

    for name in ("newjob", "compound"):
        f = facts_from_file(DATA / ver / "steps" / f"{name}.out")
        assert [(p.jobs[0].method, p.cosx) for p in f.parts] == [("HF", False), ("B3LYP", True)], name
    assert facts_from_file(DATA / "orca611" / "h2o_optfreq.out").parts == []


def test_choosing_a_calculation_in_the_window(qtbot, tmp_path):
    for p in (DATA / "orca611" / "steps").glob("optfreq_sp*"):
        shutil.copy(p, tmp_path)
    (tmp_path / "optfreq_sp_job2.gbw").write_bytes(b"gbw")
    win = _win(qtbot)
    assert win.load_document(tmp_path / "optfreq_sp.out", show_error_dialog=False)
    panel = win.info_panel
    assert not panel.step_row.isHidden() and panel.combo_step.count() == 2 and panel.combo_step.currentIndex() == 1
    assert "-76.32027928" in panel.summary_plain_text
    assert win.orbitals_panel.gbw_path().name == "optfreq_sp_job2.gbw"
    panel.combo_step.activated.emit(0)
    qtbot.waitUntil(lambda: win.document.result.step == 1, timeout=20000)
    assert win.doc_tabs.count() == 1 and panel.combo_step.currentIndex() == 0       # same tab
    assert "-74.96590119" in panel.summary_plain_text and "-76.3" not in panel.summary_plain_text
    assert win.document.vibrations is not None and win.orbitals_panel.gbw_path() is None
    win.load_document(DATA / "orca611" / "h2o_optfreq.out", show_error_dialog=False)
    assert panel.step_row.isHidden()


def test_energy_table_window_names_the_calculation(qtbot):
    from orcanvas.gui.dialogs.energy_table import COLUMNS, EnergyTableDialog

    dlg = EnergyTableDialog()
    qtbot.addWidget(dlg)
    dlg.add_paths([DATA / "orca611" / "steps" / "optfreq_sp.out"])
    assert dlg.table.item(0, 0).text().endswith("[2/2]")
    assert "HF STO-3G" in dlg.table.item(0, COLUMNS.index("gcorr")).toolTip()
    assert "HF STO-3G" in dlg.lbl_info.text() and "B3LYP def2-SVP" in dlg.lbl_info.text()


# ------------------------------------------------------------------ fractional occupations
@pytest.mark.parametrize("ver", VERSIONS)
def test_casscf_has_active_orbitals_but_no_homo(ver):
    r = parse_orca_output(DATA / ver / "states" / "casscf.out")
    o = r.orbitals
    assert o.fractional and o.fractional_orbitals() == [5, 6, 7, 8, 9]
    assert np.allclose(o.occ_alpha[5:10], [1.9953, 1.9483, 1.2498, 0.8009, 0.0057], atol=2e-4)
    assert o.homo_lumo() == (None, None) and o.gap_ev() is None


def test_ordinary_occupations_are_unchanged():
    o = parse_orca_output(DATA / "orca611" / "h2o_optfreq.out").orbitals
    assert not o.fractional and o.homo_lumo() == (4, 5) and o.gap_ev() > 0
    u = parse_orca_output(DATA / "orca611" / "ch3_uks_b3lyp.out").orbitals
    assert not u.fractional and u.homo_lumo("alpha") == (4, 5) and u.homo_lumo("beta") == (3, 4)


def test_casscf_in_the_window(qtbot):
    win = _win(qtbot)
    win.load_document(DATA / "orca611" / "states" / "casscf.out", show_error_dialog=False)
    text = win.info_panel.summary_plain_text
    assert "5 (1.995)" in text and "9 (0.006)" in text and "-14.6" not in text
    panel = win.orbitals_panel
    assert panel.selected_orbital() == (5, "alpha")
    assert panel.table.item(6, 3).text() and not panel.table.item(4, 3).text()
    levels = panel.levels.levels
    assert [lv.index for lv in levels if lv.partial] == [5, 6, 7, 8, 9]
    assert {lv.index for lv in levels} == set(range(2, 16))          # not the two 1s levels


# ------------------------------------------------------------------ spin-orbit coupling
@pytest.mark.parametrize("ver, soc3, f14", [("orca611", 3.373100, 0.173350097), ("orca700", 3.373101, 0.173350098)])
def test_both_spectra_are_read(ver, soc3, f14):
    r = parse_orca_output(DATA / ver / "states" / "soc.out")
    assert {k: len(v) for k, v in r.state_sets.items()} == {"": 8, "+SOC": 16}
    assert r.excited_states == r.state_sets[""] and r.states_kind == ""
    plain, soc = r.state_sets[""], r.state_sets["+SOC"]
    assert plain[0].energy_ev == pytest.approx(3.373069, abs=2e-6) and plain[5].fosc == pytest.approx(0.17335, abs=1e-5)
    assert soc[2].energy_ev == pytest.approx(soc3) and soc[13].fosc == pytest.approx(f14)
    assert soc[13].wavelength_nm == pytest.approx(137.0)


def test_casscf_and_nevpt2_states_are_both_there():
    r = parse_orca_output(DATA / "orca611" / "states" / "casscf.out")
    assert r.states_kind == "NEVPT2" and r.excited_states[0].energy_ev == pytest.approx(4.191160)
    assert r.state_sets["CASSCF"][0].energy_ev == pytest.approx(3.901498)


def test_switching_the_spectrum(qtbot, tmp_path):
    win = _win(qtbot)
    win.load_document(DATA / "orca611" / "states" / "soc.out", show_error_dialog=False)
    p = win.spectrum_panel
    assert not p.states_row.isHidden() and p.combo_states.count() == 2 and p.combo_states.currentData() == ""
    p.ensure_drawn()
    assert len(p._last_stick_meta) == 8
    p.combo_states.setCurrentIndex(p.combo_states.findData("+SOC"))
    p.ensure_drawn()
    assert len(p._last_stick_meta) == 16 and p._last_stick_meta[13]["fosc"] == pytest.approx(0.173350097)
    p.write_csv(tmp_path / "s.csv")
    assert "with spin-orbit coupling" in (tmp_path / "s.csv").read_text(encoding="utf-8")
    win.load_document(DATA / "orca611" / "ch2o_tddft.out", show_error_dialog=False)
    assert p.states_row.isHidden()


# ------------------------------------------------------------------ why a run failed
@pytest.mark.parametrize("ver", VERSIONS)
@pytest.mark.parametrize("name", sorted(FAILURES))
def test_failures_are_explained_with_a_way_out(ver, name, lang):
    from orcanvas.gui.strings_extra import error_hint, translate_error

    code, detail = FAILURES[name]
    r = parse_orca_output(DATA / ver / "failures" / f"{name}.out")
    assert not r.terminated_normally and r.errors[0].code == code and detail in r.errors[0].detail
    for language in ("zh_CN", "en"):
        lang(language)
        text, hint = translate_error(code, r.errors[0].detail), error_hint(code)
        assert text and hint and "{" not in text + hint and not text.startswith("err.")
        assert detail in text or code in ("not_enough_memory", "scf_not_converged")
        assert any("\u4e00" <= ch <= "\u9fff" for ch in hint) == (language == "zh_CN")


def test_the_banner_says_what_to_do(qtbot):
    from orcanvas.gui.strings_extra import error_hint

    win = _win(qtbot)
    win.load_document(DATA / "orca611" / "failures" / "noend.out", show_error_dialog=False)
    banner = win.info_panel.abnormal_banner
    assert not banner.isHidden() and "%scf" in banner.text() and error_hint("missing_end") in banner.text()


# ------------------------------------------------------------------ results not shown yet
@pytest.mark.parametrize("ver", VERSIONS)
@pytest.mark.parametrize("name, keys", [("epr3", {"epr_g", "epr_a"}),
                                        ("o2zfs", {"zfs"}), ("led", {"led"})])
def test_results_not_shown_yet_are_named(ver, name, keys):
    doc = load_file(DATA / ver / "unread" / f"{name}.out")
    assert keys <= set(doc.result.unread)
    assert any(n.code == "unread_results" for n in doc.notes)


def test_unread_results_on_the_info_page(qtbot, lang):
    lang("zh_CN")
    win = _win(qtbot)
    win.load_document(DATA / "orca611" / "unread" / "epr3.out", show_error_dialog=False)
    assert "EPR g 张量" in win.info_panel.summary_plain_text
    win.load_document(DATA / "orca611" / "h2o_optfreq.out", show_error_dialog=False)
    assert "还不能显示" not in win.info_panel.summary_plain_text
    assert parse_orca_output(DATA / "orca611" / "h2o_optfreq.out").unread == []


@pytest.mark.parametrize("ver", VERSIONS)
def test_chelpg_and_mbis_charges(ver, qtbot):
    path = DATA / ver / "unread" / "chelpg.out"
    res = parse_orca_output(path)
    assert res.chelpg_charges.tolist() == [0.377834, -0.379675, 0.000951, 0.000891]
    assert res.mbis_charges.tolist() == [0.364501, -0.392033, 0.013767, 0.013767] and res.mbis_spins is None
    assert res.unread == []
    win = _win(qtbot)
    win.load_document(path, show_error_dialog=False)
    win.color_actions["chelpg"].trigger()
    assert win.viewer.color_values.tolist() == res.chelpg_charges.tolist()
    table = win.info_panel.atom_table
    heads = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    col = next(c for c, h in enumerate(heads) if "MBIS" in h)
    assert table.item(1, col).text() == "-0.3920"


# ------------------------------------------------------------------ command line
def _cli(capsysbinary, *argv):
    from orcanvas.cli import main

    code = main([str(a) for a in argv])
    return code, json.loads(capsysbinary.readouterr().out.decode("utf-8"))


def test_cli_step_and_states(capsysbinary, tmp_path):
    steps, states = DATA / "orca611" / "steps", DATA / "orca611" / "states"
    _c, res = _cli(capsysbinary, "info", steps / "newjob.out")
    assert res["data"]["step"] == 2 and [s["charge"] for s in res["data"]["steps"]] == [0, 1]
    _c, res = _cli(capsysbinary, "info", steps / "newjob.out", "--step", "1")
    assert res["data"]["charge"] == 0 and res["data"]["gibbs_eh"] == pytest.approx(-74.95926275)
    code, res = _cli(capsysbinary, "info", steps / "newjob.out", "--step", "3")
    assert code == 1 and res["error"]["code"] == "bad_step"
    code, res = _cli(capsysbinary, "info", DATA / "orca611" / "h2o_optfreq.out", "--step", "2")
    assert code == 1 and res["error"]["code"] == "bad_step"
    # the frequencies are in calculation 1; energy and correction both from there
    _c, res = _cli(capsysbinary, "thermo", steps / "newjob.out")
    rec = res["data"]["results"][0]["recomputed"]
    assert rec["e_el_eh"] == pytest.approx(-74.96590119) and any("calculation 1 of 2" in n for n in res["notes"])
    _c, res = _cli(capsysbinary, "energies", steps / "optfreq_sp.out")
    row = res["data"]["rows"][0]
    assert (row["step"], row["thermo_from_step"], row["thermo_from_method"]) == (2, 1, "HF STO-3G")
    _c, res = _cli(capsysbinary, "info", states / "casscf.out")
    assert res["data"]["homo_number"] is None and [o["number"] for o in res["data"]["partly_occupied"]] == [5, 6, 7, 8, 9]
    assert res["data"]["state_sets"] == {"casscf": 1, "nevpt2": 1}
    code, res = _cli(capsysbinary, "cube", states / "casscf.out", "--what", "homo", "--out", tmp_path / "x.cube")
    assert code == 1 and "partly occupied" in res["error"]["message"]
    _c, res = _cli(capsysbinary, "spectrum", states / "soc.out", "--kind", "uvvis", "--states", "soc")
    assert len(res["data"]["sticks"]) == 16 and res["data"]["spin_orbit_coupling"] is True
    _c, res = _cli(capsysbinary, "data", states / "soc.out", "excited_states")
    assert len(res["data"]["excited_states"]) == 8 and any("soc" in n for n in res["notes"])
    code, res = _cli(capsysbinary, "data", states / "soc.out", "excited_states", "--states", "nevpt2")
    assert code == 1 and res["error"]["code"] == "no_state_set"
    _c, res = _cli(capsysbinary, "info", DATA / "orca611" / "unread" / "led.out")
    assert res["data"]["not_read"] == ["led"]
