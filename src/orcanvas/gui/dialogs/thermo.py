"""Tools → Thermochemistry: recompute ZPE, H, S and G under other conditions than ORCA used."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from orcanvas.analysis import thermo
from orcanvas.gui.i18n import tr

UNITS = {"kcal/mol": 627.509474, "kJ/mol": 2625.499639}
ROWS = ("e_el", "zpe", "e_vib", "e_rot", "e_trans", "u", "kt", "h", "ts_el", "ts_vib", "ts_rot", "ts_trans",
        "ts", "conc", "g", "h_corr", "g_corr")
#: rows whose ORCA value is printed (or follows from what is printed)
ORCA_ROWS = ("e_el", "zpe", "e_vib", "e_rot", "e_trans", "kt", "ts_el", "ts_vib", "ts_rot", "ts_trans")


@dataclass
class ThermoSource:
    name: str
    frequencies: np.ndarray
    symbols: list[str]
    coords: np.ndarray
    e_el: float = 0.0
    multiplicity: int = 1
    symmetry_number: int = 1
    point_group: str = "?"
    orca: dict[str, float] = field(default_factory=dict)
    orca_t: float | None = None
    orca_p: float | None = None
    hess_only: bool = False
    #: amu per atom as ORCA used them (isotopes); None: the elements' standard masses
    masses: np.ndarray | None = None


def source_from_document(doc) -> ThermoSource | None:
    """What the dialog needs from an open document (an output with frequencies or a .hess)."""
    if doc is None:
        return None
    res = getattr(doc, "result", None)
    vib = getattr(doc, "vibrations", None) or (res.vibrations if res is not None else None)
    if vib is None or vib.frequencies is None:
        return None
    if res is not None and res.geometries:
        mol = res.geometries[-1]
    else:
        mol = doc.molecule
    if mol is None:
        return None
    name = Path(doc.path).name if getattr(doc, "path", None) else "?"
    masses = getattr(vib, "masses", None)
    if masses is None and res is not None and res.masses:
        masses = np.asarray(res.masses, float)
    if masses is not None and len(masses) != len(mol.symbols):
        masses = None
    if res is not None and (res.thermo_terms.get("e_el") is not None or res.final_energy is not None):
        orca = thermo.orca_terms(res)
        orca_full = dict(orca)
        if all(k in orca for k in ORCA_ROWS):
            u = orca["e_el"] + sum(orca[k] for k in ("zpe", "e_vib", "e_rot", "e_trans"))
            ts = sum(orca[k] for k in ("ts_el", "ts_vib", "ts_rot", "ts_trans"))
            h = res.enthalpy if res.enthalpy is not None else u + orca["kt"]
            g = res.gibbs_energy if res.gibbs_energy is not None else h - ts
            orca_full.update(u=u, h=h, ts=ts, conc=0.0, g=g, h_corr=h - orca["e_el"], g_corr=g - orca["e_el"])
        e_el = res.thermo_terms.get("e_el", res.final_energy)
        return ThermoSource(name, np.asarray(vib.frequencies, float), list(mol.symbols), np.asarray(mol.coords),
                            e_el=float(e_el), multiplicity=int(res.multiplicity or mol.multiplicity or 1),
                            symmetry_number=int(res.symmetry_number or 1), point_group=res.point_group or "?",
                            orca=orca_full, orca_t=res.temperature_k, orca_p=res.pressure_atm, masses=masses)
    return ThermoSource(name, np.asarray(vib.frequencies, float), list(mol.symbols), np.asarray(mol.coords),
                        multiplicity=int(getattr(mol, "multiplicity", 1) or 1), hess_only=True, masses=masses)


def _dspin(lo, hi, dec, val, suffix) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setValue(val)
    s.setSuffix(suffix)
    s.setKeyboardTracking(False)
    return s


def describe(o: thermo.ThermoOptions | None) -> str:
    """One line for a label or a CSV cell; None: ORCA's own values."""
    if o is None:
        return tr("thermo.desc.orca")
    parts = [f"{o.temperature:g} K", f"{o.pressure:g} atm"]
    if o.scale != 1.0:
        parts.append(tr("thermo.desc.scale", s=f"{o.scale:g}"))
    parts.append("S: " + ("qRRHO" if o.qrrho_entropy else "RRHO"))
    if o.qrrho_enthalpy:
        parts.append("E: qRRHO")
    if o.omega0 != 100.0 and (o.qrrho_entropy or o.qrrho_enthalpy):
        parts.append(f"ω0 {o.omega0:g} cm⁻¹")
    if o.raise_low:
        parts.append(tr("thermo.desc.raise", v=f"{o.raise_low:g}"))
    if o.concentration:
        parts.append(f"{o.concentration:g} mol/L")
    return ", ".join(parts)


