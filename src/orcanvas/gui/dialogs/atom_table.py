"""Atom table: view and edit element symbols and Cartesian coordinates (Angstrom)."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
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

from orcanvas.core.elements import get_element
from orcanvas.core.molecule import Molecule
from orcanvas.gui.i18n import tr

_BAD = QBrush(QColor("#fecaca"))


class AtomTableDialog(QDialog):
    applied = Signal(object)            # Molecule
    rows_selected = Signal(list)        # atom indices

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("table.title"))
        self.resize(520, 560)
        self._index_base = 0
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel(tr("table.charge")))
        self.spin_charge = QSpinBox()
        self.spin_charge.setRange(-20, 20)
        top.addWidget(self.spin_charge)
        top.addWidget(QLabel(tr("table.mult")))
        self.spin_mult = QSpinBox()
        self.spin_mult.setRange(1, 15)
        top.addWidget(self.spin_mult)
        top.addStretch(1)
        lay.addLayout(top)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["#", tr("table.element"), "X (Å)", "Y (Å)", "Z (Å)"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.itemSelectionChanged.connect(self._on_selection)
        lay.addWidget(self.table, 1)
        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        lay.addWidget(self.lbl_status)
        row = QHBoxLayout()
        self.btn_add = QPushButton(tr("table.add_row"))
        self.btn_add.clicked.connect(self.add_row)
        self.btn_del = QPushButton(tr("table.delete_rows"))
        self.btn_del.clicked.connect(self.delete_rows)
        self.btn_copy = QPushButton(tr("table.copy_xyz"))
        self.btn_copy.clicked.connect(self.copy_xyz)
        self.btn_apply = QPushButton(tr("table.apply"))
        self.btn_apply.setDefault(True)
        self.btn_apply.clicked.connect(self.apply)
        btn_close = QPushButton(tr("table.close"))
        btn_close.clicked.connect(self.close)
        for b in (self.btn_add, self.btn_del, self.btn_copy):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.btn_apply)
        row.addWidget(btn_close)
        lay.addLayout(row)

    # ------------------------------------------------------------------ data in / out
    def set_molecule(self, mol: Molecule | None, index_base: int = 0) -> None:
        self._index_base = index_base
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        if mol is not None:
            self.spin_charge.setValue(int(mol.charge))
            self.spin_mult.setValue(int(mol.multiplicity))
            self.table.setRowCount(mol.natoms)
            for i, (sym, xyz) in enumerate(zip(mol.symbols, mol.coords)):
                self._set_row(i, sym, xyz)
        self.table.blockSignals(False)
        self.lbl_status.setText("")

    def _set_row(self, i: int, sym: str, xyz) -> None:
        num = QTableWidgetItem(str(i + self._index_base))
        num.setFlags(num.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.table.setItem(i, 0, num)
        self.table.setItem(i, 1, QTableWidgetItem(sym))
        for c in range(3):
            self.table.setItem(i, 2 + c, QTableWidgetItem(f"{float(xyz[c]):.6f}"))

    def molecule(self) -> Molecule | None:
        """The table as a molecule, or None (bad cells are highlighted)."""
        syms, coords, bad = [], [], []
        for r in range(self.table.rowCount()):
            items = [self.table.item(r, c) for c in range(1, 5)]
            for it in items:
                if it is not None:
                    it.setBackground(QBrush())
            text = [it.text().strip() if it is not None else "" for it in items]
            el = get_element(text[0]) if text[0] else None
            if el is None or el.number <= 0:
                bad.append((r, 1))
            try:
                xyz = [float(t.replace(",", ".")) for t in text[1:]]
            except ValueError:
                bad.append((r, 2))
                xyz = [0.0, 0.0, 0.0]
            syms.append(el.symbol if el is not None and el.number > 0 else "X")
            coords.append(xyz)
        if bad:
            for r, c in bad:
                for cc in ((1,) if c == 1 else (2, 3, 4)):
                    it = self.table.item(r, cc)
                    if it is not None:
                        it.setBackground(_BAD)
            self.lbl_status.setText(tr("table.bad_cells", n=len(bad)))
            return None
        if not syms:
            self.lbl_status.setText(tr("table.empty"))
            return None
        mol = Molecule(syms, np.array(coords, dtype=np.float64), charge=self.spin_charge.value(),
                       multiplicity=self.spin_mult.value())
        d = np.linalg.norm(mol.coords[:, None] - mol.coords[None], axis=-1)
        np.fill_diagonal(d, 1e9)
        close = int((d < 0.4).sum() // 2)
        self.lbl_status.setText(tr("table.too_close", n=close) if close else "")
        return mol

    # ------------------------------------------------------------------ actions
    def apply(self) -> bool:
        mol = self.molecule()
        if mol is None:
            return False
        self.applied.emit(mol)
        return True

    def add_row(self) -> None:
        r = self.table.rowCount()
        last = [0.0, 0.0, 0.0]
        if r:
            try:
                last = [float(self.table.item(r - 1, c).text()) for c in (2, 3, 4)]
            except (AttributeError, ValueError):
                pass
        self.table.insertRow(r)
        self._set_row(r, "H", [last[0] + 1.0, last[1], last[2]])
        self.table.scrollToBottom()

    def delete_rows(self) -> None:
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.table.removeRow(r)
        for r in range(self.table.rowCount()):
            self.table.item(r, 0).setText(str(r + self._index_base))

    def copy_xyz(self) -> None:
        mol = self.molecule()
        if mol is not None:
            QGuiApplication.clipboard().setText(mol.to_xyz_string())

    def select_atoms(self, indices: list[int]) -> None:
        self.table.blockSignals(True)
        self.table.clearSelection()
        mode = self.table.selectionMode()
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        for i in indices:
            if 0 <= i < self.table.rowCount():
                self.table.selectRow(i)
        self.table.setSelectionMode(mode)
        self.table.blockSignals(False)

    def _on_selection(self) -> None:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        self.rows_selected.emit(rows[:4])
