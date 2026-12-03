"""Superpose several structures on the first one and compare them in one 3-D view."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from orcanvas.analysis.align import AlignError, align
from orcanvas.core.molecule import Frame, Molecule
from orcanvas.gui.i18n import tr

#: one colour per structure (the reference is the first)
PALETTE = ("#475569", "#2563eb", "#dc2626", "#16a34a", "#d97706", "#7c3aed", "#0891b2", "#db2777", "#65a30d",
           "#9333ea")


class OverlayDialog(QDialog):
    def __init__(self, entries: list[tuple[str, Molecule]] | None = None, parent: QWidget | None = None,
                 *, with_view: bool = True, index_base: int = 0) -> None:
        super().__init__(parent)
        self.index_base = index_base
        self.setWindowTitle(tr("ovl.title"))
        self.resize(1100, 640)
        #: (label, molecule as loaded)
        self.entries: list[tuple[str, Molecule]] = []
        #: aligned coordinates per entry (None where it could not be aligned) and the results
        self.results: list = []
        self._last_dir = ""

        root = QHBoxLayout(self)
        left = QVBoxLayout()
        root.addLayout(left, 0)
        hint = QLabel(tr("ovl.hint"))
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #475569;")
        left.addWidget(hint)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([tr("ovl.col.file"), tr("ovl.col.atoms"), tr("ovl.col.rmsd"),
                                              tr("ovl.col.max")])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setMinimumWidth(430)
        left.addWidget(self.table, 1)
        self.chk_heavy = QCheckBox(tr("ovl.heavy"))
        self.chk_heavy.toggled.connect(lambda _on: self.recompute())
        left.addWidget(self.chk_heavy)
        row = QHBoxLayout()
        self.btn_add = QPushButton(tr("ovl.add"))
        self.btn_add.clicked.connect(self._add_files)
        self.btn_remove = QPushButton(tr("ovl.remove"))
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_ref = QPushButton(tr("ovl.make_ref"))
        self.btn_ref.clicked.connect(self._make_reference)
        self.btn_export = QPushButton(tr("ovl.export"))
        self.btn_export.clicked.connect(self._export)
        #: () -> [(label, Molecule)] of the structures open in the window's other tabs
        self.tabs_provider = None
        self.btn_tabs = QPushButton(tr("ovl.add_tabs"))
        self.btn_tabs.setToolTip(tr("ovl.add_tabs_tip"))
        self.btn_tabs.clicked.connect(self.add_open_tabs)
        self.btn_tabs.setVisible(False)
        for b in (self.btn_add, self.btn_tabs, self.btn_remove, self.btn_ref, self.btn_export):
            row.addWidget(b)
        left.addLayout(row)

        self.plotter = None
        if with_view:
            from pyvistaqt import QtInteractor

            self.plotter = QtInteractor(self)
            self.plotter.set_background("#f1f5f9")
            root.addWidget(self.plotter.interactor, 1)
        for label, mol in entries or []:
            self.add_structure(label, mol)

    # ------------------------------------------------------------------ data
    def add_structure(self, label: str, mol: Molecule) -> None:
        self.entries.append((label, mol.copy()))
        self.recompute()

    def set_tabs_provider(self, provider) -> None:
        self.tabs_provider = provider
        self.btn_tabs.setVisible(provider is not None)

    def add_open_tabs(self) -> int:
        """Add the structures of the window's other tabs (each once)."""
        if self.tabs_provider is None:
            return 0
        have = {label for label, _ in self.entries}
        n = 0
        for label, mol in self.tabs_provider():
            if label not in have and mol is not None and mol.natoms:
                self.add_structure(label, mol)
                have.add(label)
                n += 1
        return n

    def add_file(self, path: str | Path) -> bool:
        from orcanvas.io.registry import load_file

        try:
            doc = load_file(path)
        except Exception as exc:  # noqa: BLE001 - shown to the user
            QMessageBox.warning(self, tr("ovl.title"), f"{Path(path).name}: {exc}")
            return False
        if doc.molecule is None:
            return False
        self._last_dir = str(Path(path).parent)
        if doc.ensemble and len(doc.frames) > 1:      # a GOAT ensemble: every conformer
            for k, fr in enumerate(doc.frames):
                self.entries.append((f"{Path(path).name} #{doc.ensemble[k][0]}", fr.molecule.copy()))
            self.recompute()
        else:
            self.add_structure(Path(path).name, doc.molecule)
        return True

    def recompute(self) -> None:
        self.results = []
        if not self.entries:
            self._fill()
            return
        ref = self.entries[0][1]
        heavy = self.chk_heavy.isChecked()
        for k, (_label, mol) in enumerate(self.entries):
            if k == 0:
                self.results.append(None)
                continue
            try:
                self.results.append(align(mol, ref, heavy_only=heavy))
            except AlignError as exc:
                self.results.append(str(exc))
        self._fill()
        self._draw()

    def aligned(self, k: int) -> np.ndarray | None:
        if k == 0:
            return np.asarray(self.entries[0][1].coords, dtype=np.float64)
        r = self.results[k] if k < len(self.results) else None
        return None if r is None or isinstance(r, str) else r.coords

    def _fill(self) -> None:
        self.table.setRowCount(len(self.entries))
        for k, (label, mol) in enumerate(self.entries):
            res = self.results[k] if k < len(self.results) else None
            if k == 0:
                rmsd, mx = tr("ovl.reference"), ""
            elif isinstance(res, str):
                rmsd, mx = tr(f"ovl.err.{res}"), ""
            else:
                rmsd, mx = f"{res.rmsd:.3f}", f"{res.max_dev:.3f} ({mol.symbols[res.worst_atom]}{res.worst_atom + self.index_base})"
            for c, v in enumerate((label, str(mol.natoms), rmsd, mx)):
                item = QTableWidgetItem(v)
                if c == 0:
                    item.setForeground(QBrush(QColor(PALETTE[k % len(PALETTE)])))
                else:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(k, c, item)

    def _draw(self) -> None:
        if self.plotter is None:
            return
        import pyvista as pv

        self.plotter.clear()
        for k, (_label, mol) in enumerate(self.entries):
            xyz = self.aligned(k)
            if xyz is None:
                continue
            colour = PALETTE[k % len(PALETTE)]
            m = Molecule(list(mol.symbols), xyz)
            bonds = [(i, j) for i, j, o in m.ensure_bonds() if o >= 1.0]
            if bonds:
                lines = np.hstack([[2, i, j] for i, j in bonds])
                poly = pv.PolyData(xyz, lines=lines)
                self.plotter.add_mesh(poly.tube(radius=0.07 if k == 0 else 0.05), color=colour,
                                      opacity=1.0 if k == 0 else 0.85, smooth_shading=True, reset_camera=False)
            heavy = np.array([s.upper() != "H" for s in mol.symbols])
            if heavy.any():
                self.plotter.add_mesh(pv.PolyData(xyz[heavy]), color=colour, point_size=11 if k == 0 else 8,
                                      render_points_as_spheres=True, reset_camera=False)
        self.plotter.reset_camera()
        self.plotter.render()

    # ------------------------------------------------------------------ actions
    def _add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr("ovl.add"), self._last_dir, tr("ovl.filter"))
        for p in paths:
            self.add_file(p)

    def _remove_selected(self) -> None:
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            del self.entries[r]
        self.recompute()

    def _make_reference(self) -> None:
        r = self.table.currentRow()
        if r > 0:
            self.entries.insert(0, self.entries.pop(r))
            self.recompute()

    def write_xyz(self, path: str | Path) -> int:
        from orcanvas.io.xyz import write_xyz

        frames = []
        for k, (label, mol) in enumerate(self.entries):
            xyz = self.aligned(k)
            if xyz is not None:
                frames.append(Frame(molecule=Molecule(list(mol.symbols), xyz), comment=label))
        write_xyz(path, frames)
        return len(frames)

    def _export(self) -> None:
        if not self.entries:
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("ovl.export"), self._last_dir, "XYZ (*.xyz)")
        if path:
            self.write_xyz(path)

    def _close_view(self) -> None:
        if self.plotter is not None:
            self.plotter.close()
            self.plotter = None

    def done(self, result: int) -> None:  # noqa: D401 - Qt override
        """Esc and the close button both end here: free the 3-D view."""
        self._close_view()
        super().done(result)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._close_view()
        super().closeEvent(event)
