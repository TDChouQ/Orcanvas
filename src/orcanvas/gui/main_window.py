"""Main application window coordinating the 3D viewer, dock panels, menus, and settings."""

from __future__ import annotations

import logging
import platform
import re
import sys
import threading
from pathlib import Path

import numpy as np
import PySide6
import vtkmodules.vtkCommonCore as vtk_core
from PySide6.QtCore import QObject, QPoint, QRect, QSettings, Qt, QThread, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QPainter,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QDockWidget,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from orcanvas import __url__, __version__
from orcanvas.builder import EditHistory
from orcanvas.core.molecule import Frame, Molecule
from orcanvas.core.smiles import molecule_from_smiles, smiles_available
from orcanvas.gui.dialogs.atom_table import AtomTableDialog
from orcanvas.gui.dialogs.export_image import ExportImageDialog
from orcanvas.gui.dialogs.job_setup import JobSetupDialog
from orcanvas.gui.dialogs.settings import SettingsDialog
from orcanvas.gui.doc_tabs import DocumentTabBar, Workspace
from orcanvas.gui.i18n import tr
from orcanvas.gui.icons import make_app_icon
from orcanvas.gui.main_window_ui import (  # noqa: F401 - path helpers re-exported
    TAB_KEYS,
    MainWindowUiMixin,
    default_log_path,
    default_settings_path,
)
from orcanvas.gui.panels.build import BuildPanel
from orcanvas.gui.panels.info import InfoPanel
from orcanvas.gui.panels.jobs import JobsPanel
from orcanvas.gui.panels.orbitals import OrbitalsPanel
from orcanvas.gui.panels.remote_jobs import RemoteJobsPanel
from orcanvas.gui.panels.spectrum import SpectrumPanel
from orcanvas.gui.panels.trajectory import TrajectoryPanel
from orcanvas.gui.panels.vibrations import VibrationsPanel
from orcanvas.gui.viewer3d import DISPLAY_STYLES, LABEL_MODES, Viewer3D
from orcanvas.inputgen.versions import needs_orca7
from orcanvas.io.orca_types import CHARGE_SETS
from orcanvas.io.registry import Document, load_file
from orcanvas.io.structure_formats import is_periodic_target, write_structure
from orcanvas.io.textenc import read_text
from orcanvas.io.xyz import write_xyz
from orcanvas.runtime.companion import resolve_plot_tools
from orcanvas.runtime.orca_installs import major_of
from orcanvas.runtime.resources import machine_resources
from orcanvas.runtime.settings import Settings

logger = logging.getLogger("orcanvas")


class _LoadWorker(QThread):
    """Parse a file off the GUI thread; emits the Document or an error message."""

    loaded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()
    #: 0..1000 — big trajectories report how far the indexing got
    progress = Signal(int)

    def __init__(self, path: Path, parent: QWidget | None = None, step: int | None = None) -> None:
        super().__init__(parent)
        self._path = path
        self._step = step
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        from orcanvas.io.xyz_index import LoadCancelled

        try:
            doc = load_file(self._path, progress=lambda f: self.progress.emit(int(f * 1000)),
                            cancel=lambda: self._cancel, step=self._step)
            if self._cancel:
                self.cancelled.emit()
            else:
                self.loaded.emit(doc)
        except LoadCancelled:
            self.cancelled.emit()
        except Exception as exc:  # noqa: BLE001 - reported to the user
            logger.exception("Failed to open file: %s", self._path)
            self.failed.emit(str(exc))


class _VersionDetector(QObject):
    """Detects missing ORCA versions on a daemon thread (never blocks the GUI or closing the app)."""

    found = Signal(dict)

    def start(self, installs) -> threading.Thread:
        """Emits ``found({install id: (version, install key at detection time)})``."""
        from orcanvas.runtime.orca_installs import OrcaInstall, detect_missing_versions, install_key

        snapshot = [OrcaInstall.from_dict(i.to_dict()) for i in installs]
        keys = {i.id: install_key(i) for i in snapshot}

        def work() -> None:
            result = {k: (v, keys[k]) for k, v in detect_missing_versions(snapshot).items()}
            try:
                self.found.emit(result)
            except RuntimeError:          # the window (and this object) is already gone
                pass

        t = threading.Thread(target=work, name="orcanvas-orca-version", daemon=True)
        t.start()
        return t


