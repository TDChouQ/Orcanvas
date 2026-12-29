"""The reaction project dialog, the SI export and what they write."""

from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox

from orcanvas.analysis import reaction as rx
from orcanvas.gui import strings_reaction
from orcanvas.gui.dialogs.export_si import ExportSIDialog
from orcanvas.gui.dialogs.reaction import ReactionDialog, issue_text
from orcanvas.gui.i18n import get_language, set_language
from orcanvas.report import si

ROOT = Path(__file__).resolve().parents[1]
TUTORIAL = ROOT / "examples" / "14_tutorial_vinyl_alcohol"
DATA = ROOT / "tests" / "data" / "orca611"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@pytest.fixture(autouse=True)
def discard_changes(monkeypatch):
    """The windows are closed at the end of a test: never wait for an answer about unsaved changes."""
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)


@pytest.fixture
def dlg(qtbot):
    d = ReactionDialog()
    qtbot.addWidget(d)
    d.show()
    return d


@pytest.fixture
def hcn(dlg):
    dlg.add_paths([DATA / f"{n}.out" for n in ("hcn_optfreq", "hcn_optts_freq", "hnc_optfreq")])
    return dlg


def names(d):
    return [s.name for s in d.reaction.states]


def test_every_check_has_a_chinese_text():
    assert set(strings_reaction.ISSUE_ZH) == set(rx.ISSUE_EN)
    for code, zh in strings_reaction.ISSUE_ZH.items():
        assert set(re.findall(r"{(\w+)}", zh)) == set(re.findall(r"{(\w+)}", rx.ISSUE_EN[code])), code


def test_table_follows_the_project(hcn):
    assert names(hcn) == ["hcn_optfreq", "hcn_optts_freq", "hnc"]
    top = hcn.tree.topLevelItem(1)
    rel = hcn.evaluation.relative()
    assert top.text(1) == f"{rel[1]:+.2f}" and top.text(3).startswith("-") and "hcn_optts_freq.out" in top.text(5)
    assert not hcn.list_issues.count()
    assert hcn.add_paths([DATA / "hnc_optfreq.out"]) == 0
    hcn.combo_unit.setCurrentText("kJ/mol")
    assert hcn.tree.topLevelItem(1).text(1) == f"{rel[1] * 4.184:+.2f}"
    hcn.select(2)
    hcn.set_reference()
    assert hcn.reaction.reference == 2 and hcn.tree.topLevelItem(2).text(1) == "0.00"
    hcn.move_state(-1)
    assert names(hcn) == ["hcn_optfreq", "hnc", "hcn_optts_freq"] and hcn.reaction.reference == 1


