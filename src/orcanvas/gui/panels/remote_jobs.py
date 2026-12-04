"""Remote Jobs tab: jobs submitted over SSH, their state, output tail, fetch and cancel.

The list is kept in ``remote_jobs.json`` next to the settings, so jobs that run for days
are still there after Orcanvas is restarted; saving merges with what another Orcanvas
window wrote meanwhile.  Every SSH step runs in a thread (one at a time); unfinished jobs
are refreshed a few seconds after start-up and then every two minutes.  Jobs that end are
fetched one after the other (files above :data:`AUTO_FETCH_MAX` stay on the server).
"""

from __future__ import annotations

import copy
from pathlib import Path
import time
from typing import Callable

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

from orcanvas.gui.dialogs.remote import RemoteTask, remote_error_text
from orcanvas.gui.i18n import tr
from orcanvas.runtime.remote import RemoteJob, RemoteProfile, RemoteSession, load_jobs, save_jobs

_COLORS = {"queued": "#a16207", "running": "#2563eb", "finished": "#15803d", "failed": "#dc2626",
           "cancelled": "#64748b", "unknown": "#64748b", "submitted": "#a16207"}
REFRESH_MS = 120_000
FIRST_REFRESH_MS = 5_000
#: automatic fetches leave files bigger than this on the server
AUTO_FETCH_MAX = 200 * 1024 * 1024
#: a manual fetch asks first when everything together is bigger than this
ASK_FETCH_TOTAL = 500 * 1024 * 1024


def _backup(out: Path) -> None:
    from orcanvas.runtime.jobs import backup_output

    backup_output(out.with_suffix(".inp"))


def detail_text(detail: str, short: bool = False) -> str:
    """The remote job's status detail in words (``short``: a few words for the table)."""
    if not detail:
        return ""
    head, _, rest = detail.partition(" ")
    if short:
        key = f"rem.dshort.{head.lower()}"
        text = tr(key, n=rest)
        if text != key:
            return text
    key = f"rem.detail.{head.lower()}"
    text = tr(key, n=rest)
    return text if text != key else detail


def _mb(n: int) -> str:
    return f"{n / 1048576:.0f} MB" if n >= 1048576 else f"{n / 1024:.0f} kB"