class MainWindow(MainWindowUiMixin, QMainWindow):
    """Primary Orcanvas window with 3D molecular viewer and right analysis dock."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        settings_path: Path | None = None,
        restore_state: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings_path = settings_path or default_settings_path()
        self._settings = settings if settings is not None else Settings.load(self._settings_path)
        self._persist_state = restore_state
        self._workspaces: list[Workspace] = [Workspace()]
        self._ws_index = 0
        self.doc_tabs: DocumentTabBar | None = None
        self._syncing_controls = False
        self._load_token = 0
        self._load_workers: list[_LoadWorker] = []
        self._remote_browser = None              # Calculate → Browse Remote Files (non-modal)
        #: status-bar text to show once a given file has loaded (path key -> text), e.g. a version note
        self._status_after_load: dict[str, str] = {}
        #: background detection of ORCA versions the settings do not know (see detect_orca_versions)
        self._auto_detect_versions = False
        self._version_detector = _VersionDetector(self)
        self._version_detector.found.connect(self._on_versions_found)
        self._version_thread: threading.Thread | None = None
        self._version_tried: set[tuple[str, str, str, str]] = set()
        self._detect_retry_pending = False
        #: versions detected this session, by installation configuration (see _fill_known_versions)
        self._versions_found: dict[tuple[str, str, str, str], str] = {}

        self.setWindowTitle(tr("app.window_title"))
        self.setWindowIcon(make_app_icon())
        self.setAcceptDrops(True)
        self.resize(1360, 860)

        # Central 3D viewer, with a tab per open document above it
        self.viewer = Viewer3D(self)
        central = QWidget(self)
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        self.doc_tabs = DocumentTabBar(central)
        self.doc_tabs.addTab(self._workspaces[0].label())
        self.doc_tabs.setVisible(False)
        cl.addWidget(self.doc_tabs)
        # the start page lies over the 3-D view while the tab is empty
        from PySide6.QtWidgets import QStackedLayout

        from orcanvas.gui.start_page import StartPage

        view_box = QWidget(central)
        # one page at a time: the VTK view is a native window, which would cover any widget laid over it
        stack = QStackedLayout(view_box)
        stack.addWidget(self.viewer)
        self.start_page = StartPage(view_box)
        stack.addWidget(self.start_page)
        self._view_stack = stack
        cl.addWidget(view_box, 1)
        self.setCentralWidget(central)

        # Right dock with four tabs
        self.dock = QDockWidget(tr("app.dock_title"), self)
        self.dock.setObjectName("AnalysisDock")
        self.dock.setAllowedAreas(
            Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.LeftDockWidgetArea
        )
        self.dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        self.dock.setMinimumWidth(440)

        self.tabs = QTabWidget(self.dock)
        self.info_panel = InfoPanel(self.tabs)
        self.trajectory_panel = TrajectoryPanel(self.tabs)
        self.vibrations_panel = VibrationsPanel(self.tabs)
        self.spectrum_panel = SpectrumPanel(self.tabs)

        self.tabs.addTab(self.info_panel, tr("tab.info"))
        self.tabs.addTab(self.trajectory_panel, tr("tab.trajectory"))
        self.tabs.addTab(self.vibrations_panel, tr("tab.vibrations"))
        self.tabs.addTab(self.spectrum_panel, tr("tab.spectra"))
        self.orbitals_panel = OrbitalsPanel(self.tabs)
        self.orbitals_panel.selection_provider = lambda: list(self.viewer.selected_atoms)
        self.tabs.addTab(self.orbitals_panel, tr("tab.orbitals"))
        self.build_panel = BuildPanel(self.tabs)
        self.tabs.addTab(self.build_panel, tr("tab.build"))
        self._atom_table: AtomTableDialog | None = None
        self._symmetry = None
        self._nbo = None
        self._energy_table = None
        self._reaction = None
        self._thermo = None
        self._methods = None
        self._last_remote = ""
        self.jobs_panel = JobsPanel(self)
        self.tabs.addTab(self.jobs_panel, tr("tab.jobs"))
        self.remote_panel = RemoteJobsPanel(lambda: self._settings.remote_profiles,
                                            self._settings_path.parent / "remote_jobs.json", self)
        self.tabs.addTab(self.remote_panel, tr("tab.remote"))
        for i in range(self.tabs.indexOf(self.jobs_panel)):  # the job tabs are always available
            self.tabs.setTabEnabled(i, False)
        self.tabs.setTabEnabled(self.tabs.indexOf(self.build_panel), True)  # build from nothing

        self.dock.setWidget(self.tabs)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)

        # Menus, toolbar, status bar
        self._build_actions()
        self._build_menus()
        self._build_toolbar()
        self._build_statusbar()
        self._connect_signals()

        # Apply initial settings
        self.apply_settings(self._settings, save=False)

        if restore_state:
            self._restore_window_state()
        else:
            self.resizeDocks([self.dock], [480], Qt.Orientation.Horizontal)

        self.statusBar().showMessage(tr("app.no_file"))
        self._show_start_page(self._doc is None and self.viewer.molecule is None)

    # ------------------------------------------------------------------ UI setup
    def _build_statusbar(self) -> None:
        sb = self.statusBar()
        self.lbl_measurement = QLabel(tr("measure.hint"))
        self.lbl_measurement.setStyleSheet("color: #334155; padding: 0 6px;")
        sb.addPermanentWidget(self.lbl_measurement)

    def _connect_signals(self) -> None:
        self.start_page.open_requested.connect(self.open_file_dialog)
        self.start_page.smiles_requested.connect(lambda: self.new_from_smiles())
        self.start_page.examples_requested.connect(self.open_examples)
        self.start_page.orca_requested.connect(lambda: self.open_settings_dialog(initial_tab=1))
        self.start_page.guide_requested.connect(self.open_guide)
        self.viewer.selection_changed.connect(self._on_viewer_selection_changed)
        self.info_panel.atoms_selected.connect(self._on_info_atoms_selected)
        self.info_panel.step_requested.connect(self._on_step_requested)
        self.info_panel.status_message.connect(lambda m: self.statusBar().showMessage(m, 4000))

        self.trajectory_panel.frame_changed.connect(self._on_trajectory_frame_changed)
        self.trajectory_panel.status_message.connect(lambda m: self.statusBar().showMessage(m, 4000))

        self.vibrations_panel.coordinates_updated.connect(self.viewer.update_coordinates)
        self.vibrations_panel.movie_requested.connect(lambda: self.export_movie_dialog("vibration"))
        self.vibrations_panel.thermo_requested.connect(lambda: self.open_thermo())
        self.trajectory_panel.movie_requested.connect(lambda: self.export_movie_dialog("trajectory"))
        self.vibrations_panel.arrows_updated.connect(self.viewer.set_displacement_arrows)
        self.vibrations_panel.status_message.connect(lambda m: self.statusBar().showMessage(m, 4000))
        self.orbitals_panel.surfaces_changed.connect(self.viewer.set_surfaces)
        self.build_panel.edited.connect(self.apply_edit)
        self.build_panel.new_requested.connect(lambda m: self.open_new_molecule(m, tr("build.new_label")))
        self.build_panel.message.connect(lambda m: self.statusBar().showMessage(m, 8000))
        self.build_panel.table_requested.connect(self.open_atom_table)
        self.build_panel.place_mode_changed.connect(self.viewer.set_place_mode)
        # placing atoms in an empty window happens in the 3-D view: the start page makes way
        self.build_panel.place_mode_changed.connect(lambda on, *_a: on and self._show_start_page(False))
        self.build_panel.drag_mode_changed.connect(self.viewer.set_drag_mode)
        self.viewer.drag_finished.connect(self._on_atoms_dragged)
        self.viewer.place_requested.connect(self.build_panel.place)
        self.tabs.currentChanged.connect(self._leave_build_modes)
        self.viewer.selection_changed.connect(self._on_selection_for_editing)
        self.orbitals_panel.cube_shown.connect(lambda: self.viewer.reset_view(include_surfaces=True))

        self.spectrum_panel.ir_mode_selected.connect(self._on_ir_stick_clicked)
        self.spectrum_panel.nmr.atoms_selected.connect(self.viewer.set_selected_atoms)
        self.spectrum_panel.nmr.set_references(self._settings.nmr_references)
        self.spectrum_panel.nmr.reference_changed.connect(self._on_nmr_reference)
        self.spectrum_panel.status_message.connect(lambda m: self.statusBar().showMessage(m, 4000))

        self.tabs.currentChanged.connect(self._on_tab_changed)

        self.jobs_panel.version_note.connect(self._remember_status_after_load)
        self.jobs_panel.open_result.connect(self.open_file_async)
        self.doc_tabs.currentChanged.connect(lambda i: self.switch_tab(i) if i != self._ws_index else None)
        self.doc_tabs.tabCloseRequested.connect(lambda i: self.close_tab(i))
        self.doc_tabs.tabMoved.connect(self._on_doc_tab_moved)
        self.doc_tabs.close_others_requested.connect(self.close_other_tabs)
        self.jobs_panel.status_message.connect(lambda m: self.statusBar().showMessage(m, 6000))
        self.remote_panel.open_result.connect(self.open_file_async)
        self.remote_panel.result_fetched.connect(self._remote_result_fetched)
        self.remote_panel.status_message.connect(lambda m: self.statusBar().showMessage(m, 8000))

    # ------------------------------------------------------------------ calculations
    def open_job_setup(self) -> None:
        """Calculate → Calculation Setup: build an input for the structure on screen."""
        doc = self._doc
        if doc is None or doc.molecule is None:
            QMessageBox.information(self, tr("job.title"), tr("iss.no_structure"))
            return
        mol = doc.molecule.copy()
        mol.coords = self.viewer.current_coords.copy() if len(self.viewer.current_coords) == mol.natoms else mol.coords
        res = doc.result
        charge = res.charge if res is not None and res.charge is not None else mol.charge
        mult = res.multiplicity if res is not None and res.multiplicity is not None else mol.multiplicity
        initial_spec, notes = None, None
        if doc.path.suffix.lower() == ".inp":             # GaussView-style: start from the file's own settings
            from orcanvas.inputgen.from_input import spec_from_input_text
            from orcanvas.io.registry import load_file

            def _structure(p):
                return load_file(p).molecule

            try:
                rb = spec_from_input_text(read_text(doc.path),
                                          base_dir=doc.path.parent, read_structure=_structure,
                                          stem=doc.path.stem)
                initial_spec, notes = rb.spec, [("rb.read_from", {"name": doc.path.name}), *rb.notes]
                initial_spec.charge, initial_spec.multiplicity = charge, mult
            except (OSError, ValueError):
                initial_spec = None
        from orcanvas.inputgen.templates import TEMPLATE_FILE_NAME

        pre_inst = self._settings.orca_install(self._settings.last_orca) or self._settings.default_orca_install()
        res_cfg = pre_inst.tool if pre_inst is not None else self._settings.tools.get("orca")
        dlg = JobSetupDialog(
            mol,
            default_dir=doc.path.parent,
            default_stem=doc.path.stem,
            charge=charge,
            multiplicity=mult,
            selected_atoms=lambda: list(self.viewer.selected_atoms),
            index_base=self._settings.atom_index_base,
            resources=machine_resources(res_cfg),
            templates_path=self._settings_path.parent / TEMPLATE_FILE_NAME,
            initial_spec=initial_spec,
            initial_notes=notes,
            orca_installs=self._settings.orca_installs,
            default_orca=self._settings.default_orca,
            last_orca=self._settings.last_orca,
            remote_profiles=self._settings.remote_profiles,
            parent=self,
        )
        dlg.run_requested.connect(self.run_input_file)
        dlg.remote_requested.connect(lambda p, d=dlg: self.submit_remote(p, profile_name=d.selected_remote_name))
        dlg.setModal(False)
        dlg.show()
        self._job_dialog = dlg  # keep a reference while it is open

    def open_restart(self, path=None):
        """Calculate → Continue a Calculation: a new input from the output on screen (or ``path``)."""
        from orcanvas.gui.dialogs.restart import RestartDialog

        step = None
        doc = self._doc
        if path is None and doc is not None and doc.kind == "orca_out" and doc.path.suffix.lower() in (".out", ".log"):
            path, step = doc.path, doc.result.step if doc.result is not None else None
        dlg = RestartDialog(self, path, step)
        dlg.run_requested.connect(self.run_input_file)
        dlg.show()
        self._restart = dlg
        return dlg

    def _pick_orca_install(self) -> str | None:
        """Ask the user which configured ORCA installation to use; returns its id or None on cancel."""
        from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QLabel, QVBoxLayout

        dlg = QDialog(self)
        dlg.setWindowTitle(tr("jobs.pick_orca_title"))
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(tr("jobs.pick_orca_prompt")))
        combo = QComboBox(dlg)
        unknown = tr("job.orca.version_unknown")
        for inst in self._settings.orca_installs:
            name = inst.name.strip() or tr("settings.orca.unnamed")
            ver = inst.version.strip() or unknown
            combo.addItem(f"{name} ({ver})", inst.id)
        default_inst = self._settings.default_orca_install()
        if default_inst is not None:
            idx = combo.findData(default_inst.id)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        lay.addWidget(combo)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, dlg)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        lay.addWidget(btns)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        return str(combo.currentData() or "")

    def run_input_file(self, path: str | None = None, install_id: str | None = None) -> None:
        """Run an ORCA input with the chosen/default ORCA (asks for a file when ``path`` is None)."""
        if not path:
            start = str(self._doc.path.parent) if self._doc is not None else str(Path.cwd())
            path, _ = QFileDialog.getOpenFileName(self, tr("jobs.run_inp_title"), start, tr("job.save_filter"))
            if not path:
                return
            if not install_id and len(self._settings.orca_installs) > 1:
                picked = self._pick_orca_install()
                if picked is None:
                    return
                install_id = picked

        inst = self._settings.orca_install(install_id) if install_id else None
        if inst is None:
            inst = self._settings.default_orca_install()
        if inst is not None:
            cfg = inst.tool
            chosen_id = inst.id
            expected_version = inst.version.strip()
            install_name = inst.name.strip() or tr("settings.orca.unnamed")
        else:
            cfg = self._settings.tools.get("orca")
            chosen_id = ""
            expected_version = ""
            install_name = ""
        if cfg is None or not cfg.path.strip():
            self._ask_configure_orca()
            return
        if inst is not None and major_of(inst.version) == 6:
            try:
                inp_text = read_text(path)
            except OSError:
                inp_text = ""
            orca7_words = needs_orca7(inp_text)
            if orca7_words:
                ans = QMessageBox.question(
                    self,
                    tr("jobs.orca7_on_6_title"),
                    tr(
                        "jobs.orca7_on_6_body",
                        file=Path(path).name,
                        words=", ".join(orca7_words),
                        install=install_name,
                        version=expected_version,
                    ),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if ans != QMessageBox.StandardButton.Yes:
                    return
        from orcanvas.runtime.jobs import followup_of

        problems: list[str] = []
        then = followup_of(path, problems)
        if self.jobs_panel.submit(
            path,
            cfg,
            low_priority=self._settings.low_priority_jobs,
            then=then,
            expected_version=expected_version,
            install_name=install_name,
        ) is not None:
            if chosen_id and self._settings.last_orca != chosen_id:
                self._settings.last_orca = chosen_id
                self._save_settings_silent()
            if problems:
                QMessageBox.warning(self, tr("jobs.start_failed_title"),
                                    tr("jobs.followup_mismatch", name=Path(path).stem + "_sp.inp"))
            self.tabs.setCurrentIndex(self.tabs.indexOf(self.jobs_panel))

    # ------------------------------------------------------------------ remote submission
    def open_remote_servers(self) -> bool:
        """Calculate → Remote Servers: edit the SSH profiles; True if the user pressed OK."""
        from orcanvas.gui.dialogs.remote import RemoteProfilesDialog

        dlg = RemoteProfilesDialog(self._settings.remote_profiles, self)
        if dlg.exec() != RemoteProfilesDialog.DialogCode.Accepted:
            return False
        self._settings.remote_profiles = dlg.profiles
        self._save_settings_silent()
        return True

    def submit_remote(self, path: str | None = None, profile_name: str | None = None) -> None:
        """Calculate → Submit to Remote: send an ORCA input to a server over SSH."""
        from orcanvas.gui.dialogs.remote import RemoteSubmitDialog

        if not self._settings.remote_profiles:
            QMessageBox.information(self, tr("rem.submit_title"), tr("rem.no_servers"))
            if not self.open_remote_servers() or not self._settings.remote_profiles:
                return
        if not path:
            doc = self._doc
            if doc is not None and doc.path.suffix.lower() == ".inp" and doc.path.is_file():
                path = str(doc.path)
            else:
                start = str(doc.path.parent) if doc is not None else str(Path.cwd())
                path, _ = QFileDialog.getOpenFileName(self, tr("rem.submit_title"), start, tr("job.save_filter"))
                if not path:
                    return
        dlg = RemoteSubmitDialog(
            path,
            self._settings.remote_profiles,
            self,
            last_profile=profile_name or self._last_remote,
        )
        dlg.submitted.connect(self._remote_submitted)
        dlg.exec()

    def submit_remote_batch(self, paths: list[str] | None = None):
        """Calculate → Submit Several to Remote: one job per input, to one server."""
        from orcanvas.gui.dialogs.remote import RemoteBatchSubmitDialog

        if not self._settings.remote_profiles:
            QMessageBox.information(self, tr("rem.batch_title"), tr("rem.no_servers"))
            if not self.open_remote_servers() or not self._settings.remote_profiles:
                return None
        if not paths:
            doc = self._doc
            start = str(doc.path.parent) if doc is not None else str(Path.cwd())
            paths, _ = QFileDialog.getOpenFileNames(self, tr("rem.batch_pick"), start, tr("job.save_filter"))
            if not paths:
                return None
        dlg = RemoteBatchSubmitDialog(paths, self._settings.remote_profiles, self, last_profile=self._last_remote)
        dlg.submitted.connect(self._remote_submitted)
        dlg.exec()
        return dlg

    def browse_remote(self):
        """Calculate → Browse Remote Files: look into a server's folders and download results."""
        from orcanvas.gui.dialogs.remote import RemoteBrowserDialog

        if not self._settings.remote_profiles:
            QMessageBox.information(self, tr("rem.browse_title"), tr("rem.no_servers"))
            if not self.open_remote_servers() or not self._settings.remote_profiles:
                return None
        doc = self._doc
        local = doc.path.parent if doc is not None and getattr(doc, "path", None) else Path.home()
        dlg = RemoteBrowserDialog(self._settings.remote_profiles, self, last_profile=self._last_remote, local_dir=local)
        dlg.open_file.connect(self.open_file_async)
        dlg.show()
        self._remote_browser = dlg
        return dlg

    def _remote_result_fetched(self, path: str) -> None:
        """A remote job ended and came back: open it unless that would replace unsaved edits."""
        ws = self._ws()
        if ws.unsaved and not self._settings.open_in_new_tab:     # would replace unsaved edits
            self.statusBar().showMessage(tr("rem.auto_fetched", name=Path(path).name), 15000)
            return
        self.open_file_async(path)                                # in its own tab

    def _remote_submitted(self, job) -> None:
        self._last_remote = job.profile
        self.remote_panel.add_job(job)
        self.tabs.setCurrentWidget(self.remote_panel)

    # ------------------------------------------------------------------ document tabs
    def _ws(self) -> Workspace:
        return self._workspaces[self._ws_index]

    @property
    def _doc(self) -> Document | None:
        return self._ws().doc

    @_doc.setter
    def _doc(self, doc: Document | None) -> None:
        ws = self._ws()
        if doc is not ws.doc:
            ws.saved = False
        ws.doc = doc
        self._update_tab(self._ws_index)

    @property
    def _history(self) -> EditHistory:
        return self._ws().history

    @property
    def workspaces(self) -> list[Workspace]:
        return list(self._workspaces)

    def _update_tab(self, index: int) -> None:
        bar = self.doc_tabs
        if bar is None or not 0 <= index < bar.count():
            return
        ws = self._workspaces[index]
        bar.setTabText(index, ws.label())
        bar.setTabToolTip(index, ws.tooltip())
        bar.setVisible(bar.count() > 1)

    def _find_tab(self, path: Path) -> int | None:
        """The tab showing the file ``path`` as loaded (not an edited copy of it)."""
        try:
            key = path.resolve()
        except OSError:
            key = path
        for i, ws in enumerate(self._workspaces):
            d = ws.doc
            if d is not None and d.kind not in ("edited", "new"):
                try:
                    if Path(d.path).resolve() == key:
                        return i
                except OSError:
                    continue
        return None

    def _place_document(self, doc: Document, p: Path) -> None:
        """Show a newly loaded document: in the tab that already has this file, in the
        current tab when it is empty, otherwise (by default) in a new tab."""
        same = self._find_tab(p) if doc.kind not in ("edited", "new") else None
        if same is not None:
            self.switch_tab(same, show=False)
            self._ws().history.clear()
            self._ws().camera = None
        elif self._doc is not None and self._settings.open_in_new_tab:
            self.new_tab(show=False)
        self._apply_document(doc, p)

    def new_tab(self, *, show: bool = True) -> int:
        """Add an empty tab after the current one and switch to it."""
        self._store_view()
        idx = self._ws_index + 1
        self._workspaces.insert(idx, Workspace())
        self.doc_tabs.blockSignals(True)
        self.doc_tabs.insertTab(idx, self._workspaces[idx].label())
        self.doc_tabs.setCurrentIndex(idx)
        self.doc_tabs.blockSignals(False)
        self._ws_index = idx
        self._update_tab(idx)
        if show:
            self._display_workspace(self._ws())
        return idx

    def _store_view(self) -> None:
        ws = self._ws()
        ws.camera = self.viewer.camera_state()
        ws.selection = list(self.viewer.selected_atoms)
        ws.dock_tab = self.tabs.currentIndex()

    def switch_tab(self, index: int, *, show: bool = True) -> None:
        if not 0 <= index < len(self._workspaces):
            return
        if index != self._ws_index:
            self._store_view()
            self._leave_build_modes()
            self._ws_index = index
        if self.doc_tabs.currentIndex() != index:
            self.doc_tabs.blockSignals(True)
            self.doc_tabs.setCurrentIndex(index)
            self.doc_tabs.blockSignals(False)
        if show:
            self._display_workspace(self._ws())
            self.statusBar().clearMessage()

    def _display_workspace(self, ws: Workspace) -> None:
        """Put a tab's document, camera, selection and analysis page back on screen."""
        doc = ws.doc
        if doc is None:
            self._show_empty()
        elif doc.kind == "edited":
            self._display_edited(doc, ws.selection, keep_camera=False)
        else:
            self._apply_document(doc, Path(doc.path), switching=True)
        if doc is not None:
            self.viewer.set_camera_state(ws.camera)
            if ws.selection:
                self.viewer.set_selected_atoms([i for i in ws.selection if doc.molecule is not None
                                                and i < doc.molecule.natoms])
            if self.tabs.isTabEnabled(ws.dock_tab):
                self.tabs.setCurrentIndex(ws.dock_tab)
        self.act_undo.setEnabled(ws.history.can_undo)
        self.act_redo.setEnabled(ws.history.can_redo)
        self._update_tab(self._ws_index)

    def _show_empty(self) -> None:
        self.vibrations_panel.stop_animation(reset_geometry=False)
        self.trajectory_panel.stop_playback()
        self.viewer.set_molecule(None)
        for panel in (self.info_panel, self.trajectory_panel, self.vibrations_panel, self.spectrum_panel,
                      self.orbitals_panel):
            panel.set_document(None)
        self.build_panel.set_molecule(None)
        was = self.tabs.currentWidget()
        for i in range(self.tabs.indexOf(self.jobs_panel)):
            self.tabs.setTabEnabled(i, False)
        self.tabs.setTabEnabled(self.tabs.indexOf(self.build_panel), True)
        if was not in (self.jobs_panel, self.remote_panel):      # an empty window: build from nothing
            self.tabs.setCurrentWidget(self.build_panel)
        self._refresh_symmetry()
        self._refresh_color_actions()
        self._refresh_dipole()
        self._refresh_thermo()
        self._refresh_nbo()
        self.setWindowTitle(tr("app.window_title"))
        self._show_start_page(True)

    def _show_start_page(self, on: bool) -> None:
        sp = getattr(self, "start_page", None)
        if sp is None:
            return
        if on:
            cfg = self._settings.tools.get("orca")
            sp.set_orca_status(cfg.path if cfg is not None else "", getattr(cfg, "mode", "native"))
        self._view_stack.setCurrentWidget(sp if on else self.viewer)

    def _ask_configure_orca(self) -> None:
        """ORCA is needed and not set up: say so, with a button straight to its settings page."""
        box = QMessageBox(QMessageBox.Icon.Warning, tr("jobs.start_failed_title"),
                          tr("jobs.err.orca_not_configured"), parent=self)
        go = box.addButton(tr("jobs.go_settings"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is go:
            self.open_settings_dialog(initial_tab=1)
    def close_tab(self, index: int | None = None, *, ask: bool = True) -> bool:
        """Close a tab (asks first when its structure is not saved).  False if kept."""
        index = self._ws_index if index is None else index
        if not 0 <= index < len(self._workspaces):
            return False
        ws = self._workspaces[index]
        if ask and ws.unsaved:
            ans = QMessageBox.question(self, tr("tabs.close"), tr("tabs.close_unsaved", name=ws.label().lstrip("*")))
            if ans != QMessageBox.StandardButton.Yes:
                return False
        was_current = index == self._ws_index
        if was_current:
            self._leave_build_modes()
        del self._workspaces[index]
        self.doc_tabs.blockSignals(True)
        self.doc_tabs.removeTab(index)
        if not self._workspaces:
            self._workspaces.append(Workspace())
            self.doc_tabs.addTab(self._workspaces[0].label())
        if index < self._ws_index or (was_current and self._ws_index >= len(self._workspaces)):
            self._ws_index = max(0, self._ws_index - 1)
        self.doc_tabs.setCurrentIndex(self._ws_index)
        self.doc_tabs.blockSignals(False)
        if was_current:
            self._display_workspace(self._ws())
        self._update_tab(self._ws_index)
        return True

    def close_other_tabs(self, keep: int) -> None:
        keep_uid = self._workspaces[keep].uid
        for ws in [w for w in self._workspaces if w.uid != keep_uid]:
            if not self.close_tab(self._workspaces.index(ws)):
                continue
        self.switch_tab(next(i for i, w in enumerate(self._workspaces) if w.uid == keep_uid))

    def _on_doc_tab_moved(self, frm: int, to: int) -> None:
        """The user dragged a tab: keep the workspace list in the same order."""
        ws = self._workspaces.pop(frm)
        self._workspaces.insert(to, ws)
        self._ws_index = self.doc_tabs.currentIndex()

    def _other_tab_structures(self) -> list:
        """(label, molecule) of the structures shown in the other tabs (for the overlay)."""
        out = []
        for i, ws in enumerate(self._workspaces):
            if i != self._ws_index and ws.doc is not None and ws.doc.molecule is not None:
                out.append((ws.label(), ws.doc.molecule))
        return out

    def _open_tab_outputs(self, kind: str = "") -> list[Path]:
        """Outputs open in the tabs, as files (``kind`` "orca_out": ORCA's only)."""
        return [Path(ws.doc.path) for ws in self._workspaces
                if ws.doc is not None and ws.doc.kind not in ("edited", "new") and kind in ("", ws.doc.kind)
                and Path(ws.doc.path).suffix.lower() in (".out", ".log")]

    def next_tab(self, step: int = 1) -> None:
        n = len(self._workspaces)
        if n > 1:
            self.switch_tab((self._ws_index + step) % n)

    # ------------------------------------------------------------------ document loading
    @property
    def document(self) -> Document | None:
        return self._doc

    def open_file_dialog(self) -> None:
        start_dir = str(self._doc.path.parent) if self._doc is not None else str(Path.cwd())
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("dialog.open_title"),
            start_dir,
            tr("dialog.open_filter"),
        )
        if path:
            self.open_file_async(path)

    # Interactive opens (dialog, recent files, drag-and-drop) parse in a worker thread so a
    # large output never freezes the window; scripted/CLI opens use load_document().
    def _on_step_requested(self, step: int) -> None:
        """Show another calculation of the same output, in the same tab."""
        if self._doc is not None:
            self.open_file_async(self._doc.path, step=step)

    def open_file_async(self, path: str | Path, step: int | None = None) -> None:
        p = Path(path)
        if p.suffix.lower() == ".orcrxn":
            self.open_reaction(p)
            return
        self._load_token += 1
        token = self._load_token
        worker = _LoadWorker(p, self, step)
        self._load_workers.append(worker)
        worker.loaded.connect(lambda doc, t=token, fp=p: self._on_async_loaded(t, fp, doc))
        worker.failed.connect(lambda err, t=token, fp=p: self._on_async_failed(t, fp, err))
        worker.cancelled.connect(lambda t=token, fp=p: self._on_async_cancelled(t, fp))
        worker.finished.connect(lambda w=worker: self._forget_worker(w))
        # a progress dialog with Cancel appears only when loading takes a while (big trajectories)
        dlg = QProgressDialog(tr("app.loading", filename=p.name), tr("app.cancel_loading"), 0, 1000, self)
        dlg.setWindowTitle(tr("app.name"))
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(600)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setValue(0)
        worker.progress.connect(dlg.setValue)
        dlg.canceled.connect(worker.cancel)
        worker.finished.connect(dlg.close)
        worker.finished.connect(dlg.deleteLater)
        self._load_dialog = dlg
        QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)
        self.statusBar().showMessage(tr("app.loading", filename=p.name))
        worker.start()

    def _forget_worker(self, worker: "_LoadWorker") -> None:
        if worker in self._load_workers:
            self._load_workers.remove(worker)
        worker.deleteLater()

    def _on_async_loaded(self, token: int, path: Path, doc: Document) -> None:
        QApplication.restoreOverrideCursor()
        self._place_document(doc, path)          # every file opened gets shown (its own tab)

    def _on_async_cancelled(self, token: int, path: Path) -> None:
        QApplication.restoreOverrideCursor()
        self.statusBar().showMessage(tr("app.loading_cancelled", filename=path.name), 5000)

    def _on_async_failed(self, token: int, path: Path, error: str) -> None:
        QApplication.restoreOverrideCursor()
        self.statusBar().clearMessage()
        QMessageBox.warning(self, tr("app.open_error_title"), tr("app.open_error_body", path=str(path), error=error))

    def load_document(self, path: str | Path, *, show_error_dialog: bool = True, step: int | None = None) -> bool:
        """Load a supported file synchronously into the viewer and panels without crashing."""
        p = Path(path).absolute()
        if p.suffix.lower() == ".orcrxn":
            self.open_reaction(p)
            return True
        try:
            doc = load_file(p, step=step)
        except Exception as exc:
            logger.exception("Failed to open file: %s", p)
            if show_error_dialog:
                QMessageBox.warning(
                    self,
                    tr("app.open_error_title"),
                    tr("app.open_error_body", path=str(p), error=str(exc)),
                )
            return False
        self._place_document(doc, p)
        return True

    def _apply_document(self, doc: Document, p: Path, *, switching: bool = False) -> None:
        """Show ``doc`` in the current tab (``switching``: coming back to a tab, nothing is reset)."""
        self._show_start_page(False)
        self.vibrations_panel.stop_animation(reset_geometry=False)
        self.trajectory_panel.stop_playback()

        first_document = self._doc is None and not switching
        self._doc = doc
        self.setWindowTitle(tr("app.window_title_file", filename=p.name))

        charges = doc.result.mulliken_charges if doc.result is not None else None
        self.viewer.set_molecule(doc.molecule, keep_camera=False, charges=charges)

        self.info_panel.set_document(doc)
        self.trajectory_panel.set_document(doc)
        self.vibrations_panel.set_document(doc)
        self._refresh_thermo()
        self._refresh_nbo()
        self.spectrum_panel.set_document(doc)
        self.orbitals_panel.set_document(doc)
        self._schedule_view_check()
        if doc.kind != "edited":
            if not switching:
                self._history.clear()
            if self._atom_table is not None and self._atom_table.isVisible():
                self._atom_table.set_molecule(doc.molecule, self._settings.atom_index_base)
        self._refresh_symmetry()
        self.build_panel.set_molecule(self._editable_molecule())
        self.act_undo.setEnabled(self._history.can_undo)
        self.act_redo.setEnabled(self._history.can_redo)

        # Enable / disable tabs strictly according to available data
        has_traj = len(doc.frames) > 1 or doc.scan is not None or doc.reaction_path is not None
        has_vib = doc.vibrations is not None
        has_spec = (doc.vibrations is not None) or bool(doc.excited_states) or (
            doc.result is not None and bool(doc.result.nmr_shieldings or doc.result.nmr_couplings))

        self.tabs.setTabEnabled(0, True)
        self.tabs.setTabEnabled(1, has_traj)
        self.tabs.setTabEnabled(2, has_vib)
        self.tabs.setTabEnabled(3, has_spec)
        self.tabs.setTabEnabled(4, self.orbitals_panel.has_content(doc))
        self.tabs.setTabEnabled(5, True)
        # stay on the Jobs tab only if the user was looking at it (not just because it was
        # the only enabled tab before the first document)
        if switching:
            pass                                       # the tab's own analysis page is restored
        elif doc.cube is not None:
            self.tabs.setCurrentWidget(self.orbitals_panel)
        elif (doc.reaction_path is not None or doc.md is not None or doc.ensemble) \
                and (first_document or self.tabs.currentWidget() is not self.jobs_panel):
            self.tabs.setCurrentWidget(self.trajectory_panel)
        elif doc.kind in ("edited", "new") and self.tabs.currentWidget() is self.build_panel:
            pass
        elif first_document or self.tabs.currentWidget() is not self.jobs_panel:
            self.tabs.setCurrentIndex(0)

        # Enable/disable charge label option depending on available charges
        has_charges = charges is not None and len(charges) > 0
        self.label_actions["charge"].setEnabled(has_charges)
        self._refresh_color_actions()
        self._refresh_dipole()

        # Record in recent files (skip in ephemeral screenshot runs)
        if self._persist_state and p.is_file() and not switching:
            self._settings.add_recent_file(p.resolve())
            self._save_settings_silent()
            self._rebuild_recent_menu()

        if doc.kind == "new":
            self.setWindowTitle(tr("app.window_title_file", filename=tr("doc.unsaved", name=p.name)))
        if switching:
            return
        extra = self._status_after_load.pop(self._path_key(p), "")
        loaded = tr("app.loaded_file", filename=p.name)
        self.statusBar().showMessage(f"{loaded} — {extra}" if extra else loaded, 20000 if extra else 5000)

    def select_tab_by_name(self, name: str) -> bool:
        key = name.strip().lower()
        if key not in TAB_KEYS:
            return False
        idx = TAB_KEYS.index(key)
        if not self.tabs.isTabEnabled(idx):
            return False
        self.tabs.setCurrentIndex(idx)
        return True

    # ------------------------------------------------------------------ view controls
    def _set_style(self, style: str) -> None:
        if self._syncing_controls or style not in DISPLAY_STYLES:
            return
        self._syncing_controls = True
        try:
            self.style_actions[style].setChecked(True)
            idx = self.combo_style.findData(style)
            if idx >= 0:
                self.combo_style.setCurrentIndex(idx)
            self.viewer.set_display_style(style)
        finally:
            self._syncing_controls = False

    _CHARGE_ATTR = CHARGE_SETS

    def _charge_set(self, key: str):
        """Charges ``key`` of the document on screen, or None (also for an edited structure)."""
        doc = self._doc
        if doc is None or doc.result is None or doc.kind == "edited" or key not in self._CHARGE_ATTR:
            return None
        values = getattr(doc.result, self._CHARGE_ATTR[key], None)
        mol = self.viewer.molecule
        if values is None or mol is None or len(values) != mol.natoms:
            return None
        return np.asarray(values, dtype=np.float64)

    def _refresh_color_actions(self) -> None:
        for key, act in self.color_actions.items():
            act.setEnabled(key == "off" or self._charge_set(key) is not None)
        chosen = next((k for k, a in self.color_actions.items() if a.isChecked()), "off")
        if chosen != "off" and self._charge_set(chosen) is None:
            self.color_actions["off"].setChecked(True)
            chosen = "off"
        self._set_color_by(chosen)

    def _set_color_by(self, key: str) -> None:
        values = self._charge_set(key) if key != "off" else None
        self.color_actions["off" if values is None else key].setChecked(True)
        names = {"mulliken": "Mulliken charges", "loewdin": "Loewdin charges", "hirshfeld": "Hirshfeld charges",
                 "natural": "Natural charges", "esp": "ESP-fitted charges", "chelpg": "CHELPG charges",
                 "mbis": "MBIS charges"}
        self.viewer.set_color_by_values(values, names.get(key, "") if values is not None else "")

    def _dipole_now(self):
        """(vector in Debye, centre of mass in Å) for the document on screen, or None."""
        doc = self._doc
        res = doc.result if doc is not None else None
        mol = self.viewer.molecule
        if res is None or doc.kind == "edited" or res.dipole_vector_au is None or mol is None:
            return None
        from orcanvas.core.elements import get_element

        m = np.array([get_element(sy).mass for sy in mol.symbols])
        com = (m[:, None] * np.asarray(mol.coords)).sum(axis=0) / m.sum()
        return np.asarray(res.dipole_vector_au, dtype=np.float64) * 2.541746, com

    def _refresh_dipole(self) -> None:
        d = self._dipole_now()
        self.act_dipole.setEnabled(d is not None)
        if d is not None and self.act_dipole.isChecked():
            self.viewer.set_dipole(*d)
        else:
            self.viewer.set_dipole(None)

    def _set_label_mode(self, mode: str) -> None:
        if self._syncing_controls or mode not in LABEL_MODES:
            return
        self._syncing_controls = True
        try:
            self.label_actions[mode].setChecked(True)
            idx = self.combo_labels.findData(mode)
            if idx >= 0:
                self.combo_labels.setCurrentIndex(idx)
            self.viewer.set_label_mode(mode)
        finally:
            self._syncing_controls = False

    def _on_nmr_reference(self, element: str, value) -> None:
        refs = dict(self._settings.nmr_references)
        if value is None:
            refs.pop(element, None)
        else:
            refs[element] = float(value)
        if refs != self._settings.nmr_references:
            self._settings.nmr_references = refs
            if self._persist_state:
                self._save_settings_silent()

    def _set_open_in_new_tab(self, on: bool) -> None:
        self._settings.open_in_new_tab = bool(on)
        if self._persist_state:
            self._save_settings_silent()

    def _set_show_bond_orders(self, show: bool) -> None:
        self.viewer.set_show_bond_orders(show)
        if self._settings.show_bond_orders != show:
            self._settings.show_bond_orders = show
            if self._persist_state:
                self._save_settings_silent()

    def _set_contacts(self) -> None:
        """View → Weak Interactions: hydrogen bonds, close contacts and their distances."""
        s = self._settings
        s.show_hbonds = self.act_hbonds.isChecked()
        s.show_contacts = self.act_contacts.isChecked()
        s.show_contact_distances = self.act_contact_distances.isChecked()
        self.act_contact_distances.setEnabled(s.show_hbonds or s.show_contacts)
        self.viewer.set_contacts(hbonds=s.show_hbonds, contacts=s.show_contacts, distances=s.show_contact_distances)
        mol = self.viewer.molecule
        if mol is not None and (s.show_hbonds or s.show_contacts):
            if mol.natoms > self.viewer.CONTACT_MAX_ATOMS:
                text = tr("contacts.too_big", n=self.viewer.CONTACT_MAX_ATOMS)
            else:
                nh, nc = self.viewer.contact_counts
                text = ", ".join(t for t, on in ((tr("contacts.n_hbonds", n=nh), s.show_hbonds),
                                                 (tr("contacts.n_contacts", n=nc), s.show_contacts)) if on)
            self.statusBar().showMessage(text, 8000)
        if self._persist_state:
            self._save_settings_silent()

    def _set_show_hydrogens(self, show: bool) -> None:
        if self._syncing_controls:
            return
        self._syncing_controls = True
        try:
            self.act_show_h.setChecked(show)
            self.act_tb_h.setChecked(show)
            self.viewer.set_show_hydrogens(show)
        finally:
            self._syncing_controls = False

    def _set_orthographic(self, ortho: bool) -> None:
        if self._syncing_controls:
            return
        self._syncing_controls = True
        try:
            self.act_orthographic.setChecked(ortho)
            self.act_perspective.setChecked(not ortho)
            self.act_tb_ortho.setChecked(ortho)
            self.viewer.set_orthographic(ortho)
        finally:
            self._syncing_controls = False

    def choose_background_color(self) -> None:
        current = QColor(self._settings.background_color)
        chosen = QColorDialog.getColor(current, self, tr("dialog.bg_color_title"))
        if chosen.isValid():
            hex_c = chosen.name()
            self._settings.background_color = hex_c
            self.viewer.set_background_color(hex_c)
            self._save_settings_silent()

    # ------------------------------------------------------------------ panel coordination
    def _on_viewer_selection_changed(self, indices: list[int], text: str) -> None:
        self.lbl_measurement.setText(text if text else tr("measure.hint"))
        self.info_panel.set_selected_atoms(indices)

    def _on_info_atoms_selected(self, indices: list[int]) -> None:
        self.viewer.set_selected_atoms(indices)

    def _on_trajectory_frame_changed(self, index: int) -> None:
        if self._doc is None or not (0 <= index < len(self._doc.frames)):
            return
        frame = self._doc.frames[index]
        cur = self.viewer.molecule
        if (
            cur is not None
            and cur.natoms == frame.molecule.natoms
            and cur.symbols == frame.molecule.symbols
        ):
            # bonds form and break along reaction paths, scans and MD runs
            self.viewer.update_coordinates(frame.molecule.coords, rebond=True)
        else:
            self.viewer.set_molecule(frame.molecule, keep_camera=True)
        # the Build tab copies the molecule; refresh it when it is shown, not on every played frame
        if self.tabs.currentWidget() is self.build_panel:
            self.build_panel.set_molecule(self._editable_molecule())

    def _on_ir_stick_clicked(self, mode_index: int) -> None:
        if self.tabs.isTabEnabled(2):
            self.tabs.setCurrentIndex(2)
            self.vibrations_panel.select_mode(mode_index, start_animation=True)

    def _on_tab_changed(self, index: int) -> None:
        # Stop active animations / arrows when leaving Vibrations or Trajectory tabs
        if index != 2:
            self.vibrations_panel.stop_animation(reset_geometry=True)
            self.vibrations_panel.clear_arrows()
        if index != 1:
            self.trajectory_panel.stop_playback()
        if self.tabs.widget(index) is self.build_panel:
            self.build_panel.set_molecule(self._editable_molecule())

    # ------------------------------------------------------------------ exports
    def save_current_xyz(self) -> None:
        """File → Save Current Structure As… (format from the extension or the chosen filter)."""
        mol = self.viewer.molecule
        if mol is None or mol.natoms == 0:
            QMessageBox.information(self, tr("app.name"), tr("app.no_structure"))
            return
        start = str(self._doc.path.with_suffix(".xyz")) if self._doc is not None else ""
        path, chosen = QFileDialog.getSaveFileName(
            self, tr("dialog.save_xyz_title"), start, tr("dialog.save_struct_filter")
        )
        if not path:
            return
        p = Path(path)
        if not p.suffix and not p.name.upper().startswith(("POSCAR", "CONTCAR")):
            m = re.search(r"\(\*(\.\w+)", chosen or "")
            p = p.with_suffix(m.group(1) if m else ".xyz")
        try:
            snap = mol.copy()
            snap.coords = self.viewer.current_coords.copy()
            if self._doc is not None and self._doc.result is not None:
                if self._doc.result.charge is not None:
                    snap.charge = self._doc.result.charge
                if self._doc.result.multiplicity is not None:
                    snap.multiplicity = self._doc.result.multiplicity
            write_structure(p, [snap])
            self.statusBar().showMessage(tr("app.saved_file", filename=p.name), 4000)
            if snap.cell is None and is_periodic_target(p):
                # a molecule written as CIF / POSCAR gets a box: say so (REVIEW_FABLE_4 B4)
                from orcanvas.io.periodic import _cell_or_box

                box = np.diag(_cell_or_box(snap))
                QMessageBox.information(self, tr("app.name"), tr("periodic.box_written", name=p.name,
                                        a=f"{box[0]:.2f}", b=f"{box[1]:.2f}", c=f"{box[2]:.2f}"))
            ws = self._ws()
            if ws.doc is not None and ws.doc.kind in ("edited", "new"):
                ws.doc.path = p                 # the tab now stands for that file
                ws.saved = True
                self._update_tab(self._ws_index)
                self.setWindowTitle(tr("app.window_title_file", filename=p.name))
        except Exception as exc:
            logger.exception("Failed to write structure: %s", p)
            QMessageBox.warning(
                self, tr("app.save_error_title"), tr("app.save_error_body", path=str(p), error=exc)
            )

    def new_from_smiles(self, smiles: str | None = None, *, show_errors: bool = True) -> bool:
        """File → New Structure from SMILES… (RDKit force-field geometry)."""
        if not smiles_available():
            if show_errors:
                QMessageBox.information(self, tr("smiles.title"), tr("smiles.no_rdkit"))
            return False
        if smiles is None:
            smiles, ok = QInputDialog.getText(self, tr("smiles.title"), tr("smiles.prompt"))
            if not ok or not smiles.strip():
                return False
        QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)
        try:
            mol = molecule_from_smiles(smiles)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            logger.warning("SMILES %r failed: %s", smiles, exc)
            if show_errors:
                QMessageBox.warning(self, tr("smiles.title"), tr("smiles.failed", error=exc))
            return False
        QApplication.restoreOverrideCursor()
        self.open_new_molecule(mol, f"SMILES {smiles.strip()}")
        self.statusBar().showMessage(tr("smiles.done", formula=mol.formula()), 8000)
        return True

    def open_new_molecule(self, mol: Molecule, comment: str = "") -> None:
        """Show a structure that has no file yet (SMILES, builder)."""
        if self._doc is not None:
            folder = self._doc.path.parent
        elif self._settings.recent_files:
            folder = Path(self._settings.recent_files[0]).parent
        else:
            folder = Path.home()
        name = mol.formula() or "molecule"
        doc = Document(path=folder / f"{name}.xyz", kind="new", molecule=mol,
                       frames=[Frame(molecule=mol, comment=comment)])
        self._place_document(doc, doc.path)

    # ------------------------------------------------------------------ editing
    def _editable_molecule(self) -> Molecule | None:
        """The structure on screen (current frame coordinates, charge/multiplicity of the job)."""
        doc = self._doc
        shown = self.viewer.molecule
        if doc is None or shown is None or shown.natoms == 0:
            return None
        mol = shown.copy()
        if len(self.viewer.current_coords) == mol.natoms:
            mol.coords = self.viewer.current_coords.copy()
        mol.bonds = None
        res = doc.result
        if res is not None:
            if res.charge is not None:
                mol.charge = res.charge
            if res.multiplicity is not None:
                mol.multiplicity = res.multiplicity
        return mol

    def _on_selection_for_editing(self, indices: list, _text: str = "") -> None:
        self.build_panel.set_selection(indices)
        if self._atom_table is not None and self._atom_table.isVisible():
            self._atom_table.select_atoms(indices)

    def open_atom_table(self) -> None:
        """Edit → Atom Table: element symbols and coordinates of the structure on screen."""
        if self._atom_table is None:
            self._atom_table = AtomTableDialog(self)
            self._atom_table.applied.connect(lambda m: self.apply_edit(m, []))
            self._atom_table.rows_selected.connect(self.viewer.set_selected_atoms)
        self._atom_table.set_molecule(self._editable_molecule(), self._settings.atom_index_base)
        self._atom_table.show()
        self._atom_table.raise_()

    def open_symmetry(self) -> None:
        """Edit → Point Group and Symmetrize."""
        from orcanvas.gui.dialogs.symmetry import SymmetryDialog

        if self._symmetry is None:
            self._symmetry = SymmetryDialog(self)
            self._symmetry.elements_changed.connect(self._show_symmetry_elements)
            self._symmetry.symmetrize_requested.connect(self._apply_symmetrized)
        self._symmetry.set_molecule(self._editable_molecule())
        self._symmetry.show()
        self._symmetry.raise_()

    def _refresh_symmetry(self) -> None:
        if self._symmetry is not None and self._symmetry.isVisible():
            self._symmetry.set_molecule(self._editable_molecule())

    def _show_symmetry_elements(self, elements) -> None:
        dlg = self._symmetry
        self.viewer.set_symmetry_elements(
            elements,
            show_axes=dlg is None or dlg.chk_axes.isChecked(),
            show_planes=dlg is not None and dlg.chk_planes.isChecked(),
        )

    def _apply_symmetrized(self, coords) -> None:
        from orcanvas.builder import EditError, with_coordinates

        mol = self._editable_molecule()
        if mol is None:
            return
        try:
            new = with_coordinates(mol, coords)
        except EditError:
            return
        self.apply_edit(new, list(self.viewer.selected_atoms))

    def open_overlay(self, paths=None):
        """Tools → Overlay Structures: the structure on screen is the reference."""
        from orcanvas.gui.dialogs.overlay import OverlayDialog

        mol = self._editable_molecule()
        entries = [(self._doc.path.name if self._doc is not None else "—", mol)] if mol is not None else []
        dlg = OverlayDialog(entries, self, index_base=self._settings.atom_index_base)
        dlg.set_tabs_provider(self._other_tab_structures)
        if self._doc is not None:
            dlg._last_dir = str(self._doc.path.parent)
        for p in paths or []:
            dlg.add_file(p)
        dlg.show()
        self._overlay = dlg
        return dlg

    def open_energy_table(self, paths=None):
        """Tools → Energy Table: several outputs side by side (the current output is added)."""
        from orcanvas.gui.dialogs.energy_table import EnergyTableDialog

        if self._energy_table is None:
            self._energy_table = EnergyTableDialog(self)
            self._energy_table.open_requested.connect(lambda p: self.load_document(Path(p)))
            self._energy_table.tabs_provider = self._open_tab_outputs
            self._energy_table.btn_tabs.setVisible(True)
            if self._doc is not None and self._doc.path.suffix.lower() in (".out", ".log") and self._doc.kind != "edited":
                self._energy_table._last_dir = str(self._doc.path.parent)
                self._energy_table.add_paths([self._doc.path])
        if paths:
            self._energy_table.add_paths(paths)
        self._energy_table.show()
        self._energy_table.raise_()
        return self._energy_table

    def open_reaction(self, project=None):
        """Tools → Reaction Project, or a project file opened like any other file."""
        from orcanvas.gui.dialogs.reaction import ReactionDialog

        if self._reaction is None:
            self._reaction = dlg = ReactionDialog(self)
            dlg.open_requested.connect(lambda p: self.load_document(Path(p)))
            dlg.restart_requested.connect(self.open_restart)
            dlg.tabs_provider = self._open_tab_outputs
            if self._doc is not None:
                dlg._last_dir = str(self._doc.path.parent)
            dlg.refresh()
        if project is not None:
            self._reaction.open_project(project)
        self._reaction.show()
        self._reaction.raise_()
        return self._reaction

    def open_methods(self, paths=None):
        """Tools → Methods Section for a Paper: computational details from the open outputs."""
        from orcanvas.gui.dialogs.methods import MethodsDialog

        if self._methods is None:
            self._methods = MethodsDialog(self)
            self._methods.tabs_provider = lambda: self._open_tab_outputs("orca_out")
            self._methods.btn_tabs.setVisible(True)
            self._methods.add_paths(self._open_tab_outputs("orca_out"))
        elif self._doc is not None and self._doc.kind == "orca_out" and \
                self._doc.path.suffix.lower() in (".out", ".log"):
            self._methods.add_paths([self._doc.path])
        if paths:
            self._methods.add_paths(paths)
        self._methods.show()
        self._methods.raise_()
        return self._methods

    def open_thermo(self):
        """Tools → Thermochemistry: recompute ZPE, H, S and G of the current output."""
        from orcanvas.gui.dialogs.thermo import ThermoDialog, source_from_document

        if self._thermo is None:
            self._thermo = ThermoDialog(self)
        if self._doc is not None and getattr(self._doc, "path", None):
            self._thermo._last_dir = str(self._doc.path.parent)
        self._thermo.set_source(source_from_document(self._doc))
        self._thermo.show()
        self._thermo.raise_()
        return self._thermo

    def _nbo_of_document(self):
        return self._doc.result.nbo if self._doc is not None and self._doc.result is not None else None

    def open_nbo(self):
        """Tools → NBO Analysis: donor–acceptor interactions and natural bond orbitals."""
        from orcanvas.gui.dialogs.nbo import NboDialog

        if self._nbo is None:
            self._nbo = NboDialog(self)
            self._nbo.atoms_selected.connect(self.viewer.set_selected_atoms)
        self._nbo.set_analysis(self._nbo_of_document(), self._settings.atom_index_base)
        self._nbo.show()
        self._nbo.raise_()
        return self._nbo

    def _refresh_nbo(self) -> None:
        nbo = self._nbo_of_document()
        self.act_nbo.setEnabled(nbo is not None)
        if self._nbo is not None and self._nbo.isVisible():
            self._nbo.set_analysis(nbo, self._settings.atom_index_base)

    def _refresh_thermo(self) -> None:
        """An open thermochemistry window follows the current document."""
        if self._thermo is not None and self._thermo.isVisible():
            from orcanvas.gui.dialogs.thermo import source_from_document

            src = source_from_document(self._doc)
            cur = self._thermo.source
            if src is None or cur is None or src.name != cur.name or len(src.frequencies) != len(cur.frequencies):
                self._thermo.set_source(src)

    def _leave_build_modes(self, _index: int = -1) -> None:
        """Click-to-place and drag mode only live while the Build tab is in front."""
        if self.tabs.currentWidget() is not self.build_panel:
            self.build_panel.btn_place.setChecked(False)
            self.build_panel.btn_drag.setChecked(False)

    def _on_atoms_dragged(self, indices: list, start, coords) -> None:
        """Atoms moved with the mouse (drag mode): one undoable edit back to ``start``."""
        from orcanvas.builder import EditError, with_coordinates

        mol = self._editable_molecule()          # already shows the dragged geometry
        if mol is None:
            return
        try:
            before = with_coordinates(mol, start)
            new = with_coordinates(mol, coords)
        except EditError:
            self.viewer.update_coordinates(np.asarray(start))
            return
        self._history.push(before)
        self._show_edited(new, list(self.viewer.selected_atoms))
        self.statusBar().showMessage(tr("build.dragged", n=len(indices)), 4000)

    def apply_edit(self, mol: Molecule, selection: list[int] | None = None) -> None:
        """Replace the structure on screen with an edited one (undoable)."""
        before = self._editable_molecule()
        if before is not None:
            self._history.push(before)
        self._show_edited(mol, selection or [])

    def undo_edit(self) -> bool:
        cur = self._editable_molecule()
        prev = self._history.undo(cur) if cur is not None else None
        if prev is None:
            return False
        self._show_edited(prev, [])
        return True

    def redo_edit(self) -> bool:
        cur = self._editable_molecule()
        nxt = self._history.redo(cur) if cur is not None else None
        if nxt is None:
            return False
        self._show_edited(nxt, [])
        return True

    def _show_edited(self, mol: Molecule, selection: list[int]) -> None:
        path = self._doc.path if self._doc is not None else Path.home() / "molecule.xyz"
        doc = Document(path=path, kind="edited", molecule=mol, frames=[Frame(molecule=mol, comment="edited")])
        self._display_edited(doc, selection)

    def _display_edited(self, doc: Document, selection: list[int], *, keep_camera: bool = True) -> None:
        self._show_start_page(False)
        mol = doc.molecule
        path = doc.path
        keep_tab = self.tabs.currentWidget()
        self.vibrations_panel.stop_animation(reset_geometry=False)
        self.trajectory_panel.stop_playback()
        self._doc = doc
        self.viewer.set_molecule(mol, keep_camera=keep_camera)
        if selection:
            self.viewer.set_selected_atoms([i for i in selection if i < mol.natoms])
        for panel in (self.info_panel, self.trajectory_panel, self.vibrations_panel, self.spectrum_panel,
                      self.orbitals_panel):
            panel.set_document(doc)
        self.build_panel.set_molecule(self._editable_molecule())
        self.build_panel.set_selection(self.viewer.selected_atoms)
        if self._atom_table is not None and self._atom_table.isVisible():
            self._atom_table.set_molecule(self._editable_molecule(), self._settings.atom_index_base)
        self._refresh_symmetry()
        for i in (1, 2, 3, 4):
            self.tabs.setTabEnabled(i, False)
        self.tabs.setTabEnabled(5, True)
        if keep_tab is not None and self.tabs.isTabEnabled(self.tabs.indexOf(keep_tab)):
            self.tabs.setCurrentWidget(keep_tab)
        self.label_actions["charge"].setEnabled(False)
        # charges and the dipole belong to the computed structure, not to an edited one
        self._refresh_color_actions()
        self._refresh_dipole()
        self.setWindowTitle(tr("app.window_title_file", filename=tr("doc.modified", name=path.name)))
        self.act_undo.setEnabled(self._history.can_undo)
        self.act_redo.setEnabled(self._history.can_redo)

    def export_all_frames_xyz(self) -> None:
        if self._doc is None or not self._doc.frames:
            QMessageBox.information(self, tr("app.name"), tr("app.no_frames"))
            return
        path, _ = QFileDialog.getSaveFileName(
            self, tr("dialog.save_xyz_title"), "", tr("dialog.save_xyz_filter")
        )
        if not path:
            return
        try:
            if hasattr(self._doc.frames, "copy_to"):  # huge indexed trajectory: byte copy
                self._doc.frames.copy_to(path)
            else:
                write_xyz(path, self._doc.frames)
            self.statusBar().showMessage(tr("app.exported_file", filename=Path(path).name), 4000)
        except Exception as exc:
            logger.exception("Failed to export multi-frame XYZ: %s", path)
            QMessageBox.warning(
                self, tr("app.save_error_title"), tr("app.save_error_body", path=path, error=exc)
            )

    def export_image_dialog(self) -> None:
        default_name = (
            str(self._doc.path.with_suffix(".png")) if self._doc is not None else str(Path.cwd() / "orcanvas.png")
        )
        size = self.viewer.plotter.window_size
        dlg = ExportImageDialog(default_path=default_name, view_size=(int(size[0]), int(size[1])), parent=self)
        if dlg.exec() != ExportImageDialog.DialogCode.Accepted:
            return
        out = dlg.output_path
        if not out:
            return
        try:
            w, h = self.viewer.export_image(out, scale=dlg.scale, background=dlg.background, dpi=dlg.dpi,
                                            show_axes=dlg.show_axes)
            self.statusBar().showMessage(tr("export_img.done", filename=Path(out).name, w=w, h=h), 6000)
        except Exception as exc:
            logger.exception("Failed to export 3D image: %s", out)
            QMessageBox.warning(
                self, tr("app.save_error_title"), tr("app.save_error_body", path=out, error=exc)
            )

    def _movie_kind(self) -> str | None:
        """What an animation would show now: the selected vibration (when its tab is in front)
        or the document's frames."""
        doc = self._doc
        vib_ready = self.vibrations_panel.animation_source() is not None
        traj_ready = doc is not None and len(doc.frames) > 1
        if vib_ready and (self.tabs.currentWidget() is self.vibrations_panel or not traj_ready):
            return "vibration"
        return "trajectory" if traj_ready else None

    def export_movie_dialog(self, kind: str | None = None, *, options=None) -> Path | None:
        """Export the selected vibration or the trajectory as GIF/MP4. ``options`` (a
        :class:`MovieOptions`) skips the dialog (tests, scripting)."""
        from orcanvas.gui.dialogs.export_movie import ExportMovieDialog
        from orcanvas.gui.movie import (
            MovieFrame,
            MovieWriter,
            render_movie,
            trajectory_indices,
            vibration_frames,
        )
        from orcanvas.gui.panels.vibrations import format_frequency

        kind = kind or self._movie_kind()
        doc = self._doc
        if kind is None or doc is None or (kind == "trajectory" and len(doc.frames) < 2) or \
                (kind == "vibration" and self.vibrations_panel.animation_source() is None):
            QMessageBox.information(self, tr("app.name"), tr("movie.nothing"))
            return None
        vib = self.vibrations_panel.animation_source() if kind == "vibration" else None
        n = len(doc.frames)
        if vib is not None:
            what = tr("movie.what_vib", mode=vib[3] + self._settings.atom_index_base,
                      freq=format_frequency(vib[4]))
            default = doc.path.with_name(f"{doc.path.stem}_mode{vib[3] + self._settings.atom_index_base}.gif")
        else:
            what = tr("movie.what_traj", n=n)
            default = doc.path.with_name(f"{doc.path.stem}_traj.gif")
        if options is None:
            size = self.viewer.plotter.window_size
            dlg = ExportMovieDialog(kind, what=what, default_path=str(default), n_frames=n,
                                    view_size=(int(size[0]), int(size[1])), parent=self)
            if dlg.exec() != ExportMovieDialog.DialogCode.Accepted:
                return None
            options = dlg.options()

        # frames
        if vib is not None:
            self.vibrations_panel.stop_animation(reset_geometry=False)
            eq, mode, amp, idx, freq = vib
            caption = f"Mode {idx + self._settings.atom_index_base}: {format_frequency(freq)} cm-1"
            frames = vibration_frames(eq, mode, amp, periods=options.periods, per_period=options.per_period,
                                      caption=caption)
            rebond, restore = False, eq
        else:
            self.trajectory_panel.stop_playback()
            idx_list = trajectory_indices(n, options.start, options.end, options.stride, bounce=options.bounce)
            energies = [doc.frames[i].energy for i in idx_list]
            ref = next((e for e in energies if e is not None), None)
            md = getattr(doc, "md", None)
            frames = []
            for i, e in zip(idx_list, energies):
                parts = [f"Frame {i + 1}/{n}"]
                if md is not None and i < len(md.frame_time):
                    parts.append(f"t = {float(md.frame_time[i]):.1f} fs")
                elif e is not None and ref is not None:
                    parts.append(f"dE = {(e - ref) * 627.5094740631:+.2f} kcal/mol")
                frames.append(MovieFrame(doc.frames[i].molecule.coords, "   ".join(parts)))
            rebond = True
            cur = self.trajectory_panel.current_frame_index
            restore = doc.frames[min(max(cur, 0), n - 1)].molecule.coords

        progress = QProgressDialog(tr("movie.rendering"), tr("movie.cancel"), 0, len(frames), self)
        progress.setWindowTitle(tr("movie.title"))
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(300)

        def tick(i: int) -> bool:
            progress.setValue(i)
            QApplication.processEvents()
            return not progress.wasCanceled()

        out = Path(options.path)
        try:
            writer = MovieWriter(out, options.fps)
            count = render_movie(self.viewer, frames, writer, scale=options.scale, background=options.background,
                                 rebond=rebond, captions=options.captions, progress=tick)
        except Exception as exc:  # noqa: BLE001 - MovieError, OSError, a failed render: report, no file
            logger.exception("Animation export failed: %s", out)
            QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=str(out), error=exc))
            count = -2
        finally:
            progress.close()
            self.viewer.update_coordinates(restore, rebond=rebond)
        if count < 0:
            if count == -1:
                self.statusBar().showMessage(tr("movie.cancelled"), 4000)
            return None
        mb = out.stat().st_size / 1e6
        self.statusBar().showMessage(tr("movie.done", filename=out.name, n=count, mb=f"{mb:.1f}"), 8000)
        return out

    # ------------------------------------------------------------------ settings & dialogs
    def open_settings_dialog(self, *, initial_tab: int = 0) -> SettingsDialog:
        dlg = SettingsDialog(self._settings, initial_tab=initial_tab, parent=self)
        dlg.settings_applied.connect(lambda s: self.apply_settings(s, save=True))
        software = self._settings.software_rendering
        dlg.exec()
        if self._settings.software_rendering != software:
            self._offer_restart()
        return dlg

    def apply_settings(self, settings: Settings, *, save: bool = True) -> None:
        self._settings = settings
        if getattr(self, "start_page", None) is not None and self._view_stack.currentWidget() is self.start_page:
            self._show_start_page(True)              # the ORCA line
        self.viewer.set_atom_index_base(settings.atom_index_base)
        self.viewer.set_background_color(settings.background_color)
        self._set_style(settings.display_style)
        self.act_bond_orders.blockSignals(True)
        self.act_bond_orders.setChecked(settings.show_bond_orders)
        self.act_bond_orders.blockSignals(False)
        self.act_open_in_new_tab.blockSignals(True)
        self.act_open_in_new_tab.setChecked(settings.open_in_new_tab)
        self.act_open_in_new_tab.blockSignals(False)
        self.viewer.set_show_bond_orders(settings.show_bond_orders)
        for act, on in ((self.act_hbonds, settings.show_hbonds), (self.act_contacts, settings.show_contacts),
                        (self.act_contact_distances, settings.show_contact_distances)):
            act.blockSignals(True)
            act.setChecked(on)
            act.blockSignals(False)
        self.act_contact_distances.setEnabled(settings.show_hbonds or settings.show_contacts)
        self.viewer.set_contacts(hbonds=settings.show_hbonds, contacts=settings.show_contacts,
                                 distances=settings.show_contact_distances)
        self.info_panel.set_atom_index_base(settings.atom_index_base)
        self.info_panel.set_energy_unit(settings.energy_unit)
        self.trajectory_panel.set_atom_index_base(settings.atom_index_base)
        self.orbitals_panel.index_base = settings.atom_index_base
        self.spectrum_panel.nmr.set_atom_index_base(settings.atom_index_base)
        self.spectrum_panel.nmr.set_references(settings.nmr_references)
        # orca_plot / orca_vpot of the ORCA that wrote the file on screen (6.1.1's cannot read 7.0.0 files)
        self.orbitals_panel.set_tool_resolver(lambda ver, s=settings: resolve_plot_tools(s, ver))
        if self._fill_known_versions():
            self.orbitals_panel.refresh_tools()
        if save:
            self._save_settings_silent()
        if self._auto_detect_versions:
            self.detect_orca_versions()

    @staticmethod
    def _path_key(path) -> str:
        import os

        return os.path.normcase(os.path.abspath(str(path)))

    def _remember_status_after_load(self, path: str, text: str) -> None:
        self._status_after_load[self._path_key(path)] = text

    # ------------------------------------------------------------------ graphics
    def enable_update_check(self) -> None:
        """Ask once a day, in the background, whether there is a newer release (can be switched off)."""
        from orcanvas.runtime import updates

        if self._settings.check_updates and updates.due(self._settings.last_update_check):
            self.check_for_updates()

    def check_for_updates(self, *, manual: bool = False) -> None:
        from orcanvas.gui.update_notice import UpdateChecker

        if getattr(self, "_update_checker", None) is not None:
            self._update_manual = self._update_manual or manual
            return
        self._update_manual = manual
        self._update_checker = UpdateChecker(self)
        self._update_checker.finished.connect(self._on_update_answer)
        self.act_updates.setEnabled(False)
        if manual:
            self.statusBar().showMessage(tr("update.asking"), 8000)
        self._update_checker.start()

    def _on_update_answer(self, release, error: str) -> None:
        from datetime import date

        from orcanvas.gui.update_notice import UpdateNotice, show_result
        from orcanvas.runtime import updates

        self._update_checker.deleteLater()
        self._update_checker = None
        self.act_updates.setEnabled(True)
        if release is not None:                          # after a failure the next start asks again
            self._settings.last_update_check = date.today().isoformat()
            if self._persist_state:
                self._save_settings_silent()
        if self._update_manual:
            show_result(self, release, error)
        elif release is None:
            logger.info("Update check failed: %s", error)
        elif updates.is_newer(release.version) and release.version != self._settings.skipped_version:
            self.update_notice = UpdateNotice(release, self)
            self.update_notice.skipped.connect(self._skip_version)
            self.statusBar().addPermanentWidget(self.update_notice)

    def _skip_version(self, version: str) -> None:
        self._settings.skipped_version = version
        if self._persist_state:
            self._save_settings_silent()

    def enable_view_check(self, delay_ms: int = 1200) -> None:
        """After the first structure is on screen, look once whether the 3-D view really shows it."""
        self._view_check_delay = delay_ms

    def _schedule_view_check(self) -> None:
        delay, self._view_check_delay = getattr(self, "_view_check_delay", None), None
        if delay is not None:
            from PySide6.QtCore import QTimer

            QTimer.singleShot(delay, self.check_view)

    def check_view(self) -> str:
        """Offer software rendering when the graphics driver does not draw the 3-D view."""
        from orcanvas.gui.diagnostics import view_problem
        from orcanvas.runtime import software_gl

        try:
            problem = view_problem(self.viewer) if self._view_stack.currentWidget() is self.viewer else ""
        except Exception:                                # the check must never be the problem itself
            logger.exception("Checking the 3-D view failed")
            return ""
        if not problem:
            return ""
        logger.warning("The 3-D view is not drawn correctly (%s)", problem)
        if software_gl.is_active():
            QMessageBox.warning(self, tr("app.name"), tr("graphics.problem_soft"))
            return problem
        box = QMessageBox(QMessageBox.Icon.Warning, tr("app.name"), tr("graphics.problem"), parent=self)
        use = box.addButton(tr("graphics.use_software"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("graphics.later"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is use:
            self._settings.software_rendering = True
            self._save_settings_silent()
            self.restart_program()
        return problem

    def show_ai_dialog(self) -> None:
        """Help → Connect an AI Assistant."""
        from orcanvas.gui.dialogs.ai_connect import AiConnectDialog

        AiConnectDialog(self).exec()

    def show_graphics_dialog(self) -> None:
        """Help → Graphics and Diagnostics."""
        from orcanvas.gui.diagnostics import environment_text
        from orcanvas.gui.dialogs.graphics import GraphicsDialog

        dlg = GraphicsDialog(environment_text(self.viewer.plotter.render_window),
                             self._settings.software_rendering, self)
        dlg.exec()
        changed = dlg.chk_software.isChecked() != self._settings.software_rendering
        if changed:
            self._settings.software_rendering = dlg.chk_software.isChecked()
            self._save_settings_silent()
        if changed and dlg.restart_needed:
            self._offer_restart()

    def _offer_restart(self) -> None:
        box = QMessageBox(QMessageBox.Icon.Question, tr("graphics.restart_title"), tr("graphics.restart"), parent=self)
        now = box.addButton(tr("graphics.restart_now"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("graphics.later"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is now:
            self.restart_program()

    def restart_program(self) -> bool:
        """Close (with the usual questions about unsaved structures and running jobs) and start again
        with the file on screen."""
        from PySide6.QtCore import QProcess

        from orcanvas.runtime import software_gl

        doc = self._doc
        files = [str(doc.path)] if doc is not None and Path(doc.path).is_file() else []
        if not self.close():
            return False
        software_gl.reset_environment()
        args = files if getattr(sys, "frozen", False) else ["-m", "orcanvas", *files]
        return bool(QProcess.startDetached(sys.executable, args)[0])

    # ------------------------------------------------------------------ ORCA version detection
    def enable_version_detection(self, delay_ms: int = 1500) -> None:
        """Detect unknown ORCA versions now (after ``delay_ms``) and whenever the settings change."""
        from PySide6.QtCore import QTimer

        self._auto_detect_versions = True
        QTimer.singleShot(delay_ms, self.detect_orca_versions)

    @staticmethod
    def _install_key(inst) -> tuple[str, str, str, str]:
        from orcanvas.runtime.orca_installs import install_key

        return install_key(inst)

    def _fill_known_versions(self) -> bool:
        """Give installations without a version the one detected earlier for the same configuration
        (the settings dialog, open while detection ran, writes its older copy back). True if any."""
        filled = False
        for inst in self._settings.orca_installs:
            if not inst.version.strip():
                ver = self._versions_found.get(self._install_key(inst), "")
                if ver:
                    inst.version = ver
                    filled = True
        return filled

    def detect_orca_versions(self) -> bool:
        """Start detecting the versions of ORCA installations that have none (settings migrated
        from 0.6, or added without pressing Test). Each installation is tried once per session.
        Returns True when a detection was started."""
        from orcanvas.runtime.orca_installs import needs_version

        if self._version_thread is not None and self._version_thread.is_alive():
            if self._auto_detect_versions and not self._detect_retry_pending:
                # e.g. called from its own result, before it ended; one retry chain at a time, and none
                # after the window is gone (the window is the timer's context)
                from PySide6.QtCore import QTimer

                self._detect_retry_pending = True
                QTimer.singleShot(200, self, self._retry_detect_versions)
            return False
        todo = [i for i in self._settings.orca_installs
                if needs_version(i) and self._install_key(i) not in self._version_tried]
        if not todo:
            return False
        self._version_tried.update(self._install_key(i) for i in todo)
        self._version_thread = self._version_detector.start(todo)
        return True

    def _retry_detect_versions(self) -> None:
        self._detect_retry_pending = False
        self.detect_orca_versions()

    def _on_versions_found(self, found: dict) -> None:
        changed = []
        for inst_id, (ver, key) in found.items():
            self._versions_found[key] = ver
            inst = self._settings.orca_install(inst_id)
            if inst is None or inst.version.strip():
                continue
            if self._install_key(inst) != key:
                # the entry was changed while ORCA was asked: that answer is not its version
                self._version_tried.discard(self._install_key(inst))
                continue
            inst.version = ver
            name = inst.name.strip() or tr("settings.orca.unnamed")
            changed.append(name if ver in name else f"{name} {ver}")
        if changed:
            self._save_settings_silent()
            self.orbitals_panel.refresh_tools()       # the file on screen may now get other tools
            self.statusBar().showMessage(tr("app.orca_version_detected", what=", ".join(changed)), 8000)
        # an installation added while this ran is picked up now
        if self._auto_detect_versions:
            self.detect_orca_versions()

    def _save_settings_silent(self) -> None:
        try:
            self._settings.save(self._settings_path)
        except Exception:
            logger.exception("Failed to save settings to %s", self._settings_path)

    def _clear_recent_files(self) -> None:
        self._settings.recent_files.clear()
        self._save_settings_silent()
        self._rebuild_recent_menu()

    def show_about_dialog(self) -> None:
        import matplotlib
        import pyvista

        deps = "<br>".join([
            f"Python {platform.python_version()}",
            f"PySide6 {PySide6.__version__}",
            f"VTK {vtk_core.vtkVersion.GetVTKVersion()}",
            f"PyVista {pyvista.__version__}",
            f"NumPy {np.__version__}",
            f"Matplotlib {matplotlib.__version__}",
        ])
        QMessageBox.about(
            self,
            tr("about.title"),
            tr("about.body", version=__version__, deps=deps, url=__url__),
        )

    # ------------------------------------------------------------------ Help menu
    def _open_url(self, url: str) -> bool:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        return QDesktopServices.openUrl(QUrl(url))

    def open_guide(self) -> bool:
        from orcanvas.gui.i18n import get_language
        from orcanvas.runtime.locations import guide_url

        return self._open_url(guide_url(get_language()))

    def open_examples(self) -> Path | None:
        """Help → Open the Examples Folder: a file dialog in the examples shipped with Orcanvas."""
        from orcanvas.runtime.locations import examples_dir

        d = examples_dir()
        if d is None:
            QMessageBox.information(self, tr("app.name"), tr("help.no_examples"))
            return None
        path, _ = QFileDialog.getOpenFileName(self, tr("menu.help.examples"), str(d), tr("dialog.open_filter"))
        if path:
            self.open_file_async(path)
        return d

    def report_issue(self) -> bool:
        from orcanvas.runtime.locations import issues_url

        return self._open_url(issues_url())

    def show_licences(self) -> str:
        """Help → Third-Party Licences: the list shipped next to the program (or its page online)."""
        from orcanvas.runtime.locations import third_party_file

        f = third_party_file()
        if f is not None:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices

            QDesktopServices.openUrl(QUrl.fromLocalFile(str(f)))
            return str(f)
        url = f"{__url__}/blob/main/packaging/THIRD_PARTY_LICENSES.md"
        self._open_url(url)
        return url

    # ------------------------------------------------------------------ window screenshot compositing
    def grab_composited_pixmap(self) -> QPixmap:
        """Grab full window composed with the live VTK OpenGL framebuffer."""
        pm = self.grab()
        if self._view_stack.currentWidget() is not self.viewer:      # the start page is showing
            return pm
        vtk_img = self.viewer.grab_qimage()
        if vtk_img.isNull():
            return pm

        interactor = self.viewer.plotter.interactor
        top_left = interactor.mapTo(self, QPoint(0, 0))
        target_rect = QRect(top_left, interactor.size())

        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(target_rect, vtk_img)
        painter.end()
        return pm

    # ------------------------------------------------------------------ drag & drop / persistence
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        files = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        files = [f for f in files if Path(f).is_file()]
        if not files:
            super().dropEvent(event)
            return
        event.acceptProposedAction()
        for f in files:                                   # each in its own tab
            self.open_file_async(f)

    def _restore_window_state(self) -> None:
        qs = QSettings("Orcanvas", "Orcanvas")
        geom = qs.value("window/geometry")
        state = qs.value("window/state")
        if geom is not None:
            self.restoreGeometry(geom)
        if state is not None:
            self.restoreState(state)
        else:
            self.resizeDocks([self.dock], [480], Qt.Orientation.Horizontal)

    def _save_window_state(self) -> None:
        qs = QSettings("Orcanvas", "Orcanvas")
        qs.setValue("window/geometry", self.saveGeometry())
        qs.setValue("window/state", self.saveState())

    def closeEvent(self, event) -> None:
        unsaved = [w.label().lstrip("*") for w in self._workspaces if w.unsaved]
        if unsaved and self._persist_state:
            ans = QMessageBox.question(self, tr("tabs.close"), tr("tabs.quit_unsaved", names="\n".join(unsaved)))
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        if self._reaction is not None and self._persist_state and not self._reaction.may_discard():
            event.ignore()
            return
        if self.jobs_panel.has_running():
            ans = QMessageBox.question(self, tr("jobs.cancel"), tr("app.quit_with_jobs"))
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.jobs_panel.cancel_all()
        if self.remote_panel.is_fetching():
            ans = QMessageBox.question(self, tr("rem.fetch"), tr("rem.quit_fetching"))
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.remote_panel.shutdown()
        if self._remote_browser is not None:
            try:
                self._remote_browser.shutdown()
                self._remote_browser.close()
            except RuntimeError:                 # already deleted by Qt
                pass
            self._remote_browser = None
        for w in list(self._load_workers):
            w.cancel()
            w.wait(5000)
        self.orbitals_panel.shutdown()
        self.vibrations_panel.stop_animation(reset_geometry=False)
        self.trajectory_panel.stop_playback()
        if self._persist_state:
            self._save_window_state()
        self.viewer.close_plotter()
        super().closeEvent(event)
