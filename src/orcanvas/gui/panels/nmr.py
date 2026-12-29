"""NMR page of the Spectra tab: shieldings → chemical shifts against a reference, stick /
broadened spectrum, equivalent nuclei merged, spin-spin couplings."""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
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

from orcanvas.core.spectra import broaden
from orcanvas.gui.i18n import tr
from orcanvas.gui.mpl_config import keep_layout, style_publication_axes
from orcanvas.io.orca_types import NmrShielding

#: most common NMR isotope of each element (label only)
ISOTOPES = {"H": "¹H", "Li": "⁷Li", "B": "¹¹B", "C": "¹³C", "N": "¹⁵N", "O": "¹⁷O", "F": "¹⁹F", "Na": "²³Na",
            "Al": "²⁷Al", "Si": "²⁹Si", "P": "³¹P", "S": "³³S", "Cl": "³⁵Cl", "Se": "⁷⁷Se", "Sn": "¹¹⁹Sn",
            "Pt": "¹⁹⁵Pt", "Cd": "¹¹³Cd", "Hg": "¹⁹⁹Hg"}
_SUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")


def isotope_mathtext(el: str) -> str:
    """"¹⁹F" as matplotlib mathtext: CJK UI fonts (Microsoft YaHei) lack most superscript digits."""
    lab = ISOTOPES.get(el, el)
    mass = "".join(c for c in lab if c in "⁰¹²³⁴⁵⁶⁷⁸⁹").translate(_SUP)
    return f"$^{{{mass}}}${el}" if mass else el


#: usual experimental reference compound per element (shown as a hint)
REFERENCE_COMPOUND = {"H": "TMS", "C": "TMS", "Si": "TMS", "F": "CFCl₃", "P": "85% H₃PO₄", "Li": "LiCl (aq)",
                      "B": "BF₃·OEt₂", "N": "CH₃NO₂", "O": "H₂O", "Na": "NaCl (aq)", "Al": "Al(H₂O)₆³⁺",
                      "Se": "Me₂Se", "Sn": "Me₄Sn"}


def merge_equivalent(atoms: list[int], values: np.ndarray, tol: float) -> list[tuple[float, list[int]]]:
    """Group nuclei whose values differ by at most ``tol`` (chain-linked after sorting):
    ``[(mean value, [atoms]), …]``. ``tol <= 0`` keeps every nucleus separate."""
    order = np.argsort(values)
    groups: list[tuple[list[float], list[int]]] = []
    for k in order:
        v = float(values[k])
        if groups and tol > 0 and v - groups[-1][0][-1] <= tol:
            groups[-1][0].append(v)
            groups[-1][1].append(atoms[k])
        else:
            groups.append(([v], [atoms[k]]))
    return [(float(np.mean(vs)), sorted(ats)) for vs, ats in groups]


def reference_from_output(path: str | Path, element: str) -> float | None:
    """Mean isotropic shielding of ``element`` in an ORCA NMR output (a reference molecule)."""
    from orcanvas.io.outputs import parse_output

    rows = [r.isotropic for r in parse_output(Path(path)).nmr_shieldings if r.element == element]
    return float(np.mean(rows)) if rows else None


