"""Orbital energy-level diagram (click a level to select it, double-click to plot it)."""

from __future__ import annotations

from dataclasses import dataclass

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
import numpy as np
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSpinBox, QVBoxLayout, QWidget

from orcanvas.core.units import HARTREE_TO_EV
from orcanvas.gui.i18n import tr
from orcanvas.gui.mpl_config import configure_matplotlib, keep_layout

OCC_COLOR = "#1d4ed8"
VIRT_COLOR = "#9ca3af"
PARTIAL_COLOR = "#0f766e"
HIGHLIGHT = "#f59e0b"
DEGENERACY_EV = 0.02
#: round partly occupied orbitals, levels further below them than this are core levels: left out,
#: or the active orbitals would be one thick line
CORE_EV = 40.0


@dataclass
class Level:
    index: int          # 0-based orbital number (ORCA numbering)
    spin: str           # "alpha" / "beta"
    energy_ev: float
    occupied: bool
    x0: float
    x1: float
    partial: bool = False      # fractional occupation


def level_layout(energies_eh, occupations, spin: str, homo: int | None, window: int,
                 column: float = 0.0, width: float = 1.0, partial: list[int] | None = None) -> list[Level]:
    """Levels HOMO−window … LUMO+window, degenerate ones side by side.  Without a HOMO: the same
    window round the partly occupied orbitals ``partial``, or every level."""
    en = np.asarray(energies_eh, dtype=float) * HARTREE_TO_EV
    occ = np.asarray(occupations, dtype=float)
    n = len(en)
    partial = partial or []
    if homo is None and partial:
        lo, hi = max(0, partial[0] - window), min(n - 1, partial[-1] + window)
        while lo < partial[0] and en[lo] < en[partial].min() - CORE_EV:
            lo += 1
    elif homo is None:
        lo, hi = 0, n - 1
    else:
        lo, hi = max(0, homo - window + 1), min(n - 1, homo + window)
    out: list[Level] = []
    k = lo
    while k <= hi:
        group = [k]
        while group[-1] + 1 <= hi and abs(en[group[-1] + 1] - en[k]) < DEGENERACY_EV:
            group.append(group[-1] + 1)
        m = len(group)
        gap = 0.08 * width
        seg = (width - gap * (m - 1)) / m
        for j, idx in enumerate(group):
            x0 = column + j * (seg + gap)
            out.append(Level(idx, spin, float(en[idx]), bool(occ[idx] > 0.5), x0, x0 + seg,
                             idx in partial))
        k = group[-1] + 1
    return out


