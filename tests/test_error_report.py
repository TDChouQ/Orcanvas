"""Unexpected errors: logged, shown once, and turned into a report without personal data."""

from __future__ import annotations

import getpass
import logging
from pathlib import Path
import sys
import threading
from urllib.parse import parse_qs, urlsplit

from PySide6.QtCore import QTimer
from PySide6.QtGui import QDesktopServices, QGuiApplication
import pytest

from orcanvas.gui.diagnostics import environment_text, scrub
from orcanvas.gui.error_report import MAX_WINDOWS, ErrorReporter
from orcanvas.runtime.locations import MAX_ISSUE_URL, new_issue_url


@pytest.fixture()
def reporter(qtbot):
    r = ErrorReporter()
    yield r
    r.uninstall()
    for d in list(r.dialogs):
        d.close()


def _raise(exc):
    try:
        raise exc
    except type(exc):
        return sys.exc_info()


def test_an_error_in_a_slot_opens_the_report(reporter, qtbot, caplog, capsys):
    before = sys.excepthook
    reporter.install()
    assert sys.excepthook == reporter.handle

    with caplog.at_level(logging.ERROR, logger="orcanvas"):
        reporter.handle(*_raise(ValueError("bad value in /home/somebody/secret project/x.out")))
        qtbot.waitUntil(lambda: bool(reporter.dialogs) and reporter.dialogs[0].isVisible())
    text = reporter.dialogs[0].text.toPlainText()
    assert "ValueError: bad value" in text and "Orcanvas" in text and "test_error_report.py" in text
    assert "secret project" not in text and "x.out" in text
    assert "ValueError" in caplog.text                       # and the log has it in full
    reporter.dialogs[0].copy()
    assert QGuiApplication.clipboard().text() == text
    reporter.uninstall()
    assert sys.excepthook == before


def test_the_same_error_is_shown_once(reporter, qtbot, capsys):
    def boom():
        raise RuntimeError("again")

    for _ in range(3):
        try:
            boom()
        except RuntimeError:
            reporter.handle(*sys.exc_info())
    qtbot.wait(50)
    assert len(reporter.dialogs) == 1


def test_many_different_errors_do_not_flood_the_screen(reporter, qtbot, capsys):
    for i in range(MAX_WINDOWS + 4):
        reporter.handle(*_raise(type(f"E{i}", (Exception,), {})("x")))
    qtbot.wait(50)
    assert len(reporter.dialogs) == MAX_WINDOWS


def test_errors_in_threads_arrive_in_the_window(reporter, qtbot, capsys):
    reporter.install()
    t = threading.Thread(target=lambda: 1 / 0)
    t.start()
    t.join()
    qtbot.waitUntil(lambda: bool(reporter.dialogs))
    assert "ZeroDivisionError" in reporter.dialogs[0].text.toPlainText()


def test_ctrl_c_is_not_an_error(reporter, qtbot, capsys):
    reporter.handle(*_raise(KeyboardInterrupt()))
    qtbot.wait(20)
    assert not reporter.dialogs


def test_issue_opens_filled_in_but_nothing_is_sent(reporter, qtbot, monkeypatch, capsys):
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(lambda u: opened.append(u.toString()) or True))
    reporter.handle(*_raise(ValueError("x")))
    qtbot.waitUntil(lambda: bool(reporter.dialogs))
    assert not opened
    reporter.dialogs[0].open_issue()
    assert len(opened) == 1 and "/issues/new?" in opened[0]


def test_long_reports_fit_into_an_address_and_keep_the_error():
    body = "Orcanvas 9\n" + "\n".join(f"  File line {i} 中文" for i in range(2000)) + "\nValueError: the end"
    url = new_issue_url("ValueError in x.py:1", body)
    assert len(url) <= MAX_ISSUE_URL
    text = parse_qs(urlsplit(url).query)["body"][0]
    assert text.count("```") == 2 and "Orcanvas 9" in text and "ValueError: the end" in text and "[...]" in text
    assert len(new_issue_url("t", "x" * 50000)) <= MAX_ISSUE_URL


def test_scrub_removes_folders_and_the_user():
    win = r'File "C:\Program Files\Orcanvas\_internal\orcanvas\gui\main_window.py", line 3, in f'
    assert scrub(win) == 'File "…/orcanvas/gui/main_window.py", line 3, in f'
    assert scrub(r"cannot read D:\work\my molecule\water.out") == "cannot read …/water.out"
    assert scrub(r"\\wsl.localhost\Ubuntu\home\me\a.inp") == "…/a.inp"
    assert scrub("see https://github.com/TDChouQ/Orcanvas/issues") == "see https://github.com/TDChouQ/Orcanvas/issues"
    assert scrub("ratio 3/4 and kcal/mol") == "ratio 3/4 and kcal/mol"
    user = getpass.getuser()
    if len(user) >= 3:
        assert user not in scrub(f"owner {user} here")


def test_environment_text_has_no_home_folder(qtbot):
    text = environment_text(None)
    assert "PySide6" in text and "VTK" in text and "Software rendering" in text
    assert str(Path.home()) not in text


def test_graphics_dialog(qtbot, tmp_path, monkeypatch):
    from orcanvas.gui.dialogs.graphics import GraphicsDialog
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    win = MainWindow(settings=Settings(), settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    offered = []
    monkeypatch.setattr(win, "_offer_restart", lambda: offered.append(1))

    def tick(self):
        assert "Orcanvas" in self.text.toPlainText()
        self.chk_software.setChecked(True)
        return 1

    monkeypatch.setattr(GraphicsDialog, "exec", tick)
    win.show_graphics_dialog()
    assert win._settings.software_rendering and offered == [1]
    assert Settings.load(tmp_path / "s.json").software_rendering
    QTimer.singleShot(0, lambda: None)