class ThermoOptionsForm(QWidget):
    """Conditions and treatment of a thermochemistry recalculation (shared by the thermochemistry
    window and the energy table)."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None, *, extra_left=(), extra_right=()) -> None:
        super().__init__(parent)
        self.spin_t = _dspin(1.0, 5000.0, 2, 298.15, " K")
        self.spin_p = _dspin(1e-4, 1e4, 4, 1.0, " atm")
        self.spin_scale = _dspin(0.5, 1.5, 4, 1.0, "")
        self.spin_scale.setSingleStep(0.001)
        self.spin_scale.setToolTip(tr("thermo.scale_tip"))
        self.combo_s = QComboBox()
        self.combo_s.addItem(tr("thermo.svib.qrrho"), True)
        self.combo_s.addItem(tr("thermo.svib.rrho"), False)
        self.combo_e = QComboBox()
        self.combo_e.addItem(tr("thermo.evib.rrho"), False)
        self.combo_e.addItem(tr("thermo.evib.qrrho"), True)
        self.spin_w0 = _dspin(1.0, 1000.0, 1, 100.0, " cm⁻¹")
        raise_box = QWidget()
        raise_row = QHBoxLayout(raise_box)
        raise_row.setContentsMargins(0, 0, 0, 0)
        self.chk_raise = QCheckBox()
        self.chk_raise.setToolTip(tr("thermo.raise_tip"))
        self.spin_raise = _dspin(1.0, 1000.0, 1, 100.0, " cm⁻¹")
        self.spin_raise.setEnabled(False)
        self.chk_raise.toggled.connect(self.spin_raise.setEnabled)
        raise_row.addWidget(self.chk_raise)
        raise_row.addWidget(self.spin_raise, 1)
        self.combo_state = QComboBox()
        self.combo_state.addItem(tr("thermo.state.gas"), None)
        self.combo_state.addItem(tr("thermo.state.molar"), 1.0)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        left = [("thermo.temp", self.spin_t), ("thermo.pressure", self.spin_p), ("thermo.scale", self.spin_scale),
                ("thermo.state", self.combo_state), *extra_left]
        right = [("thermo.svib", self.combo_s), ("thermo.evib", self.combo_e), ("thermo.omega0", self.spin_w0),
                 ("thermo.raise", raise_box), *extra_right]
        for col, items in ((0, left), (2, right)):
            for row, (key, w) in enumerate(items):
                grid.addWidget(QLabel(tr(key)), row, col)
                grid.addWidget(w, row, col + 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        grid.setColumnMinimumWidth(2, 90)
        for w in (self.spin_t, self.spin_p, self.spin_scale, self.spin_w0, self.spin_raise):
            w.valueChanged.connect(lambda _v: self.changed.emit())
        for w in (self.combo_s, self.combo_e, self.combo_state):
            w.currentIndexChanged.connect(lambda _i: self.changed.emit())
        self.chk_raise.toggled.connect(lambda _b: self.changed.emit())

    def options(self) -> thermo.ThermoOptions:
        return thermo.ThermoOptions(
            temperature=self.spin_t.value(), pressure=self.spin_p.value(), scale=self.spin_scale.value(),
            qrrho_entropy=bool(self.combo_s.currentData()), qrrho_enthalpy=bool(self.combo_e.currentData()),
            omega0=self.spin_w0.value(), raise_low=self.spin_raise.value() if self.chk_raise.isChecked() else None,
            concentration=self.combo_state.currentData())

    def set_options(self, o: thermo.ThermoOptions, *, emit: bool = True) -> None:
        widgets = (self.spin_t, self.spin_p, self.spin_scale, self.spin_w0, self.combo_s, self.combo_e,
                   self.combo_state, self.chk_raise, self.spin_raise)
        for w in widgets:
            w.blockSignals(True)
        self.spin_t.setValue(o.temperature)
        self.spin_p.setValue(o.pressure)
        self.spin_scale.setValue(o.scale)
        self.spin_w0.setValue(o.omega0)
        self.combo_s.setCurrentIndex(0 if o.qrrho_entropy else 1)
        self.combo_e.setCurrentIndex(1 if o.qrrho_enthalpy else 0)
        self.combo_state.setCurrentIndex(1 if o.concentration else 0)
        self.chk_raise.setChecked(bool(o.raise_low))
        self.spin_raise.setValue(o.raise_low or 100.0)
        self.spin_raise.setEnabled(bool(o.raise_low))
        for w in widgets:
            w.blockSignals(False)
        if emit:
            self.changed.emit()


class ThermoOptionsDialog(QDialog):
    """The energy table's "Thermochemistry…": the same options for every frequency run, or ORCA's values."""

    def __init__(self, parent: QWidget | None = None, options: thermo.ThermoOptions | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("thermo.batch_title"))
        lay = QVBoxLayout(self)
        note = QLabel(tr("thermo.batch_note"))
        note.setWordWrap(True)
        lay.addWidget(note)
        self.form = ThermoOptionsForm()
        if options is not None:
            self.form.set_options(options, emit=False)
        lay.addWidget(self.form)
        self.use_orca = False
        row = QHBoxLayout()
        self.btn_orca = QPushButton(tr("thermo.batch_orca"))
        self.btn_orca.clicked.connect(self._orca)
        self.btn_ok = QPushButton(tr("thermo.batch_apply"))
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self.accept)
        btn_cancel = QPushButton(tr("movie.cancel"))
        btn_cancel.clicked.connect(self.reject)
        row.addWidget(self.btn_orca)
        row.addStretch(1)
        row.addWidget(self.btn_ok)
        row.addWidget(btn_cancel)
        lay.addLayout(row)

    def _orca(self) -> None:
        self.use_orca = True
        self.accept()

    def chosen(self) -> thermo.ThermoOptions | None:
        return None if self.use_orca else self.form.options()


class ThermoDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("thermo.title"))
        self.resize(820, 760)
        self.source: ThermoSource | None = None
        self.result: thermo.ThermoResult | None = None
        self._last_dir = ""

        lay = QVBoxLayout(self)
        self.lbl_source = QLabel(tr("thermo.none"))
        self.lbl_source.setWordWrap(True)
        lay.addWidget(self.lbl_source)
        self.lbl_low = QLabel("")
        self.lbl_low.setWordWrap(True)
        self.lbl_low.setStyleSheet("color: #a05a00;")
        self.lbl_low.setVisible(False)
        lay.addWidget(self.lbl_low)

        self.spin_sn = QSpinBox()
        self.spin_sn.setRange(1, 999)
        self.spin_sn.setToolTip(tr("thermo.sn_tip"))
        self.combo_unit = QComboBox()
        self.combo_unit.addItems(list(UNITS))
        self.form = ThermoOptionsForm(extra_left=[("thermo.sn", self.spin_sn)],
                                      extra_right=[("thermo.unit", self.combo_unit)])
        f = self.form
        self.spin_t, self.spin_p, self.spin_scale = f.spin_t, f.spin_p, f.spin_scale
        self.combo_s, self.combo_e, self.spin_w0 = f.combo_s, f.combo_e, f.spin_w0
        self.chk_raise, self.spin_raise, self.combo_state = f.chk_raise, f.spin_raise, f.combo_state
        lay.addWidget(self.form)

        self.table = QTableWidget(len(ROWS), 4)
        self.table.setHorizontalHeaderLabels(["", tr("thermo.col.eh"), tr("thermo.col.orca"), ""])
        self.table.setVerticalHeaderLabels([tr(f"thermo.row.{k}") for k in ROWS])
        self.table.setColumnHidden(0, True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 6)
        lay.addWidget(self.table, 1)
        self.lbl_note = QLabel("")
        self.lbl_note.setWordWrap(True)
        lay.addWidget(self.lbl_note)

        scan = QGroupBox(tr("thermo.scan"))
        srow = QHBoxLayout(scan)
        self.spin_from = _dspin(1.0, 5000.0, 1, 200.0, " K")
        self.spin_to = _dspin(1.0, 5000.0, 1, 500.0, " K")
        self.spin_step = _dspin(0.1, 1000.0, 1, 25.0, " K")
        for key, w in (("thermo.scan_from", self.spin_from), ("thermo.scan_to", self.spin_to),
                       ("thermo.scan_step", self.spin_step)):
            srow.addWidget(QLabel(tr(key)))
            srow.addWidget(w)
        self.btn_scan = QPushButton(tr("thermo.scan_export"))
        self.btn_scan.clicked.connect(lambda: self.export_scan())
        srow.addWidget(self.btn_scan)
        lay.addWidget(scan)

        brow = QHBoxLayout()
        self.btn_reset = QPushButton(tr("thermo.reset"))
        self.btn_reset.clicked.connect(self.reset)
        self.btn_copy = QPushButton(tr("thermo.copy"))
        self.btn_copy.clicked.connect(self.copy_table)
        self.btn_export = QPushButton(tr("thermo.export"))
        self.btn_export.clicked.connect(lambda: self.export_csv())
        brow.addWidget(self.btn_reset)
        brow.addStretch(1)
        brow.addWidget(self.btn_copy)
        brow.addWidget(self.btn_export)
        lay.addLayout(brow)
        ref = QLabel(tr("thermo.ref"))
        ref.setWordWrap(True)
        ref.setStyleSheet("color: gray; font-size: 9pt;")
        lay.addWidget(ref)

        self.form.changed.connect(self.recompute)
        self.combo_unit.currentIndexChanged.connect(self.recompute)
        self.spin_sn.valueChanged.connect(self.recompute)
        self._set_enabled(False)

    def _set_enabled(self, on: bool) -> None:
        for w in (self.table, self.btn_copy, self.btn_export, self.btn_scan, self.btn_reset):
            w.setEnabled(on)

    # ------------------------------------------------------------------ source
    def set_source(self, src: ThermoSource | None) -> None:
        self.source = src
        if src is None:
            self.lbl_source.setText(tr("thermo.none"))
            self.lbl_low.setVisible(False)
            self.result = None
            self.table.clearContents()
            self._set_enabled(False)
            return
        self._set_enabled(True)
        self.reset()

    def reset(self) -> None:
        """Back to the conditions and treatment ORCA used for this output."""
        src = self.source
        if src is None:
            return
        self.spin_sn.blockSignals(True)
        self.spin_sn.setValue(src.symmetry_number)
        self.spin_sn.blockSignals(False)
        self.form.set_options(thermo.ThermoOptions(temperature=src.orca_t or 298.15, pressure=src.orca_p or 1.0),
                              emit=False)
        self.recompute()

    def options(self) -> thermo.ThermoOptions:
        o = self.form.options()
        o.symmetry_number = self.spin_sn.value()
        return o

    def is_orca_setup(self) -> bool:
        o, src = self.options(), self.source
        return (src is not None and src.orca_t is not None and abs(o.temperature - src.orca_t) < 1e-6
                and abs(o.pressure - (src.orca_p or 1.0)) < 1e-9 and o.scale == 1.0 and o.qrrho_entropy
                and not o.qrrho_enthalpy and o.omega0 == 100.0 and o.raise_low is None and o.concentration is None
                and o.symmetry_number == src.symmetry_number)

    # ------------------------------------------------------------------ compute + show
    def recompute(self, *_a) -> None:
        src = self.source
        if src is None:
            return
        res = thermo.compute(src.frequencies, src.symbols, src.coords, e_el=src.e_el,
                             multiplicity=src.multiplicity, symmetry_number=src.symmetry_number,
                             options=self.options(), masses=src.masses)
        self.result = res
        n_real = len(res.modes)
        imag = tr("thermo.imag", n=res.n_imaginary) if res.n_imaginary else ""
        text = tr("thermo.source", name=src.name, n=n_real, imag=imag, pg=src.point_group, sn=src.symmetry_number)
        text += tr("thermo.mass", m=f"{res.total_mass:.3f}") + (tr("thermo.isotopes") if src.masses is not None
                                                             and thermo.has_isotopes(src.symbols, src.masses) else "")
        if src.hess_only:
            text += tr("thermo.hess_only")
        if res.n_tiny:
            text += "<br><span style='color:#dc2626'>" + tr("thermo.tiny_modes", n=res.n_tiny) + "</span>"
        self.lbl_source.setText(text)
        low = [m[0] for m in res.modes if m[0] < 100.0]
        if low and not self.chk_raise.isChecked():
            self.lbl_low.setText(tr("thermo.low", n=len(low), list=", ".join(f"{f:.1f}" for f in low[:8])
                                    + (" …" if len(low) > 8 else "")))
            self.lbl_low.setVisible(True)
        else:
            self.lbl_low.setVisible(False)
        unit = self.combo_unit.currentText()
        f = UNITS[unit]
        self.table.setHorizontalHeaderLabels(["", tr("thermo.col.eh"), tr("thermo.col.orca"),
                                              tr("thermo.col.diff", unit=unit)])
        has_orca = bool(src.orca) and not src.hess_only
        self.table.setColumnHidden(2, not has_orca)
        self.table.setColumnHidden(3, not has_orca)
        for i, key in enumerate(ROWS):
            v = self.value(key)
            self._set(i, 1, f"{v:.8f}")
            o = src.orca.get(key) if has_orca else None
            self._set(i, 2, "" if o is None else f"{o:.8f}")
            self._set(i, 3, "" if o is None else f"{(v - o) * f:+.3f}")
        if has_orca and src.orca_t is not None:
            note = tr("thermo.orca_note", t=f"{src.orca_t:g}", p=f"{(src.orca_p or 1.0):g}")
            if not self.is_orca_setup():
                note += " " + tr("thermo.orca_differs")
            self.lbl_note.setText(note)
        else:
            self.lbl_note.setText("")

    def value(self, key: str) -> float:
        r = self.result
        if key == "conc":
            return r.conc_correction
        return float(getattr(r, key))

    def _set(self, row: int, col: int, text: str) -> None:
        it = QTableWidgetItem(text)
        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.table.setItem(row, col, it)

    # ------------------------------------------------------------------ output
    def table_rows(self) -> list[list[str]]:
        unit = self.combo_unit.currentText()
        f = UNITS[unit]
        o = self.options()
        rows = [["# " + (self.source.name if self.source else ""), f"T={o.temperature:g} K", f"p={o.pressure:g} atm",
                 f"scale={o.scale:g}", f"S(vib)={'qRRHO' if o.qrrho_entropy else 'RRHO'}",
                 f"E(vib)={'qRRHO' if o.qrrho_enthalpy else 'RRHO'}", f"omega0={o.omega0:g}",
                 f"raise={o.raise_low or 0:g}", f"conc={o.concentration or 0:g}", f"sn={o.symmetry_number}"],
                ["term", "Eh", unit]]
        for key in ROWS:
            v = self.value(key)
            rows.append([key, f"{v:.8f}", f"{v * f:.3f}"])
        return rows

    def copy_table(self) -> None:
        if self.result is None:
            return
        QApplication.clipboard().setText("\n".join("\t".join(r) for r in self.table_rows()))
        self.lbl_note.setText(tr("thermo.copied"))

    def _ask_path(self, suffix: str) -> str:
        stem = Path(self.source.name).stem if self.source else "thermo"
        path, _ = QFileDialog.getSaveFileName(self, tr("thermo.export"),
                                              str(Path(self._last_dir or ".") / f"{stem}{suffix}"), "CSV (*.csv)")
        return path

    def export_csv(self, path: str | None = None) -> str | None:
        if self.result is None:
            return None
        path = path or self._ask_path("_thermo.csv")
        if not path:
            return None
        with open(path, "w", newline="", encoding="utf-8") as fh:
            csv.writer(fh).writerows(self.table_rows())
        self.lbl_note.setText(tr("thermo.saved", path=path))
        return path

    def scan_results(self) -> list[thermo.ThermoResult]:
        src = self.source
        t0, t1, dt = self.spin_from.value(), self.spin_to.value(), self.spin_step.value()
        if src is None or dt <= 0:
            return []
        n = int(np.floor(abs(t1 - t0) / dt + 1e-9)) + 1
        temps = [t0 + i * dt * (1 if t1 >= t0 else -1) for i in range(n)]
        return thermo.temperature_scan(src.frequencies, src.symbols, src.coords, e_el=src.e_el,
                                       multiplicity=src.multiplicity, symmetry_number=src.symmetry_number,
                                       options=self.options(), temperatures=temps, masses=src.masses)

    def export_scan(self, path: str | None = None) -> str | None:
        results = self.scan_results()
        if not results:
            return None
        path = path or self._ask_path("_thermo_scan.csv")
        if not path:
            return None
        unit = self.combo_unit.currentText()
        f = UNITS[unit]
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["T_K", "H_Eh", "TS_Eh", "G_Eh", f"H-E(el)_{unit}", f"TS_{unit}", f"G-E(el)_{unit}"])
            for r in results:
                w.writerow([f"{r.temperature:g}", f"{r.h:.8f}", f"{r.ts:.8f}", f"{r.g:.8f}",
                            f"{r.h_corr * f:.3f}", f"{r.ts * f:.3f}", f"{r.g_corr * f:.3f}"])
        self.lbl_note.setText(tr("thermo.saved", path=path))
        return path
