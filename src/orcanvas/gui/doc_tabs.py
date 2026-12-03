"""Several documents in one window: a tab per document above the 3-D view.

Each tab is a :class:`Workspace`: the document plus what belongs to looking at it (undo
history, camera, selected atoms, the analysis tab that was open).  Switching tabs stores the
current workspace and shows the other one in the same viewer and panels, so a second file
costs no second render window.  The bar is hidden while there is only one tab.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import itertools
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QMenu, QTabBar, QWidget

from orcanvas.builder.edit import EditHistory
from orcanvas.gui.i18n import tr

_uids = itertools.count(1)


@dataclass
class Workspace:
    doc: object | None = None                 # orcanvas.io.registry.Document
    history: EditHistory = field(default_factory=EditHistory)
    camera: tuple | None = None
    selection: list[int] = field(default_factory=list)
    dock_tab: int = 0
    #: the edited / new structure was written to a file since its last change
    saved: bool = False
    uid: int = field(default_factory=lambda: next(_uids))

    @property
    def unsaved(self) -> bool:
        """The structure exists only here (edited or new, not written to a file since)."""
        return self.doc is not None and getattr(self.doc, "kind", "") in ("edited", "new") and not self.saved

    def label(self) -> str:
        if self.doc is None:
            return tr("tabs.empty")
        name = Path(self.doc.path).name
        return f"*{name}" if self.unsaved else name

    def tooltip(self) -> str:
        if self.doc is None:
            return ""
        text = str(self.doc.path)
        return text + ("\n" + tr("tabs.unsaved_tip") if self.unsaved else "")


class DocumentTabBar(QTabBar):
    """Closable, movable tabs; right-click for "close others"."""

    close_others_requested = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setTabsClosable(True)
        self.setMovable(True)
        self.setDocumentMode(True)
        self.setExpanding(False)
        self.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.setUsesScrollButtons(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)

    def _menu(self, pos) -> None:
        idx = self.tabAt(pos)
        if idx < 0:
            return
        menu = QMenu(self)
        act_close = menu.addAction(tr("tabs.close"))
        act_others = menu.addAction(tr("tabs.close_others"))
        act_others.setEnabled(self.count() > 1)
        chosen = menu.exec(self.mapToGlobal(pos))
        if chosen is act_close:
            self.tabCloseRequested.emit(idx)
        elif chosen is act_others:
            self.close_others_requested.emit(idx)
