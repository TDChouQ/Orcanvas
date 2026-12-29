"""Tools → Reaction Project: the outputs of a mechanism, their energies, checks, diagram and SI."""

from __future__ import annotations

import copy
from pathlib import Path

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import QItemSelectionModel, Qt, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from orcanvas.analysis import reaction as rx
from orcanvas.analysis.energy_diagram import DiagramStyle, draw
from orcanvas.analysis.energy_table import EH_TO
from orcanvas.analysis.reaction import Reaction, Species, State
from orcanvas.gui.i18n import get_language, tr
from orcanvas.gui.mpl_config import configure_matplotlib
from orcanvas.gui.strings_reaction import ISSUE_ZH

COLS = ("name", "delta", "kind", "imag", "energy", "freq", "sp")
SYMBOL = {"g": "ΔG", "h": "ΔH", "e_zpe": "ΔE(ZPE)", "e": "ΔE"}
LEVEL_COLOR = {"error": "#dc2626", "warning": "#b45309", "info": "#475569"}


def issue_text(issue: rx.Issue) -> str:
    if get_language().startswith("zh"):
        values = {**issue.values, "kind": "过渡态" if issue.values.get("ts") else "极小点"}
        return ISSUE_ZH[issue.code].format(**values)
    return issue.english()


class ReactionDialog(QDialog):
    open_requested = Signal(object)          # Path of an output to show in the main window
    restart_requested = Signal(object)       # Path of an output to continue

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        configure_matplotlib()
        self.resize(1240, 720)
        self.reaction = Reaction()
        self.path: Path | None = None
        self.evaluation = rx.evaluate(self.reaction)
        self.cache = rx.RowCache()
        #: () -> [Path] of the outputs open in the window's tabs
        self.tabs_provider = None
        self._last_dir = ""
        self._dirty = False
        self._filling = False
        self._build()
        self.refresh()

    # ------------------------------------------------------------------ widgets
    def _build(self) -> None:
        root = QVBoxLayout(self)
        bar = QHBoxLayout()

        def button(key, slot, layout=bar, menu=None):
            b = QToolButton() if menu else QPushButton()
            b.setText(tr(f"rx.{key}"))
            tip = tr(f"rx.{key}_tip")
            b.setToolTip("" if tip == f"rx.{key}_tip" else tip)
            if menu is not None:
                b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
                b.setMenu(menu)
            else:
                b.setAutoDefault(False)
                b.clicked.connect(lambda _=False: slot())
            layout.addWidget(b)
            return b

        self.btn_open = button("open", self.open_dialog)
        self.btn_save = button("save", self.save)
        self.btn_save_as = button("save_as", self.save_as)
        bar.addSpacing(12)
        self.btn_add = button("add_files", self._ask_files)
        self.btn_add_dir = button("add_folder", self._ask_folder)
        self.btn_tabs = button("add_tabs", lambda: self.add_paths(self.tabs_provider() if self.tabs_provider else []))
        self.btn_relocate = button("relocate", self._ask_relocate)
        bar.addStretch(1)
        self.btn_si = button("export_si", self.export_si)
        root.addLayout(bar)

        head = QHBoxLayout()
        self.ed_title = QLineEdit()
        self.ed_title.setPlaceholderText(tr("rx.title_hint"))
        head.addWidget(self.ed_title, 1)
        head.addWidget(QLabel(tr("rx.quantity")))
        self.combo_q = QComboBox()
        for q in rx.QUANTITIES:
            self.combo_q.addItem(tr(f"rx.q.{q}"), q)
        self.combo_q.setToolTip(tr("rx.quantity_tip"))
        head.addWidget(self.combo_q)
        self.combo_unit = QComboBox()
        for u in EH_TO:
            self.combo_unit.addItem(u, u)
        head.addWidget(self.combo_unit)
        self.btn_thermo = button("thermo", self.choose_thermo, head)
        root.addLayout(head)

        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(len(COLS))
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setAlternatingRowColors(True)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.setMinimumHeight(140)
        lv.addWidget(self.tree, 3)
        edit = QHBoxLayout()
        self.btn_up = button("up", lambda: self.move_state(-1), edit)
        self.btn_down = button("down", lambda: self.move_state(1), edit)
        self.btn_combine = button("combine", self.combine, edit)
        self.btn_split = button("split", self.split_state, edit)
        self.menu_species = QMenu(self)
        self.menu_species.aboutToShow.connect(self._fill_species_menu)
        self.btn_species = button("add_species", None, edit, self.menu_species)
        self.btn_ref = button("set_ref", self.set_reference, edit)
        self.btn_remove = button("remove", self.remove_selected, edit)
        edit.addStretch(1)
        lv.addLayout(edit)
        lv.addWidget(self._build_details())
        self.lbl_issues = QLabel()
        lv.addWidget(self.lbl_issues)
        self.list_issues = QListWidget()
        self.list_issues.setWordWrap(True)
        self.list_issues.setMinimumHeight(70)
        self.list_issues.currentItemChanged.connect(self._select_issue)
        self.list_issues.itemClicked.connect(lambda it: self._select_issue(it, None))
        lv.addWidget(self.list_issues, 1)
        split.addWidget(left)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        self.figure = Figure(figsize=(5.0, 3.6))
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.setMinimumWidth(260)
        self.canvas.mpl_connect("resize_event", lambda _e: self._fit_figure())
        rv.addWidget(self.canvas, 1)
        foot = QHBoxLayout()
        foot.addStretch(1)
        self.btn_diagram = button("diagram", self.open_diagram, foot)
        rv.addLayout(foot)
        split.addWidget(right)
        split.setSizes([720, 520])
        root.addWidget(split, 1)
        self.lbl_status = QLabel(tr("rx.hint"))
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("color:#475569")
        root.addWidget(self.lbl_status)

        self.ed_title.textEdited.connect(self._title_edited)
        self.combo_q.currentIndexChanged.connect(self._compare_changed)
        self.combo_unit.currentIndexChanged.connect(self._compare_changed)
        self.tree.itemSelectionChanged.connect(self._selection_changed)
        self.tree.itemDoubleClicked.connect(self._double_clicked)

    def _build_details(self) -> QGroupBox:
        box = QGroupBox(tr("rx.details"))
        g = QGridLayout(box)
        self.ed_state = QLineEdit()
        self.ed_state.setToolTip(tr("rx.state_name_tip"))
        self.ed_route = QLineEdit()
        self.ed_route.setToolTip(tr("rx.route_tip"))
        self.ed_route.setPlaceholderText(tr("rx.route_hint"))
        self.ed_name = QLineEdit()
        self.combo_kind = QComboBox()
        for k in ("min", "ts"):
            self.combo_kind.addItem(tr(f"rx.kind.{k}"), k)
        self.spin_count = QSpinBox()
        self.spin_count.setRange(1, 99)
        self.spin_count.setToolTip(tr("rx.count_tip"))
        for c, (key, w) in enumerate((("state_name", self.ed_state), ("route", self.ed_route))):
            g.addWidget(QLabel(tr(f"rx.{key}")), 0, 2 * c)
            g.addWidget(w, 0, 2 * c + 1)
        row = QHBoxLayout()
        row.addWidget(self.ed_name, 1)
        row.addWidget(self.combo_kind)
        row.addWidget(QLabel(tr("rx.count")))
        row.addWidget(self.spin_count)
        g.addWidget(QLabel(tr("rx.species_name")), 1, 0)
        g.addLayout(row, 1, 1, 1, 3)
        self.file_edits: dict[str, QLineEdit] = {}
        for r, which in enumerate(("freq", "sp"), start=2):
            ed = QLineEdit()
            ed.setReadOnly(True)
            self.file_edits[which] = ed
            line = QHBoxLayout()
            line.addWidget(ed, 1)
            for key, slot in (("choose", self.choose_file), ("clear", self.clear_file)):
                b = QPushButton(tr(f"rx.{key}"))
                b.setAutoDefault(False)
                b.clicked.connect(lambda _=False, w=which, s=slot: s(w))
                line.addWidget(b)
            label = QLabel(tr(f"rx.file.{which}"))
            label.setToolTip(tr(f"rx.file.{which}_tip"))
            g.addWidget(label, r, 0)
            g.addLayout(line, r, 1, 1, 3)
        g.setColumnStretch(1, 3)
        g.setColumnStretch(3, 2)
        self.ed_state.editingFinished.connect(self._details_edited)
        self.ed_route.editingFinished.connect(self._details_edited)
        self.ed_name.editingFinished.connect(self._details_edited)
        self.combo_kind.activated.connect(lambda _i: self._details_edited())
        self.spin_count.valueChanged.connect(lambda _v: self._details_edited())
        self.details = box
        return box

    # ------------------------------------------------------------------ files in and out
    def add_paths(self, paths) -> int:
        """Outputs → new states at the end; those already in the project are left out. How many were added."""
        known = {p.resolve() for s in self.reaction.all_species() for p in s.paths}
        todo = [p for x in paths if (p := Path(x).absolute()).resolve() not in known]
        if not todo:
            self._say(tr("rx.nothing_new"))
            return 0
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            added, skipped = rx.from_files(todo, self.cache)
        finally:
            QApplication.restoreOverrideCursor()
        self.reaction.states += added.states
        self._last_dir = str(todo[0].parent)
        text = tr("rx.added", n=len(added.states))
        if skipped:
            text += "<br>" + tr("rx.skipped") + " " + "; ".join(
                f"{s.path.name} ({tr('rx.skip.' + s.reason, detail=s.detail)})" for s in skipped[:6]) + (
                " …" if len(skipped) > 6 else "")
        self._changed(select=len(self.reaction.states) - len(added.states) if added.states else None)
        self._say(text)
        return len(added.states)

    def _ask_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr("rx.add_files"), self._last_dir, tr("etab.filter"))
        if paths:
            self.add_paths(paths)

    def _ask_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("rx.add_folder"), self._last_dir)
        if d:
            found = sorted(p for p in Path(d).rglob("*") if p.suffix.lower() in (".out", ".log") and p.is_file()
                           and ".tmp" not in p.name)
            self.add_paths(found) if found else QMessageBox.information(self, tr("rx.window"), tr("etab.none_found"))

    def open_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("rx.open"), self._last_dir, tr("rx.filter"))
        if path:
            self.open_project(path)

    def open_project(self, path) -> bool:
        if not self.may_discard():
            return False
        try:
            new = rx.load(path)
        except rx.ReactionFileError as exc:
            QMessageBox.warning(self, tr("app.open_error_title"), tr(f"rx.err.{exc.code}", file=Path(path).name))
            return False
        except OSError as exc:
            QMessageBox.warning(self, tr("app.open_error_title"),
                                tr("app.open_error_body", path=str(path), error=str(exc)))
            return False
        self.reaction, self.path = new, Path(path).absolute()
        self._last_dir = str(self.path.parent)
        self.ed_title.setText(new.title)
        self._dirty = False
        self.refresh(select=0)
        missing = rx.missing_files(new)
        self._say(tr("rx.missing", n=len(missing)) if missing else tr("rx.opened", file=self.path.name))
        return True

    def save(self) -> bool:
        return self.save_as() if self.path is None else self._write(self.path)

    def save_as(self) -> bool:
        start = self.path or Path(self._last_dir or ".") / ((self.reaction.title or "reaction") + rx.SUFFIX)
        path, _ = QFileDialog.getSaveFileName(self, tr("rx.save_as"), str(start), tr("rx.filter"))
        if not path:
            return False
        p = Path(path)
        return self._write(p if p.suffix.lower() == rx.SUFFIX else p.with_name(p.name + rx.SUFFIX))

    def _write(self, path: Path) -> bool:
        try:
            rx.save(self.reaction, path, self.cache)
        except OSError as exc:
            QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=path, error=exc))
            return False
        self.path, self._dirty = path.absolute(), False
        self.refresh()
        self._say(tr("app.exported_file", filename=path.name))
        return True

    def may_discard(self) -> bool:
        """Ask what to do with unsaved changes; False: stay."""
        if not self._dirty or not self.reaction.states:
            return True
        std = QMessageBox.StandardButton
        ans = QMessageBox.question(self, tr("rx.window"), tr("rx.ask_save"), std.Save | std.Discard | std.Cancel)
        return self.save() if ans == std.Save else ans == std.Discard

    def closeEvent(self, event) -> None:
        if self.may_discard():
            self._dirty = False
            super().closeEvent(event)
        else:
            event.ignore()

    def reject(self) -> None:                       # Esc: the same question as the window's close button
        self.close()

    def _ask_relocate(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("rx.relocate_pick"), self._last_dir)
        if d:
            self.relocate(d)

    def relocate(self, folder) -> int:
        n = rx.relocate(self.reaction, folder)
        self._changed() if n else self.refresh()
        self._say(tr("rx.relocated", n=n, left=len(rx.missing_files(self.reaction))))
        return n

    # ------------------------------------------------------------------ selection
    def _key(self, item: QTreeWidgetItem | None) -> tuple[int, int | None] | None:
        return None if item is None else item.data(0, Qt.ItemDataRole.UserRole)

    def selected_states(self) -> list[int]:
        return sorted({self._key(i)[0] for i in self.tree.selectedItems()})

    def current(self) -> tuple[State | None, Species | None]:
        """The state and species the details are about (the species only when it is clear which one)."""
        keys = {self._key(i) for i in self.tree.selectedItems()}
        if len(keys) != 1:
            return None, None
        s, k = keys.pop()
        state = self.reaction.states[s]
        if k is None:
            k = 0 if len(state.species) == 1 else None
        return state, None if k is None else state.species[k]

    def select(self, state: int, species: int | None = None) -> None:
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for it in (top, *(top.child(j) for j in range(top.childCount()))):
                if self._key(it) == (state, species) or (it is top and top.childCount() == 0
                                                         and self._key(it)[0] == state):
                    # said outright: otherwise Qt adds to the selection while it sees Ctrl held down
                    self.tree.setCurrentItem(it, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect
                                             | QItemSelectionModel.SelectionFlag.Rows)
                    return

    def _selection_changed(self) -> None:
        state, sp = self.current()
        n = len(self.selected_states())
        self._filling = True
        self.details.setEnabled(state is not None)
        self.ed_state.setText(state.name if state else "")
        self.ed_route.setText(state.route if state else "")
        self.ed_name.setText(sp.name if sp else "")
        for w in (self.ed_name, self.combo_kind, self.spin_count, *self.file_edits.values()):
            w.setEnabled(sp is not None)
        if sp is not None:
            self.combo_kind.setCurrentIndex(self.combo_kind.findData(sp.kind))
            self.spin_count.setValue(sp.count)
        for which, ed in self.file_edits.items():
            p = getattr(sp, which) if sp else None
            ed.setText(str(p) if p else "")
            ed.setToolTip(str(p) if p else "")
            ed.setStyleSheet("color:#dc2626" if p and not p.is_file() else "")
        self._filling = False
        self.btn_combine.setEnabled(n > 1)
        self.btn_split.setEnabled(n == 1 and len(self.reaction.states[self.selected_states()[0]].species) > 1)
        self.btn_species.setEnabled(n == 1)
        for b in (self.btn_up, self.btn_down, self.btn_ref):
            b.setEnabled(n == 1)
        self.btn_remove.setEnabled(n > 0)

    # ------------------------------------------------------------------ editing
    def _changed(self, select: int | None = None, species: int | None = None) -> None:
        self._dirty = True
        self._say("")                           # what the last action said is no longer the news
        self.refresh(select, species)

    def _title_edited(self, text: str) -> None:
        self.reaction.title = text
        self._dirty = True
        self._update_window_title()

    def _compare_changed(self, _i: int) -> None:
        if not self._filling:
            self.reaction.quantity, self.reaction.unit = self.combo_q.currentData(), self.combo_unit.currentData()
            self._changed()

    def _details_edited(self) -> None:
        state, sp = self.current()
        if self._filling or state is None:
            return
        before = copy.deepcopy((state, sp))
        name = self.ed_state.text().strip()
        if sp is not None:
            new = self.ed_name.text().strip() or sp.name
            if len(state.species) == 1 and state.name == sp.name:
                # one species under its own name: the two names go together
                if name != state.name:
                    new = name
                elif new != sp.name:
                    name = new
            sp.name, sp.kind, sp.count = new, self.combo_kind.currentData(), self.spin_count.value()
        state.name, state.route = name or state.name, self.ed_route.text().strip()
        if (state, sp) != before:
            self._changed()

    def choose_file(self, which: str, path: str | None = None) -> None:
        _state, sp = self.current()
        if sp is None:
            return
        if path is None:
            old = getattr(sp, which)
            start = str(old.parent) if old is not None and old.parent.is_dir() else self._last_dir
            path, _ = QFileDialog.getOpenFileName(self, tr(f"rx.file.{which}"), start, tr("etab.filter"))
        if path:
            setattr(sp, which, Path(path).absolute())
            sp.seen.pop(which, None)
            self._changed()

    def clear_file(self, which: str) -> None:
        _state, sp = self.current()
        if sp is not None and getattr(sp, which) is not None:
            setattr(sp, which, None)
            sp.seen.pop(which, None)
            self._changed()

    def move_state(self, step: int) -> None:
        sel = self.selected_states()
        if len(sel) != 1 or not 0 <= sel[0] + step < len(self.reaction.states):
            return
        a, b, st = sel[0], sel[0] + step, self.reaction.states
        st[a], st[b] = st[b], st[a]
        r = self.reaction.reference
        self.reaction.reference = b if r == a else a if r == b else r
        self._changed(select=b)

    def combine(self) -> None:
        """The selected states become one: A and B → A + B."""
        sel = self.selected_states()
        if len(sel) < 2:
            return
        ref = self.reaction.states[self.reaction.reference]
        parts = [self.reaction.states[i] for i in sel]
        first = parts[0]
        first.name = " + ".join(p.name for p in parts)
        first.species = [s for p in parts for s in p.species]
        self.reaction.states = [s for i, s in enumerate(self.reaction.states) if i not in sel[1:]]
        self.reaction.reference = next((i for i, s in enumerate(self.reaction.states) if s is ref), sel[0])
        self._changed(select=sel[0])

    def split_state(self) -> None:
        sel = self.selected_states()
        if len(sel) != 1 or len(self.reaction.states[sel[0]].species) < 2:
            return
        i, state = sel[0], self.reaction.states[sel[0]]
        self.reaction.states[i:i + 1] = [State(s.name, [s], state.route) for s in state.species]
        if self.reaction.reference > i:
            self.reaction.reference += len(state.species) - 1
        self._changed(select=i)

    def add_species(self, species: Species) -> None:
        sel = self.selected_states()
        if len(sel) == 1:
            state = self.reaction.states[sel[0]]
            state.species.append(copy.deepcopy(species))
            state.name = f"{state.name} + {species.name}"
            self._changed(select=sel[0])

    def _fill_species_menu(self) -> None:
        self.menu_species.clear()
        seen = set()
        for s in self.reaction.all_species():
            key = (s.freq, s.sp)
            if key not in seen:
                seen.add(key)
                self.menu_species.addAction(s.name, lambda sp=s: self.add_species(sp))
        self.menu_species.addSeparator()
        self.menu_species.addAction(tr("rx.species_from_file"), self._ask_species)

    def _ask_species(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr("rx.species_from_file"), self._last_dir, tr("etab.filter"))
        for s in rx.group_files([Path(p).absolute() for p in paths], self.cache)[0]:
            self.add_species(s)

    def set_reference(self) -> None:
        sel = self.selected_states()
        if len(sel) == 1:
            self.reaction.reference = sel[0]
            self._changed()

    def remove_selected(self) -> None:
        """Take states or species out of the project (never deletes a file)."""
        keys = {self._key(i) for i in self.tree.selectedItems()}
        whole = {s for s, k in keys if k is None}
        ref = self.reaction.states[self.reaction.reference] if self.reaction.states else None
        for i, state in enumerate(self.reaction.states):
            drop = {k for s, k in keys if s == i and k is not None}
            state.species = [s for k, s in enumerate(state.species) if k not in drop]
            if drop and not state.species:
                whole.add(i)
        self.reaction.states = [s for i, s in enumerate(self.reaction.states) if i not in whole]
        self.reaction.reference = next((i for i, s in enumerate(self.reaction.states) if s is ref), 0)
        self._changed()

    def choose_thermo(self) -> None:
        from orcanvas.gui.dialogs.thermo import ThermoOptionsDialog

        dlg = ThermoOptionsDialog(self, self.reaction.thermo)
        if dlg.exec():
            self.reaction.thermo = dlg.chosen()
            self._changed()

    def _context_menu(self, pos) -> None:
        state, sp = self.current()
        if state is None:
            return
        menu = QMenu(self)
        menu.addAction(tr("rx.set_ref"), self.set_reference)
        for p in sp.paths if sp is not None else ():
            if p.is_file():
                act: QAction = menu.addAction(tr("rx.show_file", file=p.name))
                act.triggered.connect(lambda _=False, f=p: self.open_requested.emit(f))
        if sp is not None and sp.freq is not None and sp.freq.is_file():
            menu.addAction(tr("rx.restart", file=sp.freq.name), lambda: self.restart_requested.emit(sp.freq))
        menu.addAction(tr("rx.remove"), self.remove_selected)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _double_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        s, k = self._key(item)
        state = self.reaction.states[s]
        if k is None and len(state.species) != 1:
            return
        p = next((p for p in state.species[k or 0].paths if p.is_file()), None)
        if p is not None:
            self.open_requested.emit(p)

    # ------------------------------------------------------------------ view
    def _say(self, text: str) -> None:
        self.lbl_status.setText(text)

    def _update_window_title(self) -> None:
        name = self.path.name if self.path is not None else tr("rx.unsaved")
        self.setWindowTitle(f"{tr('rx.window')} - {'*' if self._dirty else ''}{name}")

    def refresh(self, select: int | None = None, species: int | None = None) -> None:
        old = [self._key(i) for i in self.tree.selectedItems()]
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.evaluation = rx.evaluate(self.reaction, self.cache)
        finally:
            QApplication.restoreOverrideCursor()
        r = self.reaction
        self._filling = True
        self.combo_q.setCurrentIndex(self.combo_q.findData(r.quantity))
        self.combo_unit.setCurrentIndex(self.combo_unit.findData(r.unit))
        self._filling = False
        self._fill_tree()
        if select is not None:
            self.select(select, species)
        elif len(old) == 1 and old[0][0] < len(r.states):
            self.select(*old[0])
        self._selection_changed()
        self._fill_issues()
        self._draw()
        self._update_window_title()
        has = bool(r.states)
        for b in (self.btn_save, self.btn_save_as, self.btn_si, self.btn_diagram):
            b.setEnabled(has)
        self.btn_relocate.setVisible(bool(rx.missing_files(r)))
        self.btn_tabs.setVisible(self.tabs_provider is not None)

    def _fill_tree(self) -> None:
        ev, r = self.evaluation, self.reaction
        rel = ev.relative()
        self.tree.setHeaderLabels([tr("rx.col.delta", q=SYMBOL[r.quantity], unit=r.unit) if c == "delta" else
                                   tr(f"rx.col.{c}") for c in COLS])
        self.tree.blockSignals(True)
        self.tree.clear()
        bold = QFont()
        bold.setBold(True)
        for i, sv in enumerate(ev.states):
            top = self._item((i, None))
            name = sv.state.name + (f"  [{sv.state.route}]" if sv.state.route else "")
            top.setText(0, name)
            top.setText(1, "" if rel[i] is None else f"{rel[i]:+.2f}" if i != r.reference else "0.00")
            if i == r.reference:
                top.setFont(0, bold)
                top.setFont(1, bold)
                top.setToolTip(0, tr("rx.is_ref"))
                for c in range(len(COLS)):
                    top.setBackground(c, QBrush(QColor("#fef9c3")))
            total = sv.value(r.quantity)
            if len(sv.species) == 1:
                self._species_cells(top, sv.species[0], ev.level_of(i))
            else:
                top.setText(4, "" if total is None else f"{total:.6f}")
                self._mark(top, ev.level_of(i))
                for k, v in enumerate(sv.species):
                    child = self._item((i, k))
                    child.setText(0, v.species.name)
                    self._species_cells(child, v, ev.level_of(i, k))
                    top.addChild(child)
            self.tree.addTopLevelItem(top)
            top.setExpanded(True)
        self.tree.blockSignals(False)
        for c in range(len(COLS)):
            self.tree.resizeColumnToContents(c)
            self.tree.setColumnWidth(c, min(self.tree.columnWidth(c) + 8, 230))
        self.tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)

    def _item(self, key) -> QTreeWidgetItem:
        it = QTreeWidgetItem()
        it.setData(0, Qt.ItemDataRole.UserRole, key)
        for c in (1, 3, 4):
            it.setTextAlignment(c, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return it

    def _species_cells(self, it: QTreeWidgetItem, v: rx.SpeciesValues, level: str) -> None:
        s = v.species
        if s.count > 1:
            it.setText(0, f"{s.count} × {it.text(0)}")
        it.setText(2, tr(f"rx.kind.{s.kind}"))
        if v.thermo is not None and v.thermo.n_imag is not None:
            imag = [f for f in (v.thermo.freqs if v.thermo.freqs is not None else ()) if f < -10.0]
            it.setText(3, ", ".join(f"{f:.0f}" for f in sorted(imag)[:3]) or "0")
        val = v.value(self.reaction.quantity)
        it.setText(4, "" if val is None else f"{val * s.count:.6f}")
        for c, p in ((5, s.freq), (6, s.sp)):
            it.setText(c, p.name if p else "")
            it.setToolTip(c, str(p) if p else "")
            if p is not None and not p.is_file():
                it.setForeground(c, QBrush(QColor("#dc2626")))
        self._mark(it, level)

    def _mark(self, it: QTreeWidgetItem, level: str) -> None:
        if level:
            it.setText(0, "⚠ " + it.text(0))
            it.setForeground(0, QBrush(QColor(LEVEL_COLOR[level])))

    def _where(self, issue: rx.Issue) -> str:
        if issue.state is None:
            return ""
        state = self.reaction.states[issue.state]
        if issue.species is None or len(state.species) == 1:
            return state.name
        return f"{state.name} / {state.species[issue.species].name}"

    def _fill_issues(self) -> None:
        self.list_issues.blockSignals(True)
        self.list_issues.clear()
        issues = self.evaluation.issues
        for x in issues:
            where = self._where(x)
            it = QListWidgetItem(f"{tr('rx.level.' + x.level)}  {where + ': ' if where else ''}{issue_text(x)}")
            it.setForeground(QBrush(QColor(LEVEL_COLOR[x.level])))
            it.setData(Qt.ItemDataRole.UserRole, None if x.state is None else (x.state, x.species))
            self.list_issues.addItem(it)
        self.list_issues.blockSignals(False)
        if not self.reaction.states:
            self.lbl_issues.setText("")
        elif not issues:
            self.lbl_issues.setText(f"<span style='color:#15803d'>{tr('rx.checks_ok')}</span>")
        else:
            n = sum(x.level == "error" for x in issues)
            self.lbl_issues.setText(tr("rx.checks", errors=n, warnings=len(issues) - n))
        self.list_issues.setVisible(bool(issues))

    def _select_issue(self, item: QListWidgetItem | None, _old) -> None:
        key = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if key is not None:
            self.select(*key)

    # ------------------------------------------------------------------ figure and export
    def _draw(self) -> None:
        r = self.reaction
        series = [s for s in self.evaluation.series() if s.levels]
        draw(series, DiagramStyle(unit=r.unit, quantity=SYMBOL[r.quantity], font_pt=8.0,
                                  ts_color="#dc2626" if len(series) < 2 else ""), figure=self.figure)
        self._fit_figure()

    def _fit_figure(self) -> None:
        dpi = self.figure.dpi or 100
        w, h = self.canvas.width(), self.canvas.height()
        if w > 50 and h > 50:
            self.figure.set_size_inches(w / dpi, h / dpi, forward=False)
            try:
                self.figure.tight_layout()
            except (ValueError, RuntimeError):      # nothing drawn yet
                pass
        self.canvas.draw_idle()

    def open_diagram(self):
        """The diagram in its own window, with the size, fonts and labels to choose."""
        from orcanvas.gui.dialogs.energy_diagram import EnergyDiagramDialog

        series = [s for s in self.evaluation.series() if s.levels]
        if sum(len(s.levels) for s in series) < 2:
            QMessageBox.information(self, tr("ediag.title"), tr("ediag.need_two"))
            return None
        start = str((self.path or Path(self._last_dir or ".") / "x").parent)
        dlg = EnergyDiagramDialog([], quantity=SYMBOL[self.reaction.quantity], unit=self.reaction.unit, parent=self,
                                  start_dir=start)
        dlg.set_series(series)
        dlg.ed_title.setText("")
        dlg.show()
        self._diagram = dlg
        return dlg

    def export_si(self):
        from orcanvas.gui.dialogs.export_si import ExportSIDialog

        dlg = ExportSIDialog(self.reaction, self.evaluation, self, start=self.path or Path(self._last_dir or "."))
        if dlg.exec():
            self._say(tr("si.done", names=", ".join(p.name for p in dlg.written)))
        return dlg
