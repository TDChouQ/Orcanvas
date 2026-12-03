"""What an empty window shows: the first steps (REVIEW_FABLE_4 S11).

It lies over the 3-D view while the current tab has no structure, and goes away as soon as a
file is opened or a structure is built."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from orcanvas.gui.i18n import tr


class StartPage(QFrame):
    open_requested = Signal()
    smiles_requested = Signal()
    examples_requested = Signal()
    orca_requested = Signal()
    guide_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("StartPage")
        self.setAutoFillBackground(True)
        self.setStyleSheet(
            "#StartPage { background: #f8fafc; }"
            "#StartPage QPushButton { padding: 14px 18px; font-size: 14px; min-width: 220px; text-align: left; }"
            "#StartTitle { font-size: 22px; font-weight: 600; color: #0f172a; }"
            "#StartSub { color: #475569; font-size: 13px; }"
        )
        outer = QVBoxLayout(self)
        outer.addStretch(2)
        box = QWidget(self)
        box.setMinimumWidth(480)
        box.setMaximumWidth(620)
        lay = QVBoxLayout(box)
        lay.setSpacing(10)
        title = QLabel(tr("start.title"), box)
        title.setObjectName("StartTitle")
        sub = QLabel(tr("start.subtitle"), box)
        sub.setObjectName("StartSub")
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
            grid.addWidget(b, k // 2, k % 2)
        lay.addLayout(grid)
        self.lbl_orca = QLabel("", box)
        self.lbl_orca.setObjectName("StartSub")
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
