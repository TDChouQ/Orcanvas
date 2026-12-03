"""Controls for the ESP colour bar: visibility, range, unit, colour map, ticks, title, export."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QWidget,
)

from orcanvas.gui.colorbar import COLORMAPS, UNITS, ColorbarSpec, save_colorbar
from orcanvas.gui.i18n import tr


class ColorbarControls(QGroupBox):
    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(tr("cbar.group"), parent)
        self._values_kcal: np.ndarray | None = None
        self._busy = False
        form = QFormLayout(self)

        self.chk_show = QCheckBox(tr("cbar.show"))
        self.chk_show.setChecked(True)
        form.addRow("", self.chk_show)

        rng = QHBoxLayout()
        self.spin_min = self._spin()
        self.spin_max = self._spin()
        self.chk_sym = QCheckBox(tr("cbar.symmetric"))
        self.chk_sym.setChecked(True)
        self.btn_auto = QPushButton(tr("cbar.auto"))
        self.btn_auto.setToolTip(tr("cbar.auto_tip"))
        for w in (self.spin_min, self.spin_max, self.chk_sym, self.btn_auto):
            rng.addWidget(w)
        form.addRow(tr("cbar.range"), rng)

        self.combo_unit = QComboBox()
        for key, (label, _f) in UNITS.items():
            self.combo_unit.addItem(label, key)
        self.combo_cmap = QComboBox()
        for key, _name in COLORMAPS:
            self.combo_cmap.addItem(tr(f"cbar.cmap.{key}"), key)
        um = QHBoxLayout()
        um.addWidget(self.combo_unit)
        um.addWidget(self.combo_cmap, 1)
        form.addRow(tr("cbar.unit_cmap"), um)

        tk = QHBoxLayout()
        self.spin_ticks = QSpinBox()
        self.spin_ticks.setRange(2, 11)
        self.spin_ticks.setValue(5)
        self.spin_ticks.setPrefix(tr("cbar.ticks_prefix"))
        self.spin_dec = QSpinBox()
        self.spin_dec.setRange(0, 4)
        self.spin_dec.setValue(0)
        self.spin_dec.setPrefix(tr("cbar.decimals_prefix"))
        tk.addWidget(self.spin_ticks)
        tk.addWidget(self.spin_dec)
        form.addRow(tr("cbar.ticks"), tk)

        tt = QHBoxLayout()
        self.edit_title = QLineEdit("ESP")
        self.combo_orient = QComboBox()
        self.combo_orient.addItem(tr("cbar.vertical"), "vertical")
        self.combo_orient.addItem(tr("cbar.horizontal"), "horizontal")
        self.combo_orient.setToolTip(tr("cbar.orient_tip"))
        tt.addWidget(self.edit_title, 1)
        tt.addWidget(self.combo_orient)
        form.addRow(tr("cbar.title"), tt)

        ex = QHBoxLayout()
        self.spin_len = QDoubleSpinBox()
        self.spin_len.setRange(2.0, 30.0)
        self.spin_len.setValue(6.0)
        self.spin_len.setSuffix(" cm")
        self.btn_export = QPushButton(tr("cbar.export"))
        self.btn_export.clicked.connect(self.export_dialog)
        ex.addWidget(self.spin_len)
        ex.addWidget(self.btn_export, 1)
        form.addRow(tr("cbar.export_len"), ex)

        self.chk_show.toggled.connect(self._emit)
        self.spin_min.valueChanged.connect(lambda v: self._range_edited("min"))
        self.spin_max.valueChanged.connect(lambda v: self._range_edited("max"))
        self.chk_sym.toggled.connect(lambda on: self._range_edited("max"))
        self.btn_auto.clicked.connect(self.auto_range)
        self.combo_unit.currentIndexChanged.connect(self._unit_changed)
        for w in (self.combo_cmap, self.combo_orient):
            w.currentIndexChanged.connect(self._emit)
        for w in (self.spin_ticks, self.spin_dec):
            w.valueChanged.connect(self._emit)
        self.edit_title.editingFinished.connect(self._emit)
        self._prev_unit = "kcal"

    @staticmethod
    def _spin() -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(-1.0e6, 1.0e6)
        s.setDecimals(3)
        s.setKeyboardTracking(False)
        return s

    # ------------------------------------------------------------------ API
    def set_values(self, values_kcal: np.ndarray) -> None:
        """New data on the surface (kcal/mol); the range is set automatically."""
        self._values_kcal = np.asarray(values_kcal, dtype=float)
        self.auto_range()

    def spec(self) -> ColorbarSpec:
        return ColorbarSpec(cmap_key=str(self.combo_cmap.currentData()), vmin=self.spin_min.value(),
                            vmax=self.spin_max.value(), unit=str(self.combo_unit.currentData()),
                            title=self.edit_title.text(), n_ticks=self.spin_ticks.value(),
                            decimals=self.spin_dec.value(), orientation=str(self.combo_orient.currentData()),
                            show=self.chk_show.isChecked())

    def auto_range(self) -> None:
        if self._values_kcal is None or self._values_kcal.size == 0:
            return
        v = self._values_kcal * self.spec().factor
        if self.chk_sym.isChecked():
            r = float(np.percentile(np.abs(v), 98))
            r = _nice(r)
            self._set_range(-r, r)
        else:
            self._set_range(_nice_floor(float(np.percentile(v, 1))), _nice(float(np.percentile(v, 99))))
        self._emit()

    def export_dialog(self) -> None:
        path, chosen = QFileDialog.getSaveFileName(self, tr("cbar.export"), "colorbar.png", tr("cbar.export_filter"))
        if not path:
            return
        transparent = "透明" in chosen or "transparent" in chosen.lower()
        flt = chosen.lower()
        from pathlib import Path

        p = Path(path)
        if p.suffix.lower() not in (".png", ".tif", ".tiff", ".svg"):
            p = p.with_suffix(".svg" if "svg" in flt else ".tif" if "tif" in flt else ".png")
        try:
            save_colorbar(p, self.spec(), length_cm=self.spin_len.value(), transparent=transparent)
        except Exception as exc:
            QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=str(p), error=exc))

    # ------------------------------------------------------------------ internals
    def _set_range(self, lo: float, hi: float) -> None:
        self._busy = True
        self.spin_min.setValue(lo)
        self.spin_max.setValue(hi)
        self._busy = False

    def _range_edited(self, which: str) -> None:
        if self._busy:
            return
        if self.chk_sym.isChecked():
            self._busy = True
            if which == "min":
                self.spin_max.setValue(abs(self.spin_min.value()))
                self.spin_min.setValue(-abs(self.spin_min.value()))
            else:
                self.spin_min.setValue(-abs(self.spin_max.value()))
                self.spin_max.setValue(abs(self.spin_max.value()))
            self._busy = False
        self._emit()

    def _unit_changed(self) -> None:
        new = str(self.combo_unit.currentData())
        f = UNITS[new][1] / UNITS[self._prev_unit][1]
        self._prev_unit = new
        lo, hi = self.spin_min.value() * f, self.spin_max.value() * f
        if self.chk_sym.isChecked():
            r = _nice(max(abs(lo), abs(hi)) * 0.999)  # tidy tick values in the new unit
            lo, hi = -r, r
        self._set_range(lo, hi)
        if new == "au":
            self.spin_dec.setValue(max(self.spin_dec.value(), 3))
        elif new == "ev":
            self.spin_dec.setValue(max(self.spin_dec.value(), 2))
        self._emit()

    def _emit(self, *_a) -> None:
        if not self._busy:
            self.changed.emit()


def _nice(x: float) -> float:
    """Round up to a tidy number: 1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8 × 10^k (positive)."""
    if x <= 0:
        return 1.0
    k = np.floor(np.log10(x))
    for m in (1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0):
        if m * 10 ** k >= x - 1e-12:
            return float(m * 10 ** k)
    return float(10 ** (k + 1))


def _nice_floor(x: float) -> float:
    return -_nice(-x) if x < 0 else (0.0 if x < 1e-12 else float(x))