class NmrPanel(QWidget):
    """Emits :attr:`atoms_selected` when a peak or a table row is clicked."""

    atoms_selected = Signal(list)
    status_message = Signal(str)
    #: the user changed a reference shielding: (element, value or None)
    reference_changed = Signal(str, object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._shield: list[NmrShielding] = []
        self._couplings: dict[tuple[int, int], float] = {}
        self._refs: dict[str, float] = {}
        self._ref_source: dict[str, str] = {}
        self._symbols: list[str] = []
        self._groups: list[tuple[float, list[int]]] = []
        self._base = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        g = QGridLayout()
        g.addWidget(QLabel(tr("nmr.nucleus")), 0, 0)
        self.combo_el = QComboBox()
        self.combo_el.currentIndexChanged.connect(self._on_element)
        g.addWidget(self.combo_el, 0, 1)
        self.chk_ref = QCheckBox(tr("nmr.use_reference"))
        self.chk_ref.toggled.connect(self._on_ref_toggled)
        g.addWidget(self.chk_ref, 0, 2)
        g.addWidget(QLabel(tr("nmr.sigma_ref")), 1, 0)
        self.spin_ref = QDoubleSpinBox()
        self.spin_ref.setRange(-5000.0, 10000.0)
        self.spin_ref.setDecimals(3)
        self.spin_ref.setSuffix(" ppm")
        self.spin_ref.setKeyboardTracking(False)
        self.spin_ref.valueChanged.connect(self._on_ref_value)
        g.addWidget(self.spin_ref, 1, 1)
        self.btn_ref_file = QPushButton(tr("nmr.ref_from_file"))
        self.btn_ref_file.setToolTip(tr("nmr.ref_from_file_tip"))
        self.btn_ref_file.clicked.connect(self._reference_from_file)
        g.addWidget(self.btn_ref_file, 1, 2)
        self.lbl_ref = QLabel("")
        self.lbl_ref.setWordWrap(True)
        self.lbl_ref.setStyleSheet("color: #64748b;")
        g.addWidget(self.lbl_ref, 2, 0, 1, 3)
        g.addWidget(QLabel(tr("nmr.merge")), 3, 0)
        self.spin_tol = QDoubleSpinBox()
        self.spin_tol.setRange(0.0, 50.0)
        self.spin_tol.setDecimals(2)
        self.spin_tol.setSingleStep(0.05)
        self.spin_tol.setValue(0.05)
        self.spin_tol.setSuffix(" ppm")
        self.spin_tol.setToolTip(tr("nmr.merge_tip"))
        self.spin_tol.valueChanged.connect(self._replot)
        g.addWidget(self.spin_tol, 3, 1)
        self.chk_broad = QCheckBox(tr("nmr.broaden"))
        self.chk_broad.toggled.connect(self._replot)
        g.addWidget(self.chk_broad, 3, 2)
        root.addLayout(g)

        self.figure = Figure(figsize=(4.8, 3.0), dpi=100)
        self.canvas = FigureCanvasQTAgg(self.figure)
        keep_layout(self.canvas, pad=1.0)
        self.canvas.setMinimumHeight(220)
        self.canvas.mpl_connect("button_press_event", self._on_click)
        root.addWidget(self.canvas, 1)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels([tr("nmr.col.atoms"), tr("nmr.col.n"), tr("nmr.col.sigma"),
                                              tr("nmr.col.delta"), tr("nmr.col.aniso")])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.itemSelectionChanged.connect(self._on_table_selection)
        self.table.setMaximumHeight(170)
        root.addWidget(self.table)

        self.lbl_j = QLabel(tr("nmr.couplings"))
        root.addWidget(self.lbl_j)
        self.table_j = QTableWidget(0, 2)
        self.table_j.setHorizontalHeaderLabels([tr("nmr.col.pair"), tr("nmr.col.j")])
        self.table_j.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table_j.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table_j.setMaximumHeight(130)
        root.addWidget(self.table_j)

        row = QHBoxLayout()
        self.btn_export_plot = QPushButton(tr("spec.export_plot"))
        self.btn_export_plot.clicked.connect(self._export_plot)
        self.btn_export_csv = QPushButton(tr("spec.export_csv"))
        self.btn_export_csv.clicked.connect(self._export_csv)
        row.addWidget(self.btn_export_plot)
        row.addWidget(self.btn_export_csv)
        root.addLayout(row)

    # ------------------------------------------------------------------ data in
    def set_references(self, refs: dict[str, float]) -> None:
        """Reference shieldings remembered in the settings (``{element: σ_ref}``)."""
        self._refs = dict(refs)

    def set_atom_index_base(self, base: int) -> None:
        base = 1 if base == 1 else 0
        if base != self._base or self._shield:
            self._base = base
            self._replot()         # nothing to redraw at start-up (no data yet)

    def set_data(self, shieldings: list[NmrShielding], couplings: dict[tuple[int, int], float],
                 symbols: list[str]) -> None:
        self._shield = list(shieldings)
        self._couplings = dict(couplings)
        self._symbols = list(symbols)
        els = []
        for r in self._shield:
            if r.element not in els:
                els.append(r.element)
        for pair in sorted(self._couplings):      # a couplings-only run still gets a per-element J table
            for i in pair:
                e = self._sym(i)
                if e and e not in els:
                    els.append(e)
        # H, then C, then the rest in order of appearance
        els = sorted(els, key=lambda e: {"H": 0, "C": 1}.get(e, 2))    # sorted() is stable
        self.combo_el.blockSignals(True)
        self.combo_el.clear()
        for e in els:
            self.combo_el.addItem(ISOTOPES.get(e, e), e)
        self.combo_el.blockSignals(False)
        self._on_element()

    def element(self) -> str:
        return str(self.combo_el.currentData() or "")

    # ------------------------------------------------------------------ reference
    def _on_element(self, *_a) -> None:
        el = self.element()
        has_ref = el in self._refs
        for w in (self.chk_ref, self.spin_ref):
            w.blockSignals(True)
        self.chk_ref.setChecked(has_ref)
        self.spin_ref.setValue(self._refs.get(el, 0.0))
        for w in (self.chk_ref, self.spin_ref):
            w.blockSignals(False)
        self._update_ref_label()
        had_selection = self.table.selectionModel().hasSelection()
        self.table.clearSelection()          # rows now mean other atoms; reselecting row 0 must re-emit
        if had_selection:
            self.atoms_selected.emit([])
        self._replot()

    def _update_ref_label(self) -> None:
        el = self.element()
        self.spin_ref.setEnabled(self.chk_ref.isChecked())
        comp = REFERENCE_COMPOUND.get(el)
        src = self._ref_source.get(el)
        parts = []
        if comp:
            parts.append(tr("nmr.ref_usual", compound=comp))
        if src:
            parts.append(tr("nmr.ref_from", file=src))
        if not self.chk_ref.isChecked():
            parts.append(tr("nmr.showing_sigma"))
        self.lbl_ref.setText("  ".join(parts))

    def set_reference(self, element: str, value: float | None, source: str = "") -> None:
        if value is None:
            self._refs.pop(element, None)
        else:
            self._refs[element] = float(value)
        if source:
            self._ref_source[element] = source
        self.reference_changed.emit(element, value)
        if element == self.element():
            self._on_element()

    def _on_ref_toggled(self, on: bool) -> None:
        self.set_reference(self.element(), self.spin_ref.value() if on else None)

    def _on_ref_value(self, v: float) -> None:
        if self.chk_ref.isChecked():
            self.set_reference(self.element(), v)

    def _reference_from_file(self) -> None:
        el = self.element()
        if not el:
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("nmr.ref_from_file"), "", tr("nmr.ref_filter"))
        if not path:
            return
        try:
            v = reference_from_output(path, el)
        except Exception as exc:  # noqa: BLE001 - shown to the user
            QMessageBox.warning(self, tr("app.name"), tr("app.open_error_body", path=path, error=exc))
            return
        if v is None:
            QMessageBox.information(self, tr("app.name"), tr("nmr.ref_none_in_file", element=el, file=Path(path).name))
            return
        self.set_reference(el, v, Path(path).name)
        self.status_message.emit(tr("nmr.ref_set", element=el, value=v, file=Path(path).name))

    # ------------------------------------------------------------------ values & plot
    def values(self) -> tuple[list[int], np.ndarray, np.ndarray, np.ndarray]:
        """(atoms, σ, plotted value (δ or σ), anisotropy) of the current element."""
        el = self.element()
        rows = [r for r in self._shield if r.element == el]
        atoms = [r.atom for r in rows]
        sigma = np.array([r.isotropic for r in rows], dtype=float)
        aniso = np.array([r.anisotropy for r in rows], dtype=float)
        shown = (self._refs[el] - sigma) if (self.chk_ref.isChecked() and el in self._refs) else sigma
        return atoms, sigma, shown, aniso

    def _label(self, i: int) -> str:
        sym = self._symbols[i] if 0 <= i < len(self._symbols) else "?"
        return f"{sym}{i + self._base}"

    def _replot(self, *_a) -> None:
        self.figure.clear()
        ax = self.figure.add_subplot(111)
        self.ax = ax
        style_publication_axes(ax)
        atoms, sigma, shown, aniso = self.values()
        self._groups = merge_equivalent(atoms, shown, self.spin_tol.value()) if atoms else []
        use_delta = self.chk_ref.isChecked() and self.element() in self._refs
        if self._groups:
            xs = np.array([g[0] for g in self._groups])
            hs = np.array([len(g[1]) for g in self._groups], dtype=float)
            ax.vlines(xs, 0, hs, color="#2563eb", linewidth=1.8)
            span = max(1.0, float(np.ptp(xs)))
            if self.chk_broad.isChecked():
                x = np.linspace(xs.min() - 0.15 * span - 1, xs.max() + 0.15 * span + 1, 4000)
                fwhm = max(0.002 * span, 0.02)
                y = broaden(xs, hs, x, fwhm, "lorentzian")
                y *= hs.max() / max(y.max(), 1e-12)
                ax.plot(x, y, color="#0f172a", linewidth=1.0)
            for x0, h, (_, ats) in zip(xs, hs, self._groups):
                ax.annotate(",".join(self._label(a) for a in ats[:4]) + ("…" if len(ats) > 4 else ""),
                            (x0, h), xytext=(0, 3), textcoords="offset points", ha="center", va="bottom",
                            fontsize=7.5, color="#334155", rotation=90 if len(self._groups) > 8 else 0)
            pad = 0.08 * span + 0.5
            ax.set_xlim(xs.max() + pad, xs.min() - pad)       # NMR convention: high δ on the left
            ax.set_ylim(0, hs.max() * 1.35)
        else:
            ax.text(0.5, 0.5, tr("nmr.no_shielding"), transform=ax.transAxes, ha="center", va="center",
                    fontsize=9, color="#64748b")
            ax.set_yticks([])
        iso = isotope_mathtext(self.element())
        ax.set_xlabel(tr("nmr.xlabel_delta" if use_delta else "nmr.xlabel_sigma", iso=iso), fontsize=9.5)
        ax.set_ylabel(tr("nmr.ylabel"), fontsize=9.5)
        self.figure.tight_layout(pad=1.0)
        self.canvas.draw_idle()
        self._fill_tables(atoms, sigma, shown, aniso, use_delta)

    def _fill_tables(self, atoms, sigma, shown, aniso, use_delta: bool) -> None:
        idx = {a: k for k, a in enumerate(atoms)}
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._groups))
        for r, (_v, ats) in enumerate(self._groups):
            ks = [idx[a] for a in ats]
            cells = [", ".join(self._label(a) for a in ats), str(len(ats)), f"{np.mean(sigma[ks]):.3f}",
                     f"{np.mean(shown[ks]):.3f}" if use_delta else "—", f"{np.mean(aniso[ks]):.2f}"]
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                it.setData(Qt.ItemDataRole.UserRole, ats)
                self.table.setItem(r, c, it)
        self.table.blockSignals(False)
        el = self.element()
        pairs = [((i, j), v) for (i, j), v in sorted(self._couplings.items())
                 if el in (self._sym(i), self._sym(j))]
        self.lbl_j.setVisible(bool(self._couplings))
        self.table_j.setVisible(bool(self._couplings))
        self.table_j.setRowCount(len(pairs))
        for r, ((i, j), v) in enumerate(pairs):
            self.table_j.setItem(r, 0, QTableWidgetItem(f"{self._label(i)} – {self._label(j)}"))
            self.table_j.setItem(r, 1, QTableWidgetItem(f"{v:.2f}"))

    def _sym(self, i: int) -> str:
        return self._symbols[i] if 0 <= i < len(self._symbols) else ""

    # ------------------------------------------------------------------ interaction
    def _on_click(self, event) -> None:
        if event.inaxes is None or event.xdata is None or not self._groups:
            return
        xs = np.array([g[0] for g in self._groups])
        k = int(np.argmin(np.abs(xs - float(event.xdata))))
        self.table.selectRow(k)

    def _on_table_selection(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self.atoms_selected.emit(list(self._groups[rows[0].row()][1]))

    # ------------------------------------------------------------------ export
    def _export_plot(self) -> None:
        path, chosen = QFileDialog.getSaveFileName(self, tr("dialog.export_plot_title"), "",
                                                   tr("dialog.export_plot_filter"))
        if not path:
            return
        from orcanvas.gui.panels.spectrum import export_figure

        export_figure(self.figure, path, chosen or "")
        self.status_message.emit(tr("app.exported_file", filename=Path(path).name))

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("dialog.export_csv_title"), "", tr("dialog.export_csv_filter"))
        if not path:
            return
        self.write_csv(path)
        self.status_message.emit(tr("app.exported_file", filename=Path(path).name))

    def write_csv(self, path: str | Path) -> None:
        atoms, sigma, shown, aniso = self.values()
        el = self.element()
        use_delta = self.chk_ref.isChecked() and el in self._refs
        with open(path, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["atom", "element", "sigma_iso_ppm", "delta_ppm" if use_delta else "", "anisotropy_ppm",
                        f"sigma_ref={self._refs[el]:.4f}" if use_delta else ""])
            for k, a in enumerate(atoms):
                w.writerow([a + self._base, el, f"{sigma[k]:.4f}", f"{shown[k]:.4f}" if use_delta else "",
                            f"{aniso[k]:.4f}"])
            if self._couplings:
                w.writerow([])
                w.writerow(["atom_i", "atom_j", "J_iso_Hz"])
                for (i, j), v in sorted(self._couplings.items()):
                    w.writerow([i + self._base, j + self._base, f"{v:.4f}"])
