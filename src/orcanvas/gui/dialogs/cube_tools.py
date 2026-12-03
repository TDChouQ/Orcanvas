"""2-D slice contour plots of a cube, and cube arithmetic (Σ cₖ·Vₖ, |ψ|²)."""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from orcanvas.analysis.cube_ops import (
    CubeOpError,
    combine,
    integrate,
    plane_axis,
    plane_best_fit,
    plane_from_atoms,
    project_atoms,
    slice_values,
    square,
)
from orcanvas.core.elements import get_element
from orcanvas.gui.i18n import tr
from orcanvas.gui.mpl_config import configure_matplotlib
from orcanvas.io.cube import CubeData, CubeFormatError, read_cube, write_cube


def contour_levels(values: np.ndarray, mode: str, n: int) -> np.ndarray:
    """Contour levels: ``linear`` — n levels each side of zero up to max |v| (zero left out
    for signed data); ``log`` — positive levels 0.001·2ᵏ (densities)."""
    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return np.array([0.0, 1.0])
    top = float(np.max(np.abs(finite)))
    if top <= 0:
        return np.array([0.0, 1.0])
    if mode == "log":
        lv = 0.001 * 2.0 ** np.arange(0, 40)
        lv = lv[lv <= top]
        return lv if lv.size >= 2 else np.linspace(top / n, top, n)
    signed = float(finite.min()) < -0.05 * top
    pos = np.linspace(top / n, top, n) * 0.98
    return np.concatenate([-pos[::-1], pos]) if signed else pos


