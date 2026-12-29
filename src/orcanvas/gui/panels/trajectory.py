"""Trajectory & relaxed-scan dock panel with embedded Matplotlib energy curve."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Sequence

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from orcanvas.core.molecule import Frame
from orcanvas.core.units import convert_energy
from orcanvas.gui.i18n import tr
from orcanvas.gui.mpl_config import configure_matplotlib, keep_layout, style_publication_axes
from orcanvas.io.registry import Document
from orcanvas.io.xyz import write_xyz

TRAJ_ENERGY_UNITS: tuple[tuple[str, str], ...] = (
    ("Eh", "traj.unit.eh"),
    ("kcal/mol", "traj.unit.kcal"),
    ("kJ/mol", "traj.unit.kj"),
    ("eV", "traj.unit.ev"),
)


def convert_trajectory_energies(
    energies_eh: Sequence[float | None],
    unit: str,
) -> np.ndarray:
    """Convert frame energies (Eh) to ``Eh`` (absolute) or relative ``kcal/mol``/``kJ/mol``/``eV``.

    Relative units are shifted so the minimum finite energy equals ``0.0``.
    ``None`` entries become ``np.nan``.
    """
    arr = np.array(
        [np.nan if e is None else float(e) for e in energies_eh],
        dtype=np.float64,
    )
    valid = np.isfinite(arr)
    if not np.any(valid):
        return arr
    norm = unit.strip().lower()
    if norm in ("eh", "hartree", "au"):
        return arr
    min_eh = float(np.nanmin(arr))
    rel_eh = arr - min_eh
    return convert_energy(rel_eh, "Eh", unit)


#: curves with more points are drawn as a min/max envelope of this many bins
MAX_PLOT_POINTS = 20000


def _decimate(x: np.ndarray, y: np.ndarray, limit: int = MAX_PLOT_POINTS) -> tuple[np.ndarray, np.ndarray]:
    """Min/max decimation: keeps every spike of a long series while drawing at most ``limit``
    points (Matplotlib slows down badly with millions of points)."""
    n = len(x)
    if n <= limit:
        return x, y
    bins = limit // 2
    edges = np.linspace(0, n, bins + 1).astype(np.int64)
    xs, ys = [], []
    for a, b in zip(edges[:-1], edges[1:]):
        if b <= a:
            continue
        seg = y[a:b]
        if not np.isfinite(seg).any():
            continue
        i_min = a + int(np.nanargmin(seg))
        i_max = a + int(np.nanargmax(seg))
        for i in sorted((i_min, i_max)):
            xs.append(x[i])
            ys.append(y[i])
    return np.asarray(xs), np.asarray(ys)


class TrajectoryPanel(QWidget):
    """Playback controls, energy profile plot, and export actions for multi-frame documents."""

    frame_changed = Signal(int)
    movie_requested = Signal()
    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        configure_matplotlib()

        self._doc: Document | None = None
        self._frames: list[Frame] = []
        self._x_values: np.ndarray = np.array([], dtype=np.float64)
        self._energies_eh: list[float | None] = []
        self._current_index: int = 0
        self._playing: bool = False
        self._atom_index_base: int = 0
        self._path = None  # ReactionPath of an IRC / NEB document
        self._md = None  # MDData of a molecular-dynamics document

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # Frame slider row
        slider_row = QHBoxLayout()
        slider_row.addWidget(QLabel(tr("traj.frame")))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setMinimum(0)
        self.slider.setMaximum(0)
        self.slider.valueChanged.connect(self._on_slider_changed)
        slider_row.addWidget(self.slider, 1)

        self.spin_frame = QSpinBox()
        self.spin_frame.setMinimum(1)
        self.spin_frame.setMaximum(1)
        self.spin_frame.valueChanged.connect(self._on_spin_changed)
        slider_row.addWidget(self.spin_frame)

        self.lbl_total = QLabel("/ 0")
        slider_row.addWidget(self.lbl_total)
        root.addLayout(slider_row)

        # Playback buttons + FPS + Loop
        play_row = QHBoxLayout()
        self.btn_first = QPushButton("|◀")
        self.btn_prev = QPushButton("◀")
        self.btn_play = QPushButton("▶")
        self.btn_next = QPushButton("▶")
        self.btn_last = QPushButton("▶|")
        self.btn_first.setToolTip(tr("traj.tip_first"))
        self.btn_prev.setToolTip(tr("traj.tip_prev"))
        self.btn_play.setToolTip(tr("traj.tip_play"))
        self.btn_next.setToolTip(tr("traj.tip_next"))
        self.btn_last.setToolTip(tr("traj.tip_last"))
        for b in (self.btn_first, self.btn_prev, self.btn_play, self.btn_next, self.btn_last):
            b.setFixedWidth(36)
            play_row.addWidget(b)

        self.btn_first.clicked.connect(lambda: self.set_frame(0))
        self.btn_prev.clicked.connect(lambda: self.set_frame(max(0, self._current_index - 1)))
        self.btn_play.clicked.connect(self.toggle_play)
        self.btn_next.clicked.connect(lambda: self.set_frame(min(len(self._frames) - 1, self._current_index + 1)))
        self.btn_last.clicked.connect(lambda: self.set_frame(max(0, len(self._frames) - 1)))

        play_row.addSpacing(8)
        play_row.addWidget(QLabel(tr("traj.fps")))
        self.spin_fps = QSpinBox()
        self.spin_fps.setRange(1, 60)
        self.spin_fps.setValue(5)
        self.spin_fps.valueChanged.connect(self._update_timer_interval)
        play_row.addWidget(self.spin_fps)

        self.chk_loop = QCheckBox(tr("traj.loop"))
        self.chk_loop.setChecked(True)
        play_row.addWidget(self.chk_loop)
        play_row.addStretch(1)
        root.addLayout(play_row)

        # Unit selector row
        unit_row = QHBoxLayout()
        unit_row.addWidget(QLabel(tr("traj.unit")))
        self.combo_unit = QComboBox()
        for code, key in TRAJ_ENERGY_UNITS:
            self.combo_unit.addItem(tr(key), code)
        self.combo_unit.setCurrentIndex(1)  # default relative kcal/mol for clear trajectory curves
        self.combo_unit.currentIndexChanged.connect(self._replot)
        unit_row.addWidget(self.combo_unit, 1)
        root.addLayout(unit_row)

        # reaction path (IRC / NEB) options
        path_row = QHBoxLayout()
        self.lbl_ref = QLabel(tr("traj.ref"))
        path_row.addWidget(self.lbl_ref)
        self.combo_ref = QComboBox()
        for code in ("start", "ts", "min"):
            self.combo_ref.addItem(tr(f"traj.ref.{code}"), code)
        self.combo_ref.currentIndexChanged.connect(self._replot)
        path_row.addWidget(self.combo_ref, 1)
        self.chk_history = QCheckBox(tr("traj.neb_history"))
        self.chk_history.toggled.connect(self._replot)
        path_row.addWidget(self.chk_history)
        self.chk_overshoot = QCheckBox(tr("traj.irc_overshoot"))
        self.chk_overshoot.setToolTip(tr("traj.irc_overshoot_tip"))
        self.chk_overshoot.toggled.connect(self._replot)
        path_row.addWidget(self.chk_overshoot)
        root.addLayout(path_row)
        self._path_widgets = (self.lbl_ref, self.combo_ref, self.chk_history, self.chk_overshoot)
        for w in self._path_widgets:
            w.setVisible(False)

        # molecular dynamics options
        md_row = QHBoxLayout()
        self.lbl_md = QLabel(tr("traj.md_quantity"))
        md_row.addWidget(self.lbl_md)
        self.combo_md = QComboBox()
        self.combo_md.currentIndexChanged.connect(self._replot)
        md_row.addWidget(self.combo_md, 1)
        self.lbl_stride = QLabel(tr("traj.md_stride"))
        md_row.addWidget(self.lbl_stride)
        self.spin_stride = QSpinBox()
        self.spin_stride.setRange(1, 100000)
        self.spin_stride.setToolTip(tr("traj.md_stride_tip"))
        md_row.addWidget(self.spin_stride)
        root.addLayout(md_row)
        self._md_widgets = (self.lbl_md, self.combo_md, self.lbl_stride, self.spin_stride)
        for w in self._md_widgets:
            w.setVisible(False)
        self._md_artists = None

        self.chk_conv = QCheckBox(tr("traj.show_convergence"))
        self.chk_conv.setChecked(False)
        self.chk_conv.setEnabled(False)
        self.chk_conv.toggled.connect(self._replot)
        root.addWidget(self.chk_conv)

        # Matplotlib plot
        self.figure = Figure(figsize=(4.6, 3.3), dpi=100)
        self.canvas = FigureCanvasQTAgg(self.figure)
        keep_layout(self.canvas)
        self.canvas.setMinimumHeight(240)
        self.ax = self.figure.add_subplot(111)
        self.canvas.mpl_connect("button_press_event", self._on_plot_click)
        root.addWidget(self.canvas, 1)

        # GOAT conformer ensemble: the output's table (shown only for an ensemble)
        from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget

        self.lbl_ens = QLabel("")
        self.lbl_ens.setWordWrap(True)
        self.lbl_ens.setStyleSheet("color: #475569;")
        root.addWidget(self.lbl_ens)
        self.table_ens = QTableWidget(0, 4)
        self.table_ens.setHorizontalHeaderLabels([tr("traj.ens.conf"), tr("traj.ens.de"), tr("traj.ens.pct"),
                                                  tr("traj.ens.cum")])
        self.table_ens.verticalHeader().setVisible(False)
        self.table_ens.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table_ens.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_ens.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table_ens.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table_ens.setMinimumHeight(80)
        self.table_ens.itemSelectionChanged.connect(self._on_ens_selected)
        root.addWidget(self.table_ens, 1)
        self.lbl_ens.setVisible(False)
        self.table_ens.setVisible(False)
        self._ensemble = None

        # Export buttons
        exp_row1 = QHBoxLayout()
        self.btn_export_frame = QPushButton(tr("traj.export_frame"))
        self.btn_export_all = QPushButton(tr("traj.export_all"))
        self.btn_export_frame.clicked.connect(self._export_current_frame)
        self.btn_export_all.clicked.connect(self._export_all_frames)
        exp_row1.addWidget(self.btn_export_frame)
        exp_row1.addWidget(self.btn_export_all)
        root.addLayout(exp_row1)

        exp_row2 = QHBoxLayout()
        self.btn_export_plot = QPushButton(tr("traj.export_plot"))
        self.btn_export_csv = QPushButton(tr("traj.export_csv"))
        self.btn_export_plot.clicked.connect(self._export_plot)
        self.btn_export_csv.clicked.connect(self._export_csv)
        exp_row2.addWidget(self.btn_export_plot)
        exp_row2.addWidget(self.btn_export_csv)
        self.btn_movie = QPushButton(tr("movie.button"))
        self.btn_movie.setToolTip(tr("movie.button_tip"))
        self.btn_movie.clicked.connect(lambda: self.movie_requested.emit())
        exp_row2.addWidget(self.btn_movie)
        root.addLayout(exp_row2)

    # ------------------------------------------------------------------ public API
    @property
    def current_frame_index(self) -> int:
        return self._current_index

    def set_atom_index_base(self, base: int) -> None:
        self._atom_index_base = 1 if base == 1 else 0
        if self._doc is not None:
            self._replot()

    def set_default_energy_unit(self, unit: str) -> None:
        for idx in range(self.combo_unit.count()):
            if str(self.combo_unit.itemData(idx)).lower() == (unit or "").lower():
                self.combo_unit.setCurrentIndex(idx)
                return

    def set_document(self, doc: Document | None) -> None:
        self.stop_playback()
        self._doc = doc
        # keep the sequence as it is: a LazyFrames of a huge trajectory must not be materialised
        self._frames = doc.frames if doc is not None else []
        n = len(self._frames)

        self._path = doc.reaction_path if doc is not None else None
        for w in self._path_widgets:
            w.setVisible(self._path is not None)
        self.chk_history.setVisible(self._path is not None and bool(self._path.history))
        self.chk_overshoot.setVisible(self._path is not None and bool(self._path.overshoot))

        self._md = doc.md if (doc is not None and self._path is None) else None
        for w in self._md_widgets:
            w.setVisible(self._md is not None)
        self._md_artists = None
        if self._md is not None:
            self.combo_md.blockSignals(True)
            self.combo_md.clear()
            for key in self._md.quantities():
                self.combo_md.addItem(tr(f"traj.md.{key}"), key)
            self.combo_md.blockSignals(False)
            self.spin_stride.setValue(max(1, n // 400))

        self._ensemble = doc.ensemble if (doc is not None and doc.ensemble and len(doc.ensemble) == n) else None
        self._fill_ensemble()

        # Build X axis and energies
        if self._ensemble is not None:
            self._x_values = np.array([row[0] for row in self._ensemble], dtype=np.float64)
            self._energies_eh = [f.energy for f in self._frames]
        elif self._md is not None and len(self._md.frame_time) == n:
            self._x_values = np.asarray(self._md.frame_time, dtype=np.float64)
            self._energies_eh = []  # MD curves come from md.table, never from parsing every frame
        elif self._path is not None and len(self._path.frame_x) == n and n > 0:
            self._x_values = np.asarray(self._path.frame_x, dtype=np.float64)
            self._energies_eh = [f.energy for f in self._frames]
        elif doc is not None and doc.scan is not None and len(doc.scan[0]) > 0:
            xs, es = doc.scan
            if n == 0 or len(xs) == n:
                self._x_values = np.asarray(xs, dtype=np.float64)
                self._energies_eh = [float(e) for e in es]
            else:
                self._x_values = np.arange(1, n + 1, dtype=np.float64)
                self._energies_eh = [f.energy for f in self._frames]
        else:
            self._x_values = np.arange(1, n + 1, dtype=np.float64)
            lazy_e = getattr(self._frames, "energies", None)  # indexed trajectory: no parsing
            self._energies_eh = ([None if not np.isfinite(e) else float(e) for e in lazy_e]
                                 if lazy_e is not None else [f.energy for f in self._frames])

        cycles = doc.result.opt_cycles if (doc is not None and doc.result is not None) else []
        self.chk_conv.setEnabled(bool(cycles) and doc is not None and doc.scan is None and self._path is None
                                  and self._md is None)

        self.slider.blockSignals(True)
        self.spin_frame.blockSignals(True)
        max_idx = max(0, n - 1)
        self.slider.setRange(0, max_idx)
        self.spin_frame.setRange(1 if n > 0 else 0, n)
        self.lbl_total.setText(f"/ {n}")
        self._current_index = max_idx if n > 0 else 0
        if self._ensemble is not None:
            self._current_index = 0            # the lowest conformer (what the 3-D view shows)
        if self._path is not None and len(self._path.frame_x) == n:
            # paths open on the transition state (that is what the 3-D view shows first)
            ts = [k for k, v in self._path.frame_labels.items() if v == "TS"]
            if ts:
                self._current_index = ts[0]
        self.slider.setValue(self._current_index)
        self.spin_frame.setValue(self._current_index + 1 if n > 0 else 0)
        self.slider.blockSignals(False)
        self.spin_frame.blockSignals(False)

        self._replot()

    def set_frame(self, index: int, *, emit: bool = True) -> None:
        if not self._frames:
            return
        clamped = max(0, min(len(self._frames) - 1, int(index)))
        self._current_index = clamped
        self.slider.blockSignals(True)
        self.spin_frame.blockSignals(True)
        self.slider.setValue(clamped)
        self.spin_frame.setValue(clamped + 1)
        self.slider.blockSignals(False)
        self.spin_frame.blockSignals(False)
        if self._md is not None and self._md_artists is not None:
            self._update_md_marker()
        else:
            self._replot()
        if self._ensemble is not None and self.table_ens.currentRow() != clamped:
            self.table_ens.blockSignals(True)
            self.table_ens.selectRow(clamped)
            self.table_ens.blockSignals(False)
        if emit:
            self.frame_changed.emit(clamped)

    def toggle_play(self) -> None:
        if len(self._frames) <= 1:
            return
        if self._playing:
            self.stop_playback()
        else:
            self._playing = True
            self.btn_play.setText("⏸")
            self._update_timer_interval()
            self._timer.start()

    def stop_playback(self) -> None:
        self._playing = False
        self._timer.stop()
        self.btn_play.setText("▶")

    def current_unit(self) -> str:
        return str(self.combo_unit.currentData() or "Eh")

    # ------------------------------------------------------------------ plotting
    def _fill_ensemble(self) -> None:
        from PySide6.QtWidgets import QTableWidgetItem

        ens = self._ensemble
        on = ens is not None
        self.table_ens.setVisible(on)
        self.lbl_ens.setVisible(on)
        self.canvas.setMinimumHeight(160 if on else 240)
        self.table_ens.blockSignals(True)
        self.table_ens.setRowCount(0)
        if on:
            self.table_ens.setRowCount(len(ens))
            for r, (k, de, _deg, pct, cum) in enumerate(ens):
                for c, v in enumerate((str(k), f"{de:.3f}", f"{pct:.2f}", f"{cum:.2f}")):
                    item = QTableWidgetItem(v)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.table_ens.setItem(r, c, item)
            self.table_ens.selectRow(0)
            info = self._doc.result.goat_info if self._doc is not None and self._doc.result is not None else {}
            self.lbl_ens.setText(tr("traj.ens.info", n=len(ens), below=info.get("n_below", "?"),
                                    window=info.get("window_kcal", 3.0), s=info.get("sconf", float("nan")),
                                    g=info.get("gconf", float("nan")), t=info.get("temperature", 298.15)))
        self.table_ens.blockSignals(False)

    def _on_ens_selected(self) -> None:
        r = self.table_ens.currentRow()
        if r >= 0 and r != self._current_index:
            self.set_frame(r)

    def _x_axis_label(self) -> str:
        if self._ensemble is not None:
            return tr("traj.xlabel_conformer")
        if self._doc is not None and self._doc.scan is not None:
            sp = self._doc.result.scan_parameter if self._doc.result is not None else None
            if sp is not None and sp.atoms:
                atoms_str = ", ".join(str(a + self._atom_index_base) for a in sp.atoms)
                kind_low = sp.kind.lower()
                if kind_low == "bond":
                    return tr("traj.xlabel_scan_bond", atoms=atoms_str)
                if kind_low == "angle":
                    return tr("traj.xlabel_scan_angle", atoms=atoms_str)
                if kind_low == "dihedral":
                    return tr("traj.xlabel_scan_dihedral", atoms=atoms_str)
            if sp is not None and sp.kind:
                return sp.kind
            return tr("traj.xlabel_scan")
        return tr("traj.xlabel_step")

    def _y_axis_label(self, unit: str) -> str:
        if unit.lower() == "eh":
            return tr("traj.ylabel_eh")
        return tr("traj.ylabel_rel", unit=unit)

    def _convergence_cycles(self) -> list:
        if not self.chk_conv.isChecked() or not self.chk_conv.isEnabled():
            return []
        if self._doc is None or self._doc.result is None:
            return []
        return list(self._doc.result.opt_cycles)

    def _plot_convergence(self, ax, cycles: list) -> None:
        """Plot each criterion as value/threshold on a log axis; converged when below 1."""
        style_publication_axes(ax)
        colors = {
            "energy_change": "#0ea5e9",
            "rms_gradient": "#2563eb",
            "max_gradient": "#1e3a8a",
            "rms_step": "#16a34a",
            "max_step": "#166534",
        }
        xs = np.arange(1, len(cycles) + 1)
        for key, color in colors.items():
            ratios = []
            for c in cycles:
                val = getattr(c, key)
                tol = c.criteria.get(key, (None, False))[0]
                ratios.append(abs(val) / tol if (val is not None and tol) else np.nan)
            arr = np.asarray(ratios, dtype=np.float64)
            if np.all(~np.isfinite(arr)):
                continue
            ax.plot(xs, arr, marker="o", markersize=3.5, linewidth=1.3, color=color, label=tr(f"traj.conv.{key}"))
        ax.axhline(1.0, color="#ef4444", linestyle="--", linewidth=1.0, label=tr("traj.conv_threshold"))
        ax.set_yscale("log")
        ax.set_xlabel(tr("traj.xlabel_step"), fontsize=9, color="#0f172a")
        ax.set_ylabel(tr("traj.conv_ylabel"), fontsize=9, color="#0f172a")
        ax.legend(fontsize=7.5, frameon=False, ncol=2)

    def _scan2d(self):
        doc = self._doc
        if doc is None or doc.scan2d is None:
            return None
        coords, energies = doc.scan2d
        if len(energies) != len(self._frames) or len(energies) < 3:
            return None
        return coords, energies

    def _scan_axis_label(self, k: int) -> str:
        sp = self._doc.scan_parameters[k] if self._doc is not None and len(self._doc.scan_parameters) > k else None
        if sp is None:
            return f"q{k + 1}"
        atoms = "-".join(str(a + self._atom_index_base) for a in sp.atoms)
        key = {"bond": "traj.xlabel_scan_bond", "angle": "traj.xlabel_scan_angle",
               "dihedral": "traj.xlabel_scan_dihedral"}.get(sp.kind.lower())
        return tr(key, atoms=atoms) if key else atoms or sp.kind        # rigid Gaussian scan: name of the variable

    def _plot_scan2d(self, coords: np.ndarray, energies: np.ndarray) -> None:
        """Contour map of a 2-D relaxed surface scan; the current point is marked."""
        unit = self.current_unit()
        e = convert_trajectory_energies(list(energies), unit if unit.lower() != "eh" else "kcal/mol")
        unit_shown = unit if unit.lower() != "eh" else "kcal/mol"
        ax = self.figure.add_subplot(111)
        self.ax = ax
        x, y = coords[:, 0], coords[:, 1]
        xs, ys = np.unique(np.round(x, 6)), np.unique(np.round(y, 6))
        finite = np.isfinite(e)
        if len(xs) * len(ys) == len(e) and len(xs) > 1 and len(ys) > 1 and finite.all():
            grid = np.full((len(ys), len(xs)), np.nan)
            for xi, yi, ei in zip(np.round(x, 6), np.round(y, 6), e):
                grid[np.searchsorted(ys, yi), np.searchsorted(xs, xi)] = ei
            cf = ax.contourf(xs, ys, grid, levels=14, cmap="viridis")
            ax.contour(xs, ys, grid, levels=14, colors="white", linewidths=0.4, alpha=0.6)
        else:
            cf = ax.tricontourf(x[finite], y[finite], e[finite], levels=14, cmap="viridis")
        cb = self.figure.colorbar(cf, ax=ax, pad=0.02)
        cb.set_label(self._y_axis_label(unit_shown), fontsize=9)
        cb.ax.tick_params(labelsize=8)
        ax.scatter(x, y, s=10, c="white", edgecolors="#0f172a", linewidths=0.5, zorder=3)
        i = self._current_index
        if 0 <= i < len(x):
            ax.scatter([x[i]], [y[i]], s=70, c="#ef4444", edgecolors="white", linewidths=1.2, zorder=4)
            if np.isfinite(e[i]):
                ax.set_title(tr("traj.scan2d_point", n=i + 1, e=e[i], unit=unit_shown), fontsize=9)
        imin = int(np.nanargmin(e))
        ax.scatter([x[imin]], [y[imin]], marker="*", s=110, c="#facc15", edgecolors="#0f172a", linewidths=0.6,
                   zorder=4)
        # a little room so points on the edge of the scan are not cut in half
        for lim, v in ((ax.set_xlim, x), (ax.set_ylim, y)):
            pad = 0.04 * (float(np.ptp(v)) or 1.0)
            lim(float(v.min()) - pad, float(v.max()) + pad)
        ax.set_xlabel(self._scan_axis_label(0), fontsize=9.5, color="#0f172a")
        ax.set_ylabel(self._scan_axis_label(1), fontsize=9.5, color="#0f172a")
        ax.tick_params(labelsize=8)
        self.figure.tight_layout(pad=1.1)
        self.canvas.draw_idle()

    def _path_reference(self) -> float:
        rp = self._path
        code = str(self.combo_ref.currentData() or "start")
        if code == "ts" and rp.ts_energy() is not None:
            return float(rp.ts_energy())
        if code == "min":
            cands = [float(np.nanmin(rp.energies))]
            if rp.ts_refined is not None:
                cands.append(rp.ts_refined[1])
            return min(cands)
        return float(rp.energies[0])

    def _path_y(self, energies_eh) -> np.ndarray:
        arr = np.asarray(energies_eh, dtype=np.float64)
        unit = self.current_unit()
        if unit.lower() == "eh":
            return arr
        return convert_energy(arr - self._path_reference(), "Eh", unit)

    def _path_points(self) -> tuple[np.ndarray, np.ndarray]:
        """Plotted points: all of them, minus the IRC start-up displacement unless asked for."""
        rp = self._path
        keep = np.ones(len(rp.x), dtype=bool)
        if rp.overshoot and not self.chk_overshoot.isChecked():
            keep[rp.overshoot] = False
        return rp.x[keep], self._path_y(rp.energies[keep])

    def _path_frame_y(self, index: int) -> float | None:
        rp = self._path
        if not (0 <= index < len(rp.frame_x)) or len(rp.x) == 0:
            return None
        if rp.frame_labels.get(index) == "TS" and rp.ts_refined is not None:
            return float(self._path_y([rp.ts_refined[1]])[0])
        px, py = self._path_points()
        order = np.argsort(px)
        return float(np.interp(rp.frame_x[index], px[order], py[order]))

    @staticmethod
    def _path_x_label(rp) -> str:
        key = {
            "step": "traj.xlabel_irc",
            "bohr": "traj.xlabel_irc_bohr",
            "bohr_mw": "traj.xlabel_irc_bohr_mw",
            "angstrom": "traj.xlabel_neb",
        }.get(rp.x_unit)
        if key is None:
            key = "traj.xlabel_irc" if rp.kind == "irc" else "traj.xlabel_neb"
        return tr(key)

    def _plot_path(self) -> None:
        """Reaction-energy profile of an IRC or NEB: points, smooth NEB curve, TS star, labels."""
        rp = self._path
        ax = self.figure.add_subplot(111)
        self.ax = ax
        style_publication_axes(ax)
        unit = self.current_unit()
        blue = "#2563eb"
        x, y = self._path_points()
        if self.chk_history.isChecked() and rp.history:
            for hx, he in rp.history[:-1]:
                ax.plot(hx, self._path_y(he), color="#cbd5e1", linewidth=0.8, zorder=1)
        if rp.curve is not None:
            ax.plot(rp.curve[0], self._path_y(rp.curve[1]), color=blue, linewidth=1.8, zorder=2)
            ax.plot(x, y, linestyle="none", marker="o", markersize=5.5, markerfacecolor="#ffffff",
                    markeredgecolor=blue, markeredgewidth=1.5, zorder=3)
        else:
            dense = len(x) > 60
            ax.plot(x, y, color=blue, linewidth=1.8, marker=None if dense else "o", markersize=4,
                    markerfacecolor="#ffffff", markeredgecolor=blue, markeredgewidth=1.2, zorder=2)
        linked = len(rp.frame_x) == len(self._frames) and len(self._frames) > 0
        if linked and rp.sparse:
            fy = [self._path_y([f.energy])[0] if f.energy is not None else np.nan for f in self._frames]
            ax.plot(rp.frame_x, fy, linestyle="none", marker="o", markersize=7, color=blue, zorder=4)
            ax.set_title(tr("traj.path_sparse"), fontsize=8.5, color="#64748b")
        # transition state
        ts_xy = None
        if rp.ts_refined is not None:
            ts_xy = (rp.ts_refined[0], float(self._path_y([rp.ts_refined[1]])[0]))
        elif rp.ts_point is not None:
            ts_xy = (float(rp.x[rp.ts_point]), float(self._path_y([rp.energies[rp.ts_point]])[0]))
        if ts_xy is not None:
            # above the current-frame dot so it stays visible when the TS is selected
            ax.scatter([ts_xy[0]], [ts_xy[1]], marker="*", s=170, c="#facc15", edgecolors="#0f172a",
                       linewidths=0.7, zorder=7)
            # plain NEB: only the highest-energy image, not a converged saddle point
            name = "HEI" if (rp.ts_refined is None and rp.frame_labels.get(rp.ts_point) == "HEI") else "TS"
            text = name if unit.lower() == "eh" else tr("traj.ts_label", e=ts_xy[1]).replace("TS", name, 1)
            ax.annotate(text, ts_xy, xytext=(0, 11), textcoords="offset points", ha="center", va="bottom",
                        fontsize=8.5, color="#0f172a", zorder=8,
                        bbox={"boxstyle": "round,pad=0.15", "fc": "white", "ec": "none", "alpha": 0.8})
        if unit.lower() != "eh":
            for k, ha in ((0, "left"), (len(x) - 1, "right")):
                ax.annotate(f"{y[k]:.1f}", (x[k], y[k]), xytext=(0, -13), textcoords="offset points",
                            ha=ha, va="top", fontsize=8, color="#334155")
        # current frame
        if linked:
            cy = self._path_frame_y(self._current_index)
            cx = float(rp.frame_x[self._current_index])
            if cy is not None and np.isfinite(cy):
                ax.axvline(cx, color="#ef4444", linestyle=":", linewidth=1.1, alpha=0.75, zorder=2)
                ax.scatter([cx], [cy], color="#ef4444", s=64, zorder=6, edgecolors="#ffffff", linewidths=1.2)
        ax.set_xlabel(self._path_x_label(rp), fontsize=9.5, color="#0f172a")
        ax.set_ylabel(self._y_axis_label(unit), fontsize=9.5, color="#0f172a")
        if unit.lower() == "eh":
            ax.ticklabel_format(axis="y", useOffset=False, style="plain")
        ax.margins(x=0.04, y=0.12)
        self.figure.tight_layout(pad=1.1)
        self.canvas.draw_idle()

    # ------------------------------------------------------------------ molecular dynamics
    def _md_time_scale(self) -> tuple[float, str]:
        t = self._md.table.get("time")
        span = float(np.nanmax(t)) if t is not None and len(t) else 0.0
        return (1e-3, "ps") if span >= 2000.0 else (1.0, "fs")

    def _md_values(self, key: str, values: np.ndarray) -> tuple[np.ndarray, str]:
        """Series in display units: temperature in K, energies relative to the first point."""
        from orcanvas.io.md import ENERGY_KEYS

        if key not in ENERGY_KEYS:
            return values, tr("traj.md.ylabel_temp")
        unit = self.current_unit()
        if unit.lower() == "eh":
            return values, tr("traj.ylabel_eh")
        finite = values[np.isfinite(values)]
        ref = float(finite[0]) if len(finite) else 0.0
        return convert_energy(values - ref, "Eh", unit), tr("traj.md.ylabel_rel", unit=unit)

    def _md_frame_value(self, index: int) -> float:
        key = str(self.combo_md.currentData() or "e_pot")
        t = self._md.table.get("time")
        vals = self._md.table.get(key)
        if t is None or vals is None or not (0 <= index < len(self._md.frame_time)):
            return float("nan")
        y, _ = self._md_values(key, vals)
        k = int(np.argmin(np.abs(t - self._md.frame_time[index])))
        return float(y[k])

    def _plot_md(self) -> None:
        md = self._md
        ax = self.figure.add_subplot(111)
        self.ax = ax
        style_publication_axes(ax)
        key = str(self.combo_md.currentData() or (md.quantities()[0] if md.quantities() else "e_pot"))
        t = md.table.get("time")
        vals = md.table.get(key)
        if t is None or vals is None:
            self._md_artists = None
            self.canvas.draw_idle()
            return
        scale, tunit = self._md_time_scale()
        y, ylabel = self._md_values(key, np.asarray(vals, dtype=float))
        x = np.asarray(t, dtype=float) * scale
        xd, yd = _decimate(x, y)
        ax.plot(xd, yd, color="#93c5fd" if len(x) > 200 else "#2563eb", linewidth=0.8, zorder=2)
        if len(x) > 200:
            w = max(5, len(x) // 50)
            ok = np.isfinite(y)
            if ok.sum() > w:
                xs_ok, ys_ok = x[ok], y[ok]
                c = np.cumsum(np.concatenate([[0.0], ys_ok]))       # O(n) running mean
                smooth = (c[w:] - c[:-w]) / w
                xm = xs_ok[w // 2: w // 2 + len(smooth)]
                xm, smooth = _decimate(xm, smooth)
                ax.plot(xm, smooth, color="#1d4ed8", linewidth=1.6, zorder=3,
                        label=tr("traj.md.running_mean", n=w))
                ax.legend(fontsize=7.5, frameon=False, loc="upper right")
        vline = ax.axvline(np.nan, color="#ef4444", linestyle=":", linewidth=1.1, alpha=0.8, zorder=4)
        dot = ax.scatter([np.nan], [np.nan], color="#ef4444", s=46, zorder=5, edgecolors="#ffffff",
                         linewidths=1.0)
        # current value inside the axes (a title gets clipped when the dock is narrow)
        title = ax.text(0.02, 0.98, "", transform=ax.transAxes, ha="left", va="top", fontsize=8,
                        color="#0f172a", zorder=6,
                        bbox={"boxstyle": "round,pad=0.25", "fc": "white", "ec": "#cbd5e1", "alpha": 0.85})
        ax.set_xlabel(tr("traj.md.xlabel", unit=tunit), fontsize=9.5, color="#0f172a")
        ax.set_ylabel(ylabel, fontsize=9.5, color="#0f172a")
        if ylabel == tr("traj.ylabel_eh"):
            ax.ticklabel_format(axis="y", useOffset=False, style="plain")
        self.figure.tight_layout(pad=1.1)
        self._md_artists = (vline, dot, title, scale, key)
        self._update_md_marker()

    def _update_md_marker(self) -> None:
        vline, dot, title, scale, key = self._md_artists
        i = self._current_index
        if not (0 <= i < len(self._md.frame_time)):
            return
        tx = float(self._md.frame_time[i]) * scale
        ty = self._md_frame_value(i)
        vline.set_xdata([tx, tx])
        dot.set_offsets([[tx, ty]])
        _, tunit = self._md_time_scale()
        unit = "K" if key == "temp" else ("" if self.current_unit().lower() == "eh" else self.current_unit())
        name = self.combo_md.currentText().split("（")[0].split(" (")[0]  # drop the explanation
        title.set_text(tr("traj.md.now", t=tx, tunit=tunit, name=name, v=ty, unit=unit))
        self.canvas.draw_idle()

    def _replot(self) -> None:
        self.figure.clear()
        self._md_artists = None
        if self._md is not None:
            self._plot_md()
            return
        if self._path is not None and len(self._path.x) > 0:
            self._plot_path()
            return
        scan2d = self._scan2d()
        if scan2d is not None:
            self._plot_scan2d(*scan2d)
            return
        cycles = self._convergence_cycles()
        if cycles:
            self.ax = self.figure.add_subplot(211)
            self._plot_convergence(self.figure.add_subplot(212), cycles)
        else:
            self.ax = self.figure.add_subplot(111)
        style_publication_axes(self.ax)

        unit = self.current_unit()
        y_vals = convert_trajectory_energies(self._energies_eh, unit)
        valid = np.isfinite(y_vals) & (np.arange(len(y_vals)) < len(self._x_values))

        if not np.any(valid):
            self.ax.text(
                0.5,
                0.5,
                tr("traj.no_energy"),
                ha="center",
                va="center",
                transform=self.ax.transAxes,
                color="#64748b",
                fontsize=10,
            )
            self.ax.set_xticks([])
            self.ax.set_yticks([])
            self.figure.tight_layout()
            self.canvas.draw_idle()
            return

        xs = self._x_values[: len(y_vals)][valid]
        ys = y_vals[valid]
        many = len(xs) > 400
        xs, ys = _decimate(xs, ys)
        self.ax.plot(
            xs,
            ys,
            color="#2563eb",
            linestyle="none" if self._ensemble is not None else "-",   # conformers are not a path
            linewidth=1.2 if many else 1.8,
            marker=None if many else "o",
            markersize=5.5,
            markerfacecolor="#ffffff",
            markeredgecolor="#2563eb",
            markeredgewidth=1.6,
            zorder=3,
        )

        # Highlight current frame
        if 0 <= self._current_index < len(y_vals) and np.isfinite(y_vals[self._current_index]):
            cx = self._x_values[self._current_index]
            cy = y_vals[self._current_index]
            self.ax.axvline(cx, color="#ef4444", linestyle=":", linewidth=1.1, alpha=0.75, zorder=2)
            self.ax.scatter([cx], [cy], color="#ef4444", s=64, zorder=5, edgecolors="#ffffff", linewidths=1.2)

        self.ax.set_xlabel(self._x_axis_label(), fontsize=9.5, color="#0f172a")
        self.ax.set_ylabel(self._y_axis_label(unit), fontsize=9.5, color="#0f172a")
        if unit.lower() == "eh":
            self.ax.ticklabel_format(axis="y", useOffset=False, style="plain")
        self.figure.tight_layout(pad=1.1)
        self.canvas.draw_idle()

    # ------------------------------------------------------------------ slots
    def _on_slider_changed(self, value: int) -> None:
        self.set_frame(value)

    def _on_spin_changed(self, value: int) -> None:
        if value >= 1:
            self.set_frame(value - 1)

    def _update_timer_interval(self) -> None:
        fps = max(1, self.spin_fps.value())
        self._timer.setInterval(max(16, int(round(1000.0 / fps))))

    def _on_tick(self) -> None:
        if len(self._frames) <= 1:
            self.stop_playback()
            return
        step = self.spin_stride.value() if self._md is not None else 1
        nxt = self._current_index + step
        if nxt >= len(self._frames):
            if self.chk_loop.isChecked():
                nxt = 0
            else:
                self.stop_playback()
                return
        self.set_frame(nxt)

    def _on_plot_click(self, event) -> None:
        if event.inaxes is not self.ax or event.xdata is None or len(self._x_values) == 0:
            return
        scan2d = self._scan2d()
        if scan2d is not None:
            coords = scan2d[0]
            # nearest point in axis-normalised distance (bond in Å vs angle in degrees)
            span = np.ptp(coords, axis=0)
            span[span == 0] = 1.0
            d = ((coords - [float(event.xdata), float(event.ydata)]) / span) ** 2
            self.set_frame(int(np.argmin(d.sum(axis=1))))
            return
        xs = self._x_values
        if self._md is not None:
            xs = self._x_values * self._md_time_scale()[0]
        idx = int(np.argmin(np.abs(xs - float(event.xdata))))
        if 0 <= idx < len(self._frames):
            self.set_frame(idx)

    # ------------------------------------------------------------------ exports
    def _export_current_frame(self) -> None:
        if not self._frames:
            QMessageBox.information(self, tr("app.name"), tr("app.no_frames"))
            return
        path, _ = QFileDialog.getSaveFileName(
            self, tr("dialog.save_xyz_title"), "", tr("dialog.save_xyz_filter")
        )
        if not path:
            return
        try:
            write_xyz(path, [self._frames[self._current_index]])
            self.status_message.emit(tr("app.exported_file", filename=Path(path).name))
        except Exception as exc:
            QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=path, error=exc))

    def _export_all_frames(self) -> None:
        if not self._frames:
            QMessageBox.information(self, tr("app.name"), tr("app.no_frames"))
            return
        path, _ = QFileDialog.getSaveFileName(
            self, tr("dialog.save_xyz_title"), "", tr("dialog.save_xyz_filter")
        )
        if not path:
            return
        try:
            if hasattr(self._frames, "copy_to"):  # huge indexed trajectory: copy, do not re-write
                self._frames.copy_to(path)
            else:
                write_xyz(path, self._frames)
            self.status_message.emit(tr("app.exported_file", filename=Path(path).name))
        except Exception as exc:
            QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=path, error=exc))

    def _export_plot(self) -> None:
        path, chosen = QFileDialog.getSaveFileName(
            self, tr("dialog.export_plot_title"), "", tr("dialog.export_plot_filter")
        )
        if not path:
            return
        try:
            from orcanvas.gui.panels.spectrum import export_figure

            export_figure(self.figure, path, chosen or "")
            self.status_message.emit(tr("app.exported_file", filename=Path(path).name))
        except Exception as exc:
            QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=path, error=exc))

    def _export_csv(self) -> None:
        if len(self._x_values) == 0:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, tr("dialog.export_csv_title"), "", tr("dialog.export_csv_filter")
        )
        if not path:
            return
        if self._md is not None:
            try:
                tab = self._md.table
                keys = [k for k in ("step", "time", "temp", "e_kin", "e_pot", "e_tot", "cons") if k in tab]
                heads = {"step": "step", "time": "time_fs", "temp": "temperature_K", "e_kin": "E_kin_Eh",
                         "e_pot": "E_pot_Eh", "e_tot": "E_tot_Eh", "cons": "conserved_Eh"}
                with open(path, "w", encoding="utf-8", newline="") as fh:
                    writer = csv.writer(fh)
                    writer.writerow([heads[k] for k in keys])
                    for row in zip(*(tab[k] for k in keys)):
                        writer.writerow(["" if not np.isfinite(v) else (f"{v:.0f}" if k == "step" else f"{v:.10g}")
                                         for k, v in zip(keys, row)])
                self.status_message.emit(tr("app.exported_file", filename=Path(path).name))
            except Exception as exc:
                QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=path, error=exc))
            return
        if self._path is not None and len(self._path.x) > 0:
            try:
                unit = self.current_unit()
                rp = self._path
                y_vals = self._path_y(rp.energies)
                xlab = self._path_x_label(rp)
                with open(path, "w", encoding="utf-8", newline="") as fh:
                    writer = csv.writer(fh)
                    writer.writerow(["point", xlab, "energy_Eh", self._y_axis_label(unit)])
                    for k in range(len(rp.x)):
                        writer.writerow([k, f"{rp.x[k]:.6f}", f"{rp.energies[k]:.12f}", f"{y_vals[k]:.6f}"])
                    if rp.ts_refined is not None:
                        ty = self._path_y([rp.ts_refined[1]])[0]
                        writer.writerow(["TS", f"{rp.ts_refined[0]:.6f}", f"{rp.ts_refined[1]:.12f}", f"{ty:.6f}"])
                self.status_message.emit(tr("app.exported_file", filename=Path(path).name))
            except Exception as exc:
                QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=path, error=exc))
            return
        try:
            unit = self.current_unit()
            y_vals = convert_trajectory_energies(self._energies_eh, unit)
            with open(path, "w", encoding="utf-8", newline="") as fh:
                writer = csv.writer(fh)
                writer.writerow(["frame_index", self._x_axis_label(), "energy_Eh", self._y_axis_label(unit)])
                for idx in range(len(self._x_values)):
                    e_eh = self._energies_eh[idx] if idx < len(self._energies_eh) else None
                    y_val = y_vals[idx] if idx < len(y_vals) else np.nan
                    writer.writerow([
                        idx,
                        f"{self._x_values[idx]:.6f}",
                        "" if e_eh is None else f"{e_eh:.12f}",
                        "" if not np.isfinite(y_val) else f"{y_val:.6f}",
                    ])
            self.status_message.emit(tr("app.exported_file", filename=Path(path).name))
        except Exception as exc:
            QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=path, error=exc))
