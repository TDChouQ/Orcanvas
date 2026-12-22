"""NBO analysis: donor–acceptor interactions and natural bond orbitals."""

from __future__ import annotations

import csv
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QDoubleSpinBox, QFileDialog, QHBoxLayout,
                               QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout,
                               QWidget)

from orcanvas.gui.i18n import tr
from orcanvas.io.nbo import NboAnalysis


class _Number(QTableWidgetItem):
    """A number that sorts as a number."""

    def __init__(self, value: float, text: str) -> None:
        super().__init__(text)
        self.value = value
        self.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other) -> bool:
        return self.value < other.value if isinstance(other, _Number) else super().__lt__(other)


class NboDialog(QDialog):
    atoms_selected = Signal(list)       # atom indices to highlight

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("nbo.title"))
        self.resize(720, 520)
        self._nbo: NboAnalysis | None = None
        self._base = 0
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)

        page = QWidget()
        v = QVBoxLayout(page)
        bar = QHBoxLayout()
        bar.addWidget(QLabel(tr("nbo.min_e2")))
        self.spin_min = QDoubleSpinBox()
        self.spin_min.setRange(0.0, 1000.0)
        self.spin_min.setDecimals(2)
        self.spin_min.setValue(1.0)
        self.spin_min.setSuffix(" kcal/mol")
        bar.addWidget(self.spin_min)
        self.chk_between = QCheckBox(tr("nbo.between"))
        self.chk_between.setToolTip(tr("nbo.between_tip"))
        bar.addWidget(self.chk_between)
        self.chk_rydberg = QCheckBox(tr("nbo.hide_rydberg"))
        bar.addWidget(self.chk_rydberg)
        bar.addStretch(1)
        self.lbl_count = QLabel("")
        bar.addWidget(self.lbl_count)
        v.addLayout(bar)
        self.pairs = self._table([tr("nbo.col.donor"), tr("nbo.col.acceptor"), "E(2) (kcal/mol)", "E(j)−E(i) (Eh)",
                                  "F(i,j) (Eh)", tr("nbo.col.spin")])
        v.addWidget(self.pairs, 1)
        self.tabs.addTab(page, tr("nbo.tab.pairs"))

        self.orbitals = self._table(["#", "NBO", tr("nbo.col.occ"), tr("nbo.col.energy"), tr("nbo.col.spin")])
        self.tabs.addTab(self.orbitals, tr("nbo.tab.orbitals"))

        hint = QLabel(tr("nbo.hint"))
        hint.setWordWrap(True)
        lay.addWidget(hint)
        row = QHBoxLayout()
        self.btn_csv = QPushButton(tr("spec.export_csv"))
        self.btn_csv.clicked.connect(self._export_csv)
        row.addWidget(self.btn_csv)
        row.addStretch(1)
        close = QPushButton(tr("table.close"))
        close.clicked.connect(self.close)
        row.addWidget(close)
        lay.addLayout(row)

        self.spin_min.valueChanged.connect(lambda *_: self._fill_pairs())
        self.chk_between.toggled.connect(lambda *_: self._fill_pairs())
        self.chk_rydberg.toggled.connect(lambda *_: self._fill_pairs())

    def _table(self, headers: list[str]) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        t.horizontalHeader().setStretchLastSection(True)
        t.itemSelectionChanged.connect(lambda t=t: self._on_selection(t))
        return t

    # ------------------------------------------------------------------ data
    def set_analysis(self, nbo: NboAnalysis | None, index_base: int = 0) -> None:
        self._nbo, self._base = nbo, index_base
        self.chk_between.setEnabled(nbo is not None and any(i.between_units for i in nbo.interactions))
        if not self.chk_between.isEnabled():
            self.chk_between.setChecked(False)
        self._fill_pairs()
        self._fill_orbitals()

    def shown_interactions(self) -> list:
        if self._nbo is None:
            return []
        return [x for x in self._nbo.interactions if x.e2 >= self.spin_min.value() - 1e-9
                and (x.between_units or not self.chk_between.isChecked())
                and not (self.chk_rydberg.isChecked() and x.acceptor.kind.startswith("RY"))]

    def _fill(self, table: QTableWidget, rows: list[tuple[list, tuple[int, ...]]], with_spin: bool) -> None:
        table.blockSignals(True)
        table.setSortingEnabled(False)
        table.setRowCount(len(rows))
        for r, (cells, atoms) in enumerate(rows):
            for c, cell in enumerate(cells):
                it = _Number(*cell) if isinstance(cell, tuple) else QTableWidgetItem(cell)
                if c == 0:
                    it.setData(Qt.ItemDataRole.UserRole, list(atoms))
                table.setItem(r, c, it)
        table.setColumnHidden(table.columnCount() - 1, not with_spin)
        table.setSortingEnabled(True)
        table.blockSignals(False)

    def _fill_pairs(self) -> None:
        shown = self.shown_interactions()
        rows = [([x.donor.label(self._base), x.acceptor.label(self._base), (x.e2, f"{x.e2:.2f}"),
                  (x.gap, f"{x.gap:.2f}"), (x.fock, f"{x.fock:.3f}"), self._spin(x.spin)],
                 tuple(dict.fromkeys(x.donor.atoms + x.acceptor.atoms))) for x in shown]
        self._fill(self.pairs, rows, any(x.spin for x in shown))
        self.pairs.sortItems(2, Qt.SortOrder.DescendingOrder)
        self.lbl_count.setText(tr("nbo.count", n=len(shown), total=len(self._nbo.interactions) if self._nbo else 0))

    def _fill_orbitals(self) -> None:
        orbs = self._nbo.orbitals if self._nbo is not None else []
        rows = [([(o.number, str(o.number)), o.label(self._base), (o.occupancy, f"{o.occupancy:.5f}"),
                  (o.energy, f"{o.energy:.5f}"), self._spin(o.spin)], o.atoms) for o in orbs]
        self._fill(self.orbitals, rows, any(o.spin for o in orbs))
        self.orbitals.sortItems(0, Qt.SortOrder.AscendingOrder)

    @staticmethod
    def _spin(spin: str) -> str:
        return {"alpha": "α", "beta": "β"}.get(spin, "")

    def _on_selection(self, table: QTableWidget) -> None:
        atoms: list[int] = []
        for r in sorted({i.row() for i in table.selectedIndexes()}):
            atoms += table.item(r, 0).data(Qt.ItemDataRole.UserRole)
        self.atoms_selected.emit(list(dict.fromkeys(atoms)))

    # ------------------------------------------------------------------ export
    def write_csv(self, path: str | Path) -> None:
        """The table on the page in front, in the order shown."""
        table = self.pairs if self.tabs.currentIndex() == 0 else self.orbitals
        cols = [c for c in range(table.columnCount()) if not table.isColumnHidden(c)]
        with open(path, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow([table.horizontalHeaderItem(c).text() for c in cols])
            for r in range(table.rowCount()):
                w.writerow([table.item(r, c).text() for c in cols])

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("dialog.export_csv_title"), "", tr("dialog.export_csv_filter"))
        if path:
            self.write_csv(path)
