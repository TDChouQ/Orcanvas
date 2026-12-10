"""Tests for ORCA 6/7 version-difference warnings (Task C3)."""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtWidgets import QMessageBox

from orcanvas.core.molecule import Molecule
from orcanvas.gui.dialogs.job_setup import JobSetupDialog, manual_text_issues
from orcanvas.gui.i18n import TRANSLATIONS, get_language, set_language, tr
from orcanvas.gui.main_window import MainWindow
from orcanvas.gui.panels.jobs import JobsPanel
from orcanvas.gui.tray import AppTray
from orcanvas.inputgen.builder import JobSpec, validate
from orcanvas.inputgen.from_input import spec_from_input_text
from orcanvas.runtime.jobs import Job, output_program_version
from orcanvas.runtime.orca_installs import OrcaInstall
from orcanvas.runtime.settings import Settings
from orcanvas.runtime.tools import ToolConfig

ORCA7_H2O_OUT = Path(__file__).parent / "data" / "orca700" / "h2o_optfreq.out"

WATER = Molecule(
    ["O", "H", "H"],
    np.array([[0.0, 0.0, 0.1173], [0.0, 0.7572, -0.4692], [0.0, -0.7572, -0.4692]]),
)


@pytest.fixture(autouse=True)
def _restore_language():
    prev = get_language()
    yield
    set_language(prev)


# ------------------------------------------------------------------ builder.validate()
def test_validate_p86_warning_depends_on_target_and_method():
    # BP86 + target 7 -> warning present
    issues_7 = validate(JobSpec(task="sp", method="BP86", basis="def2-SVP", orca_version="7.0.0"), WATER)
    p86_7 = [i for i in issues_7 if i.code == "orca7_p86_changed"]
    assert len(p86_7) == 1 and p86_7[0].level == "warning"

    # Case-insensitive and user-typed P86 functionals also trigger on target 7
    for method in ("bp86", "B3P86", "mPWP86", "G96P86", "RI-BP86"):
        issues = validate(JobSpec(task="sp", method=method, basis="def2-SVP", orca_version="7"), WATER)
        assert any(i.level == "warning" and i.code == "orca7_p86_changed" for i in issues), method

    # User-typed BP86 in extra_keywords also triggers on target 7
    issues_extra = validate(JobSpec(task="sp", method="", extra_keywords="bp86", orca_version="7"), WATER)
    assert any(i.level == "warning" and i.code == "orca7_p86_changed" for i in issues_extra)

    # BP86 + target 6 -> absent
    issues_6 = validate(JobSpec(task="sp", method="BP86", basis="def2-SVP", orca_version="6.1.1"), WATER)
    assert not any(i.code == "orca7_p86_changed" for i in issues_6)

    # PBE0 + target 7 -> absent
    issues_pbe0 = validate(JobSpec(task="sp", method="PBE0", basis="def2-SVP", orca_version="7.0.0"), WATER)
    assert not any(i.code == "orca7_p86_changed" for i in issues_pbe0)


def test_validate_irc_defaults_warning_on_target_7_only():
    issues_7 = validate(JobSpec(task="irc", method="PBE0", basis="def2-SVP", orca_version="7.0.0"), WATER)
    irc_7 = [i for i in issues_7 if i.code == "orca7_irc_defaults"]
    assert len(irc_7) == 1 and irc_7[0].level == "warning"

    issues_6 = validate(JobSpec(task="irc", method="PBE0", basis="def2-SVP", orca_version="6.1.1"), WATER)
    assert not any(i.code == "orca7_irc_defaults" for i in issues_6)


