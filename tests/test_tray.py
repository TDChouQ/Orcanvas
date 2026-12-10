"""The notification-area (tray) icon."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QSystemTrayIcon


@pytest.fixture
def win(qtbot, tmp_path):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    w = MainWindow(settings=Settings(), settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(w)
    return w


def test_tray_menu_tooltip_and_notification(win, monkeypatch):
    from orcanvas import __version__
    from orcanvas.gui.i18n import set_language
    from orcanvas.gui.tray import AppTray

    set_language("en")
    tray = AppTray(win)
    try:
        assert [a.text() for a in tray.menu.actions() if a.text()] == \
            ["Show Window", "Open File…", "Jobs", "Quit Orcanvas"]
        assert tray.icon.toolTip() == f"Orcanvas {__version__}"
        assert not tray.icon.icon().isNull()

        class FakeJob:
            state = "running"
        monkeypatch.setattr(win.jobs_panel, "_jobs", [FakeJob(), FakeJob()], raising=False)
        win.jobs_panel.jobs_changed.emit()
        assert tray.icon.toolTip().endswith("2 calculation(s) running")

        shown = []
        monkeypatch.setattr(tray.icon, "showMessage", lambda *a: shown.append(a[:2]))
        monkeypatch.setattr(win, "isActiveWindow", lambda: False)
        win.jobs_panel.job_done.emit("h2o.inp", "finished")
        win.remote_panel.job_done.emit("big.inp", "failed")
        assert shown == [("Calculation ended", "h2o.inp: Finished"), ("Calculation ended", "big.inp: Failed")]

        monkeypatch.setattr(win, "isActiveWindow", lambda: True)
        win.jobs_panel.job_done.emit("h2o.inp", "finished")
        assert len(shown) == 2                 # the window is in front: the status bar is enough

        tray._show_jobs()
        assert win.tabs.currentWidget() is win.jobs_panel
    finally:
        win.jobs_panel._jobs = []          # else closing the window asks about "running" jobs
        tray.hide()
        set_language("zh_CN")


def test_tray_click_brings_the_window_back(win, qtbot):
    from orcanvas.gui.tray import AppTray

    tray = AppTray(win)
    try:
        win.show()
        win.showMinimized()
        tray._activated(QSystemTrayIcon.ActivationReason.Trigger)
        qtbot.waitUntil(lambda: not win.isMinimized(), timeout=3000)
    finally:
        tray.hide()


def test_local_job_end_is_announced(win, monkeypatch):
    """JobsPanel emits job_done when a job's state changes on a poll."""
    got = []
    win.jobs_panel.job_done.connect(lambda n, s: got.append((n, s)))

    class J:
        state = "running"
        inp_path = Path("x.inp")
        out_path = Path("does-not-exist.out")
        id = 1
        # the fields of runtime.jobs.Job the finish handler reads
        expected_version = ""
        install_name = ""
        output_version = None
        version_mismatch_notified = False

        def poll(self):
            self.state = "failed"
            return self.state
    monkeypatch.setattr(win.jobs_panel, "_jobs", [J()], raising=False)
    monkeypatch.setattr(win.jobs_panel, "_rebuild_table", lambda: None)
    win.jobs_panel._tick()
    assert got == [("x.inp", "failed")]
