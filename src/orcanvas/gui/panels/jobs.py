"""Jobs tab: running and finished ORCA calculations with a live view of the output."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import threading
import time

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from orcanvas.gui.i18n import tr
from orcanvas.runtime.jobs import (Job, JobError, backup_output, existing_output, optimization_converged,
                                  output_program_version, retire_md_dumps, start_job)
from orcanvas.runtime.tools import ToolConfig

_STATE_COLORS = {"running": "#2563eb", "finished": "#15803d", "failed": "#dc2626", "cancelled": "#64748b"}


def _fmt_elapsed(sec: float) -> str:
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class JobsPanel(QWidget):
    """Owns the :class:`Job` objects for this session."""

    open_result = Signal(str)
    status_message = Signal(str)
    #: (output path, note): a version-mismatch note for an output about to be opened automatically; the
    #: main window shows it once that file has loaded (the load's own status messages would hide it)
    version_note = Signal(str, str)
    jobs_changed = Signal()
    #: a calculation ended: input file name, state ("finished", "failed", "cancelled")
    job_done = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._jobs: list[Job] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([tr("jobs.col.name"), tr("jobs.col.state"), tr("jobs.col.time")])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setMaximumHeight(170)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.cellDoubleClicked.connect(lambda *_: self._open_selected())
        root.addWidget(self.table)

        row = QHBoxLayout()
        self.btn_cancel = QPushButton(tr("jobs.cancel"))
        self.btn_open = QPushButton(tr("jobs.open_result"))
        self.btn_folder = QPushButton(tr("jobs.open_folder"))
        for b in (self.btn_cancel, self.btn_open, self.btn_folder):
            row.addWidget(b)
        root.addLayout(row)
        self.btn_cancel.clicked.connect(self._cancel_selected)
        self.btn_open.clicked.connect(self._open_selected)
        self.btn_folder.clicked.connect(self._open_folder)

        self.chk_auto_open = QCheckBox(tr("jobs.auto_open"))
        self.chk_auto_open.setChecked(True)
        root.addWidget(self.chk_auto_open)

        self.lbl_version_note = QLabel("")
        self.lbl_version_note.setWordWrap(True)
        self.lbl_version_note.setStyleSheet("color: #b45309; padding: 2px 0;")
        self.lbl_version_note.setVisible(False)
        root.addWidget(self.lbl_version_note)

        root.addWidget(QLabel(tr("jobs.live_output")))
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(8)
        self.output.setFont(mono)
        root.addWidget(self.output, 1)

        self._cancelling: dict[int, threading.Thread] = {}
        #: job id -> follow-up input (<stem>_sp.inp) started when that job ends normally
        self._chain: dict[int, tuple[Path, ToolConfig, bool, str, str]] = {}
        #: job ids whose finish handler has already run (guards duplicate notices)
        self._handled_finished: set[int] = set()
        #: job id -> (actual_version, expected_version, translated_note)
        self._version_mismatches: dict[int, tuple[str, str, str]] = {}
        #: the job that finished last: the note under the list follows it, so a mismatch fixed in the
        #: settings stops showing once a job with the right version has finished (review G)
        self._last_finished_id: int | None = None
        #: transient hand-off to AppTray during synchronous job_done emission
        self._active_finish_note: str = ""
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._update_buttons()

    # ------------------------------------------------------------------ API
    @property
    def jobs(self) -> list[Job]:
        return list(self._jobs)

    def has_running(self) -> bool:
        return any(j.state == "running" for j in self._jobs)

    def _confirm_overwrite(self, inp: Path) -> bool | None:
        """Ask what to do with an existing output. True = start (after backup or overwrite),
        None = do not start."""
        out = existing_output(inp)
        if out is None:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("jobs.exists_title"))
        box.setText(tr("jobs.exists_body", out=out.name, stem=inp.stem))
        btn_backup = box.addButton(tr("jobs.exists_backup"), QMessageBox.ButtonRole.AcceptRole)
        btn_over = box.addButton(tr("jobs.exists_overwrite"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(btn_backup)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_backup:
            try:
                dest = backup_output(inp)
            except OSError as exc:
                QMessageBox.warning(self, tr("jobs.start_failed_title"), tr("jobs.err.backup_failed", detail=str(exc)))
                return None
            if dest is not None:
                self.status_message.emit(tr("jobs.backed_up", name=dest.name))
            return True
        if clicked is btn_over:
            return True
        return None

    def submit(self, inp_path: str | Path, cfg: ToolConfig, *, low_priority: bool = True,
               then: str | Path | None = None, expected_version: str = "",
               install_name: str = "") -> Job | None:
        """Start ORCA on ``inp_path``; shows a message box and returns None if it cannot start.

        Refuses a second run of an input that is still running, and asks before an existing
        ``.out`` would be overwritten (default: keep it as ``<name>.<time>.out``).  ``then`` is
        a follow-up input started (with the same settings) once this job ends normally.
        """
        inp = Path(inp_path).resolve()
        if any(j.state == "running" and j.inp_path == inp for j in self._jobs):
            QMessageBox.warning(self, tr("jobs.start_failed_title"), tr("jobs.err.already_running", detail=inp.name))
            return None
        if self._confirm_overwrite(inp) is None:
            return None
        try:
            moved = retire_md_dumps(inp)   # ORCA would append the new MD run to an old trajectory
        except OSError as exc:
            QMessageBox.warning(self, tr("jobs.start_failed_title"), tr("jobs.err.backup_failed", detail=str(exc)))
            return None
        for f in moved:
            self.status_message.emit(tr("jobs.backed_up", name=f.name))
        try:
            job = start_job(
                inp,
                cfg,
                low_priority=low_priority,
                overwrite=True,
                expected_version=expected_version,
                install_name=install_name,
            )
        except JobError as exc:
            QMessageBox.warning(self, tr("jobs.start_failed_title"), tr(f"jobs.err.{exc.code}", detail=exc.detail))
            return None
        self._jobs.insert(0, job)
        if then is not None:
            self._chain[job.id] = (Path(then).resolve(), cfg, low_priority, expected_version, install_name)
        self._rebuild_table()
        self.table.selectRow(0)
        self._timer.start()
        msg = tr("jobs.started", name=job.inp_path.name)
        if then is not None:
            msg += " " + tr("jobs.followup_queued", name=Path(then).name)
        self.status_message.emit(msg)
        self.jobs_changed.emit()
        return job

    def pending_followup(self, job: Job) -> Path | None:
        entry = self._chain.get(job.id)
        return entry[0] if entry else None

    def _start_followup(self, job: Job) -> None:
        entry = self._chain.pop(job.id, None)
        if entry is None:
            return
        fu, cfg, low, expected_version, install_name = entry
        if job.state != "finished":
            self.status_message.emit(tr("jobs.followup_skipped", name=fu.name))
            return
        if not optimization_converged(job.out_path):     # ORCA 6.1 ends "normally" after MaxIter too
            self.status_message.emit(tr("jobs.followup_not_converged", name=fu.name))
            return
        try:
            if existing_output(fu) is not None:      # no dialog for a chained run: keep the old one
                backup_output(fu)
            new = start_job(
                fu,
                cfg,
                low_priority=low,
                overwrite=True,
                expected_version=expected_version,
                install_name=install_name,
            )
        except (JobError, OSError) as exc:
            code = getattr(exc, "code", "")
            detail = tr(f"jobs.err.{code}", detail=getattr(exc, "detail", "")) if code else str(exc)
            self.status_message.emit(tr("jobs.followup_failed", name=fu.name, detail=detail))
            return
        self._jobs.insert(0, new)
        self._rebuild_table()
        self.status_message.emit(tr("jobs.started", name=fu.name))

    def cancel_job(self, job: Job) -> None:
        """Cancel ``job`` in a background thread: stopping a WSL job runs several wsl.exe calls
        (seconds; much longer if WSL hangs), which must not freeze the window."""
        if job.state != "running" or job.id in self._cancelling:
            return
        t = threading.Thread(target=job.cancel, name=f"cancel-{job.id}", daemon=True)
        self._cancelling[job.id] = t
        t.start()
        self._timer.start()
        self._rebuild_table()
        self.jobs_changed.emit()

    def is_cancelling(self, job: Job) -> bool:
        t = self._cancelling.get(job.id)
        return t is not None and t.is_alive()

    def cancel_all(self, wait_s: float = 40.0) -> None:
        """Cancel every running job and wait (with the event loop running) until they are gone."""
        for j in self._jobs:
            if j.state == "running":
                self.cancel_job(j)
        from PySide6.QtWidgets import QApplication

        deadline = time.monotonic() + wait_s
        while any(t.is_alive() for t in self._cancelling.values()) and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(0.05)

    # ------------------------------------------------------------------ internals
    def _selected(self) -> Job | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        r = rows[0].row()
        return self._jobs[r] if 0 <= r < len(self._jobs) else None

    def _rebuild_table(self) -> None:
        sel = self._selected()
        self.table.setRowCount(len(self._jobs))
        for r, job in enumerate(self._jobs):
            name = QTableWidgetItem(job.inp_path.name)
            name.setToolTip(str(job.inp_path))
            key = "cancelling" if self.is_cancelling(job) else job.state
            state_text = tr(f"jobs.state.{key}")
            mismatch = self._version_mismatches.get(job.id)
            if mismatch is not None and not self.is_cancelling(job):
                actual, expected, note = mismatch
                short = tr("jobs.version_mismatch_short", actual=actual, expected=expected)
                state_text = f"{state_text} ({short})"
                state = QTableWidgetItem(state_text)
                state.setForeground(QColor("#b45309"))
                state.setToolTip(note)
                name.setToolTip(f"{job.inp_path}\n{note}")
            else:
                state = QTableWidgetItem(state_text)
                state.setForeground(QColor(_STATE_COLORS.get(job.state, "#0f172a")))
            elapsed = QTableWidgetItem(_fmt_elapsed(job.elapsed_s))
            elapsed.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            for c, it in enumerate((name, state, elapsed)):
                self.table.setItem(r, c, it)
        if sel is not None and sel in self._jobs:
            self.table.selectRow(self._jobs.index(sel))
        self._update_buttons()

    def _update_buttons(self) -> None:
        job = self._selected()
        self.btn_cancel.setEnabled(job is not None and job.state == "running" and not self.is_cancelling(job))
        self.btn_open.setEnabled(job is not None and job.out_path.exists())
        self.btn_folder.setEnabled(job is not None)
        mismatch = self._version_mismatches.get(job.id) if job is not None else None
        if mismatch is not None:
            self.lbl_version_note.setText(mismatch[2])
            self.lbl_version_note.setVisible(True)
        elif self._last_finished_id in self._version_mismatches:
            # the mismatch of the job that finished last stays in view whichever row is selected
            last_id = self._last_finished_id
            name = next((j.inp_path.name for j in self._jobs if j.id == last_id), "")
            note = self._version_mismatches[last_id][2]
            self.lbl_version_note.setText(f"{name}: {note}" if name else note)
            self.lbl_version_note.setVisible(True)
        else:
            self.lbl_version_note.clear()
            self.lbl_version_note.setVisible(False)
        self._show_output(job)

    def _check_version_mismatch(self, job: Job) -> str | None:
        """Compare output ``Program Version`` with the install's expected version; record and return note or None."""
        cached = self._version_mismatches.get(job.id)
        if cached is not None:
            return cached[2]
        expected = job.expected_version.strip()
        if not expected or job.state not in ("finished", "failed"):
            return None
        actual = output_program_version(job.out_path)
        job.output_version = actual
        if not actual or actual.strip() == expected:
            return None
        install = job.install_name.strip() or tr("settings.orca.unnamed")
        note = tr("jobs.version_mismatch", actual=actual, install=install, expected=expected)
        self._version_mismatches[job.id] = (actual, expected, note)
        return note

    def handle_job_finished(self, job: Job, *, _rebuild: bool = True) -> str | None:
        """Run post-completion checks and emit notifications once for ``job``.

        A version mismatch is shown without a dialog (a modal box would hold up the panel until it is
        closed): in the status bar, in the job's row (orange, with the note as tooltip), under the job
        list, and in the tray notification when the window is in the background.
        Returns the version-mismatch note if a mismatch was just reported, else None.
        """
        if job.id in self._handled_finished or job.version_mismatch_notified:
            return None
        self._handled_finished.add(job.id)
        if job.state in ("finished", "failed"):
            self._last_finished_id = job.id
        note = self._check_version_mismatch(job)
        if _rebuild:
            self._rebuild_table()
        status = tr("jobs.done", name=job.inp_path.name, state=tr(f"jobs.state.{job.state}"))
        if note:
            status = f"{status} — {note}"
            job.version_mismatch_notified = True
        self.status_message.emit(status)
        self._active_finish_note = note or ""
        try:
            self.job_done.emit(job.inp_path.name, job.state)
        finally:
            self._active_finish_note = ""
        if self.chk_auto_open.isChecked() and job.state in ("finished", "failed") and job.out_path.exists():
            if note:
                self.version_note.emit(str(job.out_path), note)
            self.open_result.emit(str(job.out_path))
        return note

    def _show_output(self, job: Job | None) -> None:
        text = job.tail() if job is not None else ""
        if text != self.output.toPlainText():
            bar = self.output.verticalScrollBar()
            at_bottom = bar.value() >= bar.maximum() - 4
            self.output.setPlainText(text)
            if at_bottom:
                bar.setValue(bar.maximum())

    def _tick(self) -> None:
        finished: list[Job] = []
        for job in self._jobs:
            before = job.state
            if job.poll() != before:
                finished.append(job)
        for job in finished:
            self._check_version_mismatch(job)
            if job.state in ("finished", "failed"):
                self._last_finished_id = job.id
        self._rebuild_table()
        for job in finished:
            self.handle_job_finished(job, _rebuild=False)
        for job in [j for j in self._jobs if j.id in self._chain and j.state != "running"]:
            self._start_followup(job)
        done_cancelling = [k for k, t in self._cancelling.items() if not t.is_alive()]
        for jid in done_cancelling:
            del self._cancelling[jid]
        if finished or done_cancelling:
            self.jobs_changed.emit()
        if not self.has_running() and not self._cancelling:
            self._timer.stop()

    def _cancel_selected(self) -> None:
        job = self._selected()
        if job is None or job.state != "running":
            return
        ans = QMessageBox.question(self, tr("jobs.cancel"), tr("jobs.confirm_cancel", name=job.inp_path.name))
        if ans == QMessageBox.StandardButton.Yes:
            self.cancel_job(job)

    def _open_selected(self) -> None:
        job = self._selected()
        if job is not None and job.out_path.exists():
            self.open_result.emit(str(job.out_path))

    def _open_folder(self) -> None:
        job = self._selected()
        if job is None:
            return
        folder = str(job.workdir)
        if sys.platform == "win32":
            os.startfile(folder)  # noqa: S606 - opening a folder the user asked for
        elif sys.platform == "darwin":
            subprocess.Popen(["open", folder])
        else:
            subprocess.Popen(["xdg-open", folder])
