"""Periodic table element picker."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from orcanvas.core.elements import get_element
from orcanvas.gui.i18n import get_language, tr

ZH_NAMES = (
    "氢 氦 锂 铍 硼 碳 氮 氧 氟 氖 钠 镁 铝 硅 磷 硫 氯 氩 钾 钙 钪 钛 钒 铬 锰 铁 钴 镍 铜 锌 镓 锗 砷 硒 溴 氪 "
    "铷 锶 钇 锆 铌 钼 锝 钌 铑 钯 银 镉 铟 锡 锑 碲 碘 氙 铯 钡 镧 铈 镨 钕 钷 钐 铕 钆 铽 镝 钬 铒 铥 镱 镥 "
    "铪 钽 钨 铼 锇 铱 铂 金 汞 铊 铅 铋 钋 砹 氡 钫 镭 锕 钍 镤 铀 镎 钚 镅 锔 锫 锎 锿 镄 钔 锘 铹 "
    "𬬻 𬭊 𬭳 𬭛 𬭶 鿏 𫟼 𬬭 鿔 鿭 𫓧 镆 𫟷 鿬 鿫"
).split()

ALKALI = {3, 11, 19, 37, 55, 87}
ALKALINE = {4, 12, 20, 38, 56, 88}
METALLOIDS = {5, 14, 32, 33, 51, 52}
NONMETALS = {1, 6, 7, 8, 15, 16, 34}
HALOGENS = {9, 17, 35, 53, 85, 117}
NOBLE = {2, 10, 18, 36, 54, 86, 118}
POST_TRANSITION = {13, 31, 49, 50, 81, 82, 83, 84, 113, 114, 115, 116}

COLOURS = {
    "alkali": "#fecaca", "alkaline": "#fed7aa", "transition": "#fef3c7", "post": "#d9f99d",
    "metalloid": "#bbf7d0", "nonmetal": "#a5f3fc", "halogen": "#bfdbfe", "noble": "#ddd6fe",
    "lanthanide": "#fbcfe8", "actinide": "#f5d0fe",
}


def category(z: int) -> str:
    if z in ALKALI:
        return "alkali"
    if z in ALKALINE:
        return "alkaline"
    if 57 <= z <= 71:
        return "lanthanide"
    if 89 <= z <= 103:
        return "actinide"
    if z in METALLOIDS:
        return "metalloid"
    if z in NONMETALS:
        return "nonmetal"
    if z in HALOGENS:
        return "halogen"
    if z in NOBLE:
        return "noble"
    if z in POST_TRANSITION:
        return "post"
    return "transition"


def position(z: int) -> tuple[int, int]:
    """(row, column) in the 18-column table; lanthanides/actinides on rows 8 and 9."""
    if z == 1:
        return 0, 0
    if z == 2:
        return 0, 17
    if 57 <= z <= 71:
        return 8, z - 57 + 2
    if 89 <= z <= 103:
        return 9, z - 89 + 2
    starts = [(3, 1), (11, 2), (19, 3), (37, 4), (55, 5), (87, 6)]
    period, first = 0, 0
    for s, p in starts:
        if z >= s:
            first, period = s, p
    k = z - first
    if period in (1, 2):
        return period, k if k < 2 else k + 10
    if period in (3, 4):
        return period, k
    # periods 6 and 7: La/Ac and the f block are shown below
    if k < 2:
        return period, k
    if k >= 2 + 15:
        return period, k - 14
    return period, 2


def element_name(z: int) -> str:
    if get_language().startswith("zh") and 1 <= z <= len(ZH_NAMES):
        return ZH_NAMES[z - 1]
    return get_element(z).name


class PeriodicTableDialog(QDialog):
    element_chosen = Signal(str)

    def __init__(self, current: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("ptable.title"))
        self.chosen: str = ""
        lay = QVBoxLayout(self)
        grid = QGridLayout()
        grid.setSpacing(2)
        self.buttons: dict[str, QPushButton] = {}
        for z in range(1, 119):
            el = get_element(z)
            r, c = position(z)
            b = QPushButton(el.symbol)
            b.setFixedSize(40, 34)
            b.setToolTip(tr("ptable.tip", z=z, name=element_name(z), mass=el.mass))
            style = f"background:{COLOURS[category(z)]}; border:1px solid #94a3b8; border-radius:3px; font-weight:600;"
            if el.symbol == current:
                style += " border:2px solid #1d4ed8;"
            b.setStyleSheet(style)
            b.clicked.connect(lambda _c=False, s=el.symbol: self._choose(s))
            grid.addWidget(b, r if r < 8 else r + 1, c)
            self.buttons[el.symbol] = b
        spacer = QLabel("")
        spacer.setFixedHeight(8)
        grid.addWidget(spacer, 8, 0)
        for row, label in ((9, "57–71"), (10, "89–103")):
            lb = QLabel(label)
            lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lb.setStyleSheet("color:#64748b; font-size:10px;")
            grid.addWidget(lb, row, 0, 1, 2)
        lay.addLayout(grid)
        legend = QHBoxLayout()
        for key in COLOURS:
            lb = QLabel(tr(f"ptable.cat.{key}"))
            lb.setStyleSheet(f"background:{COLOURS[key]}; padding:2px 6px; border-radius:3px; font-size:11px;")
            legend.addWidget(lb)
        legend.addStretch(1)
        lay.addLayout(legend)

    def _choose(self, symbol: str) -> None:
        self.chosen = symbol
        self.element_chosen.emit(symbol)
        self.accept()
