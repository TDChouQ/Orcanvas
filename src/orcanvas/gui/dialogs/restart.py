"""Calculate → Continue a Calculation: a new input from an old output."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from orcanvas.gui.i18n import tr
from orcanvas.inputgen import restart as rs

#: a mode below this many cm-1 is offered besides the imaginary ones
LOW_MODE_CM1 = 100.0


class RestartDialog(QDialog):
    run_requested = Signal(str)                      # an input to run

    def __init__(self, parent: QWidget | None = None, path: str | Path | None = None, step: int | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("rs.title"))
        self.resize(820, 640)
        self.source: rs.Source | None = None
        self.saved: list[Path] = []
        self._filling = False
        self._edited = False
        root = QVBoxLayout(self)
        line = QHBoxLayout()
        line.addWidget(QLabel(tr("rs.output")))
        self.ed_source = QLineEdit()
        self.ed_source.setReadOnly(True)
        line.addWidget(self.ed_source, 1)
        self.btn_choose = QPushButton(tr("rx.choose"))
        self.btn_choose.setAutoDefault(False)
        self.btn_choose.clicked.connect(self._ask_source)
        line.addWidget(self.btn_choose)
        root.addLayout(line)
        self.lbl_reason = QLabel()
        self.lbl_reason.setWordWrap(True)
        root.addWidget(self.lbl_reason)

        form = QFormLayout()
        self.radio_last = QRadioButton(tr("rs.last"))
        self.radio_mode = QRadioButton(tr("rs.displaced"))
        group = QButtonGroup(self)
        group.addButton(self.radio_last)
        group.addButton(self.radio_mode)
        form.addRow(tr("rs.structure"), self.radio_last)
        push = QHBoxLayout()
        push.addWidget(self.radio_mode)
        self.combo_mode = QComboBox()
        push.addWidget(self.combo_mode)
        self.combo_side = QComboBox()
        for k in ("+", "-"):
            self.combo_side.addItem(tr("rs.side.plus" if k == "+" else "rs.side.minus"), 1 if k == "+" else -1)
        self.combo_side.setToolTip(tr("rs.side_tip"))
        push.addWidget(self.combo_side)
        self.spin_amp = QDoubleSpinBox()
        self.spin_amp.setRange(0.01, 2.0)
        self.spin_amp.setSingleStep(0.05)
        self.spin_amp.setValue(rs.DEFAULT_AMPLITUDE)
        self.spin_amp.setSuffix(" Å")
        self.spin_amp.setToolTip(tr("rs.amplitude_tip"))
        push.addWidget(self.spin_amp)
        push.addStretch(1)
        form.addRow("", push)
        self.combo_task = QComboBox()
        for t in rs.TASKS:
            self.combo_task.addItem(tr(f"rs.task.{t}"), t)
        form.addRow(tr("rs.task"), self.combo_task)
        self.chk_orbitals = QCheckBox(tr("rs.orbitals"))
        self.chk_orbitals.setToolTip(tr("rs.orbitals_tip"))
        form.addRow(tr("rs.guess"), self.chk_orbitals)
        name = QHBoxLayout()
        self.ed_target = QLineEdit()
        name.addWidget(self.ed_target, 1)
        browse = QPushButton(tr("si.browse"))
        browse.setAutoDefault(False)
        browse.clicked.connect(self._ask_target)
        name.addWidget(browse)
        form.addRow(tr("rs.new_input"), name)
        root.addLayout(form)

        self.text = QPlainTextEdit()
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        root.addWidget(self.text, 1)
        self.lbl_note = QLabel()
        self.lbl_note.setWordWrap(True)
        root.addWidget(self.lbl_note)
        foot = QHBoxLayout()
        self.btn_reset = QPushButton(tr("rs.reset"))
        self.btn_reset.setAutoDefault(False)
        self.btn_reset.clicked.connect(self.rebuild)
        foot.addWidget(self.btn_reset)
        foot.addStretch(1)
        self.btn_save = QPushButton(tr("rs.save"))
        self.btn_save.setAutoDefault(False)
        self.btn_save.clicked.connect(lambda: self.save())
        self.btn_run = QPushButton(tr("rs.save_run"))
        self.btn_run.setDefault(True)
        self.btn_run.clicked.connect(lambda: self.save(run=True))
        cancel = QPushButton(tr("settings.btn_cancel"))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        for b in (self.btn_save, self.btn_run, cancel):
            foot.addWidget(b)
        root.addLayout(foot)

        for w in (self.radio_last, self.radio_mode, self.chk_orbitals):
            w.toggled.connect(self._changed)
        for w in (self.combo_mode, self.combo_side, self.combo_task):
            w.currentIndexChanged.connect(self._changed)
        self.spin_amp.valueChanged.connect(self._changed)
        self.ed_target.editingFinished.connect(self._changed)
        self.text.textChanged.connect(self._text_edited)
        self.set_source(path, step)

    # ------------------------------------------------------------------ what to go on from
    def _ask_source(self) -> None:
        start = str(self.source.path.parent) if self.source is not None else ""
        path, _ = QFileDialog.getOpenFileName(self, tr("rs.output"), start, tr("etab.filter"))
        if path:
            self.set_source(path)

    def set_source(self, path: str | Path | None, step: int | None = None) -> bool:
        self.source = None
        error = tr("rs.choose_output")
        if path is not None:
            try:
                self.source = rs.read_source(path, step)
            except rs.RestartError as exc:
                error = tr(f"rs.err.{exc.code}", detail=exc.detail)
            except (OSError, ValueError) as exc:
                error = tr("app.open_error_body", path=str(path), error=str(exc))
        self.ed_source.setText(str(path or ""))
        s = self.source
        self._filling = True
        self.combo_mode.clear()
        if s is not None:
            v = s.result.vibrations
            low = [] if v is None else [int(i) for i, f in enumerate(v.frequencies) if 0 < f < LOW_MODE_CM1]
            for i in [*s.imaginary, *low]:
                self.combo_mode.addItem(tr("rs.mode", n=i, f=f"{v.frequencies[i]:.1f}"), i)
            push = s.displace
            if push is not None:
                self.combo_mode.setCurrentIndex(self.combo_mode.findData(push))
            (self.radio_last if push is None else self.radio_mode).setChecked(True)
            # a structure that turned out not to be the stationary point wanted is optimised again
            again = "keep" if push is None else "optts_freq" if s.is_ts else "opt_freq"
            self.combo_task.setCurrentIndex(self.combo_task.findData(again))
            self.chk_orbitals.setChecked(s.gbw is not None and s.reason != "finished")
            self.ed_target.setText(str(rs.free_name(s.path)))
            self.lbl_reason.setText(tr(f"rs.reason.{s.reason}", mode="" if push is None else
                                       f"{v.frequencies[push]:.0f}"))
            self.lbl_reason.setStyleSheet("color:#475569")
        else:
            self.lbl_reason.setText(error)
            self.lbl_reason.setStyleSheet("color:#dc2626" if path is not None else "color:#475569")
        for w in (self.radio_last, self.radio_mode, self.combo_task, self.ed_target, self.btn_save, self.btn_run,
                  self.btn_reset, self.text):
            w.setEnabled(s is not None)
        self.radio_mode.setEnabled(self.combo_mode.count() > 0)
        self.chk_orbitals.setEnabled(s is not None and s.gbw is not None)
        self.chk_orbitals.setText(tr("rs.orbitals") + (f"  ({s.gbw.name})" if s is not None and s.gbw is not None
                                                       else f"  ({tr('rs.no_gbw')})" if s is not None else ""))
        self._filling = False
        self.rebuild()
        return s is not None

    # ------------------------------------------------------------------ the new input
    def _changed(self, *_a) -> None:
        if not self._filling:
            self.rebuild()

    def _text_edited(self) -> None:
        if not self._filling:
            self._edited = True
            self.lbl_note.setText(tr("rs.edited"))

    def target(self) -> Path:
        text = self.ed_target.text().strip()
        p = Path(text)
        if self.source is not None and not p.is_absolute():
            p = self.source.path.parent / p
        return p if p.suffix.lower() == ".inp" else p.with_name(p.name + ".inp")

    def rebuild(self) -> None:
        on = self.radio_mode.isChecked()
        for w in (self.combo_mode, self.combo_side, self.spin_amp):
            w.setEnabled(on and self.source is not None)
        text, note, ok = "", "", False
        if self.source is not None:
            try:
                text = rs.build(self.source, target=self.target(), mode=self.combo_mode.currentData() if on else None,
                                amplitude=self.spin_amp.value() * self.combo_side.currentData(),
                                task=self.combo_task.currentData(),
                                orbitals=self.chk_orbitals.isEnabled() and self.chk_orbitals.isChecked())
                ok = True
            except rs.RestartError as exc:
                note = f"<span style='color:#dc2626'>{tr(f'rs.err.{exc.code}', detail=exc.detail)}</span>"
        self._filling = True
        self.text.setPlainText(text)
        self._filling = False
        self._edited = False
        self.lbl_note.setText(note or (tr("rs.two_sides") if on and ok else ""))
        self.btn_save.setEnabled(ok)
        self.btn_run.setEnabled(ok)

    def _ask_target(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("rs.new_input"), str(self.target()), tr("job.save_filter"))
        if path:
            self.ed_target.setText(path)
            self._changed()

    def save(self, run: bool = False) -> list[Path]:
        if self.source is None:
            return []
        p = self.target()
        if p.exists() and QMessageBox.question(self, tr("rs.title"), tr("si.overwrite", names=p.name)) \
                != QMessageBox.StandardButton.Yes:
            return []
        try:
            self.saved = rs.write(self.source, p, self.text.toPlainText())
        except rs.RestartError as exc:
            QMessageBox.warning(self, tr("rs.title"), tr(f"rs.err.{exc.code}", detail=exc.detail))
            return []
        except OSError as exc:
            QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=p, error=exc))
            return []
        if run:
            self.run_requested.emit(str(p))
        self.accept()
        return self.saved
