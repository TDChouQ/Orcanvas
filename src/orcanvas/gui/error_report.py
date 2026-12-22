"""Unexpected errors: write them to the log and show a window the user can send a report from.

Python exceptions that nobody caught (also those raised in Qt slots and in threads) arrive in
``sys.excepthook`` / ``threading.excepthook``. The packaged program has no console, so without this
an error only looks like a button that does nothing. Nothing is sent anywhere by itself: the user
copies the report or opens a GitHub issue with it, and sees the whole text before.
"""

from __future__ import annotations

import faulthandler
import logging
from pathlib import Path
import sys
import threading
import traceback

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontDatabase, QGuiApplication
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from orcanvas.gui.i18n import tr
from orcanvas.runtime.locations import new_issue_url

logger = logging.getLogger("orcanvas")

#: different errors shown in one run; more are only logged (an error per frame must not flood the screen)
MAX_WINDOWS = 5


def _environment(window) -> str:
    try:
        from orcanvas.gui.diagnostics import environment_text

        viewer = getattr(window, "viewer", None)
        return environment_text(viewer.plotter.render_window if viewer is not None else None)
    except Exception:  # noqa: BLE001 - the report must appear even when this fails
        logger.exception("Collecting the environment for a report failed")
        from orcanvas import __version__

        return f"Orcanvas {__version__}"


def report_text(trace: str, environment: str) -> str:
    from orcanvas.gui.diagnostics import scrub

    return f"{environment}\n\n{scrub(trace).strip()}\n"


class ErrorReportDialog(QDialog):
    """The error in one sentence, the full report, and what can be done with it."""

    def __init__(self, summary: str, report: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("error_report.title"))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._summary = summary
        self.resize(720, 480)
        layout = QVBoxLayout(self)
        intro = QLabel(tr("error_report.intro"))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.text = QPlainTextEdit(report)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(self.text, 1)
        note = QLabel(tr("error_report.privacy"))
        note.setWordWrap(True)
        note.setStyleSheet("color: #64748b;")
        layout.addWidget(note)
        row = QHBoxLayout()
        self.btn_issue = QPushButton(tr("error_report.issue"))
        self.btn_issue.clicked.connect(self.open_issue)
        self.btn_copy = QPushButton(tr("error_report.copy"))
        self.btn_copy.clicked.connect(self.copy)
        self.btn_close = QPushButton(tr("error_report.close"))
        self.btn_close.clicked.connect(self.close)
        self.btn_close.setDefault(True)
        row.addWidget(self.btn_issue)
        row.addWidget(self.btn_copy)
        row.addStretch(1)
        row.addWidget(self.btn_close)
        layout.addLayout(row)

    def copy(self) -> None:
        QGuiApplication.clipboard().setText(self.text.toPlainText())
        self.btn_copy.setText(tr("error_report.copied"))

    def open_issue(self) -> bool:
        """The browser with a filled-in issue; the user still has to submit it there."""
        self.copy()                       # a long report is shortened in the address, not here
        return QDesktopServices.openUrl(QUrl(new_issue_url(self._summary, self.text.toPlainText())))


class ErrorReporter(QObject):
    """Receives uncaught exceptions from any thread and shows them in the GUI thread."""

    _caught = Signal(str, str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.window: QWidget | None = None
        self.dialogs: list[ErrorReportDialog] = []
        self._seen: set[str] = set()
        self._previous: tuple | None = None
        self._crash_file = None
        self._caught.connect(self._show, Qt.ConnectionType.QueuedConnection)

    # -------------------------------------------------------------- hooks
    def install(self, crash_log: Path | None = None) -> None:
        if self._previous is None:
            self._previous = (sys.excepthook, threading.excepthook)
            sys.excepthook = self.handle
            threading.excepthook = lambda a: self.handle(a.exc_type, a.exc_value, a.exc_traceback)
        if crash_log is not None:
            try:                          # a crash inside VTK or Qt ends the program: leave a trace
                self._crash_file = open(crash_log, "w", encoding="utf-8")
                faulthandler.enable(self._crash_file)
            except (OSError, RuntimeError):
                self._crash_file = None

    def uninstall(self) -> None:
        if self._previous is not None:
            sys.excepthook, threading.excepthook = self._previous
            self._previous = None
        if self._crash_file is not None:
            faulthandler.disable()
            self._crash_file.close()
            self._crash_file = None

    def handle(self, exc_type, exc, tb) -> None:
        if exc_type is None or issubclass(exc_type, (KeyboardInterrupt, SystemExit)):
            sys.__excepthook__(exc_type, exc, tb)
            return
        trace = "".join(traceback.format_exception(exc_type, exc, tb))
        logger.error("Unexpected error\n%s", trace)
        if sys.stderr is not None:
            sys.stderr.write(trace)
        last = traceback.extract_tb(tb)[-1:] if tb is not None else []
        where = f"{Path(last[0].filename).name}:{last[0].lineno}" if last else ""
        key = f"{exc_type.__name__}@{where}"
        if key in self._seen or len(self._seen) >= MAX_WINDOWS:
            return
        self._seen.add(key)
        self._caught.emit(f"{exc_type.__name__} in {where}" if where else exc_type.__name__, trace)

    # -------------------------------------------------------------- window
    def _show(self, summary: str, trace: str) -> None:
        dlg = ErrorReportDialog(summary, report_text(trace, _environment(self.window)), self.window)
        self.dialogs.append(dlg)
        dlg.destroyed.connect(lambda *_: self.dialogs.remove(dlg) if dlg in self.dialogs else None)
        QTimer.singleShot(0, dlg.show)
