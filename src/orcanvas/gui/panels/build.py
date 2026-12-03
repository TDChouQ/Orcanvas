"""Build tab: lightweight editing of the structure on screen (version 4A)."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from orcanvas.builder import (
    EditError,
    add_hydrogens,
    delete_atoms,
    group_names,
    place_fragment,
    set_angle,
    set_bond_order,
    set_dihedral,
    set_distance,
    set_element,
    substitute,
)
from orcanvas.builder.cleanup import cleanup_available, mmff_cleanup
from orcanvas.core.molecule import Molecule
from orcanvas.gui.i18n import tr

ELEMENTS = ("H", "C", "N", "O", "F", "Si", "P", "S", "Cl", "Br", "I", "B", "Li", "Na", "K", "Mg", "Ca",
            "Al", "Ti", "Mn", "Fe", "Co", "Ni", "Cu", "Zn", "Se", "Pd", "Pt", "Ag", "Au")


class BuildPanel(QWidget):
    """Emits :attr:`edited` with ``(new_molecule, new_selection)``; the window applies it."""

    edited = Signal(object, list)
    place_mode_changed = Signal(bool)
    drag_mode_changed = Signal(bool)
    table_requested = Signal()
    new_requested = Signal(object)          # a fresh molecule (start from one atom)
    message = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mol: Molecule | None = None
        self._sel: list[int] = []
        self._index_base = 0
        root = QVBoxLayout(self)

        self.lbl_sel = QLabel(tr("build.nothing_selected"))
        self.lbl_sel.setWordWrap(True)
        root.addWidget(self.lbl_sel)

        # --- atoms
        grp = QGroupBox(tr("build.group.atoms"))
        g = QGridLayout(grp)
        self.combo_element = QComboBox()
        self.combo_element.setEditable(True)
        self.combo_element.addItems(ELEMENTS)
        self.combo_element.setCurrentText("C")
        self.btn_element = QPushButton(tr("build.set_element"))
        self.btn_element.clicked.connect(self.change_element)
        from PySide6.QtWidgets import QToolButton

        self.btn_ptable = QToolButton()
        self.btn_ptable.setText(tr("ptable.button").rstrip("…."))
        self.btn_ptable.setToolTip(tr("ptable.title"))
        self.btn_ptable.clicked.connect(self.pick_element)
        erow = QHBoxLayout()
        erow.setSpacing(2)
        erow.addWidget(self.combo_element, 1)
        erow.addWidget(self.btn_ptable)
        g.addWidget(QLabel(tr("build.element")), 0, 0)
        g.addLayout(erow, 0, 1)
        g.addWidget(self.btn_element, 0, 2)
        self.combo_group = QComboBox()
        self.combo_group.addItems(group_names())
        self.btn_group = QPushButton(tr("build.substitute"))
        self.btn_group.setToolTip(tr("build.substitute_tip"))
        self.btn_group.clicked.connect(self.substitute_group)
        self.btn_frags = QToolButton()
        self.btn_frags.setText(tr("frag.button").rstrip("…."))
        self.btn_frags.setToolTip(tr("frag.title"))
        self.btn_frags.clicked.connect(self.pick_group)
        grow = QHBoxLayout()
        grow.setSpacing(2)
        grow.addWidget(self.combo_group, 1)
        grow.addWidget(self.btn_frags)
        g.addWidget(QLabel(tr("build.group")), 1, 0)
        g.addLayout(grow, 1, 1)
        g.addWidget(self.btn_group, 1, 2)
        self.btn_delete = QPushButton(tr("build.delete"))
        self.btn_delete.clicked.connect(self.delete_selected)
        self.btn_h_all = QPushButton(tr("build.add_h_all"))
        self.btn_h_all.clicked.connect(lambda: self.add_h(selected_only=False))
        self.btn_h_sel = QPushButton(tr("build.add_h_sel"))
        self.btn_h_sel.clicked.connect(lambda: self.add_h(selected_only=True))
        row = QHBoxLayout()
        row.addWidget(self.btn_delete)
        row.addWidget(self.btn_h_all)
        row.addWidget(self.btn_h_sel)
        g.addLayout(row, 2, 0, 1, 3)
        prow = QHBoxLayout()
        self.btn_place = QPushButton(tr("build.place_mode"))
        self.btn_place.setCheckable(True)
        self.btn_place.setToolTip(tr("build.place_tip"))
        self.btn_place.toggled.connect(self.place_mode_changed.emit)
        self.combo_place = QComboBox()
        self.combo_place.addItem(tr("build.place_element"), "element")
        self.combo_place.addItem(tr("build.place_group"), "group")
        prow.addWidget(self.btn_place, 1)
        prow.addWidget(self.combo_place)
        self.btn_drag = QPushButton(tr("build.drag_mode"))
        self.btn_drag.setCheckable(True)
        self.btn_drag.setToolTip(tr("build.drag_tip"))
        self.btn_drag.toggled.connect(self._on_drag_toggled)
        self.btn_place.toggled.connect(lambda on: on and self.btn_drag.setChecked(False))
        prow.addWidget(self.btn_drag, 1)
        g.addLayout(prow, 3, 0, 1, 3)
        root.addWidget(grp)

        # --- bond between two selected atoms (GaussView's Modify Bond)
        grpb = QGroupBox(tr("build.group.bond"))
        vb = QVBoxLayout(grpb)
        self.lbl_bond = QLabel(tr("build.bond_hint"))
        self.lbl_bond.setWordWrap(True)
        vb.addWidget(self.lbl_bond)
        brow = QHBoxLayout()
        self.bond_buttons: dict[float, QPushButton] = {}
        for order, key in ((0.0, "build.bond.none"), (1.0, "build.bond.single"), (1.5, "build.bond.aromatic"),
                           (2.0, "build.bond.double"), (3.0, "build.bond.triple")):
            b = QPushButton(tr(key))
            b.setCheckable(True)
            b.clicked.connect(lambda _c=False, o=order: self.set_bond(o))
            brow.addWidget(b)
            self.bond_buttons[order] = b
        vb.addLayout(brow)
        self.chk_adjust_h = QCheckBox(tr("build.bond_adjust_h"))
        self.chk_adjust_h.setChecked(True)
        self.chk_adjust_h.setToolTip(tr("build.bond_adjust_h_tip"))
        vb.addWidget(self.chk_adjust_h)
        root.addWidget(grpb)

        # --- geometry
        grp2 = QGroupBox(tr("build.group.geometry"))
        f = QFormLayout(grp2)
        self.lbl_param = QLabel(tr("build.param_hint"))
        self.lbl_param.setWordWrap(True)
        f.addRow(self.lbl_param)
        prow = QHBoxLayout()
        self.spin_value = QDoubleSpinBox()
        self.spin_value.setDecimals(3)
        self.spin_value.setKeyboardTracking(False)
        self.btn_apply = QPushButton(tr("build.apply"))
        self.btn_apply.clicked.connect(self.apply_parameter)
        prow.addWidget(self.spin_value, 1)
        prow.addWidget(self.btn_apply)
        f.addRow(prow)
        self.lbl_moves = QLabel(tr("build.moves_hint"))
        self.lbl_moves.setWordWrap(True)
        self.lbl_moves.setStyleSheet("color: #64748b;")
        f.addRow(self.lbl_moves)
        root.addWidget(grp2)

        # --- whole structure
        grp3 = QGroupBox(tr("build.group.structure"))
        h = QHBoxLayout(grp3)
        self.btn_new = QPushButton(tr("build.new_atom"))
        self.btn_new.setToolTip(tr("build.new_atom_tip"))
        self.btn_new.clicked.connect(self.start_new)
        self.btn_clean = QPushButton(tr("build.cleanup"))
        self.btn_clean.setToolTip(tr("build.cleanup_tip") if cleanup_available() else tr("build.cleanup_no_rdkit"))
        self.btn_clean.clicked.connect(self.cleanup)
        self.btn_table = QPushButton(tr("build.table"))
        self.btn_table.clicked.connect(self.table_requested.emit)
        h.addWidget(self.btn_new)
        h.addWidget(self.btn_table)
        h.addWidget(self.btn_clean)
        root.addWidget(grp3)
        root.addStretch(1)
        self._refresh()

    # ------------------------------------------------------------------ inputs from the window
    def set_molecule(self, mol: Molecule | None) -> None:
        self._mol = mol
        self._sel = [i for i in self._sel if mol is not None and i < mol.natoms]
        self._refresh()

    def set_selection(self, indices: list[int]) -> None:
        self._sel = list(indices)
        self._refresh()

    def set_atom_index_base(self, base: int) -> None:
        self._index_base = base
        self._refresh()

    # ------------------------------------------------------------------ actions
    def _emit(self, func: Callable[[], tuple[Molecule, list[int]]]) -> bool:
        if self._mol is None:
            return False
        try:
            mol, sel = func()
        except EditError as exc:
            self.message.emit(tr(f"build.err.{exc.code}", **exc.params))
            return False
        self.edited.emit(mol, sel)
        return True

    def pick_element(self) -> str:
        """Periodic table → element box (the choice is used by "set element" and placing)."""
        from orcanvas.gui.dialogs.periodic_table import PeriodicTableDialog

        dlg = PeriodicTableDialog(self.combo_element.currentText().strip(), self)
        if dlg.exec() and dlg.chosen:
            self.combo_element.setCurrentText(dlg.chosen)
            if self.combo_place.findData("element") >= 0:
                self.combo_place.setCurrentIndex(self.combo_place.findData("element"))
        return dlg.chosen

    def pick_group(self) -> str:
        """Fragment library → group box."""
        from orcanvas.gui.dialogs.fragments import FragmentDialog

        dlg = FragmentDialog(self.combo_group.currentText(), self)
        if dlg.exec() and dlg.chosen:
            i = self.combo_group.findText(dlg.chosen)
            if i >= 0:
                self.combo_group.setCurrentIndex(i)
            if self.combo_place.findData("group") >= 0:
                self.combo_place.setCurrentIndex(self.combo_place.findData("group"))
        return dlg.chosen

    def change_element(self) -> bool:
        if not self._sel:
            return False
        sym = self.combo_element.currentText().strip()
        return self._emit(lambda: (set_element(self._mol, self._sel, sym), list(self._sel)))

    def delete_selected(self) -> bool:
        if not self._sel:
            return False
        return self._emit(lambda: (delete_atoms(self._mol, self._sel), []))

    def add_h(self, *, selected_only: bool) -> bool:
        if selected_only and not self._sel:
            return False
        atoms = self._sel if selected_only else None
        return self._emit(lambda: (add_hydrogens(self._mol, atoms)[0], list(self._sel)))

    def substitute_group(self) -> bool:
        if not self._sel:
            return False
        group = self.combo_group.currentText()

        def run() -> tuple[Molecule, list[int]]:
            mol = self._mol
            # highest index first so earlier indices stay valid while terminal atoms are removed
            for atom in sorted(self._sel, reverse=True):
                mol, _ = substitute(mol, atom, group)
            return mol, []

        return self._emit(run)

    def current_bond_order(self) -> float | None:
        """Order of the bond between the two selected atoms (0 = none); None unless two are selected."""
        if self._mol is None or len(self._sel) != 2:
            return None
        a, b = sorted(self._sel)
        for i, j, o in self._mol.copy().ensure_bonds():
            if (i, j) == (a, b):
                return o
        return 0.0

    def set_bond(self, order: float) -> bool:
        if self._mol is None or len(self._sel) != 2:
            return False
        a, b = self._sel
        adjust = self.chk_adjust_h.isChecked()
        return self._emit(lambda: set_bond_order(self._mol, a, b, order, adjust_hydrogens=adjust))

    def apply_parameter(self) -> bool:
        n = len(self._sel)
        if self._mol is None or n not in (2, 3, 4):
            return False
        v = float(self.spin_value.value())
        s = self._sel
        funcs = {2: lambda: set_distance(self._mol, s[0], s[1], v),
                 3: lambda: set_angle(self._mol, s[0], s[1], s[2], v),
                 4: lambda: set_dihedral(self._mol, s[0], s[1], s[2], s[3], v)}
        return self._emit(lambda: (funcs[n](), list(s)))

    def _on_drag_toggled(self, on: bool) -> None:
        if on:
            self.btn_place.setChecked(False)     # one mouse mode at a time
        self.drag_mode_changed.emit(on)

    def place(self, target, point) -> bool:
        """Viewer click in place mode: element/group on atom ``target`` or new fragment at ``point``."""
        kind = str(self.combo_place.currentData())
        value = (self.combo_element.currentText() if kind == "element" else self.combo_group.currentText()).strip()
        try:
            mol, new = place_fragment(self._mol, target, point, kind, value)
        except EditError as exc:
            self.message.emit(tr(f"build.err.{exc.code}", **exc.params))
            return False
        if self._mol is None:
            self.new_requested.emit(mol)
        else:
            self.edited.emit(mol, [])
        return True

    def start_new(self) -> None:
        sym = self.combo_element.currentText().strip() or "C"
        try:
            mol = set_element(Molecule(["C"], [[0.0, 0.0, 0.0]]), [0], sym)
        except EditError as exc:
            self.message.emit(tr(f"build.err.{exc.code}", **exc.params))
            return
        mol, _ = add_hydrogens(mol)
        self.new_requested.emit(mol)

    def cleanup(self) -> bool:
        if not cleanup_available():
            self.message.emit(tr("build.cleanup_no_rdkit"))
            return False
        return self._emit(lambda: (mmff_cleanup(self._mol), list(self._sel)))

    # ------------------------------------------------------------------ display
    def _label(self, i: int) -> str:
        return f"{self._mol.symbols[i]}{i + self._index_base}"

    def _refresh(self) -> None:
        mol, sel = self._mol, self._sel
        has_mol = mol is not None and mol.natoms > 0
        for w in (self.btn_h_all, self.btn_clean, self.btn_table):
            w.setEnabled(has_mol)
        for w in (self.btn_element, self.btn_group, self.btn_delete, self.btn_h_sel):
            w.setEnabled(has_mol and bool(sel))
        if not has_mol or not sel:
            self.lbl_sel.setText(tr("build.nothing_selected"))
        else:
            self.lbl_sel.setText(tr("build.selected", atoms=", ".join(self._label(i) for i in sel)))
        n = len(sel) if has_mol else 0
        current = self.current_bond_order() if n == 2 else None
        for order, btn in self.bond_buttons.items():
            btn.setEnabled(n == 2)
            btn.setChecked(current is not None and abs(current - order) < 0.01)
        if n == 2:
            kind = {0.0: "none", 0.5: "partial", 1.0: "single", 1.5: "aromatic", 2.0: "double", 3.0: "triple"}
            self.lbl_bond.setText(tr("build.bond_now", a=self._label(sel[0]), b=self._label(sel[1]),
                                     kind=tr(f"build.bond_state.{kind.get(current, 'single')}")))
        else:
            self.lbl_bond.setText(tr("build.bond_hint"))
        self.spin_value.blockSignals(True)
        if n == 2:
            self.spin_value.setRange(0.2, 20.0)
            self.spin_value.setSingleStep(0.01)
            self.spin_value.setSuffix(" Å")
            self.spin_value.setValue(mol.distance(*sel))
            self.lbl_param.setText(tr("build.param_distance", a=self._label(sel[0]), b=self._label(sel[1])))
        elif n == 3:
            self.spin_value.setRange(1.0, 179.0)
            self.spin_value.setSingleStep(1.0)
            self.spin_value.setSuffix(" °")
            self.spin_value.setValue(mol.angle(*sel))
            self.lbl_param.setText(tr("build.param_angle", a=self._label(sel[0]), b=self._label(sel[1]),
                                      c=self._label(sel[2])))
        elif n == 4:
            self.spin_value.setRange(-180.0, 180.0)
            self.spin_value.setSingleStep(5.0)
            self.spin_value.setSuffix(" °")
            try:
                self.spin_value.setValue(mol.dihedral(*sel))
            except ValueError:
                self.spin_value.setValue(0.0)
            self.lbl_param.setText(tr("build.param_dihedral", a=self._label(sel[0]), b=self._label(sel[1]),
                                      c=self._label(sel[2]), d=self._label(sel[3])))
        else:
            self.lbl_param.setText(tr("build.param_hint"))
        self.spin_value.blockSignals(False)
        self.spin_value.setEnabled(n in (2, 3, 4))
        self.btn_apply.setEnabled(n in (2, 3, 4))
