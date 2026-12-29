"""Orbitals tab: orbital list (from the output), orca_plot cubes, and isosurface controls."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from orcanvas.core.units import HARTREE_TO_EV
from orcanvas.gui.i18n import tr
from orcanvas.gui.panels.colorbar_controls import ColorbarControls
from orcanvas.gui.panels.orbital_levels import OrbitalLevelsWidget
from orcanvas.gui.isosurface import enclosed_fraction, isosurface, orbital_surfaces
from orcanvas.core.gto import BasisError
from orcanvas.io.cube import CubeData, read_cube, write_cube
from orcanvas.io.registry import Document
from orcanvas.runtime.orca_plot import (
    OrcaPlotError,
    esp_on_points,
    missing_density_files,
    plot_cis_density,
    plot_density_cube,
    plot_mo_cube,
)
from orcanvas.runtime.tools import ToolConfig

DEFAULT_POS_COLOR = "#2f6fdb"
DEFAULT_NEG_COLOR = "#d9483b"


class _PlotWorker(QThread):
    done = Signal(object, str)      # (CubeData, label)
    failed = Signal(str, str)       # (code, detail)

    def __init__(self, make_cube, label: str, parent=None):
        super().__init__(parent)
        self._make_cube = make_cube   # (cancel) -> Path of a cube file, or CubeData
        self._label = label
        self.cancelled = False
        #: which document this computation belongs to (results for another one are dropped)
        self.generation = -1

    def cancel(self) -> None:
        self.cancelled = True

    def run(self) -> None:
        try:
            made = self._make_cube(lambda: self.cancelled)
            cube = made if isinstance(made, CubeData) else read_cube(made)
        except OrcaPlotError as exc:
            self.failed.emit(exc.code, exc.detail)
            return
        except InterruptedError:
            self.failed.emit("cancelled", "")
            return
        except BasisError as exc:
            self.failed.emit("basis", str(exc))
            return
        except Exception as exc:  # unreadable cube etc.
            self.failed.emit("failed", str(exc))
            return
        self.done.emit(cube, self._label)


HARTREE_TO_KCAL = 627.5095
ESP_DENSITY_ISO = 0.001


class _EspWorker(QThread):
    done = Signal(object, object, str)   # (density cube, mesh with point_data["esp"] in kcal/mol, label)
    failed = Signal(str, str)

    def __init__(self, plot_cfg: ToolConfig, vpot_cfg: ToolConfig, gbw: Path, grid: int, label: str, parent=None):
        super().__init__(parent)
        self._args = (plot_cfg, vpot_cfg, gbw, grid)
        self._label = label
        self.cancelled = False
        self.generation = -1

    def cancel(self) -> None:
        self.cancelled = True

    def run(self) -> None:
        plot_cfg, vpot_cfg, gbw, grid = self._args
        stop = lambda: self.cancelled  # noqa: E731
        try:
            cube = read_cube(plot_density_cube(plot_cfg, gbw, "eldens", grid=grid, cancel=stop))
            if self.cancelled:
                raise OrcaPlotError("cancelled")
            mesh = isosurface(cube, ESP_DENSITY_ISO)
            if mesh.n_points == 0:
                raise OrcaPlotError("no_output", "empty density surface")
            mesh.point_data["esp"] = esp_on_points(vpot_cfg, gbw, mesh.points, cancel=stop) * HARTREE_TO_KCAL
        except OrcaPlotError as exc:
            self.failed.emit(exc.code, exc.detail)
            return
        except Exception as exc:
            self.failed.emit("failed", str(exc))
            return
        self.done.emit(cube, mesh, self._label)


class OrbitalsPanel(QWidget):
    """Emits :attr:`surfaces_changed` with ``[(name, mesh, colour, opacity), ...]`` (``[]`` hides)."""

    surfaces_changed = Signal(list)
    #: a new data set was loaded and drawn (the view may want to fit it)
    cube_shown = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._doc: Document | None = None
        self._cube: CubeData | None = None
        self._cube_label = ""
        self._tool = ToolConfig()
        self._vpot = ToolConfig()
        #: picks (orca_plot, orca_vpot) for the ORCA version of the output on screen (None: fixed tools)
        self._resolver = None
        #: ORCA version of the orca_plot / orca_vpot in use ("" = unknown, e.g. a path set by hand)
        self._tool_version = ""
        self._vpot_version = ""
        self._esp_mesh = None
        self._worker: _PlotWorker | None = None
        self._busy = False
        #: bumped whenever the document changes; a worker started for an older one is ignored
        self._generation = 0
        #: workers that were cancelled but may still be finishing (kept alive until they end)
        self._retired: list[QThread] = []
        self._pos_color = DEFAULT_POS_COLOR
        self._neg_color = DEFAULT_NEG_COLOR
        #: recently shown cubes (label, CubeData) for cube arithmetic
        self._history: list[tuple[str, CubeData]] = []
        #: set by the main window: atom numbering base and the selected atoms (for 2-D slices)
        self.index_base = 0
        self.selection_provider = None

        root = QVBoxLayout(self)

        # --- orbital list
        self.grp_orbitals = QGroupBox(tr("orb.group.list"))
        gl = QVBoxLayout(self.grp_orbitals)
        top = QHBoxLayout()
        self.combo_spin = QComboBox()
        self.combo_spin.addItem("α", "alpha")
        self.combo_spin.addItem("β", "beta")
        self.combo_spin.currentIndexChanged.connect(self._fill_table)
        self.lbl_spin = QLabel(tr("orb.spin"))
        top.addWidget(self.lbl_spin)
        top.addWidget(self.combo_spin)
        self.lbl_source_file = QLabel(tr("orb.orbital_file"))
        self.combo_orbfile = QComboBox()
        self.combo_orbfile.setToolTip(tr("orb.orbital_file_tip"))
        self.combo_orbfile.currentIndexChanged.connect(self._on_orbfile_changed)
        top.addWidget(self.lbl_source_file)
        top.addWidget(self.combo_orbfile, 1)
        top.addStretch(1)
        gl.addLayout(top)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([tr("orb.col.no"), tr("orb.col.occ"), tr("orb.col.energy"), ""])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.doubleClicked.connect(lambda *_: self.plot_selected())
        self.table.itemSelectionChanged.connect(self._on_table_selection)
        self.levels = OrbitalLevelsWidget()
        self.levels.level_clicked.connect(self.select_orbital)
        self.levels.level_activated.connect(self._on_level_activated)
        self.view_tabs = QTabWidget()
        self.view_tabs.addTab(self.table, tr("orb.view.list"))
        self.view_tabs.addTab(self.levels, tr("orb.view.levels"))
        gl.addWidget(self.view_tabs, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("orb.grid")))
        self.spin_grid = QSpinBox()
        self.spin_grid.setRange(30, 200)
        self.spin_grid.setSingleStep(10)
        self.spin_grid.setValue(80)
        self.spin_grid.setToolTip(tr("orb.grid_tip"))
        row.addWidget(self.spin_grid)
        self.btn_plot = QPushButton(tr("orb.plot"))
        self.btn_plot.clicked.connect(self.plot_selected)
        row.addWidget(self.btn_plot, 1)
        gl.addLayout(row)
        drow = QHBoxLayout()
        self.btn_eldens = QPushButton(tr("orb.eldens"))
        self.btn_eldens.clicked.connect(lambda: self.plot_density("eldens"))
        self.btn_spindens = QPushButton(tr("orb.spindens"))
        self.btn_spindens.clicked.connect(lambda: self.plot_density("spindens"))
        self.btn_esp = QPushButton(tr("orb.esp"))
        self.btn_esp.setToolTip(tr("orb.esp_tip"))
        self.btn_esp.clicked.connect(self.plot_esp)
        drow.addWidget(self.btn_eldens)
        drow.addWidget(self.btn_spindens)
        drow.addWidget(self.btn_esp)
        gl.addLayout(drow)
        self.btn_cancel_plot = QPushButton(tr("orb.cancel"))
        self.btn_cancel_plot.setVisible(False)
        self.btn_cancel_plot.clicked.connect(self.cancel_running)
        gl.addWidget(self.btn_cancel_plot)
        self.lbl_orb_status = QLabel("")
        self.lbl_orb_status.setWordWrap(True)
        gl.addWidget(self.lbl_orb_status)
        root.addWidget(self.grp_orbitals, 3)

        # --- excited states: difference / transition densities and natural transition orbitals
        self.grp_states = QWidget()
        sl = QVBoxLayout(self.grp_states)
        srow = QHBoxLayout()
        self.combo_state = QComboBox()
        self.combo_state.currentIndexChanged.connect(self._fill_nto)
        srow.addWidget(self.combo_state, 1)
        self.btn_diff = QPushButton(tr("orb.diff_dens"))
        self.btn_diff.setToolTip(tr("orb.diff_dens_tip"))
        self.btn_diff.clicked.connect(lambda: self.plot_cis("diff"))
        self.btn_trans = QPushButton(tr("orb.trans_dens"))
        self.btn_trans.clicked.connect(lambda: self.plot_cis("trans"))
        srow.addWidget(self.btn_diff)
        srow.addWidget(self.btn_trans)
        sl.addLayout(srow)
        self.nto_table = QTableWidget(0, 3)
        self.nto_table.setHorizontalHeaderLabels([tr("orb.nto.hole"), tr("orb.nto.particle"), tr("orb.nto.weight")])
        self.nto_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.nto_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.nto_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.nto_table.verticalHeader().setVisible(False)
        self.nto_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.nto_table.setMinimumHeight(48)
        self.nto_table.cellDoubleClicked.connect(lambda r, c: self.plot_nto(r, "particle" if c == 1 else "hole"))
        sl.addWidget(self.nto_table)
        nrow = QHBoxLayout()
        self.btn_hole = QPushButton(tr("orb.nto.plot_hole"))
        self.btn_hole.clicked.connect(lambda: self.plot_nto(self.nto_table.currentRow(), "hole"))
        self.btn_particle = QPushButton(tr("orb.nto.plot_particle"))
        self.btn_particle.clicked.connect(lambda: self.plot_nto(self.nto_table.currentRow(), "particle"))
        nrow.addWidget(self.btn_hole)
        nrow.addWidget(self.btn_particle)
        sl.addLayout(nrow)
        self.lbl_nto = QLabel("")
        self.lbl_nto.setWordWrap(True)
        self.lbl_nto.setStyleSheet("color: #64748b; font-size: 11px;")
        sl.addWidget(self.lbl_nto)
        # a third page next to the list and the level diagram (no extra height for the panel)
        from PySide6.QtWidgets import QFrame, QScrollArea

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self.grp_states)
        self.view_tabs.addTab(scroll, tr("orb.group.states"))
        self.view_tabs.setTabVisible(2, False)   # only for outputs with excited states

        # --- isosurface
        self.grp_surface = QGroupBox(tr("orb.group.surface"))
        form = QFormLayout(self.grp_surface)
        self._surface_form = form
        self.lbl_source = QLabel(tr("orb.none"))
        self.lbl_source.setWordWrap(True)
        form.addRow(tr("orb.source"), self.lbl_source)
        self.combo_set = QComboBox()
        self.combo_set.currentIndexChanged.connect(self._on_set_changed)
        form.addRow(tr("orb.dataset"), self.combo_set)
        iso_row = QHBoxLayout()
        self.spin_iso = QDoubleSpinBox()
        self.spin_iso.setDecimals(4)
        self.spin_iso.setRange(0.0001, 1000.0)
        self.spin_iso.setSingleStep(0.005)
        self.spin_iso.setValue(0.05)
        self.spin_iso.setKeyboardTracking(False)
        self.spin_iso.valueChanged.connect(self._rebuild)
        iso_row.addWidget(self.spin_iso)
        self.lbl_fraction = QLabel("")
        iso_row.addWidget(self.lbl_fraction, 1)
        form.addRow(tr("orb.isovalue"), iso_row)
        self.slider_opacity = QSlider(Qt.Orientation.Horizontal)
        self.slider_opacity.setRange(10, 100)
        self.slider_opacity.setValue(85)
        self.slider_opacity.valueChanged.connect(self._rebuild)
        form.addRow(tr("orb.opacity"), self.slider_opacity)
        self.chk_negative = QCheckBox(tr("orb.negative"))
        self.chk_negative.setChecked(True)
        self.chk_negative.toggled.connect(self._rebuild)
        form.addRow("", self.chk_negative)
        col_row = QHBoxLayout()
        self.btn_pos = QPushButton(tr("orb.color_pos"))
        self.btn_neg = QPushButton(tr("orb.color_neg"))
        self.btn_pos.clicked.connect(lambda: self._pick_color("pos"))
        self.btn_neg.clicked.connect(lambda: self._pick_color("neg"))
        col_row.addWidget(self.btn_pos)
        col_row.addWidget(self.btn_neg)
        form.addRow(tr("orb.colors"), col_row)
        btn_row = QHBoxLayout()
        self.chk_show = QCheckBox(tr("orb.show"))
        self.chk_show.setChecked(True)
        self.chk_show.toggled.connect(self._rebuild)
        btn_row.addWidget(self.chk_show)
        self.btn_save_cube = QPushButton(tr("orb.save_cube"))
        self.btn_save_cube.clicked.connect(self._save_cube)
        btn_row.addWidget(self.btn_save_cube)
        form.addRow("", btn_row)
        tool_row = QHBoxLayout()
        self.btn_slice = QPushButton(tr("orb.slice"))
        self.btn_slice.setToolTip(tr("orb.slice_tip"))
        self.btn_slice.clicked.connect(self.open_slice)
        self.btn_cmath = QPushButton(tr("orb.cube_math"))
        self.btn_cmath.setToolTip(tr("orb.cube_math_tip"))
        self.btn_cmath.clicked.connect(self.open_cube_math)
        tool_row.addWidget(self.btn_slice)
        tool_row.addWidget(self.btn_cmath)
        form.addRow("", tool_row)
        root.addWidget(self.grp_surface, 2)
        self.cbar = ColorbarControls(self)
        self.cbar.changed.connect(self._rebuild)
        self.cbar.setVisible(False)
        root.addWidget(self.cbar)
        form.setRowVisible(self.combo_set, False)
        self._update_color_buttons()
        self._set_surface_enabled(False)

    # ------------------------------------------------------------------ public API
    def set_tool_config(self, cfg: ToolConfig, vpot: ToolConfig | None = None) -> None:
        """Use these tools for every file (no per-version choice)."""
        self._resolver = None
        self._tool_version = ""
        self._vpot_version = ""
        self._tool = cfg
        if vpot is not None:
            self._vpot = vpot
        self._update_plot_button()

    def set_tool_resolver(self, resolver) -> None:
        """``resolver(output_version)`` returns ``(orca_plot, orca_vpot)`` as
        :class:`orcanvas.runtime.companion.ResolvedTool`: the tools of the ORCA that wrote the file."""
        self._resolver = resolver
        self._refresh_tools()
        self._update_plot_button()

    def refresh_tools(self) -> None:
        """Choose the tools again for the file on screen (e.g. after an ORCA version was detected)."""
        self._refresh_tools()
        self._update_plot_button()

    def _output_version(self) -> str:
        result = self._doc.result if self._doc is not None else None
        return (getattr(result, "version", None) or "").strip()

    def _refresh_tools(self) -> None:
        if self._resolver is None:
            return
        plot, vpot = self._resolver(self._output_version() or None)
        self._tool, self._vpot = plot.cfg, vpot.cfg
        self._tool_version = plot.version
        self._vpot_version = vpot.version
        tip = tr("orb.tool_tip", path=plot.cfg.path, v=plot.version or tr("orb.tool_version_unknown")) \
            if plot.cfg.path.strip() else ""
        self.btn_plot.setToolTip(tip)

    def plot_esp(self) -> bool:
        """Electron density surface (ρ = 0.001) coloured by the electrostatic potential."""
        gbw = self.gbw_path()
        if gbw is None or self.busy:
            return False
        label = tr("orb.esp_label", file=gbw.name)
        self._launch(_EspWorker(self._tool, self._vpot, gbw, self.spin_grid.value(), label, self),
                     self._on_esp_done, tr("orb.running_esp"))
        return True

    def _on_esp_done(self, cube: CubeData, mesh, label: str) -> None:
        self._busy = False
        self.btn_cancel_plot.setVisible(False)
        self.lbl_orb_status.setText("")
        self._update_plot_button()
        self.show_cube(cube, label)
        self._esp_mesh = mesh
        v = np.asarray(mesh.point_data["esp"])
        self.cbar.set_values(v)
        self.cbar.setVisible(True)
        self.spin_iso.blockSignals(True)
        self.spin_iso.setValue(ESP_DENSITY_ISO)  # show the density value the surface was made at
        self.spin_iso.blockSignals(False)
        self.spin_iso.setEnabled(False)
        self.chk_negative.setEnabled(False)
        self._rebuild()

    @property
    def esp_mode(self) -> bool:
        return self._esp_mesh is not None

    def set_document(self, doc: Document | None) -> None:
        # a calculation for the previous file must not end up on this one
        self._generation += 1
        if self._worker is not None:
            self.cancel_running()
            self.lbl_orb_status.setText("")
        self._doc = doc
        self._cube = None
        self._esp_mesh = None
        self.cbar.setVisible(False)
        self._cube_label = ""
        self.lbl_orb_status.setText("")
        cube = getattr(doc, "cube", None) if doc is not None else None
        orbitals = doc.result.orbitals if doc is not None and doc.result is not None else None
        self.grp_orbitals.setVisible(orbitals is not None)
        unrestricted = orbitals is not None and not orbitals.restricted
        self.combo_spin.setVisible(unrestricted)
        self.lbl_spin.setVisible(unrestricted)
        self.combo_spin.setCurrentIndex(0)
        self.levels.set_orbitals(orbitals)
        self._fill_orbital_files()
        self._fill_table()
        self._fill_states()
        self._refresh_tools()
        self._update_plot_button()
        if cube is not None:
            self.show_cube(cube, doc.path.name)
        else:
            self._set_surface_enabled(False)
            self.lbl_source.setText(tr("orb.none"))
            self.surfaces_changed.emit([])

    def has_content(self, doc: Document | None) -> bool:
        if doc is None:
            return False
        return getattr(doc, "cube", None) is not None or (doc.result is not None and doc.result.orbitals is not None)

    def gbw_path(self) -> Path | None:
        if self._doc is None or self._doc.result is None:
            return None
        g = self._doc.sibling(".gbw")
        return g if g.is_file() else None

    def show_cube(self, cube: CubeData, label: str) -> None:
        self._esp_mesh = None
        self.cbar.setVisible(False)
        self._cube = cube
        self._cube_label = label
        self._history = [(lb, c) for lb, c in self._history if c is not cube][-5:] + [(label, cube)]
        self.lbl_source.setText(label)
        self.combo_set.blockSignals(True)
        self.combo_set.clear()
        for k in range(len(cube.volumes)):
            oid = cube.orbital_ids[k] if k < len(cube.orbital_ids) else None
            self.combo_set.addItem(tr("orb.set_mo", n=oid) if oid is not None else tr("orb.set_n", n=k + 1), k)
        self.combo_set.blockSignals(False)
        self._surface_form.setRowVisible(self.combo_set, len(cube.volumes) > 1)
        self._set_surface_enabled(True)
        self.chk_negative.setEnabled(cube.is_signed)
        self.spin_iso.blockSignals(True)
        self.spin_iso.setValue(max(cube.suggested_isovalue(0), self.spin_iso.minimum()))
        self.spin_iso.blockSignals(False)
        self.chk_show.setChecked(True)
        self._rebuild()
        self.cube_shown.emit()

    def selected_orbital(self) -> tuple[int, str] | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        item = self.table.item(rows[0].row(), 0)
        return int(item.data(Qt.ItemDataRole.UserRole)), self.combo_spin.currentData()

    def select_orbital(self, index: int, spin: str = "alpha") -> None:
        """Select orbital ``index`` of ``spin`` in the list (switching the spin if needed)."""
        if spin == "beta" and not self.combo_spin.isHidden() and self.combo_spin.currentData() != "beta":
            self.combo_spin.setCurrentIndex(1)
        elif spin == "alpha" and self.combo_spin.currentData() != "alpha":
            self.combo_spin.setCurrentIndex(0)
        if 0 <= index < self.table.rowCount():
            self.table.selectRow(index)
            self.table.scrollToItem(self.table.item(index, 0), QAbstractItemView.ScrollHint.PositionAtCenter)

    def _on_level_activated(self, index: int, spin: str) -> None:
        self.select_orbital(index, spin)
        self.plot_selected()

    def _on_table_selection(self) -> None:
        sel = self.selected_orbital()
        if sel is not None:
            self.levels.set_highlight(*sel)

    @property
    def _wavefunction(self):
        """Basis set and orbitals of a .molden / .fchk file (drawn here, without orca_plot)."""
        return getattr(self._doc, "wavefunction", None) if self._doc is not None else None

    def plot_selected(self) -> bool:
        sel = self.selected_orbital()
        wf = self._wavefunction
        if wf is not None and sel is not None and not self.busy:
            index, spin = sel
            number = index + self._doc.result.orbitals.first_number
            key = "orb.label" if not self.combo_spin.isHidden() else "orb.label_r"
            label = tr(key, n=number, spin="α" if spin == "alpha" else "β", file=self._doc.path.name)
            points = self.spin_grid.value()
            self._start(lambda stop: wf.orbital_cube(index, spin, points=points, cancel=stop), label,
                        tr("orb.running_own", n=number))
            return True
        gbw = self.orbital_file()
        if sel is None or gbw is None or self.busy:
            return False
        index, spin = sel
        if self.combo_orbfile.currentData() not in (None, "gbw"):
            spin = "alpha"
        label = tr("orb.label", n=index, spin="α" if spin == "alpha" else "β", file=gbw.name) if not self.combo_spin.isHidden() \
            else tr("orb.label_r", n=index, file=gbw.name)
        cfg, grid = self._tool, self.spin_grid.value()
        self._start(lambda stop: plot_mo_cube(cfg, gbw, index, spin, grid=grid, cancel=stop), label,
                    tr("orb.running", n=index))
        return True

    def plot_named(self, what: str) -> bool:
        """``homo``, ``lumo``, an orbital number as shown in the table, ``eldens``, ``spindens`` or ``esp``."""
        what = what.strip().lower()
        if what == "esp":
            return self.plot_esp()
        if what in ("eldens", "spindens"):
            return self.plot_density(what)
        orb = self._doc.result.orbitals if self._doc is not None and self._doc.result is not None else None
        if orb is None:
            return False
        if what in ("homo", "lumo"):
            index = orb.homo_lumo()[0 if what == "homo" else 1]
        elif what.isdigit():
            index = int(what) - orb.first_number
        else:
            return False
        if index is None or not 0 <= index < len(orb.energy_alpha):
            return False
        self.select_orbital(index)
        return self.plot_selected()

    @property
    def has_surface(self) -> bool:
        """True when a cube file or a computed orbital / density is on screen."""
        return self._cube is not None

    def plot_density(self, kind: str) -> bool:
        """``kind`` = ``eldens`` (electron density) or ``spindens`` (spin density)."""
        wf = self._wavefunction
        if wf is not None and not self.busy:
            points = self.spin_grid.value()
            self._start(lambda stop: wf.density_cube(kind, points=points, cancel=stop),
                        tr(f"orb.{kind}_label", file=self._doc.path.name), tr("orb.running_dens"))
            return True
        gbw = self.gbw_path()
        if gbw is None or self.busy:
            return False
        cfg, grid = self._tool, self.spin_grid.value()
        label = tr(f"orb.{kind}_label", file=gbw.name)
        self._start(lambda stop: plot_density_cube(cfg, gbw, kind, grid=grid, cancel=stop), label,
                    tr("orb.running_dens"))
        return True

    def _start(self, make_cube, label: str, status: str) -> None:
        self._launch(_PlotWorker(make_cube, label, self), self._on_plot_done, status)

    def _launch(self, worker, on_done, status: str) -> None:
        self._busy = True
        worker.generation = self._generation
        self._worker = worker
        worker.done.connect(lambda *a, w=worker: self._if_current(w, on_done, *a))
        worker.failed.connect(lambda *a, w=worker: self._if_current(w, self._on_plot_failed, *a))
        worker.finished.connect(lambda w=worker: self._forget(w))
        for b in (self.btn_plot, self.btn_eldens, self.btn_spindens, self.btn_esp, self.btn_diff, self.btn_trans,
                  self.btn_hole, self.btn_particle):
            b.setEnabled(False)
        self.btn_cancel_plot.setVisible(True)
        self.btn_cancel_plot.setEnabled(True)
        self.lbl_orb_status.setText(status)
        worker.start()

    def _if_current(self, worker, slot, *args) -> None:
        """Deliver a result only if it belongs to the document still on screen."""
        if worker is not self._worker or worker.generation != self._generation or worker.cancelled:
            return
        slot(*args)

    def _forget(self, worker) -> None:
        if worker in self._retired:
            self._retired.remove(worker)
        if worker is self._worker:
            self._worker = None
            if self._busy:  # ended without a delivered result (cancelled / stale)
                self._busy = False
                self.btn_cancel_plot.setVisible(False)
                self._update_plot_button()
        worker.deleteLater()

    def cancel_running(self) -> None:
        """Stop the orca_plot / orca_vpot run in progress (kills the external program)."""
        w = self._worker
        if w is None:
            return
        w.cancel()
        self._retired.append(w)
        self._worker = None
        self._busy = False
        self.btn_cancel_plot.setVisible(False)
        self.lbl_orb_status.setText(tr("orb.cancelled"))
        self._update_plot_button()

    def shutdown(self, timeout_ms: int = 20000) -> None:
        """Cancel and wait for every worker (window closing)."""
        self.cancel_running()
        for w in list(self._retired):
            if w.wait(timeout_ms):
                self._retired.remove(w)

    @property
    def busy(self) -> bool:
        return self._busy

    # ------------------------------------------------------------------ internals
    def _fill_table(self) -> None:
        self.table.setRowCount(0)
        doc = self._doc
        orbitals = doc.result.orbitals if doc is not None and doc.result is not None else None
        if orbitals is None:
            return
        kind = self.combo_orbfile.currentData()
        if kind not in (None, "gbw"):
            self._fill_table_other(kind, len(orbitals.energy_alpha))
            return
        spin = self.combo_spin.currentData() or "alpha"
        if spin == "beta" and orbitals.restricted:
            spin = "alpha"
        occ = orbitals.occ_alpha if spin == "alpha" else orbitals.occ_beta
        en = orbitals.energy_alpha if spin == "alpha" else orbitals.energy_beta
        homo, lumo = orbitals.homo_lumo(spin)
        partial = orbitals.fractional_orbitals(spin)
        tags: dict[int, str] = {k: tr("orb.partial") for k in partial}
        if homo is not None:
            tags[homo] = "HOMO"
            for d in range(1, 4):
                tags[homo - d] = f"HOMO−{d}"
        if lumo is not None:
            tags[lumo] = "LUMO"
            for d in range(1, 4):
                tags[lumo + d] = f"LUMO+{d}"
        self.table.setRowCount(len(en))
        for r in range(len(en)):
            idx = r
            values = [str(idx + orbitals.first_number), f"{occ[r]:.4f}".rstrip("0").rstrip("."), f"{en[r] * HARTREE_TO_EV:.3f}", tags.get(idx, "")]
            for c, v in enumerate(values):
                item = QTableWidgetItem(v)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if c == 0:
                    item.setData(Qt.ItemDataRole.UserRole, idx)
                if idx in (homo, lumo):
                    item.setForeground(QColor("#1d4ed8") if idx == homo else QColor("#b91c1c"))
                elif idx in partial:
                    item.setForeground(QColor("#0f766e"))
                self.table.setItem(r, c, item)
        first = homo if homo is not None else partial[0] if partial else None
        if first is not None:
            self.table.selectRow(first)
            self.table.scrollToItem(self.table.item(first, 0), QAbstractItemView.ScrollHint.PositionAtCenter)

    def _update_plot_button(self) -> None:
        wf = self._wavefunction
        if wf is not None:
            free = not self.busy
            self.btn_plot.setEnabled(free)
            self.btn_plot.setToolTip(tr("orb.own_tip"))
            self.btn_eldens.setEnabled(free)
            self.btn_eldens.setToolTip(tr("orb.own_density_tip"))
            self.btn_spindens.setVisible(wf.coef_beta is not None)
            self.btn_spindens.setEnabled(free)
            self.btn_spindens.setToolTip(tr("orb.own_density_tip"))
            self.btn_esp.setEnabled(False)
            self.btn_esp.setToolTip(tr("orb.no_esp_own"))
            for b in (self.btn_diff, self.btn_trans, self.btn_hole, self.btn_particle):
                b.setEnabled(False)
            self.lbl_orb_status.setText("")
            return
        self.btn_esp.setToolTip(tr("orb.esp_tip"))
        gbw = self.gbw_path()
        ok = gbw is not None and bool(self._tool.path.strip()) and not self.busy
        self.btn_plot.setEnabled(ok)
        missing = missing_density_files(gbw) if gbw is not None else []
        dens = ok and not missing
        self.btn_eldens.setEnabled(dens)
        orbitals = self._doc.result.orbitals if self._doc is not None and self._doc.result is not None else None
        self.btn_spindens.setVisible(orbitals is not None and not orbitals.restricted)
        self.btn_spindens.setEnabled(dens)
        self.btn_esp.setEnabled(dens and bool(self._vpot.path.strip()))
        cis = ok and gbw.with_suffix(".cis").is_file()
        self.btn_diff.setEnabled(cis)
        self.btn_trans.setEnabled(cis)
        self.btn_diff.setToolTip(tr("orb.diff_dens_tip") if cis or gbw is None else tr("orb.no_cis", file=gbw.with_suffix(".cis").name))
        self.btn_trans.setToolTip(self.btn_diff.toolTip() if not cis else "")
        nto_ok = ok and self._current_nto() is not None
        self.btn_hole.setEnabled(nto_ok)
        self.btn_particle.setEnabled(nto_ok)
        tip = tr("orb.no_densities", file=", ".join(missing)) if missing else ""
        self.btn_eldens.setToolTip(tip)
        if tip:
            self.btn_esp.setToolTip(tip)
        self.btn_spindens.setToolTip(tip)
        if self._doc is None or self._doc.result is None or self._doc.result.orbitals is None:
            return
        if gbw is None:
            self.lbl_orb_status.setText(tr("orb.no_gbw", file=self._doc.sibling(".gbw").name))
        elif not self._tool.path.strip():
            self.lbl_orb_status.setText(tr("orb.no_tool"))
        else:
            self.lbl_orb_status.setText("")

    def _on_plot_done(self, cube: CubeData, label: str) -> None:
        self._busy = False
        self.btn_cancel_plot.setVisible(False)
        self.lbl_orb_status.setText("")
        self._update_plot_button()
        self.show_cube(cube, label)

    def _on_plot_failed(self, code: str, detail: str) -> None:
        self._busy = False
        self.btn_cancel_plot.setVisible(False)
        self._update_plot_button()
        if code in ("gbw_version", "gbw_version_vpot"):
            unknown = tr("orb.tool_version_unknown")
            tool = self._tool_version if code == "gbw_version" else self._vpot_version
            self.lbl_orb_status.setText(tr(f"orb.err.{code}", gbw=self._output_version() or unknown,
                                           tool=tool or unknown))
            return
        msg = tr(f"orb.err.{code}")
        self.lbl_orb_status.setText(msg + (f"\n{detail}" if detail else ""))

    def _on_set_changed(self) -> None:
        if self._cube is None:
            return
        k = self.combo_set.currentData() or 0
        self.spin_iso.blockSignals(True)
        self.spin_iso.setValue(max(self._cube.suggested_isovalue(k), self.spin_iso.minimum()))
        self.spin_iso.blockSignals(False)
        self._rebuild()

    def _set_surface_enabled(self, on: bool) -> None:
        for w in (self.combo_set, self.spin_iso, self.slider_opacity, self.chk_negative, self.btn_pos,
                  self.btn_neg, self.chk_show, self.btn_save_cube, self.btn_slice, self.btn_cmath):
            w.setEnabled(on)

    def _pick_color(self, which: str) -> None:
        current = QColor(self._pos_color if which == "pos" else self._neg_color)
        col = QColorDialog.getColor(current, self, tr("orb.colors"))
        if not col.isValid():
            return
        if which == "pos":
            self._pos_color = col.name()
        else:
            self._neg_color = col.name()
        self._update_color_buttons()
        self._rebuild()

    def _update_color_buttons(self) -> None:
        for btn, col in ((self.btn_pos, self._pos_color), (self.btn_neg, self._neg_color)):
            pm = QPixmap(14, 14)
            pm.fill(QColor(col))
            btn.setIcon(QIcon(pm))

    def _rebuild(self) -> None:
        if self._cube is None or not self.chk_show.isChecked():
            self.lbl_fraction.setText("")
            self.surfaces_changed.emit([])
            return
        if self._esp_mesh is not None:
            spec = self.cbar.spec()
            v = np.asarray(self._esp_mesh.point_data["esp"]) * spec.factor
            self._esp_mesh.point_data["esp_show"] = v
            self.lbl_fraction.setText(tr("orb.esp_minmax_u", lo=float(v.min()), hi=float(v.max()),
                                         unit=spec.unit_label, d=max(1, spec.decimals)))
            style = {"scalars": "esp_show", "clim": (spec.vmin, spec.vmax), "cmap": spec.cmap,
                     "title": spec.full_title, "colorbar": spec}
            self.surfaces_changed.emit([("esp", self._esp_mesh, style, self.slider_opacity.value() / 100.0)])
            return
        k = self.combo_set.currentData() or 0
        iso = float(self.spin_iso.value())
        signed = self._cube.is_signed
        surfaces = orbital_surfaces(self._cube, iso, k, negative=signed and self.chk_negative.isChecked())
        opacity = self.slider_opacity.value() / 100.0
        out = [(name, mesh, self._pos_color if name == "pos" else self._neg_color, opacity) for name, mesh in surfaces]
        if self._cube.kind == "orbital":
            self.lbl_fraction.setText(tr("orb.fraction", p=100.0 * enclosed_fraction(self._cube, iso, k)))
        else:
            self.lbl_fraction.setText("")
        self.surfaces_changed.emit(out)

    def _save_cube(self) -> None:
        if self._cube is None:
            return
        start = str(self._doc.path.with_suffix(".cube")) if self._doc is not None else ""
        path, _ = QFileDialog.getSaveFileName(self, tr("orb.save_cube"), start, "Cube (*.cube)")
        if path:
            write_cube(path, self._cube, self.combo_set.currentData() if len(self._cube.volumes) > 1 else None)

    # ------------------------------------------------------------------ other orbital files
    _ORB_FILE_KINDS = ("uno", "unso", "qro")

    def _fill_orbital_files(self) -> None:
        self.combo_orbfile.blockSignals(True)
        self.combo_orbfile.clear()
        self.combo_orbfile.addItem(tr("orb.file.gbw"), "gbw")
        res = self._doc.result if self._doc is not None else None
        if res is not None:
            for kind in self._ORB_FILE_KINDS:
                name = res.orbital_files.get(kind)
                if name and (self._doc.path.parent / name).is_file():
                    self.combo_orbfile.addItem(tr(f"orb.file.{kind}", file=name), kind)
        self.combo_orbfile.blockSignals(False)
        many = self.combo_orbfile.count() > 1
        self.combo_orbfile.setVisible(many)
        self.lbl_source_file.setVisible(many)

    def orbital_file(self) -> Path | None:
        """The gbw-format file the orbital list refers to (.gbw, or .uno/.unso/.qro)."""
        kind = self.combo_orbfile.currentData()
        if kind in (None, "gbw"):
            return self.gbw_path()
        name = self._doc.result.orbital_files.get(kind) if self._doc is not None and self._doc.result else None
        p = self._doc.path.parent / name if name else None
        return p if p is not None and p.is_file() else None

    def _on_orbfile_changed(self) -> None:
        other = self.combo_orbfile.currentData() not in (None, "gbw")
        orbitals = self._doc.result.orbitals if self._doc is not None and self._doc.result is not None else None
        unrestricted = orbitals is not None and not orbitals.restricted
        self.combo_spin.setVisible(unrestricted and not other)
        self.lbl_spin.setVisible(unrestricted and not other)
        if other:
            self.view_tabs.setCurrentIndex(0)
        self.view_tabs.setTabEnabled(1, not other)
        self._fill_table()
        self._update_plot_button()

    def _fill_table_other(self, kind: str, n: int) -> None:
        """Orbital list of a .uno/.unso/.qro file: QRO occupations and energies come from the
        output; ORCA does not print natural-orbital occupations, so only numbers are shown."""
        res = self._doc.result
        rows = [(i, str(occ), f"{e * HARTREE_TO_EV:.3f}") for i, occ, e in res.qro_orbitals] if kind == "qro" \
            else [(i, "–", "–") for i in range(n)]
        somo = [i for i, occ, _e in res.qro_orbitals if occ == 1] if kind == "qro" else []
        self.table.setRowCount(len(rows))
        for r, (idx, occ, en) in enumerate(rows):
            tag = "SOMO" if idx in somo else ""
            for c, v in enumerate((str(idx), occ, en, tag)):
                item = QTableWidgetItem(v)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if c == 0:
                    item.setData(Qt.ItemDataRole.UserRole, idx)
                if tag:
                    item.setForeground(QColor("#7c3aed"))
                self.table.setItem(r, c, item)
        if somo:
            self.table.selectRow(somo[0])
            self.table.scrollToItem(self.table.item(somo[0], 0), QAbstractItemView.ScrollHint.PositionAtCenter)

    # ------------------------------------------------------------------ excited states
    def _fill_states(self) -> None:
        res = self._doc.result if self._doc is not None else None
        states = res.excited_states if res is not None else []
        show = bool(states) and res.orbitals is not None
        self.view_tabs.setTabVisible(2, show)
        if not show and self.view_tabs.currentIndex() == 2:
            self.view_tabs.setCurrentIndex(0)
        self.combo_state.blockSignals(True)
        self.combo_state.clear()
        for k, st in enumerate(states, start=1):
            self.combo_state.addItem(tr("orb.state_item", n=k, ev=st.energy_ev, nm=st.wavelength_nm, f=st.fosc), k)
        self.combo_state.blockSignals(False)
        self._fill_nto()

    def _current_nto(self):
        res = self._doc.result if self._doc is not None else None
        k = self.combo_state.currentData()
        if res is None or k is None:
            return None
        for nto in res.nto_states:
            if nto.state == k and (self._doc.path.parent / nto.file).is_file():
                return nto
        return None

    def _fill_nto(self) -> None:
        self.nto_table.setRowCount(0)
        nto = self._current_nto()
        res = self._doc.result if self._doc is not None else None
        if nto is None:
            has_any = res is not None and bool(res.nto_states)
            self.lbl_nto.setText(tr("orb.nto.none_state") if has_any else tr("orb.nto.none"))
        else:
            self.lbl_nto.setText(tr("orb.nto.file", file=nto.file))
            self.nto_table.setRowCount(len(nto.pairs))
            for r, (h, p, spin, w) in enumerate(nto.pairs):
                for c, v in enumerate((f"{h}{spin}", f"{p}{spin}", f"{w:.4f}")):
                    item = QTableWidgetItem(v)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.nto_table.setItem(r, c, item)
            if nto.pairs:
                self.nto_table.setCurrentCell(0, 0)
        self._update_plot_button()

    def plot_cis(self, kind: str) -> bool:
        """TD-DFT difference (``diff``) or transition (``trans``) density of the chosen state."""
        gbw = self.gbw_path()
        k = self.combo_state.currentData()
        if gbw is None or k is None or self.busy:
            return False
        tda = self._doc.result.tddft_tda
        cfg, grid = self._tool, self.spin_grid.value()
        label = tr(f"orb.{kind}_label", n=k, file=gbw.name)
        self._start(lambda stop: plot_cis_density(cfg, gbw, k, kind, tda=tda, grid=grid, cancel=stop), label,
                    tr("orb.running_cis", n=k))
        return True

    def plot_nto(self, row: int, which: str) -> bool:
        """Hole or particle NTO of pair ``row`` of the chosen state."""
        nto = self._current_nto()
        if nto is None or not (0 <= row < len(nto.pairs)) or self.busy:
            return False
        h, p, spin, w = nto.pairs[row]
        idx = h if which == "hole" else p
        path = self._doc.path.parent / nto.file
        cfg, grid = self._tool, self.spin_grid.value()
        sp = "alpha" if spin == "a" else "beta"
        label = tr(f"orb.nto.{which}_label", n=nto.state, idx=idx, w=w)
        self._start(lambda stop: plot_mo_cube(cfg, path, idx, sp, grid=grid, cancel=stop), label,
                    tr("orb.running", n=idx))
        return True

    # ------------------------------------------------------------------ cube tools
    def open_slice(self) -> None:
        if self._cube is None:
            return
        from orcanvas.gui.dialogs.cube_tools import SliceDialog

        sel = list(self.selection_provider()) if self.selection_provider is not None else []
        dlg = SliceDialog(self._cube, self._cube_label, int(self.combo_set.currentData() or 0),
                          self.index_base, sel, self)
        dlg.show()
        self._slice_dialog = dlg

    def open_cube_math(self) -> None:
        if self._cube is None:
            return
        from orcanvas.gui.dialogs.cube_tools import CubeMathDialog

        sources = list(reversed(self._history))
        dlg = CubeMathDialog(sources, self)
        dlg.result_ready.connect(lambda cube, label: self.show_cube(cube, label))
        dlg.show()
        self._cmath_dialog = dlg
