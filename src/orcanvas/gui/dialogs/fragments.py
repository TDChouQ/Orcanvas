"""Fragment (substituent) library: categories, search, formula and SMILES."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from orcanvas.builder.groups import GROUPS, SMILES, group_formula, groups_by_category
from orcanvas.gui.i18n import tr


class FragmentDialog(QDialog):
    group_chosen = Signal(str)

    def __init__(self, current: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("frag.title"))
        self.resize(620, 480)
        self.chosen = ""
        self._cats = groups_by_category()
        lay = QVBoxLayout(self)
        self.edit_search = QLineEdit()
        self.edit_search.setPlaceholderText(tr("frag.search"))
        self.edit_search.textChanged.connect(self._fill)
        lay.addWidget(self.edit_search)
        row = QHBoxLayout()
        self.list_cat = QListWidget()
        self.list_cat.setMaximumWidth(170)
        for key, names in self._cats.items():
            it = QListWidgetItem(tr("frag.cat_n", cat=tr(f"frag.cat.{key}"), n=len(names)))
            it.setData(Qt.ItemDataRole.UserRole, key)
            self.list_cat.addItem(it)
        self.list_cat.currentRowChanged.connect(lambda _r: self._fill())
        row.addWidget(self.list_cat)
        self.list_groups = QListWidget()
        self.list_groups.itemDoubleClicked.connect(lambda _it: self._accept())
        self.list_groups.currentItemChanged.connect(self._show_info)
        row.addWidget(self.list_groups, 1)
        lay.addLayout(row, 1)
        self.lbl_info = QLabel("")
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.lbl_info)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.list_cat.setCurrentRow(0)
        if current in GROUPS:
            self.select(current)

    def _fill(self) -> None:
        text = self.edit_search.text().strip().lower()
        self.list_groups.clear()
        if text:
            names = sorted({n for ns in self._cats.values() for n in ns if text in n.lower()
                            or text in SMILES.get(n, "").lower() or text in group_formula(n).lower()}, key=str.lower)
        else:
            it = self.list_cat.currentItem()
            names = self._cats.get(it.data(Qt.ItemDataRole.UserRole), []) if it is not None else []
        for n in names:
            item = QListWidgetItem(f"{n}    ({group_formula(n)})")
            item.setData(Qt.ItemDataRole.UserRole, n)
            if n in SMILES:
                item.setToolTip(SMILES[n])
            self.list_groups.addItem(item)
        if self.list_groups.count():
            self.list_groups.setCurrentRow(0)

    def select(self, name: str) -> None:
        for r in range(self.list_cat.count()):
            if name in self._cats.get(self.list_cat.item(r).data(Qt.ItemDataRole.UserRole), []):
                self.list_cat.setCurrentRow(r)
                break
        for r in range(self.list_groups.count()):
            if self.list_groups.item(r).data(Qt.ItemDataRole.UserRole) == name:
                self.list_groups.setCurrentRow(r)
                return

    def _show_info(self, item, _prev=None) -> None:
        if item is None:
            self.lbl_info.setText("")
            return
        n = item.data(Qt.ItemDataRole.UserRole)
        smi = SMILES.get(n)
        self.lbl_info.setText(tr("frag.info", name=n, formula=group_formula(n), atoms=len(GROUPS[n]))
                              + (f"    SMILES: {smi}" if smi else ""))

    def current(self) -> str:
        it = self.list_groups.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it is not None else ""

    def _accept(self) -> None:
        name = self.current()
        if name:
            self.chosen = name
            self.group_chosen.emit(name)
            self.accept()
