"""What an empty window shows: the first steps (REVIEW_FABLE_4 S11).

It lies over the 3-D view while the current tab has no structure, and goes away as soon as a
file is opened or a structure is built."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from orcanvas.gui.i18n import tr


def _style(label: QLabel, points: float, color: str, *, bold: bool = False) -> None:
    f = label.font()
    f.setPointSizeF(points)
    f.setBold(bold)
    label.setFont(f)
    pal = label.palette()
    pal.setColor(QPalette.ColorRole.WindowText, QColor(color))
    label.setPalette(pal)


class StartPage(QFrame):
    open_requested = Signal()
    smiles_requested = Signal()
    examples_requested = Signal()
    orca_requested = Signal()
    guide_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("StartPage")
        # palette and fonts instead of a style sheet: a style sheet here cost ~0.3 s at every start
        self.setAutoFillBackground(True)
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Window, QColor("#f8fafc"))
        self.setPalette(pal)
        outer = QVBoxLayout(self)
        outer.addStretch(2)
        box = QWidget(self)
        box.setMinimumWidth(480)
        box.setMaximumWidth(620)
        lay = QVBoxLayout(box)
        lay.setSpacing(10)
        title = QLabel(tr("start.title"), box)
        _style(title, 22 * 0.75, "#0f172a", bold=True)
        sub = QLabel(tr("start.subtitle"), box)
        _style(sub, 13 * 0.75, "#475569")
        sub.setWordWrap(True)
        sub.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(title, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(sub)
        grid = QGridLayout()
        grid.setSpacing(12)
        self.btn_open = QPushButton(tr("start.open"), box)
        self.btn_smiles = QPushButton(tr("start.smiles"), box)
        self.btn_examples = QPushButton(tr("start.examples"), box)
        self.btn_orca = QPushButton(tr("start.orca"), box)
        for k, b in enumerate((self.btn_open, self.btn_smiles, self.btn_examples, self.btn_orca)):
            f = b.font()
            f.setPointSizeF(14 * 0.75)
            b.setFont(f)
            b.setMinimumSize(240, 48)
            grid.addWidget(b, k // 2, k % 2)
        lay.addLayout(grid)
        self.lbl_orca = QLabel("", box)
        _style(self.lbl_orca, 13 * 0.75, "#475569")
        self.lbl_orca.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.lbl_orca.setWordWrap(True)
        lay.addWidget(self.lbl_orca)
        self.lbl_guide = QLabel(f"<a href='guide'>{tr('start.guide')}</a>", box)
        self.lbl_guide.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.lbl_guide.linkActivated.connect(lambda _l: self.guide_requested.emit())
        lay.addWidget(self.lbl_guide)
        outer.addWidget(box, 0, Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch(3)
        self.btn_open.clicked.connect(self.open_requested)
        self.btn_smiles.clicked.connect(self.smiles_requested)
        self.btn_examples.clicked.connect(self.examples_requested)
        self.btn_orca.clicked.connect(self.orca_requested)

    def set_orca_status(self, path: str, mode: str = "native") -> None:
        if not path.strip():
            self.lbl_orca.setText(f"<span style='color:#b45309'>{tr('start.orca_missing')}</span>")
        else:
            where = "WSL" if mode == "wsl" else tr("start.local")
            self.lbl_orca.setText(tr("start.orca_set", path=path, where=where))
