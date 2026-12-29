"""Energy table across several ORCA outputs: reaction energies and barriers at a glance."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from orcanvas.analysis.energy_table import (EH_TO, QUANTITIES, EnergyRow, apply_thermo, pair_thermo, read_row,
                                            relative, write_csv)
from orcanvas.gui.i18n import tr

#: the relative value comes right after the file name: it is what the table is for
COLUMNS = ("file", "delta", "method", "status", "imag", "chg", "e", "gcorr", "gcomb", "folder")


class EnergyTableDialog(QDialog):
    open_requested = Signal(object)          # Path of a row to show in the main window

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("etab.title"))
        self.resize(1180, 520)
        self.rows: list[EnergyRow] = []
        #: None: ORCA's own thermochemistry; else every frequency run recomputed under these
        self.thermo_options = None
        self.reference: list[int] = []
        self._last_dir = ""
        root = QVBoxLayout(self)

        bar = QHBoxLayout()
        self.btn_add = QPushButton(tr("etab.add_files"))
        self.btn_add_dir = QPushButton(tr("etab.add_folder"))
        self.btn_remove = QPushButton(tr("etab.remove"))
        self.btn_clear = QPushButton(tr("etab.clear"))
        #: () -> [Path] of the outputs open in the window's tabs
        self.tabs_provider = None
        self.btn_tabs = QPushButton(tr("etab.add_tabs"))
        self.btn_tabs.setToolTip(tr("etab.add_tabs_tip"))
        self.btn_tabs.clicked.connect(lambda: self.add_paths(self.tabs_provider() if self.tabs_provider else []))
        self.btn_tabs.setVisible(False)
        for b in (self.btn_add, self.btn_add_dir, self.btn_tabs, self.btn_remove, self.btn_clear):
            bar.addWidget(b)
        bar.addSpacing(16)
        bar.addWidget(QLabel(tr("etab.compare")))
        self.combo_q = QComboBox()
        for q in QUANTITIES:
            self.combo_q.addItem(tr(f"etab.q.{q}"), q)
        self.combo_q.setCurrentIndex(QUANTITIES.index("g_comb"))
        self.combo_q.setToolTip(tr("etab.q_tip"))
        bar.addWidget(self.combo_q)
        self.combo_unit = QComboBox()
        for u in EH_TO:
            self.combo_unit.addItem(u, u)
        bar.addWidget(self.combo_unit)
        self.btn_ref = QPushButton(tr("etab.set_ref"))
        self.btn_ref.setToolTip(tr("etab.set_ref_tip"))
        bar.addWidget(self.btn_ref)
        self.btn_diagram = QPushButton(tr("etab.diagram"))
        self.btn_diagram.setToolTip(tr("etab.diagram_tip"))
        self.btn_diagram.clicked.connect(lambda: self.open_diagram())
        bar.addWidget(self.btn_diagram)
        self.btn_thermo = QPushButton(tr("etab.thermo"))
        self.btn_thermo.setToolTip(tr("etab.thermo_tip"))
        self.btn_thermo.clicked.connect(lambda: self.choose_thermo())
        bar.addWidget(self.btn_thermo)
        bar.addStretch(1)
        self.btn_csv = QPushButton(tr("etab.export_csv"))
        bar.addWidget(self.btn_csv)
        root.addLayout(bar)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels([tr(f"etab.col.{c}") for c in COLUMNS])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setWordWrap(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)   # sized in refresh(); user can drag
        hh.setStretchLastSection(True)
        root.addWidget(self.table, 1)
        self.lbl_thermo = QLabel("")
        self.lbl_thermo.setStyleSheet("color:#2563eb")
        root.addWidget(self.lbl_thermo)
        self.lbl_info = QLabel(tr("etab.hint"))
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setStyleSheet("color:#475569")
        root.addWidget(self.lbl_info)

        self.btn_add.clicked.connect(self._add_files)
        self.btn_add_dir.clicked.connect(self._add_folder)
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_clear.clicked.connect(self.clear)
        self.btn_ref.clicked.connect(self.reference_from_selection)
        self.btn_csv.clicked.connect(self._export_csv)
        self.combo_q.currentIndexChanged.connect(self.refresh)
        self.combo_unit.currentIndexChanged.connect(self.refresh)
        self.table.itemSelectionChanged.connect(self._update_selection_info)
        self.table.cellDoubleClicked.connect(lambda r, _c: self.open_requested.emit(self.rows[r].path))
        self.refresh()

    # ------------------------------------------------------------------ data
    @property
    def quantity(self) -> str:
        return str(self.combo_q.currentData())

    @property
    def unit(self) -> str:
        return str(self.combo_unit.currentData())

    def add_paths(self, paths) -> int:
        """Read outputs (already listed ones are skipped); returns how many were added."""
        known = {r.path.resolve() for r in self.rows}
        todo = [Path(p) for p in paths if Path(p).resolve() not in known]
        if not todo:
            return 0
        progress = None
        if len(todo) > 3:
            progress = QProgressDialog(tr("etab.reading"), tr("movie.cancel"), 0, len(todo), self)
            progress.setWindowModality(Qt.WindowModality.WindowModal)
            progress.setMinimumDuration(300)
        added = 0
        for k, p in enumerate(todo):
            if progress is not None:
                progress.setValue(k)
                QApplication.processEvents()
                if progress.wasCanceled():
                    break
            self.rows.append(read_row(p))
            added += 1
        if progress is not None:
            progress.close()
        apply_thermo(self.rows, self.thermo_options)
        if not self.reference and self.rows:
            # the first row that has an energy (a failed run makes a poor reference)
            self.reference = [next((i for i, r in enumerate(self.rows) if r.e is not None), 0)]
        self.refresh()
        return added

    def diagram_items(self) -> list[tuple[str, float, bool]]:
        """(label, relative energy, transition state) for the diagram: the selected rows, or all,
        in table order; rows without a value are left out."""
        rel = relative(self.rows, self.quantity, self.reference, self.unit) if self.rows else []
        sel = sorted({i.row() for i in self.table.selectedIndexes()})
        rows = sel if len(sel) >= 2 else range(len(self.rows))
        return [(self.rows[i].label, rel[i], self.rows[i].n_imag == 1) for i in rows if rel[i] is not None]

    def open_diagram(self):
        from orcanvas.gui.dialogs.energy_diagram import EnergyDiagramDialog

        items = self.diagram_items()
        if len(items) < 2:
            QMessageBox.information(self, tr("ediag.title"), tr("ediag.need_two"))
            return None
        q = {"e": "ΔE", "h": "ΔH"}.get(self.quantity, "ΔG")
        start = str(self.rows[0].path.parent) if self.rows else ""
        dlg = EnergyDiagramDialog(items, quantity=q, unit=self.unit, parent=self, start_dir=start)
        dlg.show()
        self._diagram = dlg
        return dlg

    def set_thermo(self, options) -> int:
        """Recompute every frequency run under ``options`` (None: ORCA's values); returns how many."""
        self.thermo_options = options
        n = apply_thermo(self.rows, options)
        self.refresh()
        return n

    def choose_thermo(self):
        from orcanvas.gui.dialogs.thermo import ThermoOptionsDialog

        dlg = ThermoOptionsDialog(self, self.thermo_options)
        if dlg.exec():
            self.set_thermo(dlg.chosen())
        return dlg

    def remove_selected(self) -> None:
        sel = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in sel:
            del self.rows[r]
        old = set(self.reference)
        self.reference = [i - sum(1 for s in sel if s < i) for i in sorted(old) if i not in sel]
        if not self.reference and self.rows:
            self.reference = [0]
        pair_thermo(self.rows)
        self.refresh()

    def clear(self) -> None:
        self.rows, self.reference = [], []
        self.refresh()

    def set_reference(self, indices) -> None:
        self.reference = sorted({int(i) for i in indices if 0 <= int(i) < len(self.rows)})
        self.refresh()

    def reference_from_selection(self) -> None:
        sel = sorted({i.row() for i in self.table.selectedIndexes()})
        if sel:
            self.set_reference(sel)

    # ------------------------------------------------------------------ view
    def refresh(self, *_a) -> None:
        q, unit = self.quantity, self.unit
        rel = relative(self.rows, q, self.reference, unit) if self.rows else []
        self.table.setHorizontalHeaderItem(COLUMNS.index("delta"),
                                           QTableWidgetItem(tr("etab.col.delta_q", q=tr(f"etab.q.{q}"), unit=unit)))
        self.table.setRowCount(len(self.rows))
        bold = QFont()
        bold.setBold(True)
        ref_methods = {self.rows[i].method for i in self.reference if self.rows[i].method}
        from orcanvas.gui.dialogs.thermo import describe

        desc = describe(self.thermo_options)
        from orcanvas.analysis.energy_table import atom_balance, thermo_temperatures

        balance = atom_balance(self.rows, self.reference)
        temps = thermo_temperatures(self.rows, q)
        state = tr("etab.thermo_state", desc=desc)
        if temps:
            state += "<br><span style='color:#dc2626'>" + tr("etab.mixed_t", t=" / ".join(f"{t:g}" for t in temps)) \
                + "</span>"
        self.lbl_thermo.setText(state)
        for i, r in enumerate(self.rows):
            status, warn = self._status(r)
            cells = {
                "file": r.label, "folder": str(r.path.parent), "method": r.method,
                "chg": "" if r.charge is None else f"{r.charge} / {r.multiplicity}",
                "status": status,
                "imag": "" if r.n_imag is None else str(r.n_imag),
                "e": _fmt(r.e), "gcorr": _fmt(r.g_corr if r.g_corr is not None else r.thermo_g_corr),
                "gcomb": _fmt(r.g_comb), "delta": "" if rel[i] is None else f"{rel[i]:+.2f}",
            }
            for c, text in cells.items():
                it = QTableWidgetItem(text)
                col = COLUMNS.index(c)
                if c in ("e", "gcorr", "gcomb", "delta", "imag"):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == "gcorr" and r.g_corr is None and r.thermo_from is not None:
                    it.setToolTip(tr("etab.borrowed", file=r.thermo_label) + f"\n{r.thermo_from}")
                    it.setForeground(QBrush(QColor("#2563eb")))
                if c == "gcorr" and r.recomputed:
                    it.setToolTip(tr("etab.recomputed_tip", desc=desc, orca=_fmt(r.orca_thermo[3])))
                    f = it.font()
                    f.setItalic(True)
                    it.setFont(f)
                if c == "status" and warn:
                    it.setForeground(QBrush(QColor("#dc2626")))
                if c == "delta" and rel[i] is not None and ref_methods and r.method not in ref_methods:
                    # a different level of theory: the difference means nothing
                    it.setForeground(QBrush(QColor("#94a3b8")))
                    f = it.font()
                    f.setItalic(True)
                    it.setFont(f)
                    it.setToolTip(tr("etab.other_method", method=r.method or "?", ref=" / ".join(sorted(ref_methods))))
                if c == "delta" and rel[i] is not None and balance[i]:
                    # not the same atoms as the reference: the difference is not a reaction energy
                    it.setForeground(QBrush(QColor("#dc2626")))
                    it.setText(f"{rel[i]:+.2f} ⚠")
                    it.setToolTip(tr("etab.unbalanced", diff=balance[i]))
                if c == "imag" and r.n_imag:
                    it.setForeground(QBrush(QColor("#b45309")))
                    it.setToolTip(tr("etab.lowest", f=f"{r.lowest_freq:.1f}") if r.lowest_freq is not None else "")
                if i in self.reference:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                    it.setBackground(QBrush(QColor("#fef9c3")))
                if c == "file" and r.n_steps > 1:
                    it.setToolTip(tr("etab.step_tip", k=r.step, n=r.n_steps))
                self.table.setItem(i, col, it)
        self.table.resizeColumnsToContents()
        hh = self.table.horizontalHeader()
        pad = self.table.fontMetrics().horizontalAdvance("0000")        # some styles (Windows 11) pad cells
        for k in range(len(COLUMNS)):
            hh.resizeSection(k, hh.sectionSize(k) + pad)
        col = COLUMNS.index("folder")
        hh.resizeSection(col, min(hh.sectionSize(col), 260))           # long paths: elided in the middle
        has = bool(self.rows)
        for b in (self.btn_remove, self.btn_clear, self.btn_ref, self.btn_csv):
            b.setEnabled(has)
        self._update_selection_info()

    def _status(self, r: EnergyRow) -> tuple[str, bool]:
        if r.error and not r.terminated:
            return tr("etab.st.failed", code=r.error), True
        if not r.terminated:
            return tr("etab.st.not_finished"), True
        if r.opt_status == "not_converged":
            return tr("etab.st.opt_failed"), True
        return tr("etab.st.ok"), False

    def _update_selection_info(self) -> None:
        if not self.rows:
            self.lbl_info.setText(tr("etab.hint"))
            return
        ref = " + ".join(self.rows[i].label for i in self.reference) or "—"
        text = tr("etab.ref_is", ref=ref)
        sel = sorted({i.row() for i in self.table.selectedIndexes()})
        vals = [self.rows[i].value(self.quantity) for i in sel]
        if len(sel) > 1 and all(v is not None for v in vals):
            text += "  " + tr("etab.sum", n=len(sel), v=f"{sum(vals):.8f}")
        if any(r.thermo_from is not None for r in self.rows):
            text += "<br>" + tr("etab.borrow_note")
        inner = [r for r in self.rows if r.thermo_from is not None and r.thermo_from == r.path]
        if inner:
            text += "<br>" + "<br>".join(tr("etab.step_note", file=r.path.name, k=r.step, m=r.method or "?",
                                            j=r.thermo_row.step, t=r.thermo_row.method or "?") for r in inner[:3])
        ref_methods = {self.rows[i].method for i in self.reference if self.rows[i].method}
        if ref_methods and any(r.method and r.method not in ref_methods for r in self.rows):
            text += "<br>" + tr("etab.mixed_methods")
        self.lbl_info.setText(text)

    # ------------------------------------------------------------------ files
    def _add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr("etab.add_files"), self._last_dir, tr("etab.filter"))
        if paths:
            self._last_dir = str(Path(paths[0]).parent)
            self.add_paths(paths)

    def _add_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("etab.add_folder"), self._last_dir)
        if not d:
            return
        self._last_dir = d
        found = sorted(p for p in Path(d).rglob("*.out") if p.is_file() and ".tmp" not in p.name)
        if not found:
            QMessageBox.information(self, tr("etab.title"), tr("etab.none_found"))
            return
        self.add_paths(found)

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("etab.export_csv"), str(Path(self._last_dir) / "energies.csv"),
                                              "CSV (*.csv)")
        if path:
            try:
                from orcanvas.gui.dialogs.thermo import describe

                write_csv(path, self.rows, self.quantity, self.reference, self.unit,
                          thermo_note=describe(self.thermo_options))
            except OSError as exc:
                QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=path, error=exc))


def _fmt(v) -> str:
    return "" if v is None else f"{v:.6f}"