def test_validate_orca7_syntax_on_target_6():
    # Extra keyword SmartSCF on target 6 -> warning listing SmartSCF (not error)
    spec_kw = JobSpec(
        task="sp",
        method="PBE0",
        basis="def2-SVP",
        extra_keywords="SmartSCF",
        orca_version="6.1.1",
    )
    issues_kw = validate(spec_kw, WATER)
    syn = [i for i in issues_kw if i.code == "orca7_syntax_on_orca6"]
    assert len(syn) == 1
    assert syn[0].level == "warning"
    assert "SmartSCF" in syn[0].params["words"]
    assert not any(i.level == "error" for i in issues_kw)

    # Same SmartSCF on target 7 -> no ORCA-7-on-6 warning
    spec_kw7 = JobSpec(
        task="sp",
        method="PBE0",
        basis="def2-SVP",
        extra_keywords="SmartSCF",
        orca_version="7.0.0",
    )
    assert not any(i.code == "orca7_syntax_on_orca6" for i in validate(spec_kw7, WATER))

    # Free % block (%irc Direction down) on target 6 -> warning
    spec_blk = JobSpec(
        task="sp",
        method="PBE0",
        basis="def2-SVP",
        extra_blocks="%irc\n  Direction down\nend",
        orca_version="6",
    )
    syn_blk = [i for i in validate(spec_blk, WATER) if i.code == "orca7_syntax_on_orca6"]
    assert len(syn_blk) == 1 and syn_blk[0].level == "warning"
    assert "Direction down" in syn_blk[0].params["words"]

    # Read-back .inp containing ORCA 7 keyword, validated against target 6 -> warning
    rb = spec_from_input_text("! B3LYP def2-SVP TightPNO/2026\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n")
    rb.spec.orca_version = "6.1.1"
    syn_rb = [i for i in validate(rb.spec, WATER) if i.code == "orca7_syntax_on_orca6"]
    assert len(syn_rb) == 1 and syn_rb[0].level == "warning"
    assert "TightPNO/2026" in syn_rb[0].params["words"]

    # Form-originated use_gpu on target 6 -> error (gpu_needs_orca7), not a duplicate syntax warning
    spec_gpu = JobSpec(task="sp", method="PBE0", basis="def2-SVP", use_gpu=True, orca_version="6")
    issues_gpu = validate(spec_gpu, WATER)
    gpu_errs = [i for i in issues_gpu if i.level == "error" and i.code == "gpu_needs_orca7"]
    assert len(gpu_errs) == 1
    assert not any(i.code == "orca7_syntax_on_orca6" for i in issues_gpu)


def test_manual_text_issues_warns_orca7_syntax_on_target_6():
    inp = "! B3LYP def2-SVP SmartSCF\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n"
    issues_6 = manual_text_issues(inp, orca_version="6.1.1")
    syn = [i for i in issues_6 if i.code == "orca7_syntax_on_orca6"]
    assert len(syn) == 1 and syn[0].level == "warning" and "SmartSCF" in syn[0].params["words"]

    issues_7 = manual_text_issues(inp, orca_version="7.0.0")
    assert not any(i.code == "orca7_syntax_on_orca6" for i in issues_7)


def test_job_setup_dialog_displays_version_warnings(qtbot, tmp_path: Path):
    set_language("en")
    i6 = OrcaInstall(name="ORCA 6", tool=ToolConfig(mode="native", path="/opt/orca6/orca"), version="6.1.1")
    i7 = OrcaInstall(name="ORCA 7", tool=ToolConfig(mode="native", path="/opt/orca7/orca"), version="7.0.0")
    dlg = JobSetupDialog(
        WATER,
        default_dir=tmp_path,
        default_stem="w",
        initial_spec=JobSpec(task="sp", method="BP86", basis="def2-SVP"),
        orca_installs=[i6, i7],
        default_orca=i7.id,
    )
    qtbot.addWidget(dlg)

    assert "P86" in dlg.lbl_issues.text()
    assert dlg.btn_save.isEnabled()

    # Switch to ORCA 6 and type SmartSCF -> P86 warning disappears, ORCA 7 syntax warning appears
    dlg.combo_orca.setCurrentIndex(0)
    assert "P86" not in dlg.lbl_issues.text()
    dlg.edit_extra.setText("SmartSCF")
    assert "SmartSCF" in dlg.lbl_issues.text()
    assert dlg.btn_save.isEnabled()