class SliceDialog(QDialog):
    """Contour plot of a cube on a plane (molecular plane, three atoms, or ⟂ x/y/z)."""

    def __init__(self, cube: CubeData, label: str, index: int = 0, index_base: int = 0,
                 selected: list[int] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        configure_matplotlib()
        self.setWindowTitle(tr("slice.title", label=label))
        self.resize(900, 640)
        self.cube = cube
        self.label = label
        self.index = index
        self.base = index_base
        self._last: tuple | None = None
        nat = cube.molecule.natoms
        sel = [i for i in (selected or []) if i < nat]

        root = QHBoxLayout(self)
        side = QFormLayout()
        root.addLayout(side, 0)
        self.combo_plane = QComboBox()
        self.combo_plane.addItem(tr("slice.plane.fit"), "fit")
        self.combo_plane.addItem(tr("slice.plane.atoms"), "atoms")
        for ax in ("x", "y", "z"):
            self.combo_plane.addItem(tr("slice.plane.axis", axis=ax), ax)
        side.addRow(tr("slice.plane"), self.combo_plane)
        arow = QHBoxLayout()
        self.spin_atoms = []
        for k in range(3):
            sp = QSpinBox()
            sp.setRange(self.base, nat - 1 + self.base)
            sp.setValue((sel[k] if len(sel) >= 3 else min(k, nat - 1)) + self.base)
            sp.valueChanged.connect(self.redraw)
            self.spin_atoms.append(sp)
            arow.addWidget(sp)
        side.addRow(tr("slice.atoms"), arow)
        if len(sel) >= 3:
            self.combo_plane.setCurrentIndex(1)
        self.spin_offset = QDoubleSpinBox()
        self.spin_offset.setRange(-20.0, 20.0)
        self.spin_offset.setDecimals(2)
        self.spin_offset.setSingleStep(0.1)
        self.spin_offset.setSuffix(" Å")
        side.addRow(tr("slice.offset"), self.spin_offset)
        self.spin_half = QDoubleSpinBox()
        self.spin_half.setRange(0.5, 50.0)
        self.spin_half.setDecimals(1)
        self.spin_half.setSuffix(" Å")
        extent = np.linalg.norm((np.array(cube.shape) - 1)[:, None] * cube.axes, axis=1)
        self.spin_half.setValue(round(float(0.5 * np.min(extent)), 1))
        side.addRow(tr("slice.half"), self.spin_half)
        self.combo_mode = QComboBox()
        self.combo_mode.addItem(tr("slice.mode.linear"), "linear")
        self.combo_mode.addItem(tr("slice.mode.log"), "log")
        self.combo_mode.setCurrentIndex(1 if (cube.kind == "density" and not cube.is_signed) else 0)
        side.addRow(tr("slice.levels"), self.combo_mode)
        self.spin_n = QSpinBox()
        self.spin_n.setRange(2, 40)
        self.spin_n.setValue(10)
        side.addRow(tr("slice.n"), self.spin_n)
        self.chk_fill = QCheckBox(tr("slice.fill"))
        self.chk_fill.setChecked(True)
        self.chk_atoms = QCheckBox(tr("slice.show_atoms"))
        self.chk_atoms.setChecked(True)
        side.addRow("", self.chk_fill)
        side.addRow("", self.chk_atoms)
        self.lbl_info = QLabel("")
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setStyleSheet("color: #475569;")
        side.addRow(self.lbl_info)
        brow = QHBoxLayout()
        self.btn_png = QPushButton(tr("spec.export_plot"))
        self.btn_csv = QPushButton(tr("spec.export_csv"))
        self.btn_png.clicked.connect(self._export_plot)
        self.btn_csv.clicked.connect(self._export_csv)
        brow.addWidget(self.btn_png)
        brow.addWidget(self.btn_csv)
        side.addRow(brow)

        for w in (self.combo_plane, self.combo_mode):
            w.currentIndexChanged.connect(self.redraw)
        for w in (self.spin_offset, self.spin_half, self.spin_n):
            w.valueChanged.connect(self.redraw)
        for w in (self.chk_fill, self.chk_atoms):
            w.toggled.connect(self.redraw)

        self.figure = Figure(figsize=(6, 6), dpi=100)
        self.canvas = FigureCanvasQTAgg(self.figure)
        root.addWidget(self.canvas, 1)
        self.redraw()

    def plane(self):
        kind = self.combo_plane.currentData()
        mol = self.cube.molecule
        for sp in self.spin_atoms:
            sp.setEnabled(kind == "atoms")
        if kind == "atoms":
            i, j, k = (sp.value() - self.base for sp in self.spin_atoms)
            p = plane_from_atoms(mol.coords, i, j, k)
        elif kind == "fit":
            p = plane_best_fit(mol.coords)
        else:
            p = plane_axis(self.cube, kind)
        p.centre = p.centre + self.spin_offset.value() * p.normal
        return p

    def redraw(self) -> None:
        self.figure.clear()
        ax = self.figure.add_subplot(111)
        try:
            plane = self.plane()
        except CubeOpError:
            self.lbl_info.setText(tr("slice.collinear"))
            self.canvas.draw_idle()
            return
        half = self.spin_half.value()
        s, t, vals = slice_values(self.cube, plane, half, n=220, index=self.index)
        self._last = (s, t, vals)
        levels = contour_levels(vals, str(self.combo_mode.currentData()), self.spin_n.value())
        signed = bool(np.nanmin(vals) < 0) if np.isfinite(vals).any() else False
        if self.chk_fill.isChecked():
            if signed:
                top = float(np.nanmax(np.abs(vals))) or 1.0
                # same convention as the isosurfaces: positive blue, negative red
                ax.contourf(s, t, vals, levels=60, cmap="RdBu", vmin=-top, vmax=top)
            else:
                ax.contourf(s, t, np.log10(np.clip(vals, 1e-6, None)) if self.combo_mode.currentData() == "log"
                            else vals, levels=60, cmap="Blues")
        neg = levels[levels < 0]
        pos = levels[levels > 0]
        if neg.size:
            ax.contour(s, t, vals, levels=neg, colors="#b91c1c", linewidths=0.8, linestyles="dashed")
        if pos.size:
            ax.contour(s, t, vals, levels=pos, colors="#1d4ed8" if signed else "#0f172a", linewidths=0.8)
        if signed:
            ax.contour(s, t, vals, levels=[0.0], colors="#64748b", linewidths=0.5, linestyles="dotted")
        if self.chk_atoms.isChecked():
            for i, x, y, d in project_atoms(self.cube.molecule.coords, plane):
                if abs(x) <= half and abs(y) <= half:
                    sym = self.cube.molecule.symbols[i]
                    ax.plot([x], [y], "o", ms=6, color=get_element(sym).color, mec="#0f172a", mew=0.6)
                    ax.annotate(f"{sym}{i + self.base}", (x, y), xytext=(4, 4), textcoords="offset points",
                                fontsize=8, color="#0f172a")
        ax.set_aspect("equal")
        ax.set_xlim(-half, half)
        ax.set_ylim(-half, half)
        ax.set_xlabel(tr("slice.xlabel"))
        ax.set_ylabel(tr("slice.ylabel"))
        ax.set_title(self.label, fontsize=9)
        self.figure.tight_layout()
        self.canvas.draw_idle()
        lv = ", ".join(f"{v:.3g}" for v in pos[:6]) + (" …" if pos.size > 6 else "")
        self.lbl_info.setText(tr("slice.info", lo=float(np.nanmin(vals)), hi=float(np.nanmax(vals)), levels=lv))

    def _export_plot(self) -> None:
        from orcanvas.gui.panels.spectrum import export_figure

        path, chosen = QFileDialog.getSaveFileName(self, tr("dialog.export_plot_title"), "",
                                                   tr("dialog.export_plot_filter"))
        if path:
            export_figure(self.figure, path, chosen or "")

    def write_csv(self, path: str | Path) -> None:
        if self._last is None:
            return
        s, t, vals = self._last
        with open(path, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["s_A", "t_A", "value"])
            for j, tv in enumerate(t):
                for i, sv in enumerate(s):
                    v = vals[j, i]
                    w.writerow([f"{sv:.4f}", f"{tv:.4f}", "" if not np.isfinite(v) else f"{v:.6e}"])

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("dialog.export_csv_title"), "", tr("dialog.export_csv_filter"))
        if path:
            self.write_csv(path)