class RemoteJobsPanel(QWidget):
    open_result = Signal(str)
    #: a job ended and its results arrived (the main window decides whether to open it)
    result_fetched = Signal(str)
    status_message = Signal(str)
    #: a job ended on the server: input file name, state ("finished", "failed", "cancelled")
    job_done = Signal(str, str)

    def __init__(self, profiles: Callable[[], list[RemoteProfile]], store: str | Path,
                 parent: QWidget | None = None, runner=None) -> None:
        super().__init__(parent)
        self._profiles = profiles
        self._store = Path(store)
        self._runner = runner
        self.jobs: list[RemoteJob] = load_jobs(self._store)
        self._removed: set[tuple[str, str, str]] = set()
        self._tasks: list[RemoteTask] = []
        self._sessions: list[RemoteSession] = []
        self._busy = False
        self._fetch_queue: list[tuple[str, str, str]] = []
        self._closing = False

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels([tr("rem.col.name"), tr("rem.col.server"), tr("rem.col.id"),
                                              tr("rem.col.state"), tr("rem.col.time")])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in range(1, 5):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setMaximumHeight(190)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.cellDoubleClicked.connect(lambda *_: self._open())
        root.addWidget(self.table)

        row1, row2 = QHBoxLayout(), QHBoxLayout()
        self.btn_refresh = QPushButton(tr("rem.refresh"))
        self.btn_tail = QPushButton(tr("rem.tail"))
        self.btn_fetch = QPushButton(tr("rem.fetch"))
        self.btn_open = QPushButton(tr("rem.open"))
        self.btn_cancel = QPushButton(tr("rem.cancel"))
        self.btn_remove = QPushButton(tr("rem.remove"))
        for b in (self.btn_refresh, self.btn_tail, self.btn_fetch):
            row1.addWidget(b)
        for b in (self.btn_open, self.btn_cancel, self.btn_remove):
            row2.addWidget(b)
        root.addLayout(row1)
        root.addLayout(row2)
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_tail.clicked.connect(self._tail)
        self.btn_fetch.clicked.connect(lambda: self.fetch(self._selected()))
        self.btn_open.clicked.connect(self._open)
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_remove.clicked.connect(self._remove)

        opt = QHBoxLayout()
        self.chk_auto = QCheckBox(tr("rem.auto_fetch"))
        self.chk_auto.setChecked(True)
        opt.addWidget(self.chk_auto)
        opt.addStretch(1)
        self.lbl_time = QLabel()
        self.lbl_time.setStyleSheet("color:#64748b")
        opt.addWidget(self.lbl_time)
        root.addLayout(opt)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(8)
        self.output.setFont(mono)
        root.addWidget(self.output, 1)

        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self.refresh)
        self._rebuild()
        self._arm_timer()
        if self.has_unfinished():
            QTimer.singleShot(FIRST_REFRESH_MS, self.refresh)

    # ------------------------------------------------------------------ API
    def add_job(self, job: RemoteJob) -> None:
        self.jobs.insert(0, job)
        self._save()
        self._rebuild()
        self.table.selectRow(0)
        self.status_message.emit(tr("rem.submitted", name=Path(job.local_input).name, id=job.job_id,
                                    server=job.profile))
        self._arm_timer()

    def has_unfinished(self) -> bool:
        return any(not j.final for j in self.jobs)

    def is_busy(self) -> bool:
        return self._busy

    def is_fetching(self) -> bool:
        return self._busy and self._busy_kind == "fetch"

    def refresh(self) -> None:
        """Ask each server about its unfinished jobs (one SSH call per server, in a thread)."""
        if self._busy or self._closing:
            return
        self._reload()
        groups: dict[str, tuple[RemoteProfile | None, list[RemoteJob]]] = {}
        for j in self.jobs:
            if not j.final:
                prof = self._profile(j, quiet=True)
                key = prof.id if prof is not None else j.profile
                groups.setdefault(key, (prof, []))[1].append(copy.deepcopy(j))
        if not groups:
            self._arm_timer()
            return
        sessions = {k: RemoteSession(p, runner=self._runner) for k, (p, _) in groups.items() if p is not None}

        def work():
            errors = {}
            for key, (prof, js) in groups.items():
                if prof is None:
                    errors[key] = tr("rem.no_profile", name=js[0].profile)
                    continue
                try:
                    sessions[key].refresh(js)
                except Exception as exc:          # noqa: BLE001 - shown in the status bar
                    errors[key] = remote_error_text(exc, prof)
            return [j for _, js in groups.values() for j in js], errors

        self._run(work, self._refreshed, list(sessions.values()), kind="refresh")

    def fetch(self, job: RemoteJob | None, *, auto: bool = False) -> None:
        """Fetch a job's files.  A manual fetch of a big job asks first; an automatic one
        leaves files above :data:`AUTO_FETCH_MAX` on the server."""
        if job is None or self._closing:
            return
        if self._busy:
            if auto and job.key not in self._fetch_queue:
                self._fetch_queue.append(job.key)
            return
        prof = self._profile(job)
        if prof is None:
            return
        work_job = copy.deepcopy(job)
        sess = RemoteSession(prof, runner=self._runner)
        if auto:
            self._run(lambda: sess.fetch(work_job, backup=_backup, max_file_bytes=AUTO_FETCH_MAX),
                      lambda res, err: self._fetched(job, work_job, prof, res, err, auto), [sess], kind="fetch")
            return

        def planned(plan, err):
            if err is not None:
                self.status_message.emit(remote_error_text(err, prof))
                return
            total = sum(s for _, s in plan)
            limit = None
            if total > ASK_FETCH_TOTAL:
                big = [f"{n} ({_mb(s)})" for n, s in sorted(plan, key=lambda x: -x[1]) if s > AUTO_FETCH_MAX]
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Icon.Question)
                box.setWindowTitle(tr("rem.fetch"))
                box.setText(tr("rem.fetch_big", total=_mb(total), files="\n".join(big[:8]) or "—",
                               limit=_mb(AUTO_FETCH_MAX)))
                b_all = box.addButton(tr("rem.fetch_all"), QMessageBox.ButtonRole.AcceptRole)
                b_small = box.addButton(tr("rem.fetch_small"), QMessageBox.ButtonRole.ActionRole)
                box.addButton(QMessageBox.StandardButton.Cancel)
                box.setDefaultButton(b_small)
                box.exec()
                if box.clickedButton() is b_small:
                    limit = AUTO_FETCH_MAX
                elif box.clickedButton() is not b_all:
                    return
            sess2 = RemoteSession(prof, runner=self._runner)
            self._run(lambda: sess2.fetch(work_job, backup=_backup, max_file_bytes=limit),
                      lambda res, err2: self._fetched(job, work_job, prof, res, err2, False), [sess2], kind="fetch")

        self._run(lambda: sess.fetch_plan(work_job), planned, [sess], kind="plan")

    def shutdown(self, wait_ms: int = 15000) -> None:
        """Stop the timer and every SSH step in progress (window closing)."""
        self._closing = True
        self._timer.stop()
        self._fetch_queue.clear()
        for s in list(self._sessions):
            s.abort()
        for t in list(self._tasks):
            t.wait(wait_ms)

    # ------------------------------------------------------------------ internals
    _busy_kind = ""

    def _run(self, fn, on_done, sessions: list[RemoteSession] = (), kind: str = "") -> None:
        self._busy = True
        self._busy_kind = kind
        self._sessions = list(sessions)
        self._update_buttons()
        task = RemoteTask(fn, self)
        task.done.connect(lambda res, err: self._finish_task(task, on_done, res, err))
        self._tasks.append(task)
        task.start()

    def _finish_task(self, task: RemoteTask, on_done, res, err) -> None:
        self._busy = False
        self._busy_kind = ""
        self._sessions = []
        if task in self._tasks:
            self._tasks.remove(task)
        task.wait(5000)               # run() has returned; let the thread end before deleting it
        task.deleteLater()
        if self._closing:
            return
        on_done(res, err)
        self._update_buttons()
        if not self._busy:
            self._pump()

    def wait_idle(self, timeout_ms: int = 30000) -> None:
        for t in list(self._tasks):
            t.wait(timeout_ms)

    def _pump(self) -> None:
        """Start the next queued automatic fetch."""
        while self._fetch_queue and not self._busy:
            key = self._fetch_queue.pop(0)
            job = next((j for j in self.jobs if j.key == key), None)
            if job is not None and job.final and not job.fetched:
                self.fetch(job, auto=True)

    def _refreshed(self, res, err) -> None:
        if err is not None:
            self.status_message.emit(str(err))
            return
        updated, errors = res
        by_key = {j.key: j for j in updated}
        for i, j in enumerate(self.jobs):
            u = by_key.get(j.key)
            if u is not None:
                if u.final and not j.final and u.state in ("finished", "failed", "cancelled"):
                    self.job_done.emit(Path(u.local_input).name, u.state)
                if u.final and not j.final and self.chk_auto.isChecked() and u.state in ("finished", "failed") \
                        and not u.fetched and u.key not in self._fetch_queue:
                    self._fetch_queue.append(u.key)
                self.jobs[i] = u
        self._save()
        self._rebuild()
        self.lbl_time.setText(tr("rem.last_refresh", time=time.strftime("%H:%M")))
        for msg in errors.values():
            self.status_message.emit(msg)
        self._arm_timer()

    def _fetched(self, job: RemoteJob, work_job: RemoteJob, prof: RemoteProfile, res, err, auto: bool) -> None:
        if err is not None:
            self.status_message.emit(remote_error_text(err, prof))
            return
        cur = next((j for j in self.jobs if j.key == job.key), job)
        cur.fetched, cur.skipped = work_job.fetched, work_job.skipped
        self._save()
        self._rebuild()
        msg = tr("rem.fetched", n=len(res), folder=str(Path(job.local_input).parent))
        if work_job.fetched and work_job.skipped:
            msg += " " + tr("rem.skipped", names=", ".join(work_job.skipped))
        self.status_message.emit(msg)
        out = Path(job.local_input).with_suffix(".out")
        if work_job.fetched and out.exists():
            (self.result_fetched if auto else self.open_result).emit(str(out))

    def _arm_timer(self) -> None:
        if self.has_unfinished() and not self._closing:
            self._timer.start()
        else:
            self._timer.stop()

    def _profile(self, job: RemoteJob, quiet: bool = False) -> RemoteProfile | None:
        profiles = self._profiles()
        prof = next((p for p in profiles if job.profile_id and p.id == job.profile_id), None) \
            or next((p for p in profiles if p.name == job.profile), None)
        if prof is None and not quiet:
            self.status_message.emit(tr("rem.no_profile", name=job.profile))
        return copy.deepcopy(prof) if prof is not None else None

    def _selected(self) -> RemoteJob | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        r = rows[0].row()
        return self.jobs[r] if 0 <= r < len(self.jobs) else None

    def _tail(self) -> None:
        job = self._selected()
        if job is None or self._busy:
            return
        prof = self._profile(job)
        if prof is None:
            return
        sess = RemoteSession(prof, runner=self._runner)
        self._run(lambda: sess.output_tail(job, 80),
                  lambda res, err: self.output.setPlainText(res if err is None else remote_error_text(err, prof)),
                  [sess], kind="tail")

    def _open(self) -> None:
        job = self._selected()
        if job is None or self._busy:
            return
        out = Path(job.local_input).with_suffix(".out")
        if job.fetched and out.exists():
            self.open_result.emit(str(out))
        elif job.final:
            self.fetch(job)

    def _cancel(self) -> None:
        job = self._selected()
        if job is None or job.final or self._busy:
            return
        ans = QMessageBox.question(self, tr("rem.cancel"), tr("rem.confirm_cancel", name=Path(job.local_input).name,
                                                               id=job.job_id))
        if ans != QMessageBox.StandardButton.Yes:
            return
        prof = self._profile(job)
        if prof is None:
            return
        sess = RemoteSession(prof, runner=self._runner)
        work_job = copy.deepcopy(job)

        def done(_res, err):
            if err is not None:
                self.status_message.emit(remote_error_text(err, prof))
                return
            job.cancel_requested = True
            self._save()
            QTimer.singleShot(1500, self.refresh)          # the scheduler decides what happened

        self._run(lambda: sess.cancel(work_job), done, [sess], kind="cancel")

    def _remove(self) -> None:
        job = self._selected()
        if job is None or self._busy:
            return
        ans = QMessageBox.question(self, tr("rem.remove"), tr("rem.confirm_remove", name=Path(job.local_input).name))
        if ans == QMessageBox.StandardButton.Yes:
            self.jobs.remove(job)
            self._removed.add(job.key)
            self._save()
            self._rebuild()
            self._arm_timer()

    def _reload(self) -> None:
        """Take in jobs another Orcanvas window added or finished meanwhile."""
        try:
            self.jobs = save_jobs(self._store, self.jobs, merge=True, removed=self._removed)
        except OSError:
            pass

    def _save(self) -> None:
        try:
            self.jobs = save_jobs(self._store, self.jobs, merge=True, removed=self._removed)
        except OSError as exc:
            self.status_message.emit(str(exc))

    def _rebuild(self) -> None:
        sel = self._selected()
        sel_key = sel.key if sel is not None else None
        self.table.setRowCount(len(self.jobs))
        for r, j in enumerate(self.jobs):
            name = Path(j.local_input).name + (" ✓" if j.fetched else "")
            state = tr(f"rem.state.{j.state}")
            det = detail_text(j.detail)
            if det and (j.state in ("failed", "cancelled") or j.detail.startswith(("query_failed", "not_in_queue"))):
                state = f"{state}（{detail_text(j.detail, short=True)}）"
            cells = [name, j.profile, j.job_id, state, time.strftime("%m-%d %H:%M", time.localtime(j.submitted))]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c == 0:
                    tip = f"{j.local_input}\n{j.remote_dir}"
                    if j.skipped:
                        tip += "\n" + tr("rem.skipped", names=", ".join(j.skipped))
                    item.setToolTip(tip)
                if c == 3:
                    item.setForeground(QColor(_COLORS.get(j.state, "#64748b")))
                    if det:
                        item.setToolTip(det)
                item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                self.table.setItem(r, c, item)
        if sel_key is not None:
            for r, j in enumerate(self.jobs):
                if j.key == sel_key:
                    self.table.selectRow(r)
                    break
        self._update_buttons()

    def _update_buttons(self) -> None:
        j = self._selected()
        idle = not self._busy
        self.btn_refresh.setEnabled(idle and self.has_unfinished())
        self.btn_tail.setEnabled(idle and j is not None)
        self.btn_fetch.setEnabled(idle and j is not None)
        self.btn_fetch.setToolTip(tr("rem.fetch_running_tip") if j is not None and not j.final else "")
        self.btn_open.setEnabled(idle and j is not None and (j.final or j.fetched))
        self.btn_cancel.setEnabled(idle and j is not None and not j.final)
        self.btn_remove.setEnabled(idle and j is not None)