# ------------------------------------------------------------------ MainWindow.run_input_file()
def test_run_input_file_asks_on_orca7_syntax_with_orca6_install(qtbot, tmp_path: Path, monkeypatch):
    set_language("en")
    i6 = OrcaInstall(name="ORCA 6", tool=ToolConfig(mode="native", path="/opt/orca6/orca"), version="6.1.1")
    i7 = OrcaInstall(name="ORCA 7", tool=ToolConfig(mode="native", path="/opt/orca7/orca"), version="7.0.0")
    i_unk = OrcaInstall(name="ORCA ?", tool=ToolConfig(mode="native", path="/opt/orca/orca"), version="")
    settings = Settings(orca_installs=[i6, i7, i_unk], default_orca=i6.id)
    win = MainWindow(settings=settings, settings_path=tmp_path / "settings.json", restore_state=False)
    qtbot.addWidget(win)

    submitted: list[tuple[str, ToolConfig, dict]] = []

    def fake_submit(path, cfg, **kwargs):
        submitted.append((str(path), cfg, kwargs))
        return object()

    monkeypatch.setattr(win.jobs_panel, "submit", fake_submit)

    inp7 = tmp_path / "dlpno2026.inp"
    inp7.write_text(
        "! DLPNO-CCSD(T) def2-TZVP def2-TZVP/C TightPNO/2026\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n",
        encoding="utf-8",
    )

    asked: list[tuple] = []
    answer = [QMessageBox.StandardButton.No]

    def fake_question(parent, title, text, buttons=None, default_button=None):
        asked.append((title, text, buttons, default_button))
        return answer[0]

    monkeypatch.setattr(QMessageBox, "question", fake_question)

    # ORCA 6.1.1 + TightPNO/2026 + answer No -> asks once (default No), submits nothing
    win.run_input_file(str(inp7), install_id=i6.id)
    assert len(asked) == 1
    assert "TightPNO/2026" in asked[0][1]
    assert "ORCA 6" in asked[0][1] and "6.1.1" in asked[0][1]
    assert asked[0][3] == QMessageBox.StandardButton.No
    assert submitted == []

    # ORCA 6.1.1 + TightPNO/2026 + answer Yes -> asks once, submits with expected_version="6.1.1"
    answer[0] = QMessageBox.StandardButton.Yes
    win.run_input_file(str(inp7), install_id=i6.id)
    assert len(asked) == 2
    assert len(submitted) == 1
    assert submitted[0][1] == i6.tool
    assert submitted[0][2]["expected_version"] == "6.1.1"
    assert submitted[0][2]["install_name"] == "ORCA 6"

    # ORCA 7.0.0 + TightPNO/2026 -> no question, submits directly
    win.run_input_file(str(inp7), install_id=i7.id)
    assert len(asked) == 2
    assert len(submitted) == 2
    assert submitted[1][1] == i7.tool
    assert submitted[1][2]["expected_version"] == "7.0.0"

    # Unknown version install -> no question
    win.run_input_file(str(inp7), install_id=i_unk.id)
    assert len(asked) == 2
    assert len(submitted) == 3

    # Plain ORCA 6 input with 6.1.1 install -> no question
    inp6 = tmp_path / "plain.inp"
    inp6.write_text("! HF STO-3G\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n", encoding="utf-8")
    win.run_input_file(str(inp6), install_id=i6.id)
    assert len(asked) == 2
    assert len(submitted) == 4


# ------------------------------------------------------------------ Post-run version mismatch
def _make_finished_job(tmp_path: Path, stem: str, *, expected_version: str, install_name: str = "ORCA 6") -> Job:
    inp = tmp_path / f"{stem}.inp"
    inp.write_text("! B3LYP def2-SVP Opt Freq\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n", encoding="utf-8")
    shutil.copyfile(ORCA7_H2O_OUT, inp.with_suffix(".out"))
    return Job(
        inp_path=inp,
        cfg=ToolConfig(mode="native", path="/opt/orca6/orca"),
        state="finished",
        expected_version=expected_version,
        install_name=install_name,
    )


