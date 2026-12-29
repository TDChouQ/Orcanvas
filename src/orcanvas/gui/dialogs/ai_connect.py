"""Help → Connect an AI Assistant: the texts that tell an AI program where ``orcanvas-cli`` is, ready to copy."""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path

from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from orcanvas.gui.i18n import tr


def cli_command() -> list[str]:
    """The command line of this copy of Orcanvas: ``orcanvas-cli`` next to the program, or this Python."""
    program = Path(sys.executable)
    if getattr(sys, "frozen", False):
        return [str(program.with_name("orcanvas-cli" + program.suffix))]
    if program.stem.lower() == "pythonw":           # has no output
        program = program.with_name("python" + program.suffix)
    return [str(program), "-m", "orcanvas.cli"]


def _shell(command: list[str]) -> str:
    if sys.platform == "win32":
        return " ".join(f'"{c}"' if " " in c or "\\" in c else c for c in command)
    return shlex.join(command)


def config_text() -> str:
    """The entry for programs with an ``mcpServers`` file (Claude Desktop, Cursor and others)."""
    program, *args = cli_command()
    return json.dumps({"mcpServers": {"orcanvas": {"command": program, "args": [*args, "mcp"]}}},
                      ensure_ascii=False, indent=2)


def claude_code_text() -> str:
    return f"claude mcp add orcanvas -- {_shell([*cli_command(), 'mcp'])}"


def sentence_text() -> str:
    return tr("ai.sentence", command=_shell(cli_command()))


class AiConnectDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("ai.title"))
        self.resize(660, 520)
        layout = QVBoxLayout(self)
        intro = QLabel(tr("ai.intro"))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.texts: list[QPlainTextEdit] = []
        self.buttons: list[QPushButton] = []
        for label, text, lines in (("ai.config", config_text(), 11), ("ai.claude_code", claude_code_text(), 2),
                                   ("ai.other", sentence_text(), 3)):
            self._block(layout, tr(label), text, lines)
        note = QLabel(tr("ai.note"))
        note.setWordWrap(True)
        note.setStyleSheet("color: #64748b;")
        layout.addWidget(note)
        row = QHBoxLayout()
        self.btn_close = QPushButton(tr("error_report.close"))
        self.btn_close.clicked.connect(self.accept)
        self.btn_close.setDefault(True)
        row.addStretch(1)
        row.addWidget(self.btn_close)
        layout.addLayout(row)

    def _block(self, layout: QVBoxLayout, label: str, text: str, lines: int) -> None:
        head = QHBoxLayout()
        title = QLabel(label)
        title.setWordWrap(True)
        button = QPushButton(tr("ai.copy"))
        head.addWidget(title, 1)
        head.addWidget(button)
        layout.addLayout(head)
        box = QPlainTextEdit(text)
        box.setReadOnly(True)
        box.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        box.setFixedHeight(box.fontMetrics().lineSpacing() * lines + 16)
        layout.addWidget(box)
        button.clicked.connect(lambda: self._copy(box, button))
        self.texts.append(box)
        self.buttons.append(button)

    def _copy(self, box: QPlainTextEdit, button: QPushButton) -> None:
        QGuiApplication.clipboard().setText(box.toPlainText())
        for b in self.buttons:
            b.setText(tr("error_report.copied") if b is button else tr("ai.copy"))