def test_rows_are_selected_while_ctrl_is_held(qtbot, hcn):
    """Qt toggles or keeps the selection when it still sees Ctrl (after Ctrl+click and Combine, say)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    hcn.show()
    ctrl = Qt.KeyboardModifier.ControlModifier
    QTest.keyPress(hcn.windowHandle(), Qt.Key.Key_Control, ctrl)
    try:
        assert QApplication.keyboardModifiers() & ctrl
        for i in (2, 0, 1, 1):
            hcn.select(i)
            assert hcn.selected_states() == [i]
    finally:
        QTest.keyRelease(hcn.windowHandle(), Qt.Key.Key_Control)


def test_editing_a_state(hcn):
    hcn.select(1)
    hcn.ed_state.setText("TS")
    hcn.ed_state.editingFinished.emit()
    state = hcn.reaction.states[1]
    assert hcn.current()[0] is state
    hcn.combo_kind.setCurrentIndex(hcn.combo_kind.findData("min"))
    hcn.combo_kind.activated.emit(0)
    assert state.species[0].kind == "min" and hcn.list_issues.count() == 1
    assert hcn.tree.topLevelItem(1).text(0).startswith("⚠")
    hcn.select(0)
    hcn.list_issues.setCurrentRow(0)                  # a click on the issue goes to the species
    assert hcn.current()[0] is state
    hcn.ed_route.setText("a")
    hcn.ed_route.editingFinished.emit()
    assert state.route == "a" and "[a]" in hcn.tree.topLevelItem(1).text(0)


def test_combine_add_and_split(hcn):
    hcn.add_paths([DATA / "h2o_optfreq.out"])
    assert "unbalanced" in {i.code for i in hcn.evaluation.issues}
    water = hcn.reaction.states[3].species[0]
    hcn.tree.clearSelection()
    for i in (2, 3):
        hcn.tree.topLevelItem(i).setSelected(True)
    hcn.combine()
    assert names(hcn) == ["hcn_optfreq", "hcn_optts_freq", "hnc + h2o"]
    for i in (0, 1):
        hcn.select(i)
        hcn.add_species(water)
    # the water was computed with another method: that is what is left to report
    assert {i.code for i in hcn.evaluation.issues} == {"mixed_energy_level", "mixed_freq_level"}
    assert None not in hcn.evaluation.relative() and hcn.tree.topLevelItem(0).childCount() == 2
    hcn.select(2)
    hcn.split_state()
    assert names(hcn)[2:] == ["hnc", "h2o"]
    hcn.select(0, 1)
    hcn.remove_selected()                             # only the water of the first state
    assert len(hcn.reaction.states[0].species) == 1 and len(hcn.reaction.states) == 4


def test_files_of_a_species(hcn, monkeypatch):
    hcn.select(0)
    hcn.choose_file("sp", str(TUTORIAL / "acetaldehyde_sp.out"))
    assert "other_molecule" in {i.code for i in hcn.evaluation.issues}
    hcn.clear_file("sp")
    assert hcn.evaluation.issues == []


def test_save_reopen_and_find_moved_files(hcn, qtbot, tmp_path, monkeypatch):
    work = tmp_path / "a"
    work.mkdir()
    for s in hcn.reaction.all_species():
        s.freq = Path(shutil.copy(s.freq, work))
    hcn.refresh()
    hcn.ed_title.setText("HCN")
    hcn.ed_title.textEdited.emit("HCN")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "hcn"), ""))
    assert hcn.save() and hcn.path == tmp_path / "hcn.orcrxn" and not hcn._dirty
    table = [hcn.tree.topLevelItem(i).text(1) for i in range(3)]
    again = ReactionDialog()
    qtbot.addWidget(again)
    assert again.open_project(tmp_path / "hcn.orcrxn")
    assert [again.tree.topLevelItem(i).text(1) for i in range(3)] == table and again.ed_title.text() == "HCN"
    assert again.evaluation.series() == hcn.evaluation.series()
    shutil.move(work, tmp_path / "b")
    again.open_project(tmp_path / "hcn.orcrxn")
    assert again.btn_relocate.isVisibleTo(again) and again.list_issues.count()
    assert again.relocate(tmp_path / "b") == 3
    assert [again.tree.topLevelItem(i).text(1) for i in range(3)] == table
    assert not again.btn_relocate.isVisibleTo(again)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Cancel)
    again.show()
    again.close()
    assert again.isVisible()                          # found files are a change; Cancel keeps the window
    again._dirty = False


def test_bad_project_file_is_explained(dlg, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: seen.append(a[2]))
    p = tmp_path / "x.orcrxn"
    p.write_text("{", encoding="utf-8")
    assert not dlg.open_project(p) and "x.orcrxn" in seen[0]


def test_main_window_opens_a_project(qtbot, tmp_path):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    r, _ = rx.from_files([DATA / "hcn_optfreq.out", DATA / "hnc_optfreq.out"])
    path = rx.save(r, tmp_path / "p.orcrxn")
    win = MainWindow(settings=Settings(language="en"), settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    win.open_file_async(path)
    assert win._reaction.isVisible() and names(win._reaction) == ["hcn", "hnc"]
    win._reaction.close()


def test_diagram_window_keeps_routes(hcn, qtbot):
    ts = hcn.reaction.states[1]
    ts.route = "one"
    hcn.reaction.states.insert(2, rx.State("TS2", ts.species, "two"))
    hcn.refresh()
    d = hcn.open_diagram()
    qtbot.addWidget(d)
    got = [(s.name, [(lv.label, lv.position) for lv in s.levels]) for s in d.series()]
    assert got == [("one", [("hcn_optfreq", 0), ("hcn_optts_freq", 1), ("hnc", 2)]),
                   ("two", [("hcn_optfreq", 0), ("TS2", 1), ("hnc", 2)])]


def test_issue_texts_in_both_languages(hcn):
    hcn.reaction.states[1].species[0].kind = "min"
    hcn.refresh()
    issue, lang = hcn.evaluation.issues[0], get_language()
    try:
        set_language("zh_CN")
        assert "虚频" in issue_text(issue)
        set_language("en")
        assert "imaginary" in issue_text(issue)
    finally:
        set_language(lang)


# ---------------------------------------------------------------------- supporting information
def printed_coordinates(out: Path) -> list[tuple[str, float, float, float]]:
    """The last coordinate block of an output, read independently of the program's parser."""
    text = out.read_text(encoding="utf-8", errors="replace")
    block = text.rsplit("CARTESIAN COORDINATES (ANGSTROEM)", 1)[1].splitlines()[2:]
    rows = []
    for line in block:
        p = line.split()
        if len(p) != 4:
            break
        rows.append((p[0], *map(float, p[1:])))
    return rows


