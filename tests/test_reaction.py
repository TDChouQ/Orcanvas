"""analysis/reaction.py: outputs of a mechanism as a project, its energies and its checks."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from orcanvas.analysis import reaction as rx
from orcanvas.analysis.energy_table import EH_TO, read_row
from orcanvas.analysis.reaction import Reaction, Species, State

ROOT = Path(__file__).resolve().parents[1]
TUTORIAL = ROOT / "examples" / "14_tutorial_vinyl_alcohol"
DATA = ROOT / "tests" / "data" / "orca611"
KCAL = EH_TO["kcal/mol"]
HCN = [DATA / f"{n}.out" for n in ("hcn_optfreq", "hcn_optts_freq", "hnc_optfreq")]


def codes(reaction, **kw):
    return {i.code for i in rx.evaluate(reaction, **kw).issues}


def hcn():
    return rx.from_files(HCN)[0]


def altered(tmp_path, source: Path, *changes, name="") -> Path:
    """A copy of a real output with one thing made wrong."""
    text = source.read_text(encoding="utf-8", errors="replace")
    for old, new in changes:
        assert old in text, old
        text = text.replace(old, new)
    out = tmp_path / (name or source.name)
    out.write_text(text, encoding="utf-8")
    return out


# ---------------------------------------------------------------------- grouping
def test_single_points_find_their_frequency_run():
    reaction, skipped = rx.from_files(sorted(TUTORIAL.glob("*.out")))
    assert not skipped
    assert [(s.name, s.kind, s.freq.name, s.sp.name) for s in reaction.all_species()] == [
        (n, "min", f"{n}.out", f"{n}_sp.out") for n in ("acetaldehyde", "vinyl_alcohol_anti", "vinyl_alcohol_syn")]


def test_transition_state_goes_between_the_minima():
    reaction = hcn()
    assert [(st.name, st.is_ts) for st in reaction.states] == [
        ("hcn_optfreq", False), ("hcn_optts_freq", True), ("hnc", False)]


def test_paths_are_not_species():
    reaction, skipped = rx.from_files(sorted((ROOT / "examples" / "06_hcn_isomerisation").glob("*.out")))
    assert {(s.path.name, s.reason) for s in skipped} == {("hcn_irc.out", "path_job"), ("hcn_irc_fwd.out", "path_job")}


def test_second_level_is_reported_not_mixed(tmp_path):
    other = shutil.copy(TUTORIAL / "acetaldehyde.out", tmp_path / "again.out")
    reaction, skipped = rx.from_files([*sorted(TUTORIAL.glob("*.out")), other])
    # a second frequency run of the same molecule is a species of its own, never dropped
    assert "again" in [s.name for s in reaction.all_species()]
    assert not skipped


@pytest.mark.parametrize("name, short", [
    ("ts1_optts_freq.out", "ts1"), ("INT2-opt-freq.out", "INT2"), ("a_sp.out", "a"), ("freq.out", "freq"),
    ("product.log", "product"), ("co2_optfreq.out", "co2")])
def test_species_name(name, short):
    assert rx.species_name(Path(name)) == short


# ---------------------------------------------------------------------- energies
def test_energies_are_single_point_plus_correction():
    reaction, _ = rx.from_files(sorted(TUTORIAL.glob("*.out")))
    ev = rx.evaluate(reaction)
    f, s = read_row(TUTORIAL / "acetaldehyde.out"), read_row(TUTORIAL / "acetaldehyde_sp.out")
    assert ev.states[0].value("e") == s.e
    assert ev.states[0].value("g") == pytest.approx(s.e + f.g - f.e, abs=1e-9)
    assert ev.states[0].value("h") == pytest.approx(s.e + f.h - f.e, abs=1e-9)
    assert ev.states[0].value("e_zpe") == pytest.approx(s.e + f.zpe, abs=1e-9)
    # the numbers of the first tutorial
    assert ev.relative("g") == pytest.approx([0.0, 13.92, 12.76], abs=0.005)
    assert ev.relative("g", "kJ/mol")[1] == pytest.approx(13.9187 * 4.184, abs=1e-3)
    assert ev.issues == []


def test_stoichiometry_and_reference():
    water = Species("H2O", count=2, freq=DATA / "h2o_optfreq.out")
    r = Reaction(states=[State("a", [Species("w", freq=DATA / "h2o_optfreq.out"),
                                     Species("w", freq=DATA / "h2o_optfreq.out")]), State("b", [water])])
    ev = rx.evaluate(r)
    assert ev.states[1].value("e") == pytest.approx(2 * read_row(DATA / "h2o_optfreq.out").e)
    assert ev.relative("g") == pytest.approx([0, 0], abs=1e-9)
    assert ev.states[1].atoms() == {"O": 2, "H": 4}
    r = hcn()
    r.reference = 2
    assert rx.evaluate(r).relative()[2] == 0.0


def test_a_missing_single_point_is_not_replaced_by_the_lower_level(tmp_path):
    r, _ = rx.from_files(sorted(TUTORIAL.glob("*.out")))
    r.states[1].species[0].sp = tmp_path / "gone.out"
    ev = rx.evaluate(r)
    assert ev.relative()[1] is None and "file_missing" in {i.code for i in ev.issues}
    assert rx.missing_files(r) == [tmp_path / "gone.out"]


def test_routes_share_the_common_states():
    states = [State("R"), State("TSa", route="a"), State("TSb1", route="b"), State("I", route="b"),
              State("TSb2", route="b"), State("P")]
    assert rx.positions(states) == [0, 1, 1, 2, 3, 4]
    r = hcn()
    ts = r.states[1]
    r.states[1:2] = [State("TS1", ts.species, "one"), State("TS2", ts.species, "two")]
    series = rx.evaluate(r).series()
    assert [(s.name, [lv.label for lv in s.levels], [lv.position for lv in s.levels]) for s in series] == [
        ("one", ["hcn_optfreq", "TS1", "hnc"], [0, 1, 2]), ("two", ["hcn_optfreq", "TS2", "hnc"], [0, 1, 2])]


def test_other_temperature():
    from orcanvas.analysis.thermo import ThermoOptions

    r = hcn()
    before = rx.evaluate(r).relative("g")
    r.thermo = ThermoOptions(temperature=500.0)
    ev = rx.evaluate(r)
    assert ev.relative("g") != before
    assert not {i.code for i in ev.issues} & {"mixed_temperature", "mixed_pressure"}
    r.thermo = None
    assert rx.evaluate(r).relative("g") == before


# ---------------------------------------------------------------------- checks
def test_correct_examples_have_no_issues():
    assert rx.evaluate(hcn()).issues == []


def test_wrong_kind():
    r = hcn()
    r.states[1].species[0].kind, r.states[0].species[0].kind = "min", "ts"
    assert {"min_imag", "ts_no_imag"} <= codes(r)


def test_saddle_point_given_as_a_minimum():
    r, _ = rx.from_files([DATA / "nh3_planar_freq.out"])
    assert r.states[0].is_ts                        # frequencies only, one imaginary mode: taken as a TS
    r.states[0].species[0].kind = "min"
    issue = next(i for i in rx.evaluate(r).issues if i.code == "min_imag")
    assert issue.values["n"] == 1 and issue.state == 0 and issue.level == "error"


def test_unbalanced_and_charge():
    r = hcn()
    r.states[2].species.append(Species("water", freq=DATA / "h2o_optfreq.out"))
    issue = next(i for i in rx.evaluate(r).issues if i.code == "unbalanced")
    assert issue.state == 2 and issue.values["diff"] == "+H2O"
    ev = rx.evaluate(r)                              # no number that is not a reaction energy, in the diagram either
    assert ev.relative()[2] is None and ev.states[2].value("g") is not None
    assert [lv.label for lv in ev.series()[0].levels] == ["hcn_optfreq", "hcn_optts_freq"]
    r.states[2].species.clear()
    assert "no_files" in codes(r)


def test_mixed_methods_and_solvent(tmp_path):
    r, _ = rx.from_files(sorted(TUTORIAL.glob("*.out")))
    r.states[1].species[0].sp = None                 # its energy is now that of the r2SCAN-3c run
    assert codes(r) == {"mixed_energy_level"}
    r, _ = rx.from_files([DATA / "h2o_optfreq.out", DATA / "h2o_cpcm_hirsh.out"])
    assert "mixed_solvent" in codes(Reaction(states=[State("a", [Species("a", freq=DATA / "h2o_optfreq.out")]),
                                                     State("b", [Species("b", sp=DATA / "h2o_cpcm_hirsh.out")])]))


def test_mixed_temperature(tmp_path):
    r = hcn()
    text = r.states[2].species[0].freq.read_text(encoding="utf-8", errors="replace")
    line = next(x for x in text.splitlines() if x.startswith("Temperature  "))
    r.states[2].species[0].freq = altered(tmp_path, r.states[2].species[0].freq,
                                          (line, line.replace("298.15", "373.15")))
    assert "mixed_temperature" in codes(r)


def test_single_point_on_another_structure():
    r, _ = rx.from_files(sorted(TUTORIAL.glob("*.out")))
    a, b = r.states[1].species[0], r.states[2].species[0]
    a.sp, b.sp = b.sp, a.sp                          # syn and anti mixed up: same atoms, other structure
    found = [i for i in rx.evaluate(r).issues if i.code == "other_structure"]
    assert [i.state for i in found] == [1, 2] and all(i.level == "error" for i in found)
    a.sp = TUTORIAL / "acetaldehyde_sp.out"
    assert {"same_file", "other_structure"} <= codes(r)
    a.sp = HCN[0]
    assert "other_molecule" in codes(r)


def test_failed_calculations(tmp_path):
    cut = tmp_path / "cut.out"
    cut.write_text((DATA / "hnc_optfreq.out").read_text(encoding="utf-8", errors="replace")
                   .replace("****ORCA TERMINATED NORMALLY****", ""), encoding="utf-8")
    assert "not_terminated" in codes(Reaction(states=[State("a", [Species("a", freq=cut)])]))
    junk = tmp_path / "junk.out"
    junk.write_text("nothing", encoding="utf-8")
    found = rx.evaluate(Reaction(states=[State("a", [Species("a", freq=junk)])])).issues
    assert found and found[0].level == "error"
    assert rx.from_files([junk])[1][0].reason == "unreadable"
    assert "not_terminated" in codes(Reaction(states=[State("a", [Species("a", sp=DATA / "h2o_scf_fail.out")])]))


def test_no_frequencies():
    r = Reaction(states=[State("a", [Species("a", sp=TUTORIAL / "acetaldehyde_sp.out")])])
    ev = rx.evaluate(r)
    assert {i.code for i in ev.issues} == {"no_freq"} and ev.states[0].value("g") is None


def test_transition_state_below_a_neighbour():
    r = hcn()
    r.states[0], r.states[1] = r.states[1], r.states[0]
    r.states[0].species[0].kind, r.states[1].species[0].kind = "min", "ts"
    issue = next(i for i in rx.evaluate(r).issues if i.code == "ts_below")
    assert issue.state == 1 and issue.values["neighbour"] == "hcn_optts_freq"


def test_every_issue_has_a_text():
    used = set()
    source = Path(rx.__file__).read_text(encoding="utf-8")
    for code in rx.ISSUE_EN:
        assert source.count(f'"{code}"') >= 2, code
        used.add(code)
    assert len(used) == len(rx.ISSUE_EN)


# ---------------------------------------------------------------------- project file
def test_save_and_load_give_the_same_energies(tmp_path):
    work = tmp_path / "work"
    shutil.copytree(TUTORIAL, work / "calc")
    r, _ = rx.from_files(sorted((work / "calc").glob("*.out")))
    r.title, r.note, r.unit, r.quantity, r.reference = "乙烯醇", "note", "kJ/mol", "h", 1
    r.states[0].route, r.states[2].species[0].count = "a", 2
    path = rx.save(r, work / "mechanism.orcrxn")
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["states"][0]["species"][0]["freq"] == "calc/acetaldehyde.out"
    again = rx.load(path)
    assert again == r
    assert rx.evaluate(again).relative() == rx.evaluate(r).relative()
    # the folder moved as a whole: nothing to do
    moved = Path(shutil.move(work, tmp_path / "elsewhere"))
    assert rx.missing_files(rx.load(moved / "mechanism.orcrxn")) == []


def test_relocate_moved_files(tmp_path):
    shutil.copytree(TUTORIAL, tmp_path / "old")
    r, _ = rx.from_files(sorted((tmp_path / "old").glob("*.out")))
    path = rx.save(r, tmp_path / "p.orcrxn")
    before = rx.evaluate(r).relative()
    shutil.move(tmp_path / "old", tmp_path / "new" / "deep")
    # another file of the same name, of another size, must not be taken
    (tmp_path / "new" / "acetaldehyde.out").write_text("something else", encoding="utf-8")
    r = rx.load(path)
    assert len(rx.missing_files(r)) == 6 and rx.evaluate(r).relative() == [None] * 3
    assert rx.relocate(r, tmp_path / "new") == 6
    assert rx.missing_files(r) == [] and rx.evaluate(r).relative() == before


def test_changed_file_is_reported(tmp_path):
    for f in TUTORIAL.glob("*.out"):
        shutil.copy(f, tmp_path)
    r, _ = rx.from_files(sorted(tmp_path.glob("*.out")))
    path = rx.save(r, tmp_path / "p.orcrxn")
    shutil.copy(tmp_path / "vinyl_alcohol_syn.out", tmp_path / "acetaldehyde.out")
    assert "file_changed" in codes(rx.load(path))


@pytest.mark.parametrize("text, code", [
    ("no json", "not_json"), ("[]", "not_a_reaction"), ("{}", "not_a_reaction"),
    ('{"orcanvas_reaction": 99}', "newer"), ('{"orcanvas_reaction": 1, "states": [3]}', "not_a_reaction")])
def test_bad_project_files(tmp_path, text, code):
    p = tmp_path / "x.orcrxn"
    p.write_text(text, encoding="utf-8")
    with pytest.raises(rx.ReactionFileError) as err:
        rx.load(p)
    assert err.value.code == code


# ---------------------------------------------------------------------- command line
def cli(capsys, *args):
    from orcanvas.cli import main

    code = main([str(a) for a in args])
    return code, json.loads(capsys.readouterr().out)


def test_command_line(capsys, tmp_path):
    code, out = cli(capsys, "reaction", TUTORIAL, "--state", "enol=vinyl_alcohol_syn", "--state",
                    "aldehyde@a=acetaldehyde", "--save", tmp_path / "p", "--si", tmp_path / "si.docx",
                    "--diagram", tmp_path / "d.png", "--title", "T")
    assert code == 0 and out["data"]["checks_passed"] and out["data"]["issues"] == []
    states = out["data"]["states"]
    assert [s["name"] for s in states] == ["enol", "aldehyde"] and states[1]["route"] == "a"
    assert states[1]["delta_g_kcal_per_mol"] == pytest.approx(-12.757, abs=1e-3)
    assert [Path(f).name for f in out["data"]["files"]] == ["p.orcrxn", "d.png", "si.docx", "si.xlsx", "si.xyz"]
    assert all(Path(f).stat().st_size > 500 for f in out["data"]["files"])
    code, again = cli(capsys, "reaction", tmp_path / "p.orcrxn", "--reference", "aldehyde", "--unit", "kJ/mol")
    assert again["data"]["title"] == "T"
    assert again["data"]["states"][0]["delta_g_kj_per_mol"] == pytest.approx(12.757 * 4.184, abs=5e-3)
    code, out = cli(capsys, "reaction", tmp_path / "p.orcrxn", "--save", tmp_path / "p.orcrxn")
    assert code == 1 and out["error"]["code"] == "file_exists"
    code, out = cli(capsys, "reaction", TUTORIAL, "--state", "x=nothing")
    assert code == 1 and out["error"]["code"] == "no_species"
    code, out = cli(capsys, "reaction", TUTORIAL, "--state", "x")
    assert code == 2


def test_command_line_reports_the_checks(capsys):
    code, out = cli(capsys, "reaction", *HCN, DATA / "h2o_optfreq.out")
    assert code == 0 and not out["data"]["checks_passed"]
    assert {"unbalanced", "mixed_energy_level"} <= {i["code"] for i in out["data"]["issues"]}
    assert out["data"]["states"][3]["delta_g_kcal_per_mol"] is None


def test_command_line_restart(capsys, tmp_path):
    shutil.copy(DATA / "nh3_planar_freq.out", tmp_path)
    code, out = cli(capsys, "restart", tmp_path / "nh3_planar_freq.out", "--displace", "--task", "opt_freq")
    assert code == 0 and out["data"]["displaced_along"] == 6 and out["data"]["reason"] == "imaginary"
    assert Path(out["data"]["files"][0]).name == "nh3_planar_freq_restart.inp"
    assert "Opt Freq" in Path(out["data"]["files"][0]).read_text(encoding="utf-8")
    code, out = cli(capsys, "restart", tmp_path / "nh3_planar_freq.out", "--orbitals")
    assert code == 1 and out["error"]["code"] == "no_orbitals"
