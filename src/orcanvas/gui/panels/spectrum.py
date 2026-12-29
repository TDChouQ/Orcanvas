"""Spectrum panel (IR, Raman, VCD, UV-Vis, ECD; NMR on its own page) backed by
``orcanvas.core.spectra``."""

from __future__ import annotations

import csv
from pathlib import Path

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
import numpy as np
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from orcanvas.core.spectra import (
    build_ecd_spectrum,
    build_ir_spectrum,
    build_uvvis_spectrum,
    build_vcd_spectrum,
    raman_intensities,
)
from orcanvas.core.units import ev_to_cm1, ev_to_nm
from orcanvas.gui.i18n import tr
from orcanvas.gui.mpl_config import configure_matplotlib, keep_layout, style_publication_axes
from orcanvas.io.orca_out import ExcitedState, Vibrations
from orcanvas.io.registry import Document


def export_figure(figure, path: str | Path, filter_text: str = "", dpi: int = 600) -> Path:
    """Save a Matplotlib figure as PNG / TIFF (white or transparent, ``dpi``) or SVG.

    The format comes from the extension, else from the chosen file-dialog filter; a filter
    mentioning "透明"/"transparent" gives a transparent background.
    """
    p = Path(path)
    flt = filter_text.lower()
    if p.suffix.lower() not in (".png", ".tif", ".tiff", ".svg"):
        p = p.with_suffix(".svg" if "svg" in flt else ".tif" if "tif" in flt else ".png")
    transparent = "透明" in filter_text or "transparent" in flt
    kwargs: dict = {"dpi": dpi, "bbox_inches": "tight", "transparent": transparent}
    if not transparent:
        kwargs["facecolor"] = "white"
    if p.suffix.lower() in (".tif", ".tiff"):
        kwargs["pil_kwargs"] = {"compression": "tiff_lzw"}
    figure.savefig(str(p), **kwargs)
    return p


#: sources plotted against wavenumber from the vibrations / against energy from excited states
VIB_SOURCES = ("ir", "raman", "vcd")
ELEC_SOURCES = ("uvvis", "ecd")
#: signed spectra (Cotton effects): curve around zero, symmetric y range
SIGNED_SOURCES = ("vcd", "ecd")

_STYLE = {
    "ir": ("#1d4ed8", "#3b82f6", "#dc2626", "#b91c1c"),
    "raman": ("#7c3aed", "#a78bfa", "#db2777", "#9d174d"),
    "vcd": ("#0f172a", "#64748b", "#dc2626", "#b91c1c"),
    "uvvis": ("#0f766e", "#14b8a6", "#ea580c", "#c2410c"),
    "ecd": ("#0f172a", "#64748b", "#ea580c", "#c2410c"),
}


def _has_values(arr, *, nonzero: bool = False) -> bool:
    """True if ``arr`` holds any finite value (any finite non-zero value with ``nonzero``: an
    achiral molecule prints a CD/VCD table of zeros, which is not worth a spectrum)."""
    if arr is None:
        return False
    a = np.asarray(arr, dtype=np.float64)
    a = a[np.isfinite(a)]
    return bool(a.size and (np.any(np.abs(a) > 1e-6) if nonzero else True))


