"""Help → Graphics and Diagnostics: what this computer draws with, and the switch to software rendering."""

from __future__ import annotations

import logging

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QFontDatabase, QGuiApplication
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from orcanvas.gui.i18n import tr
from orcanvas.runtime import software_gl

logger = logging.getLogger("orcanvas")


class GraphicsDialog(QDialog):
    def __init__(self, report: str, software: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("graphics.title"))
        self.resize(640, 420)
        layout = QVBoxLayout(self)
        self.text = QPlainTextEdit(report)
        self.text.setReadOnly(True)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        layout.addWidget(self.text, 1)
        self.chk_software = QCheckBox(tr("graphics.software"))
        self.chk_software.setChecked(software)
        layout.addWidget(self.chk_software)
        note = QLabel(tr("graphics.software_note"))
        note.setWordWrap(True)
        note.setStyleSheet("color: #64748b;")
        layout.addWidget(note)
        row = QHBoxLayout()
        self.btn_copy = QPushButton(tr("graphics.copy"))
        self.btn_copy.clicked.connect(self.copy)
        self.btn_log = QPushButton(tr("graphics.open_log"))
        self.btn_log.clicked.connect(self.open_log_folder)
        self.btn_close = QPushButton(tr("error_report.close"))
        self.btn_close.clicked.connect(self.accept)
        self.btn_close.setDefault(True)
        row.addWidget(self.btn_copy)
        row.addWidget(self.btn_log)
        row.addStretch(1)
        row.addWidget(self.btn_close)
        layout.addLayout(row)

    @property
    def restart_needed(self) -> bool:
        return self.chk_software.isChecked() != software_gl.is_active()

    def copy(self) -> None:
        QGuiApplication.clipboard().setText(self.text.toPlainText())
        self.btn_copy.setText(tr("error_report.copied"))

    def open_log_folder(self) -> bool:
        from orcanvas.gui.paths import default_log_path

        return QDesktopServices.openUrl(QUrl.fromLocalFile(str(default_log_path().parent)))