def printed_energy(out: Path) -> float:
    text = out.read_text(encoding="utf-8", errors="replace")
    return float(re.findall(r"FINAL SINGLE POINT ENERGY\s+(\S+)", text)[-1])


def docx_paragraphs(path: Path) -> list[str]:
    root = ElementTree.fromstring(zipfile.ZipFile(path).read("word/document.xml"))
    return ["".join(t.text or "" for t in p.iter(f"{W}t")) for p in root.iter(f"{W}p")]


@pytest.fixture
def tutorial():
    r, _ = rx.from_files(sorted(TUTORIAL.glob("*.out")))
    r.title = "Vinyl alcohol"
    return rx.evaluate(r)


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_word_si_has_the_numbers_of_the_outputs(tutorial, tmp_path, lang):
    path = si.write_docx(tmp_path / "si.docx", tutorial, si.SIOptions(lang=lang))
    text = docx_paragraphs(path)
    for s in tutorial.reaction.all_species():
        at = text.index(s.name, text.index("Cartesian coordinates" if lang == "en" else "笛卡尔坐标"))
        assert text[at + 1].startswith(f"E = {printed_energy(s.sp):.8f}".replace("-", "−"))
        assert text[at + 2] == "0 1"
        got = [(a, *map(float, xyz)) for a, *xyz in (x.split() for x in text[at + 3:at + 10])]
        assert got == printed_coordinates(s.freq)
    core = zipfile.ZipFile(path).read("docProps/core.xml").decode()
    assert "<dc:creator></dc:creator>" in core or "<dc:creator/>" in core
    rel = tutorial.relative("g")
    assert [f"{rel[1]:.1f}", f"{rel[2]:.1f}"] == ["13.9", "12.8"] and "13.9" in text and "12.8" in text


def test_xyz_and_excel_have_the_numbers_of_the_outputs(tutorial, tmp_path):
    lines = si.write_xyz(tmp_path / "si.xyz", tutorial).read_text(encoding="utf-8").splitlines()
    for k, s in enumerate(tutorial.reaction.all_species()):
        block = lines[9 * k:9 * k + 9]
        assert block[0] == "7" and f"E={printed_energy(s.sp):.8f} Eh" in block[1] and s.name in block[1]
        assert [(a, *map(float, x)) for a, *x in (b.split() for b in block[2:])] == printed_coordinates(s.freq)
    z = zipfile.ZipFile(si.write_xlsx(tmp_path / "si.xlsx", tutorial))
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

    def sheet(n):
        root = ElementTree.fromstring(z.read(f"xl/worksheets/sheet{n}.xml"))
        return [[(c.findtext(f"{ns}v") or "".join(t.text or "" for t in c.iter(f"{ns}t"))) for c in row]
                for row in root.iter(f"{ns}row")]

    energies = {r[0]: r for r in sheet(2)[1:]}
    coords = sheet(4)[1:]
    for s in tutorial.reaction.all_species():
        assert float(energies[s.name][4]) == pytest.approx(printed_energy(s.sp), abs=1e-9)
        mine = [(r[2], *map(float, r[3:6])) for r in coords if r[0] == s.name]
        assert mine == printed_coordinates(s.freq)
    assert sheet(5)[1][-1] == "No problems found"


def test_export_dialog(hcn, qtbot, tmp_path, monkeypatch):
    d = ExportSIDialog(hcn.reaction, hcn.evaluation, hcn, start=tmp_path / "hcn.orcrxn")
    qtbot.addWidget(d)
    d.checks["xlsx"].setChecked(False)
    qtbot.mouseClick(d.btn_export, Qt.MouseButton.LeftButton)
    assert [p.name for p in d.written] == ["hcn_SI.docx", "hcn_SI.xyz"] and all(p.is_file() for p in d.written)
    d2 = ExportSIDialog(hcn.reaction, hcn.evaluation, hcn, start=tmp_path / "hcn.orcrxn")
    qtbot.addWidget(d2)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    d2.export()
    assert not d2.written                             # existing files are not replaced without asking
