"""Preferences and external-program configuration dialog."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Callable, Sequence

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from orcanvas import orca_versions
from orcanvas.gui.i18n import tr
from orcanvas.gui.icons import make_icon
from orcanvas.runtime.orca_installs import OrcaInstall
from orcanvas.runtime.settings import DEFAULT_BACKGROUND_COLOR, Settings
from orcanvas.runtime.tools import (
    ToolConfig,
    check_tool_status,
    list_wsl_distros,
    orca_version,
    run_test_job,
)

_TOOL_SPECS: tuple[tuple[str, str, str], ...] = (
    ("orca", "ORCA", "/home/<user>/orca_6_1_1/orca"),
    ("orca_plot", "orca_plot", "/home/<user>/orca_6_1_1/orca_plot"),
    ("orca_vpot", "orca_vpot", "/home/<user>/orca_6_1_1/orca_vpot"),
    ("orca_2mkl", "orca_2mkl", "/home/<user>/orca_6_1_1/orca_2mkl"),
)


def derive_companion_tool_path(orca_path: str, tool_name: str, mode: str) -> str:
    """Derive ``orca_plot`` / ``orca_vpot`` / ``orca_2mkl`` path in the same folder as ``orca_path``."""
    raw = orca_path.strip()
    if not raw:
        return ""
    if mode == "wsl":
        parent = str(PurePosixPath(raw).parent)
        return f"{parent.rstrip('/')}/{tool_name}"
    p = Path(raw)
    suffix = p.suffix if p.suffix.lower() == ".exe" else ""
    return str(p.parent / f"{tool_name}{suffix}")


def _translated_check_with_version(cfg: ToolConfig, with_version: bool = False) -> tuple[bool, str, str]:
    """Run :func:`check_tool_status` and translate its result code; also returns detected ORCA version."""
    ok, code, params = check_tool_status(cfg)
    msg = tr(f"tool.{code}", **params).strip()
    detected = ""
    if ok and with_version:
        ver = orca_version(cfg)
        if ver:
            detected = ver
            msg += " " + tr("tool.orca_version", v=ver)
            if not orca_versions.is_tested(ver):
                msg += " " + tr("tool.orca_untested", tested=orca_versions.TESTED_LABEL)
    return ok, msg, detected


def _translated_check(cfg: ToolConfig, with_version: bool = False) -> tuple[bool, str]:
    """Run :func:`check_tool_status` and translate its result code for display; for ORCA
    also say which version it is (and whether Orcanvas is checked against it)."""
    ok, msg, _ = _translated_check_with_version(cfg, with_version=with_version)
    return ok, msg


class _ToolWorker(QThread):
    """Background worker thread for ``check_tool`` and ``run_test_job``."""

    finished_result = Signal(bool, str)

    def __init__(self, fn: Callable[[], tuple[bool, str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            ok, msg = self._fn()
        except Exception as exc:
            ok, msg = False, str(exc)
        self.finished_result.emit(ok, msg)


class _ToolConfigGroup(QGroupBox):
    """Configuration widget group for a single external executable."""

    #: emitted when a check detects an ORCA version: ``(context_id, version)``
    version_detected = Signal(str, str)

    def __init__(
        self,
        tool_key: str,
        title: str,
        wsl_placeholder: str,
        distros: Sequence[str],
        *,
        is_orca: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(title, parent)
        self.tool_key = tool_key
        self._wsl_placeholder = wsl_placeholder
        self._is_orca = is_orca
        self._context_id: str = ""
        self._workers: list[_ToolWorker] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 6, 10, 8)
        outer.setSpacing(5)

        form = QFormLayout()
        form.setSpacing(5)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        # Execution mode
        self.combo_mode = QComboBox()
        if sys.platform == "win32":
            self.combo_mode.addItem(tr("settings.tool.mode_win_native"), "native")
            self.combo_mode.addItem(tr("settings.tool.mode_wsl"), "wsl")
        elif sys.platform == "darwin":
            self.combo_mode.addItem(tr("settings.tool.mode_mac_native"), "native")
        else:
            self.combo_mode.addItem(tr("settings.tool.mode_native"), "native")
        self.combo_mode.currentIndexChanged.connect(self._on_mode_changed)
        form.addRow(tr("settings.tool.mode"), self.combo_mode)

        # Path + Browse + Warning icon
        path_row = QHBoxLayout()
        self.edit_path = QLineEdit()
        self.edit_path.textChanged.connect(self._validate_path)
        path_row.addWidget(self.edit_path, 1)

        self.lbl_warn = QLabel()
        self.lbl_warn.setPixmap(make_icon("warning", 18).pixmap(18, 18))
        self.lbl_warn.setVisible(False)
        path_row.addWidget(self.lbl_warn)

        self.btn_browse = QPushButton(tr("settings.tool.browse"))
        self.btn_browse.clicked.connect(self._browse_path)
        path_row.addWidget(self.btn_browse)
        form.addRow(tr("settings.tool.path"), path_row)

        # WSL distribution
        self.combo_distro = QComboBox()
        self.combo_distro.setEditable(True)
        for d in distros:
            self.combo_distro.addItem(d)
        form.addRow(tr("settings.tool.distro"), self.combo_distro)
        if sys.platform != "win32":                  # WSL exists only on Windows
            form.setRowVisible(self.combo_distro, False)

        # Environment setup command
        self.edit_env = QLineEdit()
        self.edit_env.setPlaceholderText(tr("settings.tool.env_placeholder"))
        form.addRow(tr("settings.tool.env"), self.edit_env)

        outer.addLayout(form)

        # Action row: Test (+ Run Test Job + Auto-fill for ORCA)
        btn_row = QHBoxLayout()
        self.btn_test = QPushButton(tr("settings.tool.test"))
        self.btn_test.clicked.connect(self._run_check_tool)
        btn_row.addWidget(self.btn_test)

        self.btn_run_job: QPushButton | None = None
        self.btn_autofill: QPushButton | None = None
        self.btn_toggle_log: QPushButton | None = None
        self.log_box: QPlainTextEdit | None = None

        if is_orca:
            self.btn_run_job = QPushButton(tr("settings.tool.run_test_job"))
            self.btn_run_job.clicked.connect(self._run_orca_test_job)
            btn_row.addWidget(self.btn_run_job)

            self.btn_autofill = QPushButton(tr("settings.tool.autofill"))
            btn_row.addWidget(self.btn_autofill)

            self.btn_toggle_log = QPushButton(tr("settings.tool.show_log"))
            self.btn_toggle_log.setCheckable(True)
            self.btn_toggle_log.setVisible(False)
            self.btn_toggle_log.toggled.connect(self._toggle_log)
            btn_row.addWidget(self.btn_toggle_log)

        btn_row.addStretch(1)
        outer.addLayout(btn_row)

        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setVisible(False)
        outer.addWidget(self.lbl_status)

        if is_orca:
            self.log_box = QPlainTextEdit()
            self.log_box.setReadOnly(True)
            self.log_box.setMaximumHeight(130)
            self.log_box.setVisible(False)
            outer.addWidget(self.log_box)

        self._on_mode_changed()

    def load_config(self, cfg: ToolConfig) -> None:
        self._mount_root = cfg.mount_root
        self._extra_args = list(cfg.extra_args)
        idx = self.combo_mode.findData(cfg.mode)
        if idx >= 0:
            self.combo_mode.setCurrentIndex(idx)
        self.edit_path.setText(cfg.path)
        self.combo_distro.setCurrentText(cfg.distro)
        self.edit_env.setText(cfg.env_setup)
        self._on_mode_changed()
        self._validate_path()

    def to_config(self) -> ToolConfig:
        mode = str(self.combo_mode.currentData() or "native")
        return ToolConfig(
            mode="wsl" if mode == "wsl" else "native",
            path=self.edit_path.text().strip(),
            distro=self.combo_distro.currentText().strip(),
            env_setup=self.edit_env.text().strip(),
            extra_args=list(getattr(self, "_extra_args", [])),
            mount_root=getattr(self, "_mount_root", "/mnt"),
        )

    def _on_mode_changed(self) -> None:
        is_wsl = self.combo_mode.currentData() == "wsl"
        self.btn_browse.setEnabled(not is_wsl)
        self.combo_distro.setEnabled(is_wsl)
        # the environment line is run by bash (WSL, Linux, macOS); native Windows ignores it
        self.edit_env.setEnabled(is_wsl or sys.platform != "win32")
        if is_wsl:
            self.edit_path.setPlaceholderText(self._wsl_placeholder)
        else:
            win_ph = rf"C:\orca_6_1_1\{self.tool_key}.exe" if sys.platform == "win32" else f"/usr/local/bin/{self.tool_key}"
            self.edit_path.setPlaceholderText(win_ph)
        self._validate_path()

    def _validate_path(self) -> None:
        path_txt = self.edit_path.text().strip()
        if not path_txt:
            self.lbl_warn.setVisible(False)
            self.lbl_warn.setToolTip("")
            return

        is_wsl = self.combo_mode.currentData() == "wsl"
        if is_wsl:
            invalid = not path_txt.startswith("/")
            self.lbl_warn.setVisible(invalid)
            self.lbl_warn.setToolTip(tr("settings.tool.warn_wsl_path") if invalid else "")
        else:
            invalid = not Path(path_txt).is_file()
            self.lbl_warn.setVisible(invalid)
            self.lbl_warn.setToolTip(tr("settings.tool.warn_native_missing") if invalid else "")

    def _browse_path(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("settings.tool.browse_title"),
            self.edit_path.text() or str(Path.home()),
        )
        if path:
            self.edit_path.setText(path)

    def _set_status(self, text: str, *, ok: bool | None) -> None:
        self.lbl_status.setText(text)
        self.lbl_status.setVisible(bool(text))
        if ok is True:
            self.lbl_status.setStyleSheet("color: #15803d; font-weight: 600;")
        elif ok is False:
            self.lbl_status.setStyleSheet("color: #dc2626; font-weight: 600;")
        else:
            self.lbl_status.setStyleSheet("color: #334155;")

    def clear_status(self) -> None:
        self.lbl_status.setText("")
        self.lbl_status.setVisible(False)
        if self.log_box is not None and self.btn_toggle_log is not None:
            self.log_box.clear()
            self.log_box.setVisible(False)
            self.btn_toggle_log.setChecked(False)
            self.btn_toggle_log.setVisible(False)

    def _run_check_tool(self) -> None:
        cfg = self.to_config()
        ctx_id = self._context_id
        self.btn_test.setEnabled(False)
        self._set_status(tr("settings.tool.testing"), ok=None)
        detected: list[str] = [""]

        def _do_check() -> tuple[bool, str]:
            ok, msg, ver = _translated_check_with_version(cfg, with_version=self._is_orca)
            detected[0] = ver
            return ok, msg

        worker = _ToolWorker(_do_check, self)
        worker.finished_result.connect(lambda ok, msg, d=detected, cid=ctx_id: self._on_check_done(ok, msg, d[0], cid))
        worker.finished.connect(lambda: self._cleanup_worker(worker))
        self._workers.append(worker)
        worker.start()

    def _on_check_done(self, ok: bool, msg: str, version: str = "", context_id: str = "") -> None:
        self.btn_test.setEnabled(True)
        key = "settings.tool.test_ok" if ok else "settings.tool.test_fail"
        self._set_status(tr(key, msg=msg), ok=ok)
        if ok and version:
            self.version_detected.emit(context_id, version)

    def _run_orca_test_job(self) -> None:
        cfg = self.to_config()
        if self.btn_run_job is not None:
            self.btn_run_job.setEnabled(False)
        self.btn_test.setEnabled(False)
        self._set_status(tr("settings.tool.running_job"), ok=None)

        def _do_job() -> tuple[bool, str]:
            with tempfile.TemporaryDirectory(prefix="orcanvas_test_") as td:
                return run_test_job(cfg, workdir=td, timeout=120.0)

        worker = _ToolWorker(_do_job, self)
        worker.finished_result.connect(self._on_job_done)
        worker.finished.connect(lambda: self._cleanup_worker(worker))
        self._workers.append(worker)
        worker.start()

    def _on_job_done(self, ok: bool, log_text: str) -> None:
        self.btn_test.setEnabled(True)
        if self.btn_run_job is not None:
            self.btn_run_job.setEnabled(True)
        self._set_status(
            tr("settings.tool.job_ok" if ok else "settings.tool.job_fail"),
            ok=ok,
        )
        if self.log_box is not None and self.btn_toggle_log is not None:
            self.log_box.setPlainText(log_text)
            self.btn_toggle_log.setVisible(True)
            if not ok:
                self.btn_toggle_log.setChecked(True)

    def _toggle_log(self, checked: bool) -> None:
        if self.log_box is not None and self.btn_toggle_log is not None:
            self.log_box.setVisible(checked)
            self.btn_toggle_log.setText(
                tr("settings.tool.hide_log" if checked else "settings.tool.show_log")
            )

    def _cleanup_worker(self, worker: _ToolWorker) -> None:
        if worker in self._workers:
            self._workers.remove(worker)
        worker.deleteLater()

    def stop_workers(self) -> None:
        for w in list(self._workers):
            if w.isRunning():
                w.quit()
                w.wait(1000)


class SettingsDialog(QDialog):
    """Modal settings dialog with General and External Programs tabs."""

    settings_applied = Signal(object)  # Settings

    def __init__(
        self,
        settings: Settings,
        *,
        distros: Sequence[str] | None = None,
        initial_tab: int = 0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("settings.title"))
        self.resize(660, 680)

        self._original = Settings.from_dict(settings.to_dict())
        self._bg_color = settings.background_color or DEFAULT_BACKGROUND_COLOR
        self._distros = list(distros) if distros is not None else list_wsl_distros()

        root = QVBoxLayout(self)
        root.setSpacing(8)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # ---- Tab 1: General ----
        general_page = QWidget()
        gen_form = QFormLayout(general_page)
        gen_form.setContentsMargins(14, 14, 14, 14)
        gen_form.setSpacing(10)
        gen_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        # Language
        lang_col = QVBoxLayout()
        lang_col.setSpacing(3)
        self.combo_lang = QComboBox()
        self.combo_lang.addItem(tr("settings.lang_auto"), "auto")
        self.combo_lang.addItem(tr("settings.lang_zh"), "zh_CN")
        self.combo_lang.addItem(tr("settings.lang_en"), "en")
        lang_col.addWidget(self.combo_lang)
        lbl_restart = QLabel(tr("settings.lang_restart_note"))
        lbl_restart.setStyleSheet("color: #64748b; font-size: 11px;")
        lang_col.addWidget(lbl_restart)
        gen_form.addRow(tr("settings.language"), lang_col)

        # Atom index base
        self.combo_base = QComboBox()
        self.combo_base.addItem(tr("settings.atom_base_0"), 0)
        self.combo_base.addItem(tr("settings.atom_base_1"), 1)
        gen_form.addRow(tr("settings.atom_base"), self.combo_base)

        # Energy unit
        self.combo_energy = QComboBox()
        for u in ("Eh", "kcal/mol", "kJ/mol", "eV"):
            self.combo_energy.addItem(u, u)
        gen_form.addRow(tr("settings.energy_unit"), self.combo_energy)
        self.chk_low_priority = QCheckBox(tr("settings.low_priority"))
        self.chk_low_priority.setToolTip(tr("settings.low_priority_tip"))
        gen_form.addRow("", self.chk_low_priority)

        # Display style
        self.combo_style = QComboBox()
        self.combo_style.addItem(tr("style.ball_and_stick"), "ball_and_stick")
        self.combo_style.addItem(tr("style.stick"), "stick")
        self.combo_style.addItem(tr("style.spacefill"), "spacefill")
        self.combo_style.addItem(tr("style.wireframe"), "wireframe")
        gen_form.addRow(tr("settings.display_style"), self.combo_style)

        # Background color
        bg_row = QHBoxLayout()
        self.bg_preview = QLabel()
        self.bg_preview.setFixedSize(44, 22)
        self.bg_preview.setFrameShape(QFrame.Shape.Box)
        self.lbl_bg_hex = QLabel(self._bg_color)
        self.btn_bg = QPushButton(tr("settings.choose_color"))
        self.btn_bg.clicked.connect(self._choose_bg_color)
        bg_row.addWidget(self.bg_preview)
        bg_row.addWidget(self.lbl_bg_hex)
        bg_row.addWidget(self.btn_bg)
        bg_row.addStretch(1)
        gen_form.addRow(tr("settings.bg_color"), bg_row)

        self.tabs.addTab(general_page, tr("settings.tab_general"))

        # ---- Tab 2: External Programs ----
        tools_scroll = QScrollArea()
        tools_scroll.setWidgetResizable(True)
        tools_scroll.setFrameShape(QFrame.Shape.NoFrame)
        tools_container = QWidget()
        tools_layout = QVBoxLayout(tools_container)
        tools_layout.setContentsMargins(10, 10, 10, 10)
        tools_layout.setSpacing(10)

        self._orca_installs: list[OrcaInstall] = []
        self._default_orca: str = ""
        self._current_orca_row: int = -1
        self._draft_version: str = ""
        self._loading_orca: bool = False

        self.tool_groups: dict[str, _ToolConfigGroup] = {}

        # ORCA installations list + editor
        self.orca_section = QGroupBox(tr("settings.orca.group"), tools_container)
        orca_sec_lay = QVBoxLayout(self.orca_section)
        orca_sec_lay.setContentsMargins(10, 8, 10, 8)
        orca_sec_lay.setSpacing(6)

        self.orca_list = QListWidget()
        # room for about four installations without scrolling, also when the tab is squeezed
        row = self.orca_list.fontMetrics().height() + 8
        self.orca_list.setMinimumHeight(4 * row)
        self.orca_list.setMaximumHeight(max(115, 4 * row + 6))
        orca_sec_lay.addWidget(self.orca_list)

        orca_btns = QHBoxLayout()
        self.btn_orca_add = QPushButton(tr("settings.orca.add"))
        self.btn_orca_remove = QPushButton(tr("settings.orca.remove"))
        self.btn_orca_default = QPushButton(tr("settings.orca.set_default"))
        orca_btns.addWidget(self.btn_orca_add)
        orca_btns.addWidget(self.btn_orca_remove)
        orca_btns.addWidget(self.btn_orca_default)
        orca_btns.addStretch(1)
        orca_sec_lay.addLayout(orca_btns)

        name_form = QFormLayout()
        name_form.setSpacing(5)
        name_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.edit_orca_name = QLineEdit()
        self.edit_orca_name.setPlaceholderText(tr("settings.orca.name_placeholder"))
        name_form.addRow(tr("settings.orca.name"), self.edit_orca_name)
        orca_sec_lay.addLayout(name_form)

        orca_key, orca_title, orca_ph = _TOOL_SPECS[0]
        orca_grp = _ToolConfigGroup(
            orca_key,
            orca_title,
            orca_ph,
            self._distros,
            is_orca=True,
            parent=self.orca_section,
        )
        self.tool_groups[orca_key] = orca_grp
        orca_sec_lay.addWidget(orca_grp)
        tools_layout.addWidget(self.orca_section)

        # Companion tools
        for key, title, wsl_ph in _TOOL_SPECS[1:]:
            grp = _ToolConfigGroup(
                key,
                title,
                wsl_ph,
                self._distros,
                is_orca=False,
                parent=tools_container,
            )
            self.tool_groups[key] = grp
            tools_layout.addWidget(grp)
        tools_layout.addStretch(1)
        tools_scroll.setWidget(tools_container)
        self.tabs.addTab(tools_scroll, tr("settings.tab_tools"))

        # Connect ORCA list / editor signals
        self.orca_list.currentRowChanged.connect(self._on_orca_row_changed)
        self.btn_orca_add.clicked.connect(self._add_orca_install)
        self.btn_orca_remove.clicked.connect(self._remove_orca_install)
        self.btn_orca_default.clicked.connect(self._set_default_orca)
        self.edit_orca_name.textEdited.connect(self._on_orca_field_edited)
        orca_grp.edit_path.textEdited.connect(self._on_orca_field_edited)
        orca_grp.combo_mode.currentIndexChanged.connect(self._on_orca_field_edited)
        orca_grp.version_detected.connect(self._on_orca_version_detected)

        # Connect auto-fill from ORCA group
        if orca_grp.btn_autofill is not None:
            orca_grp.btn_autofill.clicked.connect(self.autofill_companion_tools)
        orca_grp.edit_path.editingFinished.connect(self._autofill_if_default)

        # Dialog button box: OK / Cancel / Apply
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.Apply
        )
        ok_btn = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        cancel_btn = self.button_box.button(QDialogButtonBox.StandardButton.Cancel)
        apply_btn = self.button_box.button(QDialogButtonBox.StandardButton.Apply)
        if ok_btn is not None:
            ok_btn.setText(tr("settings.btn_ok"))
        if cancel_btn is not None:
            cancel_btn.setText(tr("settings.btn_cancel"))
        if apply_btn is not None:
            apply_btn.setText(tr("settings.btn_apply"))
            apply_btn.clicked.connect(self._on_apply)

        self.button_box.accepted.connect(self._on_accept)
        self.button_box.rejected.connect(self.reject)
        root.addWidget(self.button_box)

        self._load_settings(settings)
        if 0 <= initial_tab < self.tabs.count():
            self.tabs.setCurrentIndex(initial_tab)

    # ------------------------------------------------------------------ ORCA installations
    def _format_orca_item(self, inst: OrcaInstall) -> str:
        name = inst.name.strip() or tr("settings.orca.unnamed")
        mode_lbl = tr("settings.orca.mode_wsl") if inst.tool.mode == "wsl" else tr("settings.orca.mode_native")
        parts = [p for p in (inst.version.strip(), mode_lbl) if p]
        badge = tr("settings.orca.default_badge") if inst.id == self._default_orca else ""
        return f"{name} ({', '.join(parts)}){badge}"

    def _refresh_orca_list_labels(self) -> None:
        for row, inst in enumerate(self._orca_installs):
            item = self.orca_list.item(row)
            if item is not None:
                item.setText(self._format_orca_item(inst))
                item.setToolTip(inst.tool.path)

    def _update_orca_buttons(self) -> None:
        has_sel = 0 <= self._current_orca_row < len(self._orca_installs)
        self.btn_orca_remove.setEnabled(has_sel)
        is_def = has_sel and self._orca_installs[self._current_orca_row].id == self._default_orca
        self.btn_orca_default.setEnabled(has_sel and not is_def)

    def _store_current_orca(self) -> None:
        if not 0 <= self._current_orca_row < len(self._orca_installs):
            return
        inst = self._orca_installs[self._current_orca_row]
        new_tool = self.tool_groups["orca"].to_config()
        if new_tool.path != inst.tool.path or new_tool.mode != inst.tool.mode:
            inst.version = ""
        inst.name = self.edit_orca_name.text().strip() or tr("settings.orca.unnamed")
        inst.tool = new_tool
        item = self.orca_list.item(self._current_orca_row)
        if item is not None:
            item.setText(self._format_orca_item(inst))
            item.setToolTip(inst.tool.path)

    def _load_orca_into_editor(self, inst: OrcaInstall | None) -> None:
        self._loading_orca = True
        try:
            orca_grp = self.tool_groups["orca"]
            if inst is None:
                orca_grp._context_id = ""
                self.edit_orca_name.setText("")
                orca_grp.load_config(ToolConfig())
            else:
                orca_grp._context_id = inst.id
                self.edit_orca_name.setText(inst.name)
                orca_grp.load_config(inst.tool)
            orca_grp.clear_status()
        finally:
            self._loading_orca = False

    def _on_orca_row_changed(self, row: int) -> None:
        if self._loading_orca:
            return
        self._store_current_orca()
        self._current_orca_row = row
        if 0 <= row < len(self._orca_installs):
            self._load_orca_into_editor(self._orca_installs[row])
        else:
            self._load_orca_into_editor(None)
        self._update_orca_buttons()

    def _on_orca_field_edited(self, *_args) -> None:
        if self._loading_orca:
            return
        if 0 <= self._current_orca_row < len(self._orca_installs):
            inst = self._orca_installs[self._current_orca_row]
            new_tool = self.tool_groups["orca"].to_config()
            if new_tool.path != inst.tool.path or new_tool.mode != inst.tool.mode:
                inst.version = ""
            inst.name = self.edit_orca_name.text().strip()
            inst.tool = new_tool
            item = self.orca_list.item(self._current_orca_row)
            if item is not None:
                item.setText(self._format_orca_item(inst))
                item.setToolTip(inst.tool.path)
        else:
            self._draft_version = ""

    def _on_orca_version_detected(self, context_id: str, version: str) -> None:
        ver = version.strip()
        if not ver:
            return
        if context_id:
            for row, inst in enumerate(self._orca_installs):
                if inst.id == context_id:
                    if row == self._current_orca_row:
                        inst.tool = self.tool_groups["orca"].to_config()
                    inst.version = ver
                    item = self.orca_list.item(row)
                    if item is not None:
                        item.setText(self._format_orca_item(inst))
                        item.setToolTip(inst.tool.path)
                    return
        elif not self._orca_installs:
            self._draft_version = ver

    def _unique_orca_name(self) -> str:
        base = tr("settings.orca.unnamed")
        existing = {i.name.strip() for i in self._orca_installs}
        if base not in existing:
            return base
        n = 2
        while f"{base} {n}" in existing:
            n += 1
        return f"{base} {n}"

    def _add_orca_install(self) -> None:
        self._store_current_orca()
        inst = OrcaInstall(name=self._unique_orca_name(), tool=ToolConfig())
        self._orca_installs.append(inst)
        if not self._default_orca:
            self._default_orca = inst.id
        self.orca_list.addItem(self._format_orca_item(inst))
        self.orca_list.setCurrentRow(len(self._orca_installs) - 1)
        self.edit_orca_name.setFocus()
        self.edit_orca_name.selectAll()

    def _remove_orca_install(self) -> None:
        row = self._current_orca_row
        if not 0 <= row < len(self._orca_installs):
            return
        removed = self._orca_installs.pop(row)
        self._current_orca_row = -1
        self._loading_orca = True
        try:
            self.orca_list.takeItem(row)
        finally:
            self._loading_orca = False
        if removed.id == self._default_orca:
            self._default_orca = self._orca_installs[0].id if self._orca_installs else ""
        self._refresh_orca_list_labels()
        if self._orca_installs:
            new_row = min(row, len(self._orca_installs) - 1)
            self._current_orca_row = new_row
            self._loading_orca = True
            try:
                self.orca_list.setCurrentRow(new_row)
            finally:
                self._loading_orca = False
            self._load_orca_into_editor(self._orca_installs[new_row])
        else:
            self._draft_version = ""
            self._load_orca_into_editor(None)
        self._update_orca_buttons()

    def _set_default_orca(self) -> None:
        if not 0 <= self._current_orca_row < len(self._orca_installs):
            return
        self._store_current_orca()
        self._default_orca = self._orca_installs[self._current_orca_row].id
        self._refresh_orca_list_labels()
        self._update_orca_buttons()

    def _autofill_if_default(self) -> None:
        if not self._orca_installs or (
            0 <= self._current_orca_row < len(self._orca_installs)
            and self._orca_installs[self._current_orca_row].id == self._default_orca
        ):
            self.autofill_companion_tools()

    # ------------------------------------------------------------------ data sync
    def _load_settings(self, s: Settings) -> None:
        self._set_combo_by_data(self.combo_lang, s.language)
        self._set_combo_by_data(self.combo_base, s.atom_index_base)
        self._set_combo_by_data(self.combo_energy, s.energy_unit)
        self.chk_low_priority.setChecked(bool(s.low_priority_jobs))
        self._set_combo_by_data(self.combo_style, s.display_style)
        self._set_bg_color(s.background_color)

        self._orca_installs = [OrcaInstall.from_dict(i.to_dict()) for i in s.orca_installs]
        self._default_orca = s.default_orca
        if not self._orca_installs:
            legacy_orca = s.tools.get("orca", ToolConfig())
            if legacy_orca.path.strip():
                inst = OrcaInstall(
                    name=tr("settings.orca.unnamed"),
                    tool=ToolConfig.from_dict(legacy_orca.to_dict()),
                    version="",
                )
                self._orca_installs = [inst]
                self._default_orca = inst.id
        if self._orca_installs and not any(i.id == self._default_orca for i in self._orca_installs):
            self._default_orca = self._orca_installs[0].id

        self._loading_orca = True
        try:
            self.orca_list.clear()
            for inst in self._orca_installs:
                self.orca_list.addItem(self._format_orca_item(inst))
            self._refresh_orca_list_labels()
            if self._orca_installs:
                sel = next((idx for idx, i in enumerate(self._orca_installs) if i.id == self._default_orca), 0)
                self._current_orca_row = sel
                self.orca_list.setCurrentRow(sel)
            else:
                self._current_orca_row = -1
        finally:
            self._loading_orca = False

        if 0 <= self._current_orca_row < len(self._orca_installs):
            self._load_orca_into_editor(self._orca_installs[self._current_orca_row])
        else:
            self._load_orca_into_editor(None)
        self._update_orca_buttons()

        for key in ("orca_plot", "orca_vpot", "orca_2mkl"):
            grp = self.tool_groups[key]
            cfg = s.tools.get(key, ToolConfig())
            grp.load_config(cfg)

    def to_settings(self) -> Settings:
        """Build a new :class:`Settings` snapshot reflecting the current UI fields."""
        self._store_current_orca()
        installs = [OrcaInstall.from_dict(i.to_dict()) for i in self._orca_installs]
        default_id = self._default_orca
        if not installs:
            draft_cfg = self.tool_groups["orca"].to_config()
            if draft_cfg.path:
                draft_name = self.edit_orca_name.text().strip() or tr("settings.orca.unnamed")
                draft = OrcaInstall(name=draft_name, tool=draft_cfg, version=self._draft_version)
                installs = [draft]
                default_id = draft.id

        default_inst = next((i for i in installs if i.id == default_id), installs[0] if installs else None)
        orca_cfg = ToolConfig.from_dict(default_inst.tool.to_dict()) if default_inst is not None else ToolConfig()

        tools: dict[str, ToolConfig] = {"orca": orca_cfg}
        for comp in ("orca_plot", "orca_vpot", "orca_2mkl"):
            tools[comp] = self.tool_groups[comp].to_config()

        # Apply auto-fill convenience for empty companion tools from the default ORCA install
        if orca_cfg.path:
            for comp in ("orca_plot", "orca_vpot", "orca_2mkl"):
                comp_cfg = tools.get(comp, ToolConfig())
                if not comp_cfg.path:
                    tools[comp] = ToolConfig(
                        mode=orca_cfg.mode,
                        path=derive_companion_tool_path(orca_cfg.path, comp, orca_cfg.mode),
                        distro=orca_cfg.distro,
                        env_setup=orca_cfg.env_setup,
                        mount_root=orca_cfg.mount_root,
                    )

        last_orca = self._original.last_orca if any(i.id == self._original.last_orca for i in installs) else ""
        return Settings(
            language=str(self.combo_lang.currentData() or "auto"),
            atom_index_base=int(self.combo_base.currentData() or 0),
            energy_unit=str(self.combo_energy.currentData() or "Eh"),
            display_style=str(self.combo_style.currentData() or "ball_and_stick"),
            background_color=self._bg_color,
            tools=tools,
            recent_files=list(self._original.recent_files),
            low_priority_jobs=self.chk_low_priority.isChecked(),
            show_bond_orders=self._original.show_bond_orders,
            nmr_references=dict(self._original.nmr_references),
            open_in_new_tab=self._original.open_in_new_tab,
            remote_profiles=list(self._original.remote_profiles),
            orca_installs=installs,
            default_orca=default_inst.id if default_inst is not None else "",
            last_orca=last_orca,
        )

    def autofill_companion_tools(self) -> None:
        """Populate empty ``orca_plot`` / ``orca_vpot`` / ``orca_2mkl`` fields from the ORCA config."""
        self._store_current_orca()
        default_inst = next((i for i in self._orca_installs if i.id == self._default_orca),
                            self._orca_installs[0] if self._orca_installs else None)
        orca_cfg = default_inst.tool if default_inst is not None else self.tool_groups["orca"].to_config()
        if not orca_cfg.path:
            orca_cfg = self.tool_groups["orca"].to_config()
        if not orca_cfg.path:
            return
        for comp in ("orca_plot", "orca_vpot", "orca_2mkl"):
            grp = self.tool_groups[comp]
            if not grp.edit_path.text().strip():
                derived = derive_companion_tool_path(orca_cfg.path, comp, orca_cfg.mode)
                grp.load_config(
                    ToolConfig(
                        mode=orca_cfg.mode,
                        path=derived,
                        distro=orca_cfg.distro,
                        env_setup=orca_cfg.env_setup,
                        mount_root=orca_cfg.mount_root,
                    )
                )

    @staticmethod
    def _set_combo_by_data(combo: QComboBox, value: object) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _set_bg_color(self, hex_color: str) -> None:
        self._bg_color = hex_color
        self.bg_preview.setStyleSheet(f"background-color: {hex_color}; border: 1px solid #64748b;")
        self.lbl_bg_hex.setText(hex_color)

    def _choose_bg_color(self) -> None:
        color = QColorDialog.getColor(QColor(self._bg_color), self, tr("dialog.bg_color_title"))
        if color.isValid():
            self._set_bg_color(color.name())

    def _on_apply(self) -> None:
        self.settings_applied.emit(self.to_settings())

    def _on_accept(self) -> None:
        self.settings_applied.emit(self.to_settings())
        self.accept()

    def closeEvent(self, event) -> None:
        for grp in self.tool_groups.values():
            grp.stop_workers()
        super().closeEvent(event)
