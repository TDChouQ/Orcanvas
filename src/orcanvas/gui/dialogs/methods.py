"""Tools → Methods Section for a Paper: computational details in English and Chinese, with references."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from orcanvas.gui.i18n import tr
from orcanvas.report.facts import OutputFacts, facts_from_file
from orcanvas.report.methods import SCOPES, Report, build_report
from orcanvas.report.references import format_acs, format_gbt, to_bibtex, to_ris


def reference_list(report: Report, lang: str) -> str:
    fmt = format_gbt if lang == "zh" else format_acs
    return "\n".join(f"[{i}] {fmt(r)}" for i, r in enumerate(report.refs, 1))


class _LangPage(QWidget):
    def __init__(self, lang: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.lang = lang
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        split = QSplitter(Qt.Orientation.Vertical, self)
        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addWidget(QLabel(tr("meth.body")))
        self.body = QPlainTextEdit()
        tl.addWidget(self.body)
        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(QLabel(tr("meth.refs.zh" if lang == "zh" else "meth.refs.en")))
        self.refs = QPlainTextEdit()
        self.refs.setReadOnly(True)
        bl.addWidget(self.refs)
        split.addWidget(top)
        split.addWidget(bottom)
        split.setSizes([300, 220])
        lay.addWidget(split)
        f = QFont(self.body.font())
        f.setPointSizeF(max(f.pointSizeF(), 10.0))
        self.body.setFont(f)

    def all_text(self) -> str:
        title = "参考文献" if self.lang == "zh" else "References"
        refs = self.refs.toPlainText().strip()
        return self.body.toPlainText().strip() + (f"\n\n{title}\n{refs}" if refs else "") + "\n"


class MethodsDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("meth.title"))
        self.resize(1000, 760)
        self.report: Report | None = None
        self._facts: dict[str, OutputFacts] = {}
        #: () -> [Path] of the outputs open in the window's tabs
        self.tabs_provider = None
        self._last_dir = ""
        root = QVBoxLayout(self)

        root.addWidget(QLabel(tr("meth.files")))
        files_row = QHBoxLayout()
        self.files = QListWidget()
        self.files.setMaximumHeight(84)
        self.files.itemChanged.connect(lambda _it: self.regenerate())
        files_row.addWidget(self.files, 1)
        btns = QVBoxLayout()
        self.btn_add = QPushButton(tr("meth.add_files"))
        self.btn_add.clicked.connect(self._add_files)
        self.btn_tabs = QPushButton(tr("meth.add_tabs"))
        self.btn_tabs.clicked.connect(lambda: self.add_paths(self.tabs_provider() if self.tabs_provider else []))
        self.btn_tabs.setVisible(False)
        self.btn_remove = QPushButton(tr("meth.remove"))
        self.btn_remove.clicked.connect(self._remove)
        for b in (self.btn_add, self.btn_tabs, self.btn_remove):
            btns.addWidget(b)
        btns.addStretch(1)
        files_row.addLayout(btns)
        root.addLayout(files_row)

        opt = QHBoxLayout()
        opt.addWidget(QLabel(tr("meth.scope")))
        self.scope = QComboBox()
        for s in SCOPES:
            self.scope.addItem(tr(f"meth.scope.{s}"), s)
        self.scope.setCurrentIndex(SCOPES.index("standard"))
        self.scope.setToolTip(tr("meth.scope_tip"))
        self.scope.currentIndexChanged.connect(lambda _i: self.regenerate())
        opt.addWidget(self.scope)
        opt.addStretch(1)
        root.addLayout(opt)

        self.tabs = QTabWidget()
        self.page_zh = _LangPage("zh")
        self.page_en = _LangPage("en")
        self.tabs.addTab(self.page_zh, tr("meth.tab.zh"))
        self.tabs.addTab(self.page_en, tr("meth.tab.en"))
        root.addWidget(self.tabs, 1)

        self.notes = QLabel("")
        self.notes.setWordWrap(True)
        self.notes.setTextFormat(Qt.TextFormat.RichText)
        self.notes.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(self.notes)

        row = QHBoxLayout()
        self.btn_copy_body = QPushButton(tr("meth.copy_body"))
        self.btn_copy_body.clicked.connect(lambda: self._copy(self._page().body.toPlainText()))
        self.btn_copy_refs = QPushButton(tr("meth.copy_refs"))
        self.btn_copy_refs.clicked.connect(lambda: self._copy(self._page().refs.toPlainText()))
        self.btn_copy_all = QPushButton(tr("meth.copy_all"))
        self.btn_copy_all.clicked.connect(lambda: self._copy(self._page().all_text()))
        self.btn_save = QPushButton(tr("meth.save_txt"))
        self.btn_save.clicked.connect(self._save_txt)
        self.btn_bib = QPushButton(tr("meth.bibtex"))
        self.btn_bib.clicked.connect(lambda: self._export("bib"))
        self.btn_ris = QPushButton(tr("meth.ris"))
        self.btn_ris.clicked.connect(lambda: self._export("ris"))
        for b in (self.btn_copy_body, self.btn_copy_refs, self.btn_copy_all, self.btn_save, self.btn_bib, self.btn_ris):
            row.addWidget(b)
        row.addStretch(1)
        self.status = QLabel("")
        row.addWidget(self.status)
        root.addLayout(row)
        self.regenerate()

    # ------------------------------------------------------------------ files
    def add_paths(self, paths) -> None:
        known = {self.files.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.files.count())}
        self.files.blockSignals(True)
        for p in paths:
            key = str(Path(p))
            if key in known:
                continue
            known.add(key)
            it = QListWidgetItem(Path(p).name)
            it.setToolTip(key)
            it.setData(Qt.ItemDataRole.UserRole, key)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked)
            self.files.addItem(it)
            if not self._last_dir:
                self._last_dir = str(Path(p).parent)
        self.files.blockSignals(False)
        self.regenerate()

    def checked_paths(self) -> list[str]:
        return [self.files.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.files.count())
                if self.files.item(i).checkState() == Qt.CheckState.Checked]

    def _add_files(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(self, tr("meth.add_files"), self._last_dir, tr("meth.filter"))
        if names:
            self._last_dir = str(Path(names[0]).parent)
            self.add_paths(names)

    def _remove(self) -> None:
        for it in self.files.selectedItems():
            self._facts.pop(it.data(Qt.ItemDataRole.UserRole), None)
            self.files.takeItem(self.files.row(it))
        self.regenerate()

    # ------------------------------------------------------------------ text
    def _facts_for(self, path: str) -> OutputFacts | None:
        if path not in self._facts:
            try:
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                self._facts[path] = facts_from_file(path)
            except Exception as exc:  # unreadable file: say so, keep the others
                self.status.setText(tr("meth.read_error", file=Path(path).name, error=exc))
                return None
            finally:
                QApplication.restoreOverrideCursor()
        return self._facts[path]

    def regenerate(self) -> None:
        facts = [f for f in (self._facts_for(p) for p in self.checked_paths()) if f is not None]
        if not facts:
            self.report = None
            for page in (self.page_zh, self.page_en):
                page.body.setPlainText(tr("meth.empty"))
                page.refs.setPlainText("")
            self.notes.setText("")
            self._enable(False)
            return
        self.report = build_report(facts, self.scope.currentData())
        self.page_zh.body.setPlainText(self.report.zh)
        self.page_en.body.setPlainText(self.report.en)
        self.page_zh.refs.setPlainText(reference_list(self.report, "zh"))
        self.page_en.refs.setPlainText(reference_list(self.report, "en"))
        items = [tr(f"meth.note.{code}", **values) for code, values in self.report.notes]
        items.append(tr("meth.note_always"))
        html = "".join(f"<li>{_esc(t)}</li>" for t in items)
        self.notes.setText(f"<b>{_esc(tr('meth.notes'))}</b><ul style='margin:0'>{html}</ul>")
        self._enable(True)

    def _enable(self, on: bool) -> None:
        for b in (self.btn_copy_body, self.btn_copy_refs, self.btn_copy_all, self.btn_save, self.btn_bib, self.btn_ris):
            b.setEnabled(on)

    def _page(self) -> _LangPage:
        return self.page_zh if self.tabs.currentIndex() == 0 else self.page_en

    def _copy(self, text: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self.status.setText(tr("meth.copied"))

    def _save_txt(self) -> None:
        name, _ = QFileDialog.getSaveFileName(self, tr("meth.save_txt"), str(Path(self._last_dir) / "methods.txt"),
                                              "Text (*.txt)")
        if name:
            text = self.page_zh.all_text() + "\n\n" + self.page_en.all_text()
            Path(name).write_text(text, encoding="utf-8")
            self.status.setText(tr("meth.saved", path=name))

    def _export(self, kind: str) -> None:
        if self.report is None:
            return
        ext = ".bib" if kind == "bib" else ".ris"
        name, _ = QFileDialog.getSaveFileName(self, tr("meth.bibtex" if kind == "bib" else "meth.ris"),
                                              str(Path(self._last_dir) / f"methods_refs{ext}"), f"*{ext}")
        if name:
            text = to_bibtex(self.report.refs) if kind == "bib" else to_ris(self.report.refs)
            Path(name).write_text(text, encoding="utf-8")
            self.status.setText(tr("meth.saved", path=name))


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
