"""Remote servers (SSH profiles) and the submit-to-remote dialog."""

from __future__ import annotations

import copy
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from orcanvas.gui.i18n import tr
from orcanvas.io.textenc import read_text
from orcanvas.runtime.remote import (
    SCHEDULERS,
    RemoteError,
    RemoteJob,
    RemoteProfile,
    RemoteSession,
    _new_id,
    file_references,
    gpu_directive_notes,
    input_resources,
    input_uses_gpu,
    job_script,
    template_job_script,
)


class RemoteTask(QThread):
    """Run one blocking SSH step off the GUI thread; ``done(result, error)``."""

    done = Signal(object, object)

    def __init__(self, fn: Callable[[], Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            res, err = self._fn(), None
        except Exception as exc:                    # noqa: BLE001 - shown to the user
            res, err = None, exc
        self.done.emit(res, err)


def remote_error_text(err: BaseException, profile: RemoteProfile | None = None) -> str:
    target = profile.target if profile is not None else ""
    if isinstance(err, RemoteError):
        detail = err.detail
        if err.code == "profile":
            detail = "；".join(tr(f"rem.prob.{c}") for c in err.detail.split(",") if c)
        return tr(f"rem.err.{err.code}", target=target, detail=detail[-500:])
    return str(err)


def template_messages(codes) -> list[str]:
    """Words for the notes and checks of a job script template (``code`` or ``code:value``)."""
    out = []
    for code in codes:
        head, _, arg = str(code).partition(":")
        key = f"rem.tpl.{head}"
        text = tr(key, v=arg)
        out.append(text if text != key else str(code))
    return out


def _mono(widget: QPlainTextEdit) -> None:
    f = QFont("Consolas")
    f.setStyleHint(QFont.StyleHint.Monospace)
    f.setPointSize(9)
    widget.setFont(f)


class RemoteProfilesDialog(QDialog):
    """Edit the list of SSH servers; :attr:`profiles` holds the result after accept()."""

    def __init__(self, profiles: list[RemoteProfile], parent: QWidget | None = None,
                 runner=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("rem.servers_title"))
        self.profiles = [copy.deepcopy(p) for p in profiles]
        self._runner = runner
        self._current = -1
        self._task: RemoteTask | None = None
        self._test_session: RemoteSession | None = None

        root = QVBoxLayout(self)
        help_lbl = QLabel(tr("rem.help"))
        help_lbl.setWordWrap(True)
        root.addWidget(help_lbl)
        body = QHBoxLayout()
        root.addLayout(body, 1)

        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.setMaximumWidth(180)
        left.addWidget(self.list, 1)
        btns = QHBoxLayout()
        self.btn_new = QPushButton(tr("rem.new"))
        self.btn_copy = QPushButton(tr("rem.copy"))
        self.btn_del = QPushButton(tr("rem.delete"))
        for b in (self.btn_new, self.btn_copy, self.btn_del):
            btns.addWidget(b)
        left.addLayout(btns)
        body.addLayout(left)

        self.form_box = QWidget()
        form = QFormLayout(self.form_box)
        self.ed_name = QLineEdit()
        self.ed_host = QLineEdit()
        self.ed_user = QLineEdit()
        self.sp_port = QSpinBox()
        self.sp_port.setRange(1, 65535)
        self.ed_key = QLineEdit()
        self.ed_key.setToolTip(tr("rem.f.key_tip"))
        key_row = QHBoxLayout()
        key_row.addWidget(self.ed_key, 1)
        self.btn_key = QPushButton(tr("rem.f.browse"))
        key_row.addWidget(self.btn_key)
        self.cb_sched = QComboBox()
        for s in SCHEDULERS:
            self.cb_sched.addItem(tr(f"rem.sched.{s}"), s)
        self.ed_orca = QLineEdit()
        self.ed_orca.setPlaceholderText("/opt/orca_6_1_1/orca")
        self.ed_orca.setToolTip(tr("rem.f.orca_tip"))
        self._detected_ver = ""
        ver_row = QHBoxLayout()
        self.cb_orca_ver = QComboBox()
        self.cb_orca_ver.addItem(tr("rem.orca_ver.auto"), "")
        self.cb_orca_ver.addItem(tr("rem.orca_ver.6"), "6")
        self.cb_orca_ver.addItem(tr("rem.orca_ver.7"), "7")
        self.lbl_orca_ver = QLabel()
        self.lbl_orca_ver.setStyleSheet("color:#475569")
        ver_row.addWidget(self.cb_orca_ver)
        ver_row.addWidget(self.lbl_orca_ver, 1)
        self.ed_env = QPlainTextEdit()
        self.ed_env.setPlaceholderText("module load orca/6.1.1")
        self.ed_env.setToolTip(tr("rem.f.env_tip"))
        self.ed_env.setMaximumHeight(64)
        _mono(self.ed_env)
        self.ed_dir = QLineEdit()
        self.ed_dir.setToolTip(tr("rem.f.dir_tip"))
        self.ed_queue = QLineEdit()
        self.ed_account = QLineEdit()
        self.ed_wall = QLineEdit()
        self.ed_wall.setToolTip(tr("rem.f.walltime_tip"))
        self.ed_scratch = QLineEdit()
        self.ed_scratch.setToolTip(tr("rem.f.scratch_tip"))
        self.ed_extra = QPlainTextEdit()
        self.ed_extra.setPlaceholderText("#SBATCH --exclusive")
        self.ed_extra.setToolTip(tr("rem.f.extra_tip"))
        self.ed_extra.setMaximumHeight(56)
        _mono(self.ed_extra)
        form.addRow(tr("rem.f.name"), self.ed_name)
        form.addRow(tr("rem.f.host"), self.ed_host)
        form.addRow(tr("rem.f.user"), self.ed_user)
        form.addRow(tr("rem.f.port"), self.sp_port)
        form.addRow(tr("rem.f.key"), key_row)
        form.addRow(tr("rem.f.scheduler"), self.cb_sched)
        form.addRow(tr("rem.f.orca"), self.ed_orca)
        form.addRow(tr("rem.f.orca_version"), ver_row)
        form.addRow(tr("rem.f.env"), self.ed_env)
        form.addRow(tr("rem.f.dir"), self.ed_dir)
        form.addRow(tr("rem.f.queue"), self.ed_queue)
        form.addRow(tr("rem.f.account"), self.ed_account)
        form.addRow(tr("rem.f.walltime"), self.ed_wall)
        form.addRow(tr("rem.f.scratch"), self.ed_scratch)
        form.addRow(tr("rem.f.extra"), self.ed_extra)
        tpl_row = QHBoxLayout()
        self.btn_tpl = QPushButton(tr("rem.tpl.import"))
        self.btn_tpl.setToolTip(tr("rem.tpl.import_tip"))
        self.btn_tpl_clear = QPushButton(tr("rem.tpl.clear"))
        self.lbl_tpl = QLabel()
        self.lbl_tpl.setWordWrap(True)
        self.lbl_tpl.setStyleSheet("color:#475569")
        tpl_row.addWidget(self.btn_tpl)
        tpl_row.addWidget(self.btn_tpl_clear)
        tpl_row.addWidget(self.lbl_tpl, 1)
        form.addRow(tr("rem.tpl.label"), tpl_row)
        self._template = ""
        test_row = QHBoxLayout()
        self.btn_test = QPushButton(tr("rem.test"))
        test_row.addWidget(self.btn_test)
        test_row.addStretch(1)
        form.addRow(test_row)
        self.lbl_status = QLabel()
        self.lbl_status.setWordWrap(True)
        form.addRow(self.lbl_status)
        body.addWidget(self.form_box, 1)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        root.addWidget(self.buttons)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)

        self.list.currentRowChanged.connect(self._select)
        self.btn_new.clicked.connect(self._new)
        self.btn_copy.clicked.connect(self._copy)
        self.btn_del.clicked.connect(self._delete)
        self.btn_key.clicked.connect(self._browse_key)
        self.btn_test.clicked.connect(self._test)
        self.btn_tpl.clicked.connect(self._import_template)
        self.btn_tpl_clear.clicked.connect(lambda: self._set_template(""))
        self.ed_name.textEdited.connect(self._name_edited)
        self.ed_orca.textEdited.connect(self._orca_path_edited)
        self.cb_sched.currentIndexChanged.connect(self._sched_changed)
        self.cb_orca_ver.currentIndexChanged.connect(self._update_orca_ver_label)

        for p in self.profiles:
            self.list.addItem(p.name)
        if self.profiles:
            self.list.setCurrentRow(0)
        self._update_enabled()
        self.resize(760, 560)

    # ------------------------------------------------------------------ form <-> profile
    def _store(self) -> None:
        if not 0 <= self._current < len(self.profiles):
            return
        p = self.profiles[self._current]
        p.name = self.ed_name.text().strip()
        p.host = self.ed_host.text().strip()
        p.user = self.ed_user.text().strip()
        p.port = self.sp_port.value()
        p.identity_file = self.ed_key.text().strip()
        p.scheduler = str(self.cb_sched.currentData())
        p.orca_path = self.ed_orca.text().strip()
        p.env_setup = self.ed_env.toPlainText().strip()
        p.remote_dir = self.ed_dir.text().strip() or "~/orcanvas_jobs"
        p.queue = self.ed_queue.text().strip()
        p.account = self.ed_account.text().strip()
        p.walltime = self.ed_wall.text().strip()
        p.scratch_dir = self.ed_scratch.text().strip()
        p.extra_directives = self.ed_extra.toPlainText().strip()
        p.job_template = self._template
        ver_choice = str(self.cb_orca_ver.currentData() or "")
        p.orca_version = ver_choice if ver_choice in ("6", "7") else self._detected_ver

    def _load(self, p: RemoteProfile) -> None:
        self.ed_name.setText(p.name)
        self.ed_host.setText(p.host)
        self.ed_user.setText(p.user)
        self.sp_port.setValue(p.port)
        self.ed_key.setText(p.identity_file)
        self.cb_sched.setCurrentIndex(max(0, self.cb_sched.findData(p.scheduler)))
        self.ed_orca.setText(p.orca_path)
        self.ed_env.setPlainText(p.env_setup)
        self.ed_dir.setText(p.remote_dir)
        self.ed_queue.setText(p.queue)
        self.ed_account.setText(p.account)
        self.ed_wall.setText(p.walltime)
        self.ed_scratch.setText(p.scratch_dir)
        self.ed_extra.setPlainText(p.extra_directives)
        self._set_template(p.job_template, adopt=False)
        if p.orca_version in ("6", "7"):
            self._detected_ver = ""
            self.cb_orca_ver.setCurrentIndex(max(0, self.cb_orca_ver.findData(p.orca_version)))
        else:
            self._detected_ver = p.orca_version
            self.cb_orca_ver.setCurrentIndex(0)
        self._update_orca_ver_label()
        self._sched_changed()

    def _orca_path_edited(self, _text: str) -> None:
        self._detected_ver = ""
        self._update_orca_ver_label()

    def _update_orca_ver_label(self) -> None:
        is_auto = not str(self.cb_orca_ver.currentData() or "")
        self.lbl_orca_ver.setVisible(is_auto)
        if is_auto:
            if self._detected_ver:
                self.lbl_orca_ver.setText(tr("rem.orca_ver.detected", v=self._detected_ver))
            else:
                self.lbl_orca_ver.setText(tr("rem.orca_ver.unknown"))

    def _select(self, row: int) -> None:
        self._store()
        self._current = row
        if 0 <= row < len(self.profiles):
            self._load(self.profiles[row])
        self.lbl_status.clear()
        self._update_enabled()

    def _update_enabled(self) -> None:
        has = 0 <= self._current < len(self.profiles)
        self.form_box.setEnabled(has)
        self.btn_copy.setEnabled(has)
        self.btn_del.setEnabled(has)

    def _sched_changed(self) -> None:
        queued = self.cb_sched.currentData() != "direct"
        templ = bool(self._template.strip())          # the template brings these
        for w in (self.ed_queue, self.ed_account, self.ed_wall, self.ed_extra):
            w.setEnabled(queued and not templ)
        self.ed_env.setEnabled(not templ)

    def _import_template(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("rem.tpl.import"), str(Path.home()),
                                              tr("rem.tpl.filter"))
        if not path:
            return
        try:
            text = read_text(path)
        except OSError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        self._set_template(text)

    def _set_template(self, text: str, adopt: bool = True) -> None:
        """Keep a job script template; ``adopt``: take the scheduler and ORCA path from it."""
        from orcanvas.runtime.jobscript import parse_job_script

        self._template = text.replace("\r\n", "\n").replace("\r", "\n")
        self.btn_tpl_clear.setEnabled(bool(self._template.strip()))
        if not self._template.strip():
            self.lbl_tpl.setText(tr("rem.tpl.none"))
        else:
            parsed = parse_job_script(self._template)
            self.lbl_tpl.setText(tr("rem.tpl.summary", text=parsed.summary()))
            self.lbl_tpl.setToolTip("\n".join(template_messages(parsed.please_check + parsed.warnings)))
            if adopt:
                if parsed.orcanvas_scheduler:
                    self.cb_sched.setCurrentIndex(max(0, self.cb_sched.findData(parsed.orcanvas_scheduler)))
                if parsed.orca_binary.startswith("/") and not self.ed_orca.text().strip():
                    self.ed_orca.setText(parsed.orca_binary)
        self._sched_changed()

    def _name_edited(self, text: str) -> None:
        item = self.list.item(self._current)
        if item is not None:
            item.setText(text)

    def _unique(self, base: str) -> str:
        names = {p.name for p in self.profiles}
        name, i = base, 2
        while name in names:
            name, i = f"{base} {i}", i + 1
        return name

    def _add(self, p: RemoteProfile) -> None:
        self._store()
        self.profiles.append(p)
        self.list.addItem(p.name)
        self.list.setCurrentRow(len(self.profiles) - 1)
        self.ed_name.setFocus()

    def _new(self) -> None:
        self._add(RemoteProfile(name=self._unique(tr("rem.unnamed"))))

    def _copy(self) -> None:
        self._store()
        p = copy.deepcopy(self.profiles[self._current])
        p.name = self._unique(p.name)
        p.id = _new_id()                      # a copy is another server: its jobs must not mix
        self._add(p)

    def _delete(self) -> None:
        row = self._current
        if not 0 <= row < len(self.profiles):
            return
        self._current = -1
        del self.profiles[row]
        self.list.takeItem(row)
        if self.profiles:
            self.list.setCurrentRow(min(row, len(self.profiles) - 1))
        self._update_enabled()

    def _browse_key(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("rem.f.key"), str(Path.home() / ".ssh"))
        if path:
            self.ed_key.setText(path)

    def _test(self) -> None:
        self._store()
        p = copy.deepcopy(self.profiles[self._current])
        bad = [c for c in p.problems() if c not in ("no_name", "orca_not_absolute")]
        if bad:
            self.lbl_status.setText("；".join(tr(f"rem.prob.{c}") for c in bad))
            return
        self.lbl_status.setText(tr("rem.testing", host=p.host))
        self.btn_test.setEnabled(False)
        sess = RemoteSession(p, runner=self._runner)
        self._test_session = sess
        task = RemoteTask(sess.test, self)
        task.done.connect(lambda res, err, p=p: self._tested(p, res, err))
        self._task = task
        task.start()

    def done(self, result: int) -> None:  # noqa: D401 - Qt override
        """Closing while a connection test runs stops it first (no thread left running)."""
        if self._task is not None and self._task.isRunning():
            if self._test_session is not None:
                self._test_session.abort()
            self._task.wait(10000)
        super().done(result)

    def _tested(self, p: RemoteProfile, res, err) -> None:
        self._task = None
        self.btn_test.setEnabled(True)
        if err is not None:
            self.lbl_status.setText(remote_error_text(err, p))
            return
        word = {"ok": tr("rem.test.ok_word")}
        status = tr(
            "rem.test.ok",
            **{
                k: word.get(res.get(k, ""), tr("rem.test.missing_word"))
                for k in ("orca", "scheduler", "mpi", "dir")
            },
        )
        ver = str(res.get("orca_version", "") or "").strip()
        if ver:
            status += " " + tr("tool.orca_version", v=ver)
            for idx, live in enumerate(self.profiles):
                if live.id == p.id:
                    live.orca_version = ver
                    if idx == self._current:
                        self._detected_ver = ver
                        self.cb_orca_ver.setCurrentIndex(0)
                        self._update_orca_ver_label()
                    break
        self.lbl_status.setText(status)

    def _accept(self) -> None:
        self._store()
        names = [p.name for p in self.profiles]
        for p in self.profiles:
            if names.count(p.name) > 1:
                QMessageBox.warning(self, self.windowTitle(), tr("rem.dup_name", name=p.name))
                return
            bad = p.problems()
            if bad:
                self.list.setCurrentRow(self.profiles.index(p))
                QMessageBox.warning(self, self.windowTitle(),
                                    f"{p.name or '?'}：" + "；".join(tr(f"rem.prob.{c}") for c in bad))
                return
        self.accept()


class RemoteSubmitDialog(QDialog):
    """Pick a server, look at (and edit) the job script, submit; emits :attr:`submitted`."""

    submitted = Signal(object)          # RemoteJob

    def __init__(self, inp_path: str | Path, profiles: list[RemoteProfile], parent: QWidget | None = None,
                 last_profile: str = "", runner=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("rem.submit_title"))
        self.inp = Path(inp_path)
        self.profiles = list(profiles)
        self._runner = runner
        self._task: RemoteTask | None = None
        self._script_edited = False

        root = QVBoxLayout(self)
        form = QFormLayout()
        self.lbl_inp = QLabel(str(self.inp))
        self.lbl_inp.setWordWrap(True)
        form.addRow(tr("rem.input"), self.lbl_inp)
        self.cb_server = QComboBox()
        for p in self.profiles:
            self.cb_server.addItem(f"{p.name}  ({p.target})", p.name)
        idx = self.cb_server.findData(last_profile)
        self.cb_server.setCurrentIndex(max(0, idx))
        form.addRow(tr("rem.server"), self.cb_server)
        root.addLayout(form)
        self.lbl_info = QLabel()
        self.lbl_info.setWordWrap(True)
        root.addWidget(self.lbl_info)
        root.addWidget(QLabel(tr("rem.script")))
        self.script = QPlainTextEdit()
        _mono(self.script)
        self.script.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        root.addWidget(self.script, 1)
        self.lbl_status = QLabel()
        self.lbl_status.setWordWrap(True)
        root.addWidget(self.lbl_status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.btn_diff = self.buttons.addButton(tr("rem.tpl.diff"), QDialogButtonBox.ButtonRole.HelpRole)
        self.btn_diff.clicked.connect(self._show_diff)
        self._diff = ""
        self.btn_submit = self.buttons.addButton(tr("rem.submit"), QDialogButtonBox.ButtonRole.AcceptRole)
        root.addWidget(self.buttons)
        self.buttons.rejected.connect(self.reject)
        self.btn_submit.clicked.connect(self._submit)
        self.cb_server.currentIndexChanged.connect(self._refresh)
        self.script.textChanged.connect(self._mark_edited)
        self._refresh()
        self.resize(720, 560)

    @property
    def profile(self) -> RemoteProfile | None:
        name = self.cb_server.currentData()
        return next((p for p in self.profiles if p.name == name), None)

    def _mark_edited(self) -> None:
        self._script_edited = True

    def _plan(self) -> tuple[list[Path], list[Path], int, int, bool, list[str], list[str]]:
        from orcanvas.runtime.jobs import followup_of

        text = read_text(self.inp)
        n, mb = input_resources(text)
        use_gpu = input_uses_gpu(text)
        problems: list[str] = []
        fu = followup_of(self.inp, problems)
        chain = [fu] if fu is not None else []
        found, missing = file_references(self.inp)
        uploads = [u for u in found if u not in chain]
        return uploads, chain, n, mb, use_gpu, missing, problems

    def _refresh(self) -> None:
        p = self.profile
        if p is None:
            self.btn_submit.setEnabled(False)
            self.lbl_info.setText(tr("rem.no_servers"))
            return
        try:
            uploads, chain, n, mb, use_gpu, missing, fu_problems = self._plan()
        except OSError as exc:
            self.lbl_info.setText(str(exc))
            self.btn_submit.setEnabled(False)
            return
        lines = [tr("rem.resources", n=n, mb=mb),
                 tr("rem.files", names=", ".join([self.inp.name, *(c.name for c in chain), *(u.name for u in uploads)]))]
        if chain:
            lines.append(tr("rem.followup", name=chain[0].name))
        warn = "<span style='color:#b45309'>{}</span>"
        if missing:
            lines.append(warn.format(tr("rem.missing_files", names=", ".join(missing))))
        if fu_problems:
            lines.append(warn.format(tr("jobs.followup_mismatch", name=self.inp.stem + "_sp.inp")))
        bad = p.problems()
        if bad:
            lines.append("<span style='color:#dc2626'>" + "；".join(tr(f"rem.prob.{c}") for c in bad) + "</span>")
        self._diff = ""
        if p.job_template.strip():
            res = template_job_script(p, self.inp.name, n, mb, [u.name for u in uploads], [c.name for c in chain],
                                      use_gpu=use_gpu)
            self._diff = res.diff
            lines.append(tr("rem.tpl.used"))
            for msg in template_messages(res.notes):
                lines.append(msg)
            for msg in template_messages(res.warnings + res.please_check):
                lines.append(warn.format(msg))
            text = res.text
        else:
            for msg in template_messages(gpu_directive_notes(p, use_gpu)):
                lines.append(warn.format(msg))
            text = job_script(p, self.inp.name, n, mb, [u.name for u in uploads], [c.name for c in chain],
                              use_gpu=use_gpu)
        self.btn_diff.setVisible(bool(self._diff))
        self.lbl_info.setText("<br>".join(lines))
        self.btn_submit.setEnabled(not bad)
        self.script.blockSignals(True)
        self.script.setPlainText(text)
        self.script.blockSignals(False)
        self._script_edited = False

    def _show_diff(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("rem.tpl.diff"))
        lay = QVBoxLayout(dlg)
        view = QPlainTextEdit(self._diff)
        view.setReadOnly(True)
        view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        _mono(view)
        lay.addWidget(view)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        box.rejected.connect(dlg.reject)
        lay.addWidget(box)
        dlg.resize(760, 520)
        dlg.exec()

    def _submit(self) -> None:
        p = self.profile
        if p is None:
            return
        script = self.script.toPlainText() if self._script_edited else None
        self.btn_submit.setEnabled(False)
        self.cb_server.setEnabled(False)
        self.lbl_status.setText(tr("rem.submitting"))
        prof = copy.deepcopy(p)
        task = RemoteTask(lambda: RemoteSession(prof, runner=self._runner).submit(self.inp, script), self)
        task.done.connect(lambda res, err: self._done(prof, res, err))
        self._task = task
        task.start()

    def done(self, result: int) -> None:  # noqa: D401 - Qt override
        """The dialog stays open while it submits: the job would be lost from the list."""
        if self._task is not None and self._task.isRunning():
            self.lbl_status.setText(tr("rem.wait_submit"))
            return
        super().done(result)

    def _done(self, prof: RemoteProfile, job: RemoteJob | None, err) -> None:
        self._task = None
        if err is not None:
            self.lbl_status.setText(remote_error_text(err, prof))
            self.btn_submit.setEnabled(True)
            self.cb_server.setEnabled(True)
            return
        self.submitted.emit(job)
        self.accept()


class RemoteBatchTask(QThread):
    """Submit several inputs one after another; ``item(row, job, error)`` after each, then ``finished``."""

    item = Signal(int, object, object)

    def __init__(self, profile: RemoteProfile, inputs: list[Path], runner=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._profile = profile
        self._inputs = list(inputs)
        self._runner = runner
        self._stop = False

    def stop(self) -> None:
        """Submit no further inputs (the one being uploaded finishes)."""
        self._stop = True

    def run(self) -> None:
        sess = RemoteSession(self._profile, runner=self._runner)
        for row, inp in enumerate(self._inputs):
            if self._stop:
                break
            try:
                job, err = sess.submit(inp), None
            except Exception as exc:                # noqa: BLE001 - shown in the row
                job, err = None, exc
            self.item.emit(row, job, err)
            if isinstance(err, RemoteError) and err.code in ("auth", "host_key", "resolve", "connect", "profile", "timeout", "no_ssh"):
                break                                # the server, not this input: the rest would fail the same way


class RemoteBatchSubmitDialog(QDialog):
    """Submit several ORCA inputs to one server, each as its own job (e.g. a set of conformers)."""

    submitted = Signal(object)          # RemoteJob, once per input

    COLS = ("file", "cores", "files", "state")

    def __init__(self, inputs: list[str | Path], profiles: list[RemoteProfile], parent: QWidget | None = None,
                 last_profile: str = "", runner=None) -> None:
        from PySide6.QtWidgets import QHeaderView, QTableWidget

        super().__init__(parent)
        self.setWindowTitle(tr("rem.batch_title"))
        self.inputs = [Path(p) for p in dict.fromkeys(str(p) for p in inputs)]
        self.profiles = list(profiles)
        self._runner = runner
        self._task: RemoteBatchTask | None = None
        self.jobs: dict[int, RemoteJob] = {}
        self.errors: dict[int, str] = {}

        root = QVBoxLayout(self)
        form = QFormLayout()
        self.cb_server = QComboBox()
        for p in self.profiles:
            self.cb_server.addItem(f"{p.name}  ({p.target})", p.name)
        self.cb_server.setCurrentIndex(max(0, self.cb_server.findData(last_profile)))
        form.addRow(tr("rem.server"), self.cb_server)
        root.addLayout(form)
        self.lbl_info = QLabel()
        self.lbl_info.setWordWrap(True)
        root.addWidget(self.lbl_info)
        self.table = QTableWidget(len(self.inputs), len(self.COLS))
        self.table.setHorizontalHeaderLabels([tr(f"rem.batch.col.{c}") for c in self.COLS])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        root.addWidget(self.table, 1)
        self.lbl_status = QLabel()
        self.lbl_status.setWordWrap(True)
        root.addWidget(self.lbl_status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.btn_submit = self.buttons.addButton(tr("rem.batch_submit", n=len(self.inputs)),
                                                 QDialogButtonBox.ButtonRole.AcceptRole)
        self.btn_stop = self.buttons.addButton(tr("rem.batch_stop"), QDialogButtonBox.ButtonRole.ActionRole)
        self.btn_stop.setVisible(False)
        self.btn_submit.clicked.connect(self._submit)
        self.btn_stop.clicked.connect(self._stop)
        self.buttons.rejected.connect(self.reject)
        root.addWidget(self.buttons)
        self.cb_server.currentIndexChanged.connect(self._refresh)
        self._fill_rows()
        self._refresh()
        self.resize(820, 480)

    @property
    def profile(self) -> RemoteProfile | None:
        name = self.cb_server.currentData()
        return next((p for p in self.profiles if p.name == name), None)

    def _cell(self, row: int, col: int, text: str, tip: str = "", color: str = "") -> None:
        from PySide6.QtGui import QBrush, QColor
        from PySide6.QtWidgets import QTableWidgetItem

        it = QTableWidgetItem(text)
        if tip:
            it.setToolTip(tip)
        if color:
            it.setForeground(QBrush(QColor(color)))
        self.table.setItem(row, col, it)

    def _fill_rows(self) -> None:
        from orcanvas.io.textenc import encoding_of
        from orcanvas.runtime.jobs import followup_of

        self._blocked: set[int] = set()
        self._any_gpu = False
        for row, inp in enumerate(self.inputs):
            self._cell(row, 0, inp.name, str(inp))
            try:
                text = read_text(inp)
                n, mb = input_resources(text)
                if input_uses_gpu(text):
                    self._any_gpu = True
                found, missing = file_references(inp)
                fu = followup_of(inp)
            except OSError as exc:
                self._cell(row, 1, "")
                self._cell(row, 3, str(exc), color="#dc2626")
                self._blocked.add(row)
                continue
            self._cell(row, 1, tr("rem.batch.cores", n=n, mb=mb))
            names = [*([fu.name] if fu is not None else []), *(u.name for u in found if u != fu)]
            notes = ", ".join(names) if names else "—"
            if missing:
                self._cell(row, 2, notes + "  " + tr("rem.batch.missing", names=", ".join(missing)),
                           tr("rem.missing_files", names=", ".join(missing)), "#b45309")
            else:
                self._cell(row, 2, notes)
            if encoding_of(inp) != "utf-8":
                self._cell(row, 3, tr("rem.batch.encoding"), tr("rem.err.input_encoding", detail=inp.name, target=""),
                           "#dc2626")
                self._blocked.add(row)
            else:
                self._cell(row, 3, tr("rem.batch.ready"))

    def _refresh(self) -> None:
        p = self.profile
        if p is None:
            self.lbl_info.setText(tr("rem.no_servers"))
            self.btn_submit.setEnabled(False)
            return
        bad = p.problems()
        lines = [tr("rem.batch_info", n=len(self.inputs) - len(self._blocked))]
        if p.job_template.strip():
            lines.append(tr("rem.tpl.used"))
        if self._any_gpu:
            notes = gpu_directive_notes(p, True)
            if p.job_template.strip():
                from orcanvas.runtime.jobscript import has_gpu_request, parse_job_script

                parsed = parse_job_script(p.job_template)
                if has_gpu_request(parsed.header_lines):
                    notes = []
                elif parsed.scheduler == "tianhe" and not notes:
                    notes = ["gpu_syntax_unknown"]
            for msg in template_messages(notes):
                lines.append(f"<span style='color:#b45309'>{msg}</span>")
        if bad:
            lines.append("<span style='color:#dc2626'>" + "；".join(tr(f"rem.prob.{c}") for c in bad) + "</span>")
        self.lbl_info.setText("<br>".join(lines))
        self.btn_submit.setEnabled(not bad and bool(self.to_submit()) and self._task is None)

    def to_submit(self) -> list[int]:
        return [r for r in range(len(self.inputs)) if r not in self._blocked and r not in self.jobs]

    def _submit(self) -> None:
        p = self.profile
        rows = self.to_submit()
        if p is None or not rows:
            return
        self.btn_submit.setEnabled(False)
        self.cb_server.setEnabled(False)
        self.btn_stop.setVisible(True)
        prof = copy.deepcopy(p)
        self._rows = rows
        for r in rows:
            self.errors.pop(r, None)
            self._cell(r, 3, tr("rem.batch.waiting"))
        self._cell(rows[0], 3, tr("rem.submitting"))
        task = RemoteBatchTask(prof, [self.inputs[r] for r in rows], self._runner, self)
        task.item.connect(lambda i, job, err: self._item_done(prof, i, job, err))
        task.finished.connect(self._all_done)
        self._task = task
        task.start()

    def _item_done(self, prof: RemoteProfile, i: int, job, err) -> None:
        row = self._rows[i]
        if err is not None:
            text = remote_error_text(err, prof)
            self.errors[row] = text
            self._cell(row, 3, tr("rem.batch.failed"), text, "#dc2626")
        else:
            self.jobs[row] = job
            self._cell(row, 3, tr("rem.batch.done", id=job.job_id), job.remote_dir, "#15803d")
            self.submitted.emit(job)
        if i + 1 < len(self._rows):
            self._cell(self._rows[i + 1], 3, tr("rem.submitting"))

    def _stop(self) -> None:
        if self._task is not None:
            self._task.stop()
            self.lbl_status.setText(tr("rem.batch_stopping"))

    def _all_done(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.wait()                      # owned by the dialog; deleteLater here crashed (see panel)
        self.btn_stop.setVisible(False)
        for r in self._rows:
            if r not in self.jobs and r not in self.errors:
                self._cell(r, 3, tr("rem.batch.not_sent"))
        self.lbl_status.setText(tr("rem.batch_summary", ok=len(self.jobs), failed=len(self.errors),
                                   total=len(self._rows)))
        self.cb_server.setEnabled(True)
        # inputs that failed or were not sent can be tried again
        if self.to_submit():
            self.btn_submit.setText(tr("rem.batch_retry", n=len(self.to_submit())))
            self.btn_submit.setEnabled(True)

    def done(self, result: int) -> None:  # noqa: D401 - Qt override
        if self._task is not None and self._task.isRunning():
            self.lbl_status.setText(tr("rem.wait_submit"))
            return
        super().done(result)


def _human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


class RemoteBrowserDialog(QDialog):
    """Browse a server's folders and download files, e.g. results of jobs submitted outside Orcanvas."""

    open_file = Signal(str)             # a downloaded file to open

    OPENABLE = (".out", ".log", ".xyz", ".hess", ".inp", ".cube", ".cub", ".allxyz", ".molden", ".fchk", ".fch",
                ".trj")
    #: ask before downloading more than this at once (the same limit as fetching a job's results)
    ASK_TOTAL_BYTES = 500 * 1024 * 1024

    def __init__(self, profiles: list[RemoteProfile], parent: QWidget | None = None, last_profile: str = "",
                 local_dir: str | Path = "", runner=None) -> None:
        from PySide6.QtWidgets import (
            QAbstractItemView,
            QCheckBox,
            QHeaderView,
            QTableWidget,
        )

        super().__init__(parent)
        self.setWindowTitle(tr("rem.browse_title"))
        self.profiles = list(profiles)
        self._runner = runner
        self._task: RemoteTask | None = None
        self._session: RemoteSession | None = None
        self._closing = False
        self.local_dir = Path(local_dir) if local_dir else Path.home()
        self.where = ""
        self.entries: list[tuple[str, bool, int, float]] = []
        self.downloaded: list[Path] = []

        root = QVBoxLayout(self)
        top = QHBoxLayout()
        self.cb_server = QComboBox()
        for p in self.profiles:
            self.cb_server.addItem(f"{p.name}  ({p.target})", p.name)
        self.cb_server.setCurrentIndex(max(0, self.cb_server.findData(last_profile)))
        top.addWidget(QLabel(tr("rem.server")))
        top.addWidget(self.cb_server, 1)
        root.addLayout(top)
        nav = QHBoxLayout()
        self.btn_up = QPushButton(tr("rem.browse_up"))
        self.btn_home = QPushButton(tr("rem.browse_jobs"))
        self.ed_path = QLineEdit()
        self.btn_go = QPushButton(tr("rem.browse_go"))
        for w in (self.btn_up, self.btn_home):
            nav.addWidget(w)
        nav.addWidget(self.ed_path, 1)
        nav.addWidget(self.btn_go)
        root.addLayout(nav)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([tr("rem.browse.name"), tr("rem.browse.size"), tr("rem.browse.time")])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table, 1)
        dl = QHBoxLayout()
        dl.addWidget(QLabel(tr("rem.browse_to")))
        self.ed_local = QLineEdit(str(self.local_dir))
        btn_pick = QPushButton("…")
        btn_pick.setFixedWidth(32)
        btn_pick.clicked.connect(self._pick_local)
        dl.addWidget(self.ed_local, 1)
        dl.addWidget(btn_pick)
        self.chk_open = QCheckBox(tr("rem.browse_open"))
        self.chk_open.setChecked(True)
        dl.addWidget(self.chk_open)
        root.addLayout(dl)
        self.lbl_status = QLabel()
        self.lbl_status.setWordWrap(True)
        root.addWidget(self.lbl_status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.btn_download = self.buttons.addButton(tr("rem.browse_download"), QDialogButtonBox.ButtonRole.ActionRole)
        self.btn_download.setEnabled(False)
        self.buttons.rejected.connect(self.reject)
        root.addWidget(self.buttons)

        self.btn_up.clicked.connect(self.go_up)
        self.btn_home.clicked.connect(lambda: self.browse(""))
        self.btn_go.clicked.connect(lambda: self.browse(self.ed_path.text()))
        self.ed_path.returnPressed.connect(lambda: self.browse(self.ed_path.text()))
        self.table.cellDoubleClicked.connect(self._double_clicked)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.btn_download.clicked.connect(self.download_selected)
        self.cb_server.currentIndexChanged.connect(lambda _i: self.browse(""))
        self.resize(760, 560)
        if self.profile is not None:
            self.browse("")
        else:
            self.lbl_status.setText(tr("rem.no_servers"))

    @property
    def profile(self) -> RemoteProfile | None:
        name = self.cb_server.currentData()
        return next((p for p in self.profiles if p.name == name), None)

    def _busy(self, on: bool, text: str = "") -> None:
        for w in (self.cb_server, self.btn_up, self.btn_home, self.btn_go, self.ed_path, self.table):
            w.setEnabled(not on)
        self.btn_download.setEnabled(not on and bool(self.selected_files()))
        if text:
            self.lbl_status.setText(text)

    def _run(self, fn, then) -> None:
        prof = copy.deepcopy(self.profile)
        self._busy(True, tr("rem.browse_working"))
        sess = RemoteSession(prof, runner=self._runner)
        self._session = sess
        task = RemoteTask(lambda: fn(sess), self)

        def finish(res, err):
            task.wait()
            self._task = None
            self._session = None
            if self._closing:
                return
            self._busy(False)
            if err is not None:
                self.lbl_status.setText(remote_error_text(err, prof))
            else:
                then(res)

        task.done.connect(finish)
        self._task = task
        task.start()

    # ------------------------------------------------------------------ browsing
    def browse(self, path: str) -> None:
        if self.profile is None or self._task is not None:
            return
        self._run(lambda sess: sess.list_dir(path), self._show)

    def go_up(self) -> None:
        if self.where and self.where != "/":
            self.browse(str(PurePosixPath(self.where).parent))

    def _show(self, res) -> None:
        import datetime

        from PySide6.QtWidgets import QTableWidgetItem

        self.where, self.entries = res
        self.ed_path.setText(self.where)
        self.table.setRowCount(len(self.entries))
        for row, (name, is_dir, size, mtime) in enumerate(self.entries):
            it = QTableWidgetItem(("📁 " if is_dir else "") + name)
            self.table.setItem(row, 0, it)
            self.table.setItem(row, 1, QTableWidgetItem("" if is_dir else _human_size(size)))
            when = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M") if mtime else ""
            self.table.setItem(row, 2, QTableWidgetItem(when))
        n_files = sum(1 for e in self.entries if not e[1])
        self.lbl_status.setText(tr("rem.browse_count", dirs=len(self.entries) - n_files, files=n_files))

    def _double_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self.entries):
            name, is_dir, _s, _m = self.entries[row]
            if is_dir:
                self.browse(str(PurePosixPath(self.where) / name))
            else:
                self.table.selectRow(row)
                self.download_selected()

    def selected_files(self) -> list[tuple[str, int]]:
        rows = sorted({i.row() for i in self.table.selectedItems()})
        return [(self.entries[r][0], self.entries[r][2]) for r in rows if r < len(self.entries) and not self.entries[r][1]]

    def _selection_changed(self) -> None:
        files = self.selected_files()
        self.btn_download.setEnabled(bool(files) and self._task is None)
        if files:
            self.lbl_status.setText(tr("rem.browse_selected", n=len(files),
                                       size=_human_size(sum(s for _n, s in files))))

    def _pick_local(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("rem.browse_to"), self.ed_local.text())
        if d:
            self.ed_local.setText(d)

    # ------------------------------------------------------------------ download
    def download_selected(self, *, confirm=None, confirm_big=None) -> None:
        files = self.selected_files()
        if not files or self._task is not None:
            return
        local = Path(self.ed_local.text().strip() or str(self.local_dir))
        existing = [n for n, _s in files if (local / n).exists()]
        ask = confirm or (lambda names: QMessageBox.question(
            self, tr("rem.browse_title"), tr("rem.browse_overwrite", names=", ".join(names[:6]))
            + ("…" if len(names) > 6 else "")) == QMessageBox.StandardButton.Yes)
        if existing and not ask(existing):
            return
        total = sum(s for _n, s in files)
        if total > self.ASK_TOTAL_BYTES:
            # the same question as fetching a job's results (REVIEW_FABLE_4 S10)
            big = confirm_big or (lambda t: QMessageBox.question(
                self, tr("rem.browse_title"), tr("rem.browse_big", n=len(files), size=_human_size(t)))
                == QMessageBox.StandardButton.Yes)
            if not big(total):
                return
        names = [n for n, _s in files]
        where = self.where
        self._run(lambda sess: sess.fetch_files(where, names, local), self._downloaded)

    def _downloaded(self, paths: list[Path]) -> None:
        self.downloaded += paths
        self.lbl_status.setText(tr("rem.browse_done", n=len(paths), folder=str(paths[0].parent) if paths else ""))
        if self.chk_open.isChecked():
            for p in paths:
                if p.suffix.lower() in self.OPENABLE:
                    self.open_file.emit(str(p))

    def shutdown(self, timeout_ms: int = 15000) -> None:
        """Stop a listing or download in progress and wait for its thread (closing the dialog
        or the main window; REVIEW_FABLE_4 B5)."""
        self._closing = True
        task, sess = self._task, self._session
        if sess is not None:
            sess.abort()
        if task is not None:
            task.wait(timeout_ms)

    def done(self, result: int) -> None:  # noqa: D401 - Qt override
        self.shutdown()
        super().done(result)

    def closeEvent(self, event) -> None:  # noqa: D401 - Qt override
        self.shutdown()
        super().closeEvent(event)