def test_output_program_version_reads_orca700_fixture(tmp_path: Path):
    out = tmp_path / "h2o.out"
    shutil.copyfile(ORCA7_H2O_OUT, out)
    assert output_program_version(out) == "7.0.0"
    assert output_program_version(tmp_path / "missing.out") is None


def test_post_run_version_mismatch_notified_once_without_tray(qtbot, tmp_path: Path, monkeypatch):
    set_language("en")
    panel = JobsPanel()
    qtbot.addWidget(panel)
    panel.chk_auto_open.setChecked(False)

    job = _make_finished_job(tmp_path, "mismatch", expected_version="6.1.1", install_name="ORCA 6")
    panel._jobs.insert(0, job)
    panel._rebuild_table()
    panel.table.selectRow(0)

    statuses: list[str] = []
    panel.status_message.connect(statuses.append)
    info_calls: list[tuple[str, str]] = []
    monkeypatch.setattr(QMessageBox, "information", lambda parent, title, text, *a: info_calls.append((title, text)))

    note1 = panel.handle_job_finished(job)
    assert note1 is not None
    assert "7.0.0" in note1 and "6.1.1" in note1 and "ORCA 6" in note1
    assert info_calls == []          # no modal box: it would hold up the panel until closed
    assert len(statuses) == 1 and note1 in statuses[0]
    assert "7.0.0" in panel.table.item(0, 1).text() and "6.1.1" in panel.table.item(0, 1).text()
    assert not panel.lbl_version_note.isHidden()
    assert panel.lbl_version_note.text() == note1

    # Calling the finish handler a second time does not show the notice again
    note2 = panel.handle_job_finished(job)
    assert note2 is None
    assert info_calls == []
    assert len(statuses) == 1


def test_version_note_follows_the_job_that_finished_last(qtbot, tmp_path: Path):
    """Review G: the note under the list stayed for the whole session; it now follows the job that
    finished last (whichever row is selected), the orange row of the old job stays."""
    set_language("en")
    panel = JobsPanel()
    qtbot.addWidget(panel)
    panel.chk_auto_open.setChecked(False)
    wrong = _make_finished_job(tmp_path, "first_wrong", expected_version="6.1.1", install_name="ORCA 6")
    panel._jobs.insert(0, wrong)
    note = panel.handle_job_finished(wrong)
    assert note and panel.lbl_version_note.text() == f"first_wrong.inp: {note}"   # no row selected
    right = _make_finished_job(tmp_path, "then_right", expected_version="7.0.0", install_name="ORCA 7")
    panel._jobs.insert(0, right)
    assert panel.handle_job_finished(right) is None
    panel.table.clearSelection()
    panel._update_buttons()
    assert panel.lbl_version_note.isHidden()
    panel.table.selectRow(1)                                 # the old job still explains itself
    assert panel.lbl_version_note.text() == note
    assert "6.1.1" in panel.table.item(1, 1).text()
    panel.table.selectRow(0)
    assert panel.lbl_version_note.isHidden()


