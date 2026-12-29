"""Menu, toolbar and action construction for :class:`MainWindow` (split out to keep files small)."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QMenu,
    QToolBar,
)

from orcanvas.gui.i18n import tr
from orcanvas.gui.icons import make_icon
from orcanvas.gui.paths import default_log_path, default_settings_path  # noqa: F401 - re-exported
from orcanvas.gui.viewer3d import DISPLAY_STYLES, LABEL_MODES
from orcanvas.io.orca_types import CHARGE_SETS

logger = logging.getLogger("orcanvas")

TAB_KEYS: tuple[str, ...] = ("info", "trajectory", "vibrations", "spectra", "orbitals", "build", "jobs")


class MainWindowUiMixin:
    """Builds actions, menus, the toolbar and the recent-files menu."""

    def _build_actions(self) -> None:
        self.act_open = QAction(make_icon("open"), tr("menu.file.open"), self)
        self.act_open.setShortcut(QKeySequence.StandardKey.Open)
        self.act_open.triggered.connect(self.open_file_dialog)

        self.act_new_smiles = QAction(tr("menu.file.new_smiles"), self)
        self.act_new_smiles.setShortcut(QKeySequence("Ctrl+N"))
        self.act_new_smiles.triggered.connect(lambda: self.new_from_smiles())

        self.act_close_tab = QAction(tr("tabs.close"), self)
        self.act_close_tab.setShortcut(QKeySequence("Ctrl+W"))
        self.act_close_tab.triggered.connect(lambda: self.close_tab())
        self.act_next_tab = QAction(tr("tabs.next"), self)
        self.act_next_tab.setShortcut(QKeySequence("Ctrl+Tab"))
        self.act_next_tab.triggered.connect(lambda: self.next_tab(1))
        self.act_prev_tab = QAction(tr("tabs.prev"), self)
        self.act_prev_tab.setShortcut(QKeySequence("Ctrl+Shift+Tab"))
        self.act_prev_tab.triggered.connect(lambda: self.next_tab(-1))
        self.act_open_in_new_tab = QAction(tr("tabs.open_in_new"), self)
        self.act_open_in_new_tab.setCheckable(True)
        self.act_open_in_new_tab.toggled.connect(self._set_open_in_new_tab)
        self.act_save_xyz = QAction(make_icon("save"), tr("menu.file.save_xyz"), self)
        self.act_save_xyz.setShortcut(QKeySequence.StandardKey.Save)
        self.act_save_xyz.triggered.connect(self.save_current_xyz)

        self.act_export_all_xyz = QAction(tr("menu.file.export_all_xyz"), self)
        self.act_export_all_xyz.triggered.connect(self.export_all_frames_xyz)

        self.act_export_image = QAction(make_icon("camera"), tr("menu.file.export_image"), self)
        self.act_export_image.triggered.connect(self.export_image_dialog)
        self.act_export_movie = QAction(tr("menu.file.export_movie"), self)
        self.act_export_movie.triggered.connect(lambda: self.export_movie_dialog())

        self.act_exit = QAction(tr("menu.file.exit"), self)
        self.act_exit.setShortcut(QKeySequence.StandardKey.Quit)
        self.act_exit.triggered.connect(self.close)

        # Display style actions
        self.style_group = QActionGroup(self)
        self.style_actions: dict[str, QAction] = {}
        for style in DISPLAY_STYLES:
            act = QAction(tr(f"style.{style}"), self)
            act.setCheckable(True)
            act.setData(style)
            act.triggered.connect(lambda _chk=False, s=style: self._set_style(s))
            self.style_group.addAction(act)
            self.style_actions[style] = act
        self.style_actions["ball_and_stick"].setChecked(True)

        # Atom label actions
        self.label_group = QActionGroup(self)
        self.label_actions: dict[str, QAction] = {}
        for mode in LABEL_MODES:
            act = QAction(tr(f"label.{mode}"), self)
            act.setCheckable(True)
            act.setData(mode)
            act.triggered.connect(lambda _chk=False, m=mode: self._set_label_mode(m))
            self.label_group.addAction(act)
            self.label_actions[mode] = act
        self.label_actions["off"].setChecked(True)

        self.act_show_h = QAction(tr("menu.view.show_hydrogens"), self)
        self.act_show_h.setCheckable(True)
        self.act_show_h.setChecked(True)
        self.act_show_h.toggled.connect(self._set_show_hydrogens)
        self.act_bond_orders = QAction(tr("menu.view.bond_orders"), self)
        self.act_bond_orders.setCheckable(True)
        self.act_bond_orders.setChecked(True)
        self.act_bond_orders.toggled.connect(self._set_show_bond_orders)

        self.act_hbonds = QAction(tr("menu.view.hbonds"), self)
        self.act_hbonds.setToolTip(tr("menu.view.hbonds_tip"))
        self.act_hbonds.setShortcut(QKeySequence("Ctrl+Shift+B"))
        self.act_contacts = QAction(tr("menu.view.contacts"), self)
        self.act_contacts.setToolTip(tr("menu.view.contacts_tip"))
        self.act_contact_distances = QAction(tr("menu.view.contact_distances"), self)
        for act in (self.act_hbonds, self.act_contacts, self.act_contact_distances):
            act.setCheckable(True)
            act.toggled.connect(lambda _on: self._set_contacts())

        self.act_reset_view = QAction(make_icon("reset_view"), tr("menu.view.reset_view"), self)
        self.act_reset_view.setShortcut(QKeySequence("R"))
        self.act_reset_view.triggered.connect(self.viewer.reset_view)

        self.proj_group = QActionGroup(self)
        self.act_perspective = QAction(tr("menu.view.perspective"), self)
        self.act_perspective.setCheckable(True)
        self.act_perspective.setChecked(True)
        self.act_perspective.triggered.connect(lambda: self._set_orthographic(False))
        self.act_orthographic = QAction(tr("menu.view.orthographic"), self)
        self.act_orthographic.setCheckable(True)
        self.act_orthographic.triggered.connect(lambda: self._set_orthographic(True))
        self.proj_group.addAction(self.act_perspective)
        self.proj_group.addAction(self.act_orthographic)

        # colour atoms by charge (one charge set at a time) and the dipole arrow
        self.color_group = QActionGroup(self)
        self.color_actions: dict[str, QAction] = {}
        for key in ("off", *CHARGE_SETS):
            act = QAction(tr(f"color.{key}"), self)
            act.setCheckable(True)
            act.triggered.connect(lambda _chk=False, k=key: self._set_color_by(k))
            self.color_group.addAction(act)
            self.color_actions[key] = act
        self.color_actions["off"].setChecked(True)
        self.act_cell = QAction(tr("menu.view.cell"), self)
        self.act_cell.setCheckable(True)
        self.act_cell.setChecked(True)
        self.act_cell.setToolTip(tr("menu.view.cell_tip"))
        self.act_cell.toggled.connect(lambda on: self.viewer.set_show_cell(on))
        self.act_dipole = QAction(tr("menu.view.dipole"), self)
        self.act_dipole.setCheckable(True)
        self.act_dipole.setToolTip(tr("menu.view.dipole_tip"))
        self.act_dipole.toggled.connect(lambda _on: self._refresh_dipole())

        self.act_bg_color = QAction(tr("menu.view.background"), self)
        self.act_bg_color.triggered.connect(self.choose_background_color)

        self.act_overlay = QAction(tr("menu.tools.overlay"), self)
        self.act_overlay.triggered.connect(lambda: self.open_overlay())
        self.act_thermo = QAction(tr("menu.tools.thermo"), self)
        self.act_thermo.triggered.connect(lambda: self.open_thermo())
        self.act_nbo = QAction(tr("menu.tools.nbo"), self)
        self.act_nbo.setToolTip(tr("menu.tools.nbo_tip"))
        self.act_nbo.setEnabled(False)
        self.act_nbo.triggered.connect(lambda: self.open_nbo())
        self.act_energy_table = QAction(tr("menu.tools.energy_table"), self)
        self.act_energy_table.triggered.connect(lambda: self.open_energy_table())
        self.act_reaction = QAction(tr("menu.tools.reaction"), self)
        self.act_reaction.setToolTip(tr("menu.tools.reaction_tip"))
        self.act_reaction.triggered.connect(lambda: self.open_reaction())
        self.act_methods = QAction(tr("menu.tools.methods"), self)
        self.act_methods.triggered.connect(lambda: self.open_methods())
        self.act_settings = QAction(make_icon("settings"), tr("menu.tools.settings"), self)
        self.act_settings.triggered.connect(lambda: self.open_settings_dialog(initial_tab=0))

        self.act_job_setup = QAction(tr("menu.calc.setup"), self)
        self.act_job_setup.setShortcut(QKeySequence("Ctrl+G"))
        self.act_job_setup.triggered.connect(self.open_job_setup)
        self.act_run_inp = QAction(tr("menu.calc.run_inp"), self)
        self.act_run_inp.triggered.connect(lambda: self.run_input_file(None))
        self.act_restart = QAction(tr("menu.calc.restart"), self)
        self.act_restart.setToolTip(tr("menu.calc.restart_tip"))
        self.act_restart.triggered.connect(lambda: self.open_restart())
        self.act_remote_submit = QAction(tr("menu.calc.remote_submit"), self)
        self.act_remote_submit.triggered.connect(lambda: self.submit_remote(None))
        self.act_remote_batch = QAction(tr("menu.calc.remote_batch"), self)
        self.act_remote_batch.triggered.connect(lambda: self.submit_remote_batch(None))
        self.act_remote_browse = QAction(tr("menu.calc.remote_browse"), self)
        self.act_remote_browse.triggered.connect(lambda: self.browse_remote())
        self.act_remote_servers = QAction(tr("menu.calc.remote_servers"), self)
        self.act_remote_servers.triggered.connect(self.open_remote_servers)

        self.act_undo = QAction(tr("menu.edit.undo"), self)
        self.act_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.act_undo.triggered.connect(self.undo_edit)
        self.act_redo = QAction(tr("menu.edit.redo"), self)
        self.act_redo.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        self.act_redo.triggered.connect(self.redo_edit)
        self.act_undo.setEnabled(False)
        self.act_redo.setEnabled(False)
        self.act_delete_atoms = QAction(tr("build.delete"), self)
        self.act_delete_atoms.setShortcut(QKeySequence.StandardKey.Delete)
        self.act_delete_atoms.triggered.connect(lambda: self.build_panel.delete_selected())
        self.act_add_h = QAction(tr("build.add_h_all"), self)
        self.act_add_h.triggered.connect(lambda: self.build_panel.add_h(selected_only=False))
        self.act_atom_table = QAction(tr("build.table"), self)
        self.act_atom_table.setShortcut(QKeySequence("Ctrl+T"))
        self.act_atom_table.triggered.connect(self.open_atom_table)
        self.act_symmetry = QAction(tr("menu.edit.symmetry"), self)
        self.act_symmetry.triggered.connect(lambda: self.open_symmetry())
        self.act_build_tab = QAction(tr("menu.edit.build"), self)
        self.act_build_tab.setShortcut(QKeySequence("Ctrl+B"))
        self.act_build_tab.triggered.connect(lambda: self.tabs.setCurrentWidget(self.build_panel))

        self.act_graphics = QAction(tr("menu.help.graphics"), self)
        self.act_graphics.triggered.connect(lambda: self.show_graphics_dialog())
        self.act_about = QAction(tr("menu.help.about"), self)
        self.act_about.triggered.connect(self.show_about_dialog)
        self.act_updates = QAction(tr("menu.help.updates"), self)
        self.act_updates.triggered.connect(lambda: self.check_for_updates(manual=True))
        self.act_ai = QAction(tr("menu.help.ai"), self)
        self.act_ai.triggered.connect(lambda: self.show_ai_dialog())
        self.act_guide = QAction(tr("menu.help.guide"), self)
        self.act_guide.triggered.connect(self.open_guide)
        self.act_examples = QAction(tr("menu.help.examples"), self)
        self.act_examples.triggered.connect(self.open_examples)
        self.act_issue = QAction(tr("menu.help.issue"), self)
        self.act_issue.triggered.connect(self.report_issue)
        self.act_licences = QAction(tr("menu.help.licences"), self)
        self.act_licences.triggered.connect(self.show_licences)

    def _build_menus(self) -> None:
        mb = self.menuBar()

        # File menu
        file_menu = mb.addMenu(tr("menu.file"))
        file_menu.addAction(self.act_new_smiles)
        file_menu.addAction(self.act_open)
        self.recent_menu = QMenu(tr("menu.file.recent"), self)
        file_menu.addMenu(self.recent_menu)
        file_menu.addAction(self.act_close_tab)
        file_menu.addAction(self.act_open_in_new_tab)
        self.addAction(self.act_next_tab)          # keyboard only
        self.addAction(self.act_prev_tab)
        file_menu.addSeparator()
        file_menu.addAction(self.act_save_xyz)
        file_menu.addAction(self.act_export_all_xyz)
        file_menu.addAction(self.act_export_image)
        file_menu.addAction(self.act_export_movie)
        file_menu.addSeparator()
        file_menu.addAction(self.act_exit)
        self._rebuild_recent_menu()

        # View menu
        view_menu = mb.addMenu(tr("menu.view"))
        style_menu = view_menu.addMenu(tr("menu.view.style"))
        for act in self.style_actions.values():
            style_menu.addAction(act)

        label_menu = view_menu.addMenu(tr("menu.view.labels"))
        for act in self.label_actions.values():
            label_menu.addAction(act)

        color_menu = view_menu.addMenu(tr("menu.view.color_by"))
        for act in self.color_actions.values():
            color_menu.addAction(act)
        view_menu.addAction(self.act_dipole)
        view_menu.addAction(self.act_cell)
        view_menu.addAction(self.act_show_h)
        view_menu.addAction(self.act_bond_orders)
        weak_menu = view_menu.addMenu(tr("menu.view.weak"))
        weak_menu.setToolTipsVisible(True)
        weak_menu.addAction(self.act_hbonds)
        weak_menu.addAction(self.act_contacts)
        weak_menu.addSeparator()
        weak_menu.addAction(self.act_contact_distances)
        view_menu.addSeparator()
        view_menu.addAction(self.act_reset_view)

        proj_menu = view_menu.addMenu(tr("menu.view.projection"))
        proj_menu.addAction(self.act_perspective)
        proj_menu.addAction(self.act_orthographic)

        view_menu.addSeparator()
        view_menu.addAction(self.act_bg_color)

        # Tools menu
        edit_menu = mb.addMenu(tr("menu.edit"))
        edit_menu.addAction(self.act_undo)
        edit_menu.addAction(self.act_redo)
        edit_menu.addSeparator()
        edit_menu.addAction(self.act_delete_atoms)
        edit_menu.addAction(self.act_add_h)
        edit_menu.addAction(self.act_atom_table)
        edit_menu.addAction(self.act_symmetry)
        edit_menu.addSeparator()
        edit_menu.addAction(self.act_build_tab)

        calc_menu = mb.addMenu(tr("menu.calc"))
        calc_menu.addAction(self.act_job_setup)
        calc_menu.addAction(self.act_run_inp)
        calc_menu.addAction(self.act_restart)
        calc_menu.addSeparator()
        calc_menu.addAction(self.act_remote_submit)
        calc_menu.addAction(self.act_remote_batch)
        calc_menu.addAction(self.act_remote_browse)
        calc_menu.addAction(self.act_remote_servers)

        tools_menu = mb.addMenu(tr("menu.tools"))
        tools_menu.addAction(self.act_energy_table)
        tools_menu.addAction(self.act_reaction)
        tools_menu.addAction(self.act_thermo)
        tools_menu.addAction(self.act_nbo)
        tools_menu.addAction(self.act_overlay)
        tools_menu.addAction(self.act_methods)
        tools_menu.addSeparator()
        tools_menu.addAction(self.act_settings)

        # Help menu
        help_menu = mb.addMenu(tr("menu.help"))
        help_menu.addAction(self.act_guide)
        help_menu.addAction(self.act_examples)
        help_menu.addAction(self.act_ai)
        help_menu.addAction(self.act_issue)
        help_menu.addAction(self.act_graphics)
        help_menu.addAction(self.act_updates)
        help_menu.addSeparator()
        help_menu.addAction(self.act_licences)
        help_menu.addAction(self.act_about)

    def _build_toolbar(self) -> None:
        tb = QToolBar(tr("toolbar.main"), self)
        tb.setObjectName("MainToolbar")
        tb.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)

        tb.addAction(self.act_open)
        tb.addAction(self.act_save_xyz)
        tb.addAction(self.act_export_image)
        tb.addSeparator()

        tb.addWidget(QLabel(f" {tr('toolbar.style')} "))
        self.combo_style = QComboBox()
        for s in DISPLAY_STYLES:
            self.combo_style.addItem(tr(f"style.{s}"), s)
        self.combo_style.currentIndexChanged.connect(
            lambda _i: self._set_style(str(self.combo_style.currentData()))
        )
        tb.addWidget(self.combo_style)

        tb.addWidget(QLabel(f"  {tr('toolbar.labels')} "))
        self.combo_labels = QComboBox()
        for m in LABEL_MODES:
            self.combo_labels.addItem(tr(f"label.{m}"), m)
        self.combo_labels.currentIndexChanged.connect(
            lambda _i: self._set_label_mode(str(self.combo_labels.currentData()))
        )
        tb.addWidget(self.combo_labels)

        tb.addSeparator()
        self.act_tb_h = QAction(tr("toolbar.hydrogens"), self)
        self.act_tb_h.setCheckable(True)
        self.act_tb_h.setChecked(True)
        self.act_tb_h.toggled.connect(self._set_show_hydrogens)
        tb.addAction(self.act_tb_h)

        self.act_tb_ortho = QAction(tr("toolbar.ortho"), self)
        self.act_tb_ortho.setCheckable(True)
        self.act_tb_ortho.setChecked(False)
        self.act_tb_ortho.toggled.connect(self._set_orthographic)
        tb.addAction(self.act_tb_ortho)

        tb.addAction(self.act_reset_view)
        tb.addSeparator()
        tb.addAction(self.act_settings)

    def _rebuild_recent_menu(self) -> None:
        self.recent_menu.clear()
        if not self._settings.recent_files:
            empty = QAction(tr("menu.file.recent_empty"), self)
            empty.setEnabled(False)
            self.recent_menu.addAction(empty)
            return

        for raw_path in self._settings.recent_files:
            p = Path(raw_path)
            act = QAction(f"{p.name}  ({p.parent})", self)
            act.setToolTip(raw_path)
            act.triggered.connect(lambda _chk=False, fp=raw_path: self.open_file_async(fp))
            self.recent_menu.addAction(act)

        self.recent_menu.addSeparator()
        act_clear = QAction(tr("menu.file.recent_clear"), self)
        act_clear.triggered.connect(self._clear_recent_files)
        self.recent_menu.addAction(act_clear)
