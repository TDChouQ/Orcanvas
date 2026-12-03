"""Point group of the current structure, its symmetry elements in 3-D, and symmetrisation."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from orcanvas.core.molecule import Molecule
from orcanvas.core.symmetry import (
    DEFAULT_TOL,
    TOLERANCES,
    SymmetrizeError,
    SymmetryElements,
    detect_point_group,
    symmetrize,
    symmetry_elements,
)
from orcanvas.gui.i18n import tr

#: above this many atoms the dialog waits for "Detect" instead of detecting on every change
AUTO_DETECT_MAX_ATOMS = 400


def _pretty(name: str) -> str:
    """Schoenflies symbol with subscripts for display (C2v → C₂ᵥ is hard to read in some fonts,
    so only the digits are subscripted)."""
    sub = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
    return name[0] + name[1:].translate(sub)


class SymmetryDialog(QDialog):
    #: SymmetryElements to draw, or None to clear the 3-D overlay
    elements_changed = Signal(object)
    #: new coordinates (N×3) for the current structure
    symmetrize_requested = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("sym.title"))
        self.resize(440, 330)
        self._mol: Molecule | None = None
        self.elements: SymmetryElements | None = None

        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("sym.tol")))
        self.combo_tol = QComboBox()
        for key, tol in zip(("sym.tol.tight", "sym.tol.normal", "sym.tol.loose"), TOLERANCES):
            self.combo_tol.addItem(tr(key), tol)
        self.combo_tol.setCurrentIndex(TOLERANCES.index(DEFAULT_TOL))
        self.combo_tol.currentIndexChanged.connect(self._on_preset)
        row.addWidget(self.combo_tol)
        self.spin_tol = QDoubleSpinBox()
        self.spin_tol.setRange(0.001, 0.5)
        self.spin_tol.setDecimals(3)
        self.spin_tol.setSingleStep(0.01)
        self.spin_tol.setSuffix(" Å")
        self.spin_tol.setValue(DEFAULT_TOL)
        self.spin_tol.setToolTip(tr("sym.tol_tip"))
        self.spin_tol.valueChanged.connect(lambda _v: self._auto_detect())
        row.addWidget(self.spin_tol)
        row.addStretch(1)
        lay.addLayout(row)

        grp = QHBoxLayout()
        self.lbl_group = QLabel("–")
        f = QFont(self.lbl_group.font())
        f.setPointSize(f.pointSize() + 14)
        f.setBold(True)
        self.lbl_group.setFont(f)
        grp.addWidget(self.lbl_group)
        self.lbl_order = QLabel("")
        self.lbl_order.setStyleSheet("color: #475569;")
        grp.addWidget(self.lbl_order)
        grp.addStretch(1)
        lay.addLayout(grp)

        self.lbl_elements = QLabel("")
        self.lbl_elements.setWordWrap(True)
        lay.addWidget(self.lbl_elements)

        self.chk_axes = QCheckBox(tr("sym.show_axes"))
        self.chk_axes.setChecked(True)
        self.chk_planes = QCheckBox(tr("sym.show_planes"))
        self.chk_planes.setChecked(False)
        for chk in (self.chk_axes, self.chk_planes):
            chk.toggled.connect(lambda _on: self._emit_elements())
        show = QHBoxLayout()
        show.addWidget(self.chk_axes)
        show.addWidget(self.chk_planes)
        show.addStretch(1)
        lay.addLayout(show)
        legend = QLabel(tr("sym.legend"))
        legend.setWordWrap(True)
        legend.setStyleSheet("color: #64748b; font-size: 11px;")
        lay.addWidget(legend)

        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("color: #0f766e;")
        lay.addWidget(self.lbl_status)
        lay.addStretch(1)

        buttons = QHBoxLayout()
        self.btn_detect = QPushButton(tr("sym.detect"))
        self.btn_detect.clicked.connect(self.detect)
        self.btn_detect.setVisible(False)
        buttons.addWidget(self.btn_detect)
        buttons.addStretch(1)
        self.btn_symmetrize = QPushButton(tr("sym.symmetrize"))
        self.btn_symmetrize.setToolTip(tr("sym.symmetrize_tip"))
        self.btn_symmetrize.clicked.connect(self.symmetrize)
        buttons.addWidget(self.btn_symmetrize)
        btn_close = QPushButton(tr("sym.close"))
        btn_close.clicked.connect(self.close)
        buttons.addWidget(btn_close)
        lay.addLayout(buttons)

    # ------------------------------------------------------------------ API
    @property
    def tolerance(self) -> float:
        return float(self.spin_tol.value())

    def set_molecule(self, mol: Molecule | None, *, keep_status: bool = False) -> None:
        self._mol = mol
        if not keep_status:
            self.lbl_status.setText("")
        self._auto_detect()

    def detect(self) -> None:
        mol = self._mol
        if mol is None or mol.natoms == 0:
            self.elements = None
            self.lbl_group.setText("–")
            self.lbl_order.setText("")
            self.lbl_elements.setText(tr("sym.no_structure"))
            self.btn_symmetrize.setEnabled(False)
            self._emit_elements()
            return
        coords = np.asarray(mol.coords, dtype=np.float64)
        group = detect_point_group(mol.symbols, coords, self.tolerance)
        self.elements = symmetry_elements(mol.symbols, coords, self.tolerance, group)
        self.lbl_group.setText(_pretty(group.name))
        if group.name == "Kh":
            self.lbl_order.setText(tr("sym.atom"))
        elif self.elements.order == 0:
            self.lbl_order.setText(tr("sym.order_inf"))
        else:
            self.lbl_order.setText(tr("sym.order", n=self.elements.order))
        parts = [("E", 1)] + self.elements.summary()
        text = ", ".join(_pretty(k) if n == 1 else f"{n} {_pretty(k)}" for k, n in parts)
        self.lbl_elements.setText(tr("sym.elements", text=text) if len(parts) > 1 else
                                  tr("sym.elements", text=tr("sym.none")))
        self.btn_symmetrize.setEnabled(group.name not in ("C1", "Kh"))
        self._emit_elements()

    def symmetrize(self) -> None:
        mol = self._mol
        if mol is None:
            return
        try:
            res = symmetrize(mol.symbols, np.asarray(mol.coords, dtype=np.float64), self.tolerance)
        except SymmetrizeError as exc:
            self.lbl_status.setText(tr("sym.failed", group=str(exc)))
            return
        if res.group.name in ("C1", "Kh"):
            self.lbl_status.setText(tr("sym.nothing"))
            return
        # the main window applies the edit synchronously and refreshes this dialog (which clears
        # the status line), so the message goes in afterwards
        self.symmetrize_requested.emit(res.coords)
        self.lbl_status.setText(tr("sym.done", group=_pretty(res.group.name), max=res.max_shift,
                                   rms=res.rms_shift))

    # ------------------------------------------------------------------ internals
    def _on_preset(self, _index: int) -> None:
        tol = self.combo_tol.currentData()
        if tol is not None:
            self.spin_tol.setValue(float(tol))

    def _auto_detect(self) -> None:
        big = self._mol is not None and self._mol.natoms > AUTO_DETECT_MAX_ATOMS
        self.btn_detect.setVisible(big)
        if big:
            self.elements = None
            self.lbl_group.setText("?")
            self.lbl_order.setText("")
            self.lbl_elements.setText(tr("sym.too_big", n=AUTO_DETECT_MAX_ATOMS))
            self.btn_symmetrize.setEnabled(True)
            self._emit_elements()
            return
        self.detect()

    def _emit_elements(self) -> None:
        if not self.isVisible():
            return
        self.elements_changed.emit(self.elements)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.elements_changed.emit(self.elements)

    def hideEvent(self, event) -> None:  # noqa: N802
        self.elements_changed.emit(None)
        super().hideEvent(event)
