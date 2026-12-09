"""Icon in the notification area (Windows: the tray at the bottom right).

It shows that Orcanvas is running and how many calculations are, brings the window back with a
click, and pops up a notification when a local or remote calculation ends while the window is in
the background. Closing the window still quits the program, as before.
"""

from __future__ import annotations

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from orcanvas import __version__
from orcanvas.gui.i18n import tr
from orcanvas.gui.icons import make_app_icon


class AppTray(QObject):
    """Owns the :class:`QSystemTrayIcon` of one main window."""

    def __init__(self, win) -> None:
        super().__init__(win)
        self._win = win
        self.icon = QSystemTrayIcon(make_app_icon(), win)
        self.menu = QMenu(win)
        self.act_show = self.menu.addAction(tr("tray.show"), self.show_window)
        self.act_open = self.menu.addAction(tr("tray.open"), self._open_file)
        self.act_jobs = self.menu.addAction(tr("tray.jobs"), self._show_jobs)
        self.menu.addSeparator()
        self.act_quit = self.menu.addAction(tr("tray.quit"), win.close)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._activated)
        self.icon.messageClicked.connect(self.show_window)
        win.jobs_panel.jobs_changed.connect(self.update_tooltip)
        win.jobs_panel.job_done.connect(self._job_done)
        win.remote_panel.job_done.connect(self._job_done)
        self.update_tooltip()
        self.icon.show()

    # ------------------------------------------------------------------ state
    def running_count(self) -> int:
        return sum(1 for j in getattr(self._win.jobs_panel, "_jobs", []) if j.state == "running")

    def update_tooltip(self) -> None:
        n = self.running_count()
        text = f"Orcanvas {__version__}"
        if n:
            text += "\n" + tr("tray.running", n=n)
        self.icon.setToolTip(text)

    def _job_done(self, name: str, state: str) -> None:
        self.update_tooltip()
        win = self._win
        if win.isActiveWindow() and not win.isMinimized():
            return                     # the status bar already says it
        note = getattr(win.jobs_panel, "_active_finish_note", "") if self.sender() is win.jobs_panel else ""
        body = f"{name}: {tr(f'jobs.state.{state}')}"
        if note:
            body = f"{body}\n{note}"
            win.jobs_panel._tray_showed_finish_note = True
        icon = QSystemTrayIcon.MessageIcon.Warning if (state != "finished" or note) \
            else QSystemTrayIcon.MessageIcon.Information
        self.icon.showMessage(tr("tray.job_done_title"), body, icon, 8000)

    # ------------------------------------------------------------------ actions
    def show_window(self) -> None:
        win = self._win
        if win.isMinimized():
            win.showNormal()
        else:
            win.show()
        win.raise_()
        win.activateWindow()

    def _activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_window()

    def _open_file(self) -> None:
        self.show_window()
        self._win.open_file_dialog()

    def _show_jobs(self) -> None:
        self.show_window()
        self._win.select_tab_by_name("jobs")

    def hide(self) -> None:
        self.icon.hide()


def install_tray(win) -> AppTray | None:
    """The tray icon for ``win``, or None where the desktop has no notification area."""
    if not QSystemTrayIcon.isSystemTrayAvailable():
        return None
    return AppTray(win)


__all__ = ["AppTray", "install_tray"]