class CubeMathDialog(QDialog):
    """Linear combination of cube data sets (difference densities etc.) or |ψ|²."""

    #: (CubeData, label) to show in the orbitals panel
    result_ready = Signal(object, str)

    def __init__(self, sources: list[tuple[str, CubeData]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("cmath.title"))
        self.resize(620, 420)
        #: (label, cube, data-set index)
        self.sources: list[tuple[str, CubeData, int]] = []
        for label, cube in sources:
            self._add_source(label, cube)
        self.result: CubeData | None = None

        lay = QVBoxLayout(self)
        hint = QLabel(tr("cmath.hint"))
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #475569;")
        lay.addWidget(hint)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([tr("cmath.coef"), tr("cmath.cube")])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.btn_add_file = QPushButton(tr("cmath.add_file"))
        self.btn_add_file.clicked.connect(self._add_file)
        self.btn_add_term = QPushButton(tr("cmath.add_term"))
        self.btn_add_term.clicked.connect(lambda: self.add_term(1.0, 0))
        self.btn_remove = QPushButton(tr("cmath.remove"))
        self.btn_remove.clicked.connect(self._remove_term)
        self.combo_op = QComboBox()
        self.combo_op.addItem(tr("cmath.op.sum"), "sum")
        self.combo_op.addItem(tr("cmath.op.square"), "square")
        self.combo_op.currentIndexChanged.connect(self._on_op)
        for w in (self.btn_add_file, self.btn_add_term, self.btn_remove):
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(QLabel(tr("cmath.op")))
        row.addWidget(self.combo_op)
        lay.addLayout(row)
        self.lbl_result = QLabel("")
        self.lbl_result.setWordWrap(True)
        lay.addWidget(self.lbl_result)
        brow = QHBoxLayout()
        brow.addStretch(1)
        self.btn_compute = QPushButton(tr("cmath.compute"))
        self.btn_compute.clicked.connect(self.compute)
        self.btn_save = QPushButton(tr("orb.save_cube"))
        self.btn_save.clicked.connect(self._save)
        self.btn_save.setEnabled(False)
        brow.addWidget(self.btn_compute)
        brow.addWidget(self.btn_save)
        lay.addLayout(brow)
        # default: first − second when two or more are known, else the first alone
        self.add_term(1.0, 0)
        if len(self.sources) > 1:
            self.add_term(-1.0, 1)

    def _add_source(self, label: str, cube: CubeData) -> None:
        if len(cube.volumes) == 1:
            self.sources.append((label, cube, 0))
        else:
            for k in range(len(cube.volumes)):
                oid = cube.orbital_ids[k] if k < len(cube.orbital_ids) else k + 1
                self.sources.append((f"{label} #{oid}", cube, k))

    def _source_combo(self, current: int) -> QComboBox:
        cb = QComboBox()
        for label, _c, _k in self.sources:
            cb.addItem(label)
        cb.setCurrentIndex(max(0, min(current, len(self.sources) - 1)))
        return cb

    def add_term(self, coef: float, source: int) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        sp = QDoubleSpinBox()
        sp.setRange(-1000.0, 1000.0)
        sp.setDecimals(4)
        sp.setValue(coef)
        self.table.setCellWidget(r, 0, sp)
        self.table.setCellWidget(r, 1, self._source_combo(source))

    def _refresh_combos(self) -> None:
        for r in range(self.table.rowCount()):
            old = self.table.cellWidget(r, 1)
            cur = old.currentIndex() if old is not None else 0
            self.table.setCellWidget(r, 1, self._source_combo(cur))

    def add_cube_file(self, path: str | Path) -> bool:
        try:
            cube = read_cube(path)
        except (OSError, CubeFormatError) as exc:
            QMessageBox.warning(self, tr("cmath.title"), str(exc))
            return False
        self._add_source(Path(path).name, cube)
        self._refresh_combos()
        return True

    def _add_file(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr("cmath.add_file"), "", "Cube (*.cube *.cub)")
        for p in paths:
            self.add_cube_file(p)

    def _remove_term(self) -> None:
        r = self.table.currentRow()
        if r >= 0 and self.table.rowCount() > 1:
            self.table.removeRow(r)

    def _on_op(self) -> None:
        sq = self.combo_op.currentData() == "square"
        while sq and self.table.rowCount() > 1:
            self.table.removeRow(self.table.rowCount() - 1)
        self.btn_add_term.setEnabled(not sq)

    def terms(self) -> list[tuple[float, CubeData, int]]:
        out = []
        for r in range(self.table.rowCount()):
            coef = self.table.cellWidget(r, 0).value()
            label, cube, k = self.sources[self.table.cellWidget(r, 1).currentIndex()]
            out.append((coef, cube, k))
        return out

    def term_labels(self) -> list[tuple[float, str]]:
        return [(self.table.cellWidget(r, 0).value(), self.sources[self.table.cellWidget(r, 1).currentIndex()][0])
                for r in range(self.table.rowCount())]

    def compute(self) -> CubeData | None:
        if not self.sources:
            return None
        terms = self.terms()
        names = self.term_labels()
        if self.combo_op.currentData() == "square":
            c, cube, k = terms[0]
            res = square(cube, k)
            if c != 1.0:
                res.volumes[0] *= c * c
            label = f"|{names[0][1]}|²"
        else:
            label = " ".join(f"{'+' if c >= 0 else '−'} {abs(c):g}×{n}" for c, n in names).lstrip("+ ")
            res = combine(terms, title=f"Orcanvas: {label}"[:80])
        self.result = res
        it = integrate(res)
        self.lbl_result.setText(tr("cmath.integral", total=it.total, pos=it.positive, neg=it.negative))
        self.btn_save.setEnabled(True)
        self.result_ready.emit(res, label)
        return res

    def _save(self) -> None:
        if self.result is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("orb.save_cube"), "", "Cube (*.cube)")
        if path:
            write_cube(path, self.result)