class OrbitalLevelsWidget(QWidget):
    level_clicked = Signal(int, str)
    level_activated = Signal(int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        configure_matplotlib()
        self._orbitals = None
        self._levels: list[Level] = []
        self._highlight: tuple[int, str] | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("orb.levels.window")))
        self.spin_window = QSpinBox()
        self.spin_window.setRange(2, 50)
        self.spin_window.setValue(6)
        self.spin_window.valueChanged.connect(self._redraw)
        row.addWidget(self.spin_window)
        row.addStretch(1)
        lay.addLayout(row)
        self.figure = Figure(figsize=(3.2, 3.6), dpi=100)
        self.canvas = FigureCanvasQTAgg(self.figure)
        keep_layout(self.canvas)
        self.canvas.mpl_connect("button_press_event", self._on_click)
        lay.addWidget(self.canvas, 1)
        self.hint = QLabel(tr("orb.levels.hint"))
        self.hint.setStyleSheet("color: #64748b;")
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)

    # ------------------------------------------------------------------ API
    def set_orbitals(self, orbitals) -> None:
        self._orbitals = orbitals
        self._highlight = None
        self._redraw()

    def set_highlight(self, index: int | None, spin: str = "alpha") -> None:
        self._highlight = None if index is None else (index, spin)
        self._redraw()

    @property
    def levels(self) -> list[Level]:
        return list(self._levels)

    # ------------------------------------------------------------------ drawing
    def _redraw(self) -> None:
        fig = self.figure
        fig.clear()
        self._levels = []
        orb = self._orbitals
        if orb is None:
            self.canvas.draw_idle()
            return
        ax = fig.add_subplot(111)
        window = self.spin_window.value()
        spins = ["alpha"] if orb.restricted else ["alpha", "beta"]
        for c, spin in enumerate(spins):
            en = orb.energy_alpha if spin == "alpha" else orb.energy_beta
            occ = orb.occ_alpha if spin == "alpha" else orb.occ_beta
            if en is None or occ is None:
                continue
            homo, lumo = orb.homo_lumo(spin)
            partial = orb.fractional_orbitals(spin)
            levels = level_layout(en, occ, spin, homo, window, column=c * 1.6, width=1.0, partial=partial)
            self._levels.extend(levels)
            for lv in levels:
                hl = self._highlight == (lv.index, lv.spin)
                ax.plot([lv.x0, lv.x1], [lv.energy_ev] * 2, color=HIGHLIGHT if hl else
                        PARTIAL_COLOR if lv.partial else (OCC_COLOR if lv.occupied else VIRT_COLOR), lw=3.2 if hl else 2.0, solid_capstyle="butt")
                tag = "HOMO" if lv.index == homo else "LUMO" if lv.index == lumo else None
                if tag:
                    ax.text(c * 1.6 + 1.05, lv.energy_ev, f"{tag} ({lv.index + orb.first_number})", va="center", fontsize=8)
            # occupations of partly occupied orbitals, moved apart where the levels are close
            step = 0.08 * (max((lv.energy_ev for lv in levels), default=0.0)
                            - min((lv.energy_ev for lv in levels), default=0.0))
            y = None
            for lv in sorted((lv for lv in levels if lv.partial), key=lambda lv: lv.energy_ev):
                y = lv.energy_ev if y is None else max(lv.energy_ev, y + step)
                ax.text(c * 1.6 + 1.05, y, f"{occ[lv.index]:.2f} ({lv.index + orb.first_number})", va="center",
                        fontsize=8, color=PARTIAL_COLOR)
            if homo is not None and lumo is not None:
                eh, el = float(en[homo]) * HARTREE_TO_EV, float(en[lumo]) * HARTREE_TO_EV
                x = c * 1.6 + 0.5
                ax.annotate("", xy=(x, el), xytext=(x, eh),
                            arrowprops=dict(arrowstyle="<->", color="#475569", lw=0.9))
                ax.text(x + 0.05, (eh + el) / 2, f"{el - eh:.2f} eV", va="center", fontsize=8, color="#475569")
        if len(spins) == 2:
            ax.set_xticks([0.5, 2.1])
            ax.set_xticklabels(["α", "β"])
        else:
            ax.set_xticks([])
        ax.set_xlim(-0.2, len(spins) * 1.6 + 0.6)
        ax.set_ylabel(tr("orb.levels.energy"))
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        fig.tight_layout()
        self.canvas.draw_idle()

    def _nearest(self, x: float, y: float) -> Level | None:
        if not self._levels:
            return None
        ax = self.figure.axes[0]
        span = float(np.diff(ax.get_ylim())[0]) or 1.0
        best, best_d = None, 0.04  # in units of the visible energy range
        for lv in self._levels:
            if lv.x0 - 0.1 <= x <= lv.x1 + 0.1:
                d = abs(lv.energy_ev - y) / span
                if d < best_d:
                    best, best_d = lv, d
        return best

    def _on_click(self, event) -> None:
        if event.inaxes is None or event.xdata is None:
            return
        lv = self._nearest(float(event.xdata), float(event.ydata))
        if lv is None:
            return
        self._highlight = (lv.index, lv.spin)
        self._redraw()
        if event.dblclick:
            self.level_activated.emit(lv.index, lv.spin)
        else:
            self.level_clicked.emit(lv.index, lv.spin)
