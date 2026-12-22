"""Background check for a new release, and the line in the status bar that tells about it."""

from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QLabel, QMessageBox

from orcanvas import __version__
from orcanvas.gui.i18n import tr
from orcanvas.runtime import updates

logger = logging.getLogger("orcanvas")


class UpdateChecker(QObject):
    """Asks GitHub in a daemon thread (a slow connection never delays closing the program)."""

    finished = Signal(object, str)              # (Release or None, error text)

    def start(self) -> None:
        threading.Thread(target=self._run, name="update-check", daemon=True).start()

    def _run(self) -> None:
        release, error = None, ""
        try:
            release = updates.latest_release()
        except updates.UpdateCheckError as exc:
            error = str(exc)
        try:
            self.finished.emit(release, error)
        except RuntimeError:                    # the window was closed meanwhile
            pass


class UpdateNotice(QLabel):
    """“Orcanvas 0.8.0 is available — Release page · Skip this version”."""

    skipped = Signal(str)

    def __init__(self, release: updates.Release, parent=None) -> None:
        super().__init__(parent)
        self.release = release
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setText(f"{tr('update.available', v=release.version)} &nbsp;"
                     f"<a href='open'>{tr('update.open')}</a> &nbsp;<a href='skip'>{tr('update.skip')}</a>")
        self.linkActivated.connect(self._clicked)

    def _clicked(self, link: str) -> None:
        if link == "open":
            QDesktopServices.openUrl(QUrl(self.release.url))
        else:
            self.skipped.emit(self.release.version)
        self.hide()


def show_result(parent, release: updates.Release | None, error: str) -> None:
    """Answer to Help → Check for Updates."""
    if release is None:
        logger.info("Update check failed: %s", error)
        box = QMessageBox(QMessageBox.Icon.Warning, tr("update.title"), tr("update.failed"), parent=parent)
        url = updates.RELEASES_URL
    elif updates.is_newer(release.version):
        box = QMessageBox(QMessageBox.Icon.Information, tr("update.title"),
                          tr("update.available_long", v=release.version, now=__version__), parent=parent)
        url = release.url
    else:
        QMessageBox.information(parent, tr("update.title"), tr("update.current", now=__version__))
        return
    go = box.addButton(tr("update.open"), QMessageBox.ButtonRole.AcceptRole)
    box.addButton(QMessageBox.StandardButton.Close)
    box.exec()
    if box.clickedButton() is go:
        QDesktopServices.openUrl(QUrl(url))
