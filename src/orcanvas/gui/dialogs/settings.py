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


def _translated_check(cfg: ToolConfig, with_version: bool = False) -> tuple[bool, str]:
    """Run :func:`check_tool_status` and translate its result code for display; for ORCA
    also say which version it is (and whether Orcanvas is checked against it)."""
    ok, code, params = check_tool_status(cfg)
    msg = tr(f"tool.{code}", **params).strip()
    if ok and with_version:
        ver = orca_version(cfg)
        if ver:
            msg += " " + tr("tool.orca_version", v=ver)
            if not orca_versions.is_tested(ver):
                msg += " " + tr("tool.orca_untested", tested=orca_versions.TESTED_LABEL)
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

    def _run_check_tool(self) -> None:
        cfg = self.to_config()
        self.btn_test.setEnabled(False)
        self._set_status(tr("settings.tool.testing"), ok=None)

        worker = _ToolWorker(lambda: _translated_check(cfg, with_version=self._is_orca), self)
        worker.finished_result.connect(self._on_check_done)
        worker.finished.connect(lambda: self._cleanup_worker(worker))
        self._workers.append(worker)
        worker.start()

    def _on_check_done(self, ok: bool, msg: str) -> None:
        self.btn_test.setEnabled(True)
        key = "settings.tool.test_ok" if ok else "settings.tool.test_fail"
        self._set_status(tr(key, msg=msg), ok=ok)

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

        self.tool_groups: dict[str, _ToolConfigGroup] = {}
        for key, title, wsl_ph in _TOOL_SPECS:
            grp = _ToolConfigGroup(
                key,
                title,
                wsl_ph,
                self._distros,
                is_orca=(key == "orca"),
                parent=tools_container,
            )
            self.tool_groups[key] = grp
            tools_layout.addWidget(grp)
        tools_layout.addStretch(1)
        tools_scroll.setWidget(tools_container)
        self.tabs.addTab(tools_scroll, tr("settings.tab_tools"))

        # Connect auto-fill from ORCA group
        orca_grp = self.tool_groups["orca"]
        if orca_grp.btn_autofill is not None:
            orca_grp.btn_autofill.clicked.connect(self.autofill_companion_tools)
        orca_grp.edit_path.editingFinished.connect(self.autofill_companion_tools)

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

    # ------------------------------------------------------------------ data sync
    def _load_settings(self, s: Settings) -> None:
        self._set_combo_by_data(self.combo_lang, s.language)
        self._set_combo_by_data(self.combo_base, s.atom_index_base)
        self._set_combo_by_data(self.combo_energy, s.energy_unit)
        self.chk_low_priority.setChecked(bool(s.low_priority_jobs))
        self._set_combo_by_data(self.combo_style, s.display_style)
        self._set_bg_color(s.background_color)

        for key, grp in self.tool_groups.items():
            cfg = s.tools.get(key, ToolConfig())
            grp.load_config(cfg)

    def to_settings(self) -> Settings:
        """Build a new :class:`Settings` snapshot reflecting the current UI fields."""
        tools = {k: grp.to_config() for k, grp in self.tool_groups.items()}
        # Apply auto-fill convenience for empty companion tools if ORCA path is filled
        orca_cfg = tools.get("orca", ToolConfig())
        if orca_cfg.path:
            for comp in ("orca_plot", "orca_vpot", "orca_2mkl"):
                comp_cfg = tools.get(comp, ToolConfig())
                if not comp_cfg.path:
                    tools[comp] = ToolConfig(
                        mode=orca_cfg.mode,
                        path=derive_companion_tool_path(orca_cfg.path, comp, orca_cfg.mode),
                        distro=orca_cfg.distro,
                        env_setup=orca_cfg.env_setup,
                    )

        return Settings(
            language=str(self.combo_lang.currentData() or "auto"),
            atom_index_base=int(self.combo_base.currentData() or 0),
            energy_unit=str(self.combo_energy.currentData() or "Eh"),
            display_style=str(self.combo_style.currentData() or "ball_and_stick"),
            background_color=self._bg_color,
            tools=tools,
            recent_files=list(self._original.recent_files),
            low_priority_jobs=self.chk_low_priority.isChecked(),
        )

    def autofill_companion_tools(self) -> None:
        """Populate empty ``orca_plot`` / ``orca_2mkl`` fields from the ORCA config."""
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