class SpectrumPanel(QWidget):
    """Broadened IR / Raman / VCD / UV-Vis / ECD viewer with interactive sticks and export."""

    ir_mode_selected = Signal(int)
    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        configure_matplotlib()

        self._doc: Document | None = None
        self._vibrations: Vibrations | None = None
        self._excited_states: list[ExcitedState] = []
        self._state_sets: dict[str, list[ExcitedState]] = {}
        self._current_source: str = "ir"  # one of VIB_SOURCES, ELEC_SOURCES or "nmr"

        # Cached last computed curve & sticks for CSV export and click/hover hit-testing
        self._last_x: np.ndarray = np.array([], dtype=np.float64)
        self._last_y: np.ndarray = np.array([], dtype=np.float64)
        self._last_stick_x: np.ndarray = np.array([], dtype=np.float64)
        self._last_stick_y: np.ndarray = np.array([], dtype=np.float64)
        self._last_stick_meta: list[dict] = []
        self._stale = False                  # the spectrum changed while the page was hidden

        self._hover_annot = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(6)
        type_row = QHBoxLayout()
        type_row.addWidget(QLabel(tr("spec.type")))
        self.combo_source = QComboBox()
        self.combo_source.currentIndexChanged.connect(self._on_source_changed)
        type_row.addWidget(self.combo_source, 1)
        outer.addLayout(type_row)
        # which excited states: with / without spin-orbit coupling, CASSCF / NEVPT2
        self.states_row = QWidget()
        states_layout = QHBoxLayout(self.states_row)
        states_layout.setContentsMargins(0, 0, 0, 0)
        states_layout.addWidget(QLabel(tr("spec.states")))
        self.combo_states = QComboBox()
        self.combo_states.setToolTip(tr("spec.states_tip"))
        self.combo_states.currentIndexChanged.connect(self._on_states_changed)
        states_layout.addWidget(self.combo_states, 1)
        self.states_row.setVisible(False)
        outer.addWidget(self.states_row)
        # page 0: IR / UV-Vis; page 1: NMR
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        # Controls grid
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)

        # Row 0: line shape

        grid.addWidget(QLabel(tr("spec.shape")), 0, 2)
        self.combo_shape = QComboBox()
        self.combo_shape.addItem(tr("spec.shape.lorentzian"), "lorentzian")
        self.combo_shape.addItem(tr("spec.shape.gaussian"), "gaussian")
        self.combo_shape.currentIndexChanged.connect(self._replot)
        grid.addWidget(self.combo_shape, 0, 3)

        # Row 1: FWHM + Scale (IR) or X-unit (UV-Vis)
        self.lbl_fwhm = QLabel(tr("spec.fwhm_ir"))
        grid.addWidget(self.lbl_fwhm, 1, 0)
        self.spin_fwhm = QDoubleSpinBox()
        self.spin_fwhm.setDecimals(2)
        self.spin_fwhm.setRange(0.01, 500.0)
        self.spin_fwhm.setSingleStep(1.0)
        self.spin_fwhm.setValue(15.0)
        self.spin_fwhm.valueChanged.connect(self._replot)
        grid.addWidget(self.spin_fwhm, 1, 1)

        self.lbl_param2 = QLabel(tr("spec.scale"))
        grid.addWidget(self.lbl_param2, 1, 2)

        self.spin_scale = QDoubleSpinBox()
        self.spin_scale.setDecimals(3)
        self.spin_scale.setRange(0.500, 1.500)
        self.spin_scale.setSingleStep(0.010)
        self.spin_scale.setValue(1.000)
        self.spin_scale.valueChanged.connect(self._replot)
        grid.addWidget(self.spin_scale, 1, 3)

        self.combo_xunit = QComboBox()
        self.combo_xunit.addItem("nm", "nm")
        self.combo_xunit.addItem("eV", "eV")
        self.combo_xunit.addItem("cm⁻¹", "cm-1")
        self.combo_xunit.currentIndexChanged.connect(self._on_uv_unit_changed)
        self.combo_xunit.setVisible(False)
        grid.addWidget(self.combo_xunit, 1, 3)

        # Row 2: X range
        grid.addWidget(QLabel(tr("spec.xmin")), 2, 0)
        range_row = QHBoxLayout()
        range_row.setSpacing(6)
        self.spin_xmin = QDoubleSpinBox()
        self.spin_xmin.setDecimals(1)
        self.spin_xmin.setRange(0.0, 200000.0)
        self.spin_xmin.setValue(0.0)
        self.spin_xmin.valueChanged.connect(self._replot)
        range_row.addWidget(self.spin_xmin, 1)

        range_row.addWidget(QLabel(tr("spec.to")))

        self.spin_xmax = QDoubleSpinBox()
        self.spin_xmax.setDecimals(1)
        self.spin_xmax.setRange(0.1, 200000.0)
        self.spin_xmax.setValue(4000.0)
        self.spin_xmax.valueChanged.connect(self._replot)
        range_row.addWidget(self.spin_xmax, 1)
        grid.addLayout(range_row, 2, 1, 1, 3)

        root.addLayout(grid)

        # Checkboxes row
        opt_row = QHBoxLayout()
        self.chk_sticks = QCheckBox(tr("spec.sticks"))
        self.chk_sticks.setChecked(True)
        self.chk_sticks.toggled.connect(self._replot)
        opt_row.addWidget(self.chk_sticks)

        self.chk_norm = QCheckBox(tr("spec.normalise"))
        self.chk_norm.setChecked(False)
        self.chk_norm.toggled.connect(self._replot)
        opt_row.addWidget(self.chk_norm)
        # Raman: activity or scattering intensity at a laser line
        self.combo_raman = QComboBox()
        self.combo_raman.addItem(tr("spec.raman_activity"), "activity")
        self.combo_raman.addItem(tr("spec.raman_intensity"), "intensity")
        self.combo_raman.currentIndexChanged.connect(self._on_raman_mode)
        opt_row.addWidget(self.combo_raman)
        self.spin_laser = QDoubleSpinBox()
        self.spin_laser.setRange(200.0, 2000.0)
        self.spin_laser.setDecimals(1)
        self.spin_laser.setValue(532.0)
        self.spin_laser.setSuffix(" nm")
        self.spin_laser.setToolTip(tr("spec.laser_tip"))
        self.spin_laser.valueChanged.connect(self._replot)
        opt_row.addWidget(self.spin_laser)
        # ECD: length or velocity gauge rotatory strengths
        self.combo_gauge = QComboBox()
        self.combo_gauge.addItem(tr("spec.gauge_length"), "length")
        self.combo_gauge.addItem(tr("spec.gauge_velocity"), "velocity")
        self.combo_gauge.setToolTip(tr("spec.gauge_tip"))
        self.combo_gauge.currentIndexChanged.connect(self._replot)
        opt_row.addWidget(self.combo_gauge)
        opt_row.addStretch(1)
        root.addLayout(opt_row)

        # Matplotlib canvas
        self.figure = Figure(figsize=(4.8, 3.6), dpi=100)
        self.canvas = FigureCanvasQTAgg(self.figure)
        keep_layout(self.canvas)
        self.canvas.setMinimumHeight(250)
        self.ax = self.figure.add_subplot(111)
        self.ax2 = None
        self.canvas.mpl_connect("button_press_event", self._on_click)
        self.canvas.mpl_connect("motion_notify_event", self._on_hover)
        root.addWidget(self.canvas, 1)

        # Interactive hint / hover readout
        self.lbl_hint = QLabel("")
        self.lbl_hint.setStyleSheet("color: #475569; font-size: 11px;")
        self.lbl_hint.setWordWrap(True)
        root.addWidget(self.lbl_hint)

        # Export row
        exp_row = QHBoxLayout()
        self.btn_export_plot = QPushButton(tr("spec.export_plot"))
        self.btn_export_csv = QPushButton(tr("spec.export_csv"))
        self.btn_export_plot.clicked.connect(self._export_plot)
        self.btn_export_csv.clicked.connect(self._export_csv)
        exp_row.addWidget(self.btn_export_plot)
        exp_row.addWidget(self.btn_export_csv)
        root.addLayout(exp_row)
        self.stack.addWidget(page)

        from orcanvas.gui.panels.nmr import NmrPanel

        self.nmr = NmrPanel()
        self.nmr.status_message.connect(self.status_message.emit)
        self.stack.addWidget(self.nmr)

    # ------------------------------------------------------------------ public API
    def set_document(self, doc: Document | None) -> None:
        self._doc = doc
        self._vibrations = doc.vibrations if doc is not None else None
        self._excited_states = list(doc.excited_states) if doc is not None else []
        self._fill_states()
        self._fill_sources()

    def _fill_states(self) -> None:
        res = self._doc.result if self._doc is not None else None
        self._state_sets = dict(res.state_sets) if res is not None else {}
        self.combo_states.blockSignals(True)
        self.combo_states.clear()
        for key in self._state_sets:
            kind, _, soc = key.partition("+")
            text = tr("spec.states.soc" if soc else "spec.states.plain")
            self.combo_states.addItem(tr("spec.states.named", kind=kind, soc=text) if kind else text, key)
        if self._state_sets:
            k = self.combo_states.findData(res.states_kind)
            self.combo_states.setCurrentIndex(max(k, 0))
            self._excited_states = list(self._state_sets[self.combo_states.currentData()])
        self.combo_states.blockSignals(False)

    def _on_states_changed(self, _index: int) -> None:
        self._excited_states = list(self._state_sets.get(self.combo_states.currentData(), []))
        keep = self._current_source
        self._fill_sources()                       # a CD spectrum may exist for one set only
        self.set_source(keep if self.combo_source.findData(keep) >= 0 else "uvvis")

    def _fill_sources(self) -> None:
        doc = self._doc
        self.combo_source.blockSignals(True)
        self.combo_source.clear()
        vib = self._vibrations
        if vib is not None:
            self.combo_source.addItem(tr("spec.type.ir"), "ir")
            if _has_values(vib.raman_activity):
                self.combo_source.addItem(tr("spec.type.raman"), "raman")
            if _has_values(vib.vcd, nonzero=True):
                self.combo_source.addItem(tr("spec.type.vcd"), "vcd")
        if self._excited_states:
            self.combo_source.addItem(tr("spec.type.uvvis"), "uvvis")
            if _has_values([st.rotatory_strength for st in self._excited_states
                            if st.rotatory_strength is not None], nonzero=True):
                self.combo_source.addItem(tr("spec.type.ecd"), "ecd")
        res = doc.result if doc is not None else None
        if res is not None and (res.nmr_shieldings or res.nmr_couplings):
            self.combo_source.addItem(tr("spec.type.nmr"), "nmr")
            self.nmr.set_data(res.nmr_shieldings, res.nmr_couplings,
                              list(doc.molecule.symbols) if doc.molecule is not None else [])
        self.combo_source.blockSignals(False)

        if self.combo_source.count() > 0:
            self.combo_source.setCurrentIndex(0)
            self._apply_source_defaults(str(self.combo_source.currentData()))
        else:
            self.states_row.setVisible(False)
            self._replot()

    def set_source(self, source: str) -> None:
        for i in range(self.combo_source.count()):
            if self.combo_source.itemData(i) == source:
                self.combo_source.setCurrentIndex(i)
                return

    # ------------------------------------------------------------------ source & range defaults
    def _on_source_changed(self, _index: int) -> None:
        src = self.combo_source.currentData()
        if src:
            self._apply_source_defaults(str(src))

    def _apply_source_defaults(self, source: str) -> None:
        self._current_source = source
        self.stack.setCurrentIndex(1 if source == "nmr" else 0)
        # shown when there is a choice, or when the one set needs a name (CASSCF, SOC)
        self.states_row.setVisible(source in ELEC_SOURCES and any(self._state_sets))
        if source == "nmr":
            return
        is_ir = source in VIB_SOURCES
        self.combo_raman.setVisible(source == "raman")
        self.spin_laser.setVisible(source == "raman" and self.combo_raman.currentData() == "intensity")
        self.combo_gauge.setVisible(source == "ecd")

        self.spin_fwhm.blockSignals(True)
        self.spin_xmin.blockSignals(True)
        self.spin_xmax.blockSignals(True)
        self.combo_shape.blockSignals(True)
        self.combo_xunit.blockSignals(True)

        self.spin_scale.setVisible(is_ir)
        self.combo_xunit.setVisible(not is_ir)

        if is_ir:
            self.lbl_fwhm.setText(tr("spec.fwhm_ir"))
            self.lbl_param2.setText(tr("spec.scale"))
            self.combo_shape.setCurrentIndex(0)  # Lorentzian
            self.spin_fwhm.setRange(1.0, 200.0)
            self.spin_fwhm.setSingleStep(1.0)
            self.spin_fwhm.setDecimals(1)
            self.spin_fwhm.setValue(8.0 if source == "vcd" else 15.0)
            self.spin_xmin.setDecimals(0)
            self.spin_xmax.setDecimals(0)
            self.spin_xmin.setValue(0.0)
            self.spin_xmax.setValue(2000.0 if source == "vcd" else 4000.0)
            self.lbl_hint.setText(tr("spec.ir_hint"))
        else:
            self.lbl_fwhm.setText(tr("spec.fwhm_uv"))
            self.lbl_param2.setText(tr("spec.xunit"))
            self.combo_shape.setCurrentIndex(1)  # Gaussian
            self.spin_fwhm.setRange(0.05, 5.0)
            self.spin_fwhm.setSingleStep(0.05)
            self.spin_fwhm.setDecimals(2)
            self.spin_fwhm.setValue(0.40)
            self.combo_xunit.setCurrentIndex(0)  # nm
            self._set_uv_default_range("nm")
            self.lbl_hint.setText(tr("spec.ecd_hint" if source == "ecd" else "spec.uv_hint"))

        self.spin_fwhm.blockSignals(False)
        self.spin_xmin.blockSignals(False)
        self.spin_xmax.blockSignals(False)
        self.combo_shape.blockSignals(False)
        self.combo_xunit.blockSignals(False)
        self._replot()

    def _set_uv_default_range(self, axis: str) -> None:
        energies = np.array([s.energy_ev for s in self._excited_states if s.energy_ev > 0], dtype=np.float64)
        fwhm_ev = self.spin_fwhm.value()
        if axis == "nm":
            self.spin_xmin.setDecimals(1)
            self.spin_xmax.setDecimals(1)
            if energies.size > 0:
                lams = ev_to_nm(energies)
                lo = max(50.0, float(np.min(lams)) - 50.0)
                hi = float(np.max(lams)) + 80.0
            else:
                lo, hi = 150.0, 600.0
        elif axis == "eV":
            self.spin_xmin.setDecimals(2)
            self.spin_xmax.setDecimals(2)
            if energies.size > 0:
                lo = max(0.2, float(np.min(energies)) - 3.0 * fwhm_ev)
                hi = float(np.max(energies)) + 3.0 * fwhm_ev
            else:
                lo, hi = 1.0, 12.0
        else:
            self.spin_xmin.setDecimals(0)
            self.spin_xmax.setDecimals(0)
            if energies.size > 0:
                vals = ev_to_cm1(energies)
                pad = 3.0 * ev_to_cm1(fwhm_ev)
                lo = max(1000.0, float(np.min(vals)) - pad)
                hi = float(np.max(vals)) + pad
            else:
                lo, hi = 10000.0, 100000.0

        self.spin_xmin.setValue(lo)
        self.spin_xmax.setValue(hi)

    def _on_raman_mode(self, _index: int) -> None:
        self.spin_laser.setVisible(self._current_source == "raman"
                                   and self.combo_raman.currentData() == "intensity")
        self._replot()

    def _on_uv_unit_changed(self, _index: int) -> None:
        if self._current_source not in ELEC_SOURCES:
            return
        axis = str(self.combo_xunit.currentData() or "nm")
        self.spin_xmin.blockSignals(True)
        self.spin_xmax.blockSignals(True)
        self._set_uv_default_range(axis)
        self.spin_xmin.blockSignals(False)
        self.spin_xmax.blockSignals(False)
        self._replot()

    # ------------------------------------------------------------------ plotting
    def _replot(self) -> None:
        """Draw now, or when the page is next shown: drawing takes a good part of a second, and opening
        a file must not wait for a page that nobody looks at."""
        if self.isVisible():
            self._draw_now()
        else:
            self._stale = True

    def ensure_drawn(self) -> None:
        """The figure and the data behind it are up to date after this, also on a hidden page."""
        if self._stale:
            self._draw_now()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.ensure_drawn()

    def _draw_now(self) -> None:
        self._stale = False
        self.figure.clear()
        self.ax = self.figure.add_subplot(111)
        self.ax2 = None
        self._hover_annot = None
        self._last_x = np.array([], dtype=np.float64)
        self._last_y = np.array([], dtype=np.float64)
        self._last_stick_x = np.array([], dtype=np.float64)
        self._last_stick_y = np.array([], dtype=np.float64)
        self._last_stick_meta = []

        if self.combo_source.count() == 0:
            self.ax.set_xticks([])
            self.ax.set_yticks([])
            self.canvas.draw_idle()
            return

        if self._current_source in VIB_SOURCES:
            self._plot_vib(self._current_source)
        elif self._current_source in ELEC_SOURCES:
            self._plot_elec(self._current_source)

    def _vib_values(self, source: str) -> np.ndarray:
        """Per-mode stick heights for a vibrational source."""
        vib = self._vibrations
        n = len(vib.frequencies)
        if source == "raman":
            act = vib.raman_activity if vib.raman_activity is not None else np.full(n, np.nan)
            if self.combo_raman.currentData() == "intensity":
                return raman_intensities(np.asarray(vib.frequencies) * self.spin_scale.value(), act,
                                         laser_nm=self.spin_laser.value())
            return np.asarray(act, dtype=np.float64)
        if source == "vcd":
            return np.asarray(vib.vcd if vib.vcd is not None else np.full(n, np.nan), dtype=np.float64)
        return np.asarray(vib.ir_intensity, dtype=np.float64)

    def _vib_labels(self, source: str, norm: bool) -> tuple[str, str]:
        if source == "raman":
            inten = self.combo_raman.currentData() == "intensity"
            if norm:
                return tr("spec.raman_ylabel_norm"), tr("spec.raman_stick_label")
            return (tr("spec.raman_ylabel_int" if inten else "spec.raman_ylabel"),
                    tr("spec.raman_stick_int" if inten else "spec.raman_stick_label"))
        if source == "vcd":
            return tr("spec.cd_ylabel_norm" if norm else "spec.cd_ylabel"), tr("spec.vcd_stick_label")
        return tr("spec.ir_ylabel_norm" if norm else "spec.ir_ylabel"), tr("spec.ir_stick_label")

    def _plot_vib(self, source: str) -> None:
        show_sticks = self.chk_sticks.isChecked()
        style_publication_axes(self.ax, keep_right_spine=show_sticks)
        if self._vibrations is None:
            self.canvas.draw_idle()
            return
        signed = source in SIGNED_SOURCES
        line_c, fill_c, stick_c, axis_c = _STYLE[source]

        xmin = min(self.spin_xmin.value(), self.spin_xmax.value())
        xmax = max(self.spin_xmin.value(), self.spin_xmax.value())
        if xmax <= xmin:
            xmax = xmin + 100.0

        fwhm = max(0.5, self.spin_fwhm.value())
        scale = self.spin_scale.value()
        shape = str(self.combo_shape.currentData() or "lorentzian")
        freqs = np.asarray(self._vibrations.frequencies, dtype=np.float64)
        values = self._vib_values(source)
        build = build_vcd_spectrum if source == "vcd" else build_ir_spectrum
        x, y = build(freqs, values, fwhm=fwhm, shape=shape,  # type: ignore[arg-type]
                     scale=scale, xmin=xmin, xmax=xmax, npoints=2501)

        norm = self.chk_norm.isChecked()
        y_plot = y.copy()
        peak_y = float(np.max(np.abs(y_plot))) if y_plot.size > 0 else 0.0
        if norm and peak_y > 0.0:
            y_plot = y_plot / peak_y

        self.ax.plot(x, y_plot, color=line_c, linewidth=1.7, zorder=3)
        self.ax.fill_between(x, 0.0, y_plot, color=fill_c, alpha=0.12, zorder=2)
        if signed:
            self.ax.axhline(0.0, color="#94a3b8", linewidth=0.8, zorder=1)

        sx_list: list[float] = []
        sy_list: list[float] = []
        meta_list: list[dict] = []
        for idx, (f, val) in enumerate(zip(freqs, values)):
            if np.isfinite(f) and np.isfinite(val) and f > 1e-2:
                sx_list.append(float(f) * scale)
                sy_list.append(float(val))
                meta_list.append({"mode": idx, "freq": float(f), "val": float(val)})
        sx = np.asarray(sx_list, dtype=np.float64)
        sy = np.asarray(sy_list, dtype=np.float64)
        self._last_x, self._last_y = x, y_plot
        self._last_stick_x, self._last_stick_y, self._last_stick_meta = sx, sy, meta_list

        ylabel, stick_label = self._vib_labels(source, norm)
        if show_sticks and sx.size > 0:
            self._draw_sticks(sx, sy, stick_c, axis_c, stick_label, signed, dots=False)

        self.ax.set_xlim(xmax, xmin)  # wavenumber axis runs high → low
        self._set_ylim(y_plot, signed, 1.12)
        self.ax.set_xlabel(tr("spec.ir_xlabel"), fontsize=9.5, color="#0f172a")
        self.ax.set_ylabel(ylabel, fontsize=9.5, color="#0f172a")
        self.figure.tight_layout(pad=1.1)
        self.canvas.draw_idle()

    def _draw_sticks(self, sx, sy, color, axis_color, label, signed, *, dots) -> None:
        self.ax2 = self.ax.twinx()
        self.ax2.spines["top"].set_visible(False)
        self.ax2.spines["right"].set_color(axis_color)
        self.ax2.spines["right"].set_linewidth(1.0)
        self.ax2.vlines(sx, 0.0, sy, color=color, linewidth=1.25, alpha=0.8, zorder=4)
        if dots:
            self.ax2.scatter(sx, sy, color=color, s=16, zorder=5)
        top = float(np.max(np.abs(sy))) if sy.size else 0.0
        top = top if top > 0 else 1.0
        self.ax2.set_ylim(-top * 1.18 if signed else 0.0, top * 1.18)
        self.ax2.set_ylabel(label, fontsize=9.0, color=axis_color)
        self.ax2.tick_params(axis="y", colors=axis_color, labelsize=8.5)

    def _set_ylim(self, y_plot: np.ndarray, signed: bool, pad: float) -> None:
        top = float(np.max(np.abs(y_plot))) if y_plot.size else 0.0
        top = top * pad if top > 0 else 1.0
        self.ax.set_ylim(-top if signed else 0.0, top)

    def _rotatory(self, st: ExcitedState) -> float:
        r = st.rotatory_velocity if self.combo_gauge.currentData() == "velocity" else st.rotatory_strength
        return float(r) if r is not None else float("nan")

    def _plot_elec(self, source: str) -> None:
        show_sticks = self.chk_sticks.isChecked()
        style_publication_axes(self.ax, keep_right_spine=show_sticks)
        if not self._excited_states:
            self.canvas.draw_idle()
            return
        signed = source in SIGNED_SOURCES
        line_c, fill_c, stick_c, axis_c = _STYLE[source]

        axis = str(self.combo_xunit.currentData() or "nm")
        xmin = min(self.spin_xmin.value(), self.spin_xmax.value())
        xmax = max(self.spin_xmin.value(), self.spin_xmax.value())
        if axis == "nm":
            xmin = max(10.0, xmin)
        if xmax <= xmin:
            xmax = xmin + 10.0

        fwhm_ev = max(0.02, self.spin_fwhm.value())
        shape = str(self.combo_shape.currentData() or "gaussian")
        energies = np.array([s.energy_ev for s in self._excited_states], dtype=np.float64)
        if signed:
            heights = np.array([self._rotatory(s) for s in self._excited_states], dtype=np.float64)
            build = build_ecd_spectrum
        else:
            heights = np.array([s.fosc for s in self._excited_states], dtype=np.float64)
            build = build_uvvis_spectrum
        x, y = build(energies, heights, fwhm_ev=fwhm_ev, shape=shape,  # type: ignore[arg-type]
                     axis=axis, xmin=xmin, xmax=xmax, npoints=2001)  # type: ignore[arg-type]

        norm = self.chk_norm.isChecked()
        y_plot = y.copy()
        peak_y = float(np.max(np.abs(y_plot))) if y_plot.size > 0 else 0.0
        if norm and peak_y > 0.0:
            y_plot = y_plot / peak_y

        self.ax.plot(x, y_plot, color=line_c, linewidth=1.8, zorder=3)
        self.ax.fill_between(x, 0.0, y_plot, color=fill_c, alpha=0.12, zorder=2)
        if signed:
            self.ax.axhline(0.0, color="#94a3b8", linewidth=0.8, zorder=1)

        sx_list: list[float] = []
        sy_list: list[float] = []
        meta_list: list[dict] = []
        for idx, (st, h) in enumerate(zip(self._excited_states, heights), start=1):
            if st.energy_ev <= 0.0 or not np.isfinite(h):
                continue
            if axis == "nm":
                x_pos = st.wavelength_nm if st.wavelength_nm > 0 else float(ev_to_nm(st.energy_ev))
            elif axis == "eV":
                x_pos = st.energy_ev
            else:
                x_pos = float(ev_to_cm1(st.energy_ev))
            sx_list.append(x_pos)
            sy_list.append(float(h))
            meta_list.append({"state": idx, "label": st.label, "ev": st.energy_ev,
                              "nm": st.wavelength_nm, "fosc": st.fosc, "r": float(h)})
        sx = np.asarray(sx_list, dtype=np.float64)
        sy = np.asarray(sy_list, dtype=np.float64)
        self._last_x, self._last_y = x, y_plot
        self._last_stick_x, self._last_stick_y, self._last_stick_meta = sx, sy, meta_list

        if show_sticks and sx.size > 0:
            label = tr("spec.ecd_stick_label") if signed else tr("spec.uv_fosc_ylabel")
            self._draw_sticks(sx, sy, stick_c, axis_c, label, signed, dots=True)

        self.ax.set_xlim(xmin, xmax)
        self._set_ylim(y_plot, signed, 1.15)
        xlabel_key = {
            "nm": "spec.uv_xlabel_nm",
            "eV": "spec.uv_xlabel_ev",
            "cm-1": "spec.uv_xlabel_cm1",
        }.get(axis, "spec.uv_xlabel_nm")
        self.ax.set_xlabel(tr(xlabel_key), fontsize=9.5, color="#0f172a")
        if signed:
            ylabel = tr("spec.cd_ylabel_norm" if norm else "spec.cd_ylabel")
        else:
            ylabel = tr("spec.uv_ylabel_norm" if norm else "spec.uv_ylabel")
        self.ax.set_ylabel(ylabel, fontsize=9.5, color="#0f172a")

        annot_ax = self.ax2 if self.ax2 is not None else self.ax
        self._hover_annot = annot_ax.annotate(
            "",
            xy=(0, 0),
            xytext=(10, 12),
            textcoords="offset points",
            bbox=dict(boxstyle="round,pad=0.35", fc="#fffbeb", ec="#d97706", alpha=0.95),
            fontsize=8.5,
            color="#0f172a",
        )
        self._hover_annot.set_visible(False)
        self.figure.tight_layout(pad=1.1)
        self.canvas.draw_idle()

    # ------------------------------------------------------------------ interactive events
    def _nearest_stick(self, xdata: float) -> int | None:
        if self._last_stick_x.size == 0:
            return None
        xlim = self.ax.get_xlim()
        span = abs(xlim[1] - xlim[0])
        if span <= 0.0:
            return None
        tol = 0.03 * span
        dists = np.abs(self._last_stick_x - xdata)
        idx = int(np.argmin(dists))
        if dists[idx] <= tol:
            return idx
        return None

    def _on_click(self, event) -> None:
        if self._current_source not in VIB_SOURCES or event.xdata is None:
            return
        if event.inaxes not in (self.ax, self.ax2):
            return
        idx = self._nearest_stick(float(event.xdata))
        if idx is not None and idx < len(self._last_stick_meta):
            mode_idx = int(self._last_stick_meta[idx]["mode"])
            self.ir_mode_selected.emit(mode_idx)

    def _on_hover(self, event) -> None:
        if self._current_source not in ELEC_SOURCES or self._hover_annot is None:
            return
        ecd = self._current_source == "ecd"
        hint = tr("spec.ecd_hint" if ecd else "spec.uv_hint")
        if event.inaxes not in (self.ax, self.ax2) or event.xdata is None:
            if self._hover_annot.get_visible():
                self._hover_annot.set_visible(False)
                self.lbl_hint.setText(hint)
                self.canvas.draw_idle()
            return

        idx = self._nearest_stick(float(event.xdata))
        if idx is None or idx >= len(self._last_stick_meta):
            if self._hover_annot.get_visible():
                self._hover_annot.set_visible(False)
                self.lbl_hint.setText(hint)
                self.canvas.draw_idle()
            return

        meta = self._last_stick_meta[idx]
        if ecd:
            msg = tr("spec.ecd_hover", idx=meta["state"], ev=meta["ev"], nm=meta["nm"], r=meta["r"])
        else:
            msg = tr("spec.uv_hover", idx=meta["state"], ev=meta["ev"], nm=meta["nm"], fosc=meta["fosc"])
        self.lbl_hint.setText(msg)
        y_anchor = self._last_stick_y[idx] if self.ax2 is not None else 0.0
        self._hover_annot.xy = (self._last_stick_x[idx], y_anchor)
        self._hover_annot.set_text(msg)
        self._hover_annot.set_visible(True)
        self.canvas.draw_idle()

    # ------------------------------------------------------------------ exports
    def _export_plot(self) -> None:
        self.ensure_drawn()
        path, chosen = QFileDialog.getSaveFileName(
            self, tr("dialog.export_plot_title"), "", tr("dialog.export_plot_filter")
        )
        if not path:
            return
        try:
            export_figure(self.figure, path, chosen or "")
            self.status_message.emit(tr("app.exported_file", filename=Path(path).name))
        except Exception as exc:
            QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=path, error=exc))

    def _export_csv(self) -> None:
        self.ensure_drawn()
        if self._last_x.size == 0:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, tr("dialog.export_csv_title"), "", tr("dialog.export_csv_filter")
        )
        if not path:
            return
        try:
            self.write_csv(path)
            self.status_message.emit(tr("app.exported_file", filename=Path(path).name))
        except Exception as exc:
            QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=path, error=exc))

    def write_csv(self, path: str | Path) -> None:
        """Write broadened curve and discrete sticks as two clearly separated CSV sections."""
        self.ensure_drawn()
        with open(path, "w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            src = self._current_source
            if src in VIB_SOURCES:
                name = {"ir": "IR", "raman": "Raman", "vcd": "VCD"}[src]
                col = {"ir": "ir_intensity_km_mol", "vcd": "rotatory_strength_1e-44_esu2cm2",
                       "raman": ("raman_intensity_rel" if self.combo_raman.currentData() == "intensity"
                                 else "raman_activity_A4_amu")}[src]
                writer.writerow([f"# Curve ({name})"])
                writer.writerow(["wavenumber_cm-1", "delta_epsilon_L_mol-1_cm-1" if src == "vcd" else "intensity"])
                for xv, yv in zip(self._last_x, self._last_y):
                    writer.writerow([f"{xv:.4f}", f"{yv:.6e}"])
                writer.writerow([])
                writer.writerow([f"# Sticks ({name})"])
                writer.writerow(["mode_index", "scaled_wavenumber_cm-1", col])
                for xv, yv, meta in zip(self._last_stick_x, self._last_stick_y, self._last_stick_meta):
                    writer.writerow([meta["mode"], f"{xv:.4f}", f"{yv:.6f}"])
            else:
                axis = str(self.combo_xunit.currentData() or "nm")
                ecd = src == "ecd"
                name = "ECD" if ecd else "UV-Vis"
                if any(self._state_sets):
                    kind, _, soc = str(self.combo_states.currentData() or "").partition("+")
                    name += f", {kind}" if kind else ""
                    name += ", with spin-orbit coupling" if soc else ", without spin-orbit coupling"
                writer.writerow([f"# Curve ({name}, x={axis})"])
                writer.writerow([f"x_{axis}", "delta_epsilon_L_mol-1_cm-1" if ecd else "epsilon_L_mol-1_cm-1"])
                for xv, yv in zip(self._last_x, self._last_y):
                    writer.writerow([f"{xv:.6f}", f"{yv:.6e}"])
                writer.writerow([])
                writer.writerow([f"# Sticks ({name})"])
                if ecd:
                    gauge = str(self.combo_gauge.currentData() or "length")
                    writer.writerow(["state", "energy_eV", "wavelength_nm", f"R_{gauge}_1e-40_cgs"])
                else:
                    writer.writerow(["state", "energy_eV", "wavelength_nm", "fosc"])
                for meta in self._last_stick_meta:
                    writer.writerow([
                        meta["state"],
                        f"{meta['ev']:.6f}",
                        f"{meta['nm']:.3f}",
                        f"{meta['r']:.5f}" if ecd else f"{meta['fosc']:.8f}",
                    ])