def test_post_run_version_mismatch_included_in_tray_notification(qtbot, tmp_path: Path, monkeypatch):
    set_language("en")
    win = MainWindow(settings=Settings(), settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    win.jobs_panel.chk_auto_open.setChecked(False)
    tray = AppTray(win)
    try:
        tray_msgs: list[tuple] = []
        monkeypatch.setattr(tray.icon, "showMessage", lambda *a: tray_msgs.append(a))
        monkeypatch.setattr(win, "isActiveWindow", lambda: False)
        info_calls: list[tuple] = []
        monkeypatch.setattr(QMessageBox, "information", lambda *a: info_calls.append(a))

        job = _make_finished_job(tmp_path, "tray_mis", expected_version="6.1.1", install_name="ORCA 6")
        win.jobs_panel._jobs.insert(0, job)
        win.jobs_panel.handle_job_finished(job)
        win.jobs_panel.handle_job_finished(job)

        assert len(tray_msgs) == 1
        assert "7.0.0" in tray_msgs[0][1] and "6.1.1" in tray_msgs[0][1]
        assert info_calls == []  # never a modal box
    finally:
        win.jobs_panel._jobs = []
        tray.hide()


def test_post_run_matching_or_missing_expected_version_shows_no_note(qtbot, tmp_path: Path, monkeypatch):
    set_language("en")
    panel = JobsPanel()
    qtbot.addWidget(panel)
    panel.chk_auto_open.setChecked(False)

    info_calls: list[tuple] = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: info_calls.append(a))

    # Matching version (7.0.0 == 7.0.0) -> no note
    job_match = _make_finished_job(tmp_path, "match", expected_version="7.0.0", install_name="ORCA 7")
    panel._jobs.insert(0, job_match)
    assert panel.handle_job_finished(job_match) is None
    assert info_calls == []
    assert panel.table.item(0, 1).text() == tr("jobs.state.finished")
    assert panel.lbl_version_note.isHidden()

    # Empty expected version -> no note
    job_no_exp = _make_finished_job(tmp_path, "noexp", expected_version="", install_name="")
    panel._jobs.insert(0, job_no_exp)
    assert panel.handle_job_finished(job_no_exp) is None
    assert info_calls == []
    assert panel.table.item(0, 1).text() == tr("jobs.state.finished")
    assert panel.lbl_version_note.isHidden()


# ------------------------------------------------------------------ Bilingual coverage
def test_all_new_version_warning_strings_exist_in_both_languages():
    keys_and_params = {
        "iss.orca7_p86_changed": {},
        "iss.orca7_irc_defaults": {},
        "iss.orca7_syntax_on_orca6": {"words": "SmartSCF"},
        "jobs.orca7_on_6_title": {},
        "jobs.orca7_on_6_body": {"file": "a.inp", "words": "TightPNO/2026", "install": "ORCA 6", "version": "6.1.1"},
        "jobs.version_mismatch": {"actual": "7.0.0", "install": "ORCA 6", "expected": "6.1.1"},
        "jobs.version_mismatch_short": {"actual": "7.0.0", "expected": "6.1.1"},
    }
    for lang in ("en", "zh_CN"):
        set_language(lang)
        for key, params in keys_and_params.items():
            raw = TRANSLATIONS[lang].get(key)
            assert raw and raw.strip(), (lang, key)
            rendered = tr(key, **params)
            assert rendered and rendered != key
            for val in params.values():
                assert str(val) in rendered, (lang, key, rendered)


def test_post_run_mismatch_note_survives_opening_the_result(qtbot, tmp_path: Path):
    """Default settings ("open result when done" checked): the note must still be in the status bar
    after the output has loaded, and under the job list without selecting the row (review E)."""
    set_language("en")
    win = MainWindow(settings=Settings(), settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    assert win.jobs_panel.chk_auto_open.isChecked()
    job = _make_finished_job(tmp_path, "auto_open", expected_version="6.1.1", install_name="ORCA 6")
    win.jobs_panel._jobs.insert(0, job)
    try:
        note = win.jobs_panel.handle_job_finished(job)
        assert note and "7.0.0" in note
        qtbot.waitUntil(lambda: win.document is not None and win.document.path.name == "auto_open.out", timeout=20000)
        qtbot.waitUntil(lambda: note in win.statusBar().currentMessage(), timeout=5000)
        assert "auto_open.out" in win.statusBar().currentMessage()
        win.jobs_panel.table.clearSelection()
        win.jobs_panel._update_buttons()
        assert not win.jobs_panel.lbl_version_note.isHidden()
        assert note in win.jobs_panel.lbl_version_note.text()
    finally:
        win.jobs_panel._jobs = []
