"""Vibrational modes table, normal-mode animation, displacement arrows, and XYZ export."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSlider,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from orcanvas.core.molecule import Frame, Molecule
from orcanvas.gui.i18n import tr
from orcanvas.io.orca_out import Vibrations
from orcanvas.io.registry import Document
from orcanvas.io.xyz import write_xyz

_ZERO_MODE_THRESHOLD_CM1 = 1e-2


def compute_displaced_coords(
    eq_coords: np.ndarray,
    mode_vector: np.ndarray,
    amplitude: float,
    phase: float,
) -> np.ndarray:
    """Compute displaced Cartesian coordinates ``eq + amplitude * sin(phase) * mode``."""
    eq = np.asarray(eq_coords, dtype=np.float64)
    vec = np.asarray(mode_vector, dtype=np.float64)
    if eq.shape != vec.shape:
        raise ValueError(f"Coordinate shape {eq.shape} does not match mode shape {vec.shape}")
    return eq + (float(amplitude) * math.sin(float(phase))) * vec


def build_mode_animation_frames(
    molecule: Molecule,
    mode_vector: np.ndarray,
    amplitude: float,
    *,
    n_frames: int = 20,
    mode_index: int = 0,
    frequency_cm1: float = 0.0,
) -> list[Frame]:
    """Generate one full period (default 20 frames) of a normal-mode vibration."""
    frames: list[Frame] = []
    for k in range(n_frames):
        phase = 2.0 * math.pi * k / n_frames
        coords = compute_displaced_coords(molecule.coords, mode_vector, amplitude, phase)
        m = Molecule(
            symbols=list(molecule.symbols),
            coords=coords,
            charge=molecule.charge,
            multiplicity=molecule.multiplicity,
            cell=None if molecule.cell is None else molecule.cell.copy(),
        )
        frames.append(
            Frame(
                molecule=m,
                comment=f"Mode {mode_index} ({frequency_cm1:.2f} cm^-1) frame {k + 1}/{n_frames}",
            )
        )
    return frames


def format_frequency(freq_cm1: float) -> str:
    """Format harmonic frequency; negative frequencies appear as e.g. ``692.45i``."""
    if freq_cm1 < -_ZERO_MODE_THRESHOLD_CM1:
        return f"{abs(freq_cm1):.2f}i"
    return f"{freq_cm1:.2f}"


class _PreserveForegroundDelegate(QStyledItemDelegate):
    """Keep explicit item foreground colors (e.g. red imaginary frequencies) when selected."""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        fg = index.data(Qt.ItemDataRole.ForegroundRole)
        if isinstance(fg, (QBrush, QColor)):
            color = fg.color() if isinstance(fg, QBrush) else fg
            option.palette.setColor(QPalette.ColorRole.HighlightedText, color)
            option.palette.setColor(QPalette.ColorRole.Text, color)
        else:                                          # the selected row is light blue: no white text on it
            option.palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#1e293b"))


class VibrationsPanel(QWidget):
    """Normal-mode table, ~30 fps animation controller, and displacement vector toggle."""

    coordinates_updated = Signal(object)  # np.ndarray (N, 3)
    arrows_updated = Signal(object)  # np.ndarray (N, 3) | None
    status_message = Signal(str)
    movie_requested = Signal()
    thermo_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._doc: Document | None = None
        self._vibrations: Vibrations | None = None
        self._eq_molecule: Molecule | None = None
        self._visible_mode_indices: list[int] = []
        self._selected_mode: int | None = None
        self._playing: bool = False
        self._phase: float = 0.0

        self._timer = QTimer(self)
        self._timer.setInterval(33)  # ~30 fps
        self._timer.timeout.connect(self._on_tick)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        top_row = QHBoxLayout()
        self.chk_show_zero = QCheckBox(tr("vib.show_trans_rot"))
        self.chk_show_zero.setChecked(False)
        self.chk_show_zero.toggled.connect(self._populate_table)
        top_row.addWidget(self.chk_show_zero)
        top_row.addStretch(1)
        self.lbl_source = QLabel("")
        self.lbl_source.setStyleSheet("color: #64748b; font-size: 11px;")
        top_row.addWidget(self.lbl_source)
        root.addLayout(top_row)

        # Modes table
        self.table = QTableWidget()
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels([
            tr("vib.col.mode"),
            tr("vib.col.freq"),
            tr("vib.col.ir"),
        ])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setStyleSheet(
            "QTableWidget::item:selected { background-color: #dbeafe; }"
        )
        self.table.setItemDelegate(_PreserveForegroundDelegate(self.table))
        self.table.currentCellChanged.connect(self._on_row_selected)
        root.addWidget(self.table, 1)

        # Amplitude slider (0.05 - 1.50, default 0.50 -> int 5..150, default 50)
        amp_row = QHBoxLayout()
        amp_row.addWidget(QLabel(tr("vib.amplitude")))
        self.slider_amp = QSlider(Qt.Orientation.Horizontal)
        self.slider_amp.setRange(5, 150)
        self.slider_amp.setValue(50)
        self.slider_amp.valueChanged.connect(self._on_amp_changed)
        amp_row.addWidget(self.slider_amp, 1)
        self.lbl_amp = QLabel("0.50 Å")
        self.lbl_amp.setFixedWidth(48)
        self.lbl_amp.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        amp_row.addWidget(self.lbl_amp)
        root.addLayout(amp_row)

        # Speed slider (0.2 - 3.0 Hz, default 1.0 Hz -> int 2..30, default 10)
        spd_row = QHBoxLayout()
        spd_row.addWidget(QLabel(tr("vib.speed")))
        self.slider_speed = QSlider(Qt.Orientation.Horizontal)
        self.slider_speed.setRange(2, 30)
        self.slider_speed.setValue(10)
        self.slider_speed.valueChanged.connect(self._on_speed_changed)
        spd_row.addWidget(self.slider_speed, 1)
        self.lbl_speed = QLabel("1.0 Hz")
        self.lbl_speed.setFixedWidth(48)
        self.lbl_speed.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        spd_row.addWidget(self.lbl_speed)
        root.addLayout(spd_row)

        # Arrows toggle + playback buttons
        self.chk_arrows = QCheckBox(tr("vib.show_arrows"))
        self.chk_arrows.setChecked(True)
        self.chk_arrows.toggled.connect(self._emit_arrows)
        root.addWidget(self.chk_arrows)

        btn_row = QHBoxLayout()
        self.btn_play = QPushButton(tr("vib.play"))
        self.btn_stop = QPushButton(tr("vib.stop"))
        self.btn_play.clicked.connect(self.toggle_play)
        self.btn_stop.clicked.connect(self.stop_animation)
        btn_row.addWidget(self.btn_play)
        btn_row.addWidget(self.btn_stop)
        root.addLayout(btn_row)

        exp_row = QHBoxLayout()
        self.btn_export = QPushButton(tr("vib.export_xyz"))
        self.btn_export.clicked.connect(self._export_animation_xyz)
        self.btn_movie = QPushButton(tr("movie.button"))
        self.btn_movie.setToolTip(tr("movie.button_tip"))
        self.btn_movie.clicked.connect(lambda: self.movie_requested.emit())
        exp_row.addWidget(self.btn_export)
        exp_row.addWidget(self.btn_movie)
        self.btn_thermo = QPushButton(tr("vib.thermo"))
        self.btn_thermo.setToolTip(tr("vib.thermo_tip"))
        self.btn_thermo.clicked.connect(lambda: self.thermo_requested.emit())
        exp_row.addWidget(self.btn_thermo)
        root.addLayout(exp_row)

    # ------------------------------------------------------------------ properties
    @property
    def amplitude(self) -> float:
        return self.slider_amp.value() / 100.0

    @property
    def speed_hz(self) -> float:
        return self.slider_speed.value() / 10.0

    @property
    def selected_mode(self) -> int | None:
        return self._selected_mode

    def animation_source(self) -> tuple[np.ndarray, np.ndarray, float, int, float] | None:
        """``(equilibrium coords, mode vector, amplitude, mode index, frequency cm-1)`` of the
        selected mode, or None."""
        if self._vibrations is None or self._eq_molecule is None or self._selected_mode is None:
            return None
        i = self._selected_mode
        return (self._eq_molecule.coords.copy(), np.asarray(self._vibrations.modes[i], float), self.amplitude,
                i, float(self._vibrations.frequencies[i]))

    # ------------------------------------------------------------------ public API
    def set_document(self, doc: Document | None) -> None:
        self.stop_animation(reset_geometry=False)
        self._doc = doc
        self._vibrations = doc.vibrations if doc is not None else None
        self._eq_molecule = doc.molecule.copy() if (doc is not None and doc.molecule is not None) else None
        self._selected_mode = None

        if doc is not None and doc.vibrations is not None:
            if doc.vibrations_source == "hess" or doc.kind == "orca_hess":
                self.lbl_source.setText(tr("vib.source_hess"))
            else:
                self.lbl_source.setText(tr("vib.source_out"))
        else:
            self.lbl_source.setText("")

        self._populate_table()

    def select_mode(
        self,
        mode_index: int,
        *,
        start_animation: bool = True,
        show_arrows: bool | None = None,
    ) -> bool:
        """Select mode ``mode_index`` in the table and optionally start animation / arrows."""
        if self._vibrations is None:
            return False
        n = len(self._vibrations.frequencies)
        if not (0 <= mode_index < n):
            return False

        # Unhide trans/rot modes if the requested mode is currently hidden
        if mode_index not in self._visible_mode_indices and not self.chk_show_zero.isChecked():
            self.chk_show_zero.setChecked(True)

        if mode_index not in self._visible_mode_indices:
            return False

        if show_arrows is not None:
            self.chk_arrows.setChecked(bool(show_arrows))

        row = self._visible_mode_indices.index(mode_index)
        self.table.blockSignals(True)
        self.table.selectRow(row)
        self.table.scrollToItem(self.table.item(row, 0))
        self.table.blockSignals(False)

        self._selected_mode = mode_index
        self._phase = 0.0
        self._emit_arrows()
        if start_animation:
            self.start_animation()
        else:
            self._pause_without_reset()
            if self._eq_molecule is not None:
                self.coordinates_updated.emit(self._eq_molecule.coords.copy())
        return True

    def start_animation(self) -> None:
        if self._vibrations is None or self._eq_molecule is None or self._selected_mode is None:
            return
        self._playing = True
        self.btn_play.setText(tr("vib.pause"))
        self._timer.start()

    def _pause_without_reset(self) -> None:
        self._playing = False
        self._timer.stop()
        self.btn_play.setText(tr("vib.play"))

    def toggle_play(self) -> None:
        if self._playing:
            self._pause_without_reset()
        else:
            if self._selected_mode is None and self._visible_mode_indices:
                self.select_mode(self._visible_mode_indices[0], start_animation=True)
            else:
                self.start_animation()

    def stop_animation(self, *, reset_geometry: bool = True) -> None:
        self._playing = False
        self._timer.stop()
        self._phase = 0.0
        self.btn_play.setText(tr("vib.play"))
        if reset_geometry and self._eq_molecule is not None:
            self.coordinates_updated.emit(self._eq_molecule.coords.copy())

    def clear_arrows(self) -> None:
        self.arrows_updated.emit(None)

    # ------------------------------------------------------------------ internals
    def _populate_table(self) -> None:
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(0)
            self._visible_mode_indices.clear()
            if self._vibrations is None:
                return

            freqs = self._vibrations.frequencies
            irs = self._vibrations.ir_intensity
            show_zero = self.chk_show_zero.isChecked()

            for idx, freq in enumerate(freqs):
                if not show_zero and abs(float(freq)) < _ZERO_MODE_THRESHOLD_CM1:
                    continue
                self._visible_mode_indices.append(idx)

            self.table.setRowCount(len(self._visible_mode_indices))
            bold_font = QFont(self.table.font())
            bold_font.setBold(True)

            for row, mode_idx in enumerate(self._visible_mode_indices):
                freq = float(freqs[mode_idx])
                ir_val = float(irs[mode_idx]) if mode_idx < len(irs) else float("nan")
                is_imag = freq < -_ZERO_MODE_THRESHOLD_CM1

                item_idx = QTableWidgetItem(str(mode_idx))
                item_idx.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

                item_freq = QTableWidgetItem(format_frequency(freq))
                item_freq.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if is_imag:
                    item_freq.setForeground(QColor("#dc2626"))
                    item_freq.setFont(bold_font)

                ir_text = "—" if not math.isfinite(ir_val) else f"{ir_val:.2f}"
                item_ir = QTableWidgetItem(ir_text)
                if not math.isfinite(ir_val):
                    item_ir.setToolTip(tr("vib.ir_missing_tip"))
                item_ir.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

                self.table.setItem(row, 0, item_idx)
                self.table.setItem(row, 1, item_freq)
                self.table.setItem(row, 2, item_ir)

            hdr = self.table.horizontalHeader()
            hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)

            if self._selected_mode in self._visible_mode_indices:
                r = self._visible_mode_indices.index(self._selected_mode)
                self.table.selectRow(r)
        finally:
            self.table.blockSignals(False)

    def _on_row_selected(self, row: int, _col: int, _prev_row: int, _prev_col: int) -> None:
        if row < 0 or row >= len(self._visible_mode_indices):
            return
        mode_idx = self._visible_mode_indices[row]
        self._selected_mode = mode_idx
        self._phase = 0.0
        self._emit_arrows()
        self.start_animation()

    def _on_amp_changed(self, value: int) -> None:
        self.lbl_amp.setText(f"{value / 100.0:.2f} Å")

    def _on_speed_changed(self, value: int) -> None:
        self.lbl_speed.setText(f"{value / 10.0:.1f} Hz")

    def _emit_arrows(self) -> None:
        if (
            self.chk_arrows.isChecked()
            and self._vibrations is not None
            and self._selected_mode is not None
            and self._selected_mode < len(self._vibrations.modes)
        ):
            self.arrows_updated.emit(self._vibrations.modes[self._selected_mode])
        else:
            self.arrows_updated.emit(None)

    def _on_tick(self) -> None:
        if not self._playing or self._vibrations is None or self._eq_molecule is None or self._selected_mode is None:
            return
        dt = self._timer.interval() / 1000.0
        self._phase = (self._phase + 2.0 * math.pi * self.speed_hz * dt) % (2.0 * math.pi)
        mode_vec = self._vibrations.modes[self._selected_mode]
        coords = compute_displaced_coords(self._eq_molecule.coords, mode_vec, self.amplitude, self._phase)
        self.coordinates_updated.emit(coords)

    def _export_animation_xyz(self) -> None:
        if self._vibrations is None or self._eq_molecule is None or self._selected_mode is None:
            QMessageBox.information(self, tr("app.name"), tr("vib.no_mode_selected"))
            return
        path, _ = QFileDialog.getSaveFileName(
            self, tr("dialog.save_xyz_title"), "", tr("dialog.save_xyz_filter")
        )
        if not path:
            return
        try:
            idx = self._selected_mode
            frames = build_mode_animation_frames(
                self._eq_molecule,
                self._vibrations.modes[idx],
                self.amplitude,
                n_frames=20,
                mode_index=idx,
                frequency_cm1=float(self._vibrations.frequencies[idx]),
            )
            write_xyz(path, frames)
            self.status_message.emit(tr("app.exported_file", filename=Path(path).name))
        except Exception as exc:
            QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=path, error=exc))
