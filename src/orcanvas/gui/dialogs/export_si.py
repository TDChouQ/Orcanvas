"""Reaction project → Export SI: what to write, in which language and where."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from orcanvas.gui.i18n import tr
from orcanvas.report import si

KINDS = ("docx", "xlsx", "xyz")


class ExportSIDialog(QDialog):
    def __init__(self, reaction, evaluation, parent: QWidget | None = None, *, start: Path) -> None:
        """``start``: the project file, or a folder; the files are proposed next to it."""
        super().__init__(parent)
        self.setWindowTitle(tr("si.title"))
        self.evaluation = evaluation
        self.written: list[Path] = []
        start = Path(start)
        base = start.parent / f"{start.stem}_SI" if start.suffix else start / "reaction_SI"
        root = QVBoxLayout(self)
        errors = sum(i.level == "error" for i in evaluation.issues)
        if errors:
            warn = QLabel(tr("si.issues", n=errors))
            warn.setStyleSheet("color:#dc2626")
            warn.setWordWrap(True)
            root.addWidget(warn)
        form = QFormLayout()
        self.combo_lang = QComboBox()
        for k in ("en", "zh"):
            self.combo_lang.addItem(tr(f"si.lang.{k}"), k)
        form.addRow(tr("si.lang"), self.combo_lang)
        self.checks: dict[str, QCheckBox] = {}
        for title, keys in (("files", KINDS), ("content", ("methods", "diagram", "coords"))):
            row = QHBoxLayout()
            for k in keys:
                self.checks[k] = QCheckBox(tr(f"si.{k}"))
                self.checks[k].setChecked(True)
                row.addWidget(self.checks[k])
            row.addStretch(1)
            form.addRow(tr(f"si.{title}"), row)
        self.spin_dec = QSpinBox()
        self.spin_dec.setRange(0, 3)
        self.spin_dec.setValue(1)
        form.addRow(tr("si.decimals"), self.spin_dec)
        line = QHBoxLayout()
        self.ed_path = QLineEdit(str(base))
        self.ed_path.setMinimumWidth(380)
        browse = QPushButton(tr("si.browse"))
        browse.setAutoDefault(False)
        browse.clicked.connect(self._browse)
        line.addWidget(self.ed_path, 1)
        line.addWidget(browse)
        form.addRow(tr("si.to"), line)
        root.addLayout(form)
        note = QLabel(tr("si.note"))
        note.setWordWrap(True)
        note.setStyleSheet("color:#475569")
        root.addWidget(note)
        box = QDialogButtonBox()
        self.btn_export = box.addButton(tr("si.export"), QDialogButtonBox.ButtonRole.AcceptRole)
        box.addButton(QDialogButtonBox.StandardButton.Cancel).setText(tr("settings.btn_cancel"))
        box.accepted.connect(self.export)
        box.rejected.connect(self.reject)
        root.addWidget(box)

    def _browse(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("si.to"), self.ed_path.text())
        if path:
            self.ed_path.setText(str(self._base(path)))

    @staticmethod
    def _base(text) -> Path:
        p = Path(str(text).strip())
        return p.with_suffix("") if p.suffix.lower() in {f".{k}" for k in KINDS} else p

    def targets(self) -> dict[str, Path]:
        base = self._base(self.ed_path.text())
        return {k: base.with_name(f"{base.name}.{k}") for k in KINDS if self.checks[k].isChecked()}

    def options(self) -> si.SIOptions:
        return si.SIOptions(lang=self.combo_lang.currentData(), methods=self.checks["methods"].isChecked(),
                            diagram=self.checks["diagram"].isChecked(), coordinates=self.checks["coords"].isChecked(),
                            decimals=self.spin_dec.value())

    def export(self) -> None:
        files = self.targets()
        if not files or not self._base(self.ed_path.text()).name:
            QMessageBox.information(self, tr("si.title"), tr("si.nothing"))
            return
        old = [p.name for p in files.values() if p.exists()]
        if old and QMessageBox.question(self, tr("si.title"), tr("si.overwrite", names="\n".join(old))) \
                != QMessageBox.StandardButton.Yes:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        error, p = None, None
        try:
            for kind, p in files.items():
                if kind == "docx":
                    si.write_docx(p, self.evaluation, self.options())
                else:
                    (si.write_xlsx if kind == "xlsx" else si.write_xyz)(p, self.evaluation)
                self.written.append(p)
        except OSError as exc:                       # e.g. the old file is open in Word
            error = exc
        finally:
            QApplication.restoreOverrideCursor()
        if error is not None:
            QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=p, error=error))
            return
        self.accept()
