"""Energy table → Energy diagram: the reaction profile figure, from rows of the energy table."""

from __future__ import annotations

from pathlib import Path

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from orcanvas.analysis.energy_diagram import DiagramStyle, Level, Series, draw
from orcanvas.gui.i18n import tr
from orcanvas.gui.mpl_config import configure_matplotlib

COLS = ("use", "label", "energy", "pos", "route")


class EnergyDiagramDialog(QDialog):
    """Levels (label, energy, position, route) on the left, the figure on the right."""

    def __init__(self, items: list[tuple[str, float, bool]], *, quantity: str = "ΔG", unit: str = "kcal/mol",
                 parent: QWidget | None = None, start_dir: str = "") -> None:
        """``items``: (label, relative energy, is a transition state) in the energy table's order."""
        super().__init__(parent)
        configure_matplotlib()
        self.setWindowTitle(tr("ediag.title"))
        self.start_dir = start_dir
        self._filling = False

        root = QHBoxLayout(self)
        split = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(split)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        hint = QLabel(tr("ediag.hint"))
        hint.setWordWrap(True)
        lv.addWidget(hint)
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels([tr(f"ediag.col.{c}", unit=unit) for c in COLS])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for c in (0, 2, 3, 4):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        lv.addWidget(self.table, 1)
        move = QHBoxLayout()
        self.btn_up = QPushButton(tr("ediag.up"))
        self.btn_down = QPushButton(tr("ediag.down"))
        self.btn_renumber = QPushButton(tr("ediag.renumber"))
        self.btn_renumber.setToolTip(tr("ediag.renumber_tip"))
        for b in (self.btn_up, self.btn_down, self.btn_renumber):
            move.addWidget(b)
        move.addStretch(1)
        lv.addLayout(move)

        grid = QGridLayout()
        self.ed_quantity = QLineEdit(quantity)
        self.ed_unit = QLineEdit(unit)
        self.ed_unit.setReadOnly(True)
        self.spin_dec = QSpinBox()
        self.spin_dec.setRange(0, 3)
        self.spin_dec.setValue(1)
        self.combo_conn = QComboBox()
        for key, ls in (("dashed", "--"), ("dotted", ":"), ("solid", "-")):
            self.combo_conn.addItem(tr(f"ediag.conn.{key}"), ls)
        self.chk_axis = QCheckBox(tr("ediag.axis"))
        self.chk_axis.setChecked(True)
        self.chk_values = QCheckBox(tr("ediag.values"))
        self.chk_values.setChecked(True)
        self.chk_ts = QCheckBox(tr("ediag.ts_red"))
        self.chk_ts.setChecked(True)
        self.spin_w = QDoubleSpinBox()
        self.spin_w.setRange(2.0, 20.0)
        self.spin_w.setValue(6.5)
        self.spin_w.setSuffix(" in")
        self.spin_h = QDoubleSpinBox()
        self.spin_h.setRange(1.5, 15.0)
        self.spin_h.setValue(3.8)
        self.spin_h.setSuffix(" in")
        self.spin_font = QDoubleSpinBox()
        self.spin_font.setRange(5.0, 24.0)
        self.spin_font.setValue(9.0)
        self.spin_font.setSuffix(" pt")
        self.ed_title = QLineEdit()
        rows = ((("ediag.quantity", self.ed_quantity), ("ediag.decimals", self.spin_dec)),
                (("ediag.connector", self.combo_conn), ("ediag.font", self.spin_font)),
                (("ediag.width", self.spin_w), ("ediag.height", self.spin_h)),
                (("ediag.title_text", self.ed_title), (None, None)))
        for r, pair in enumerate(rows):
            for c, (key, w) in enumerate(pair):
                if key is None:
                    continue
                grid.addWidget(QLabel(tr(key)), r, 2 * c)
                grid.addWidget(w, r, 2 * c + 1)
        checks = QHBoxLayout()
        for w in (self.chk_axis, self.chk_values, self.chk_ts):
            checks.addWidget(w)
        checks.addStretch(1)
        lv.addLayout(grid)
        lv.addLayout(checks)
        split.addWidget(left)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        self.figure = Figure(figsize=(6.5, 3.8))
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.mpl_connect("resize_event", self._fit_preview)
        rv.addWidget(self.canvas, 1)
        out = QHBoxLayout()
        self.lbl_status = QLabel()
        out.addWidget(self.lbl_status, 1)
        self.btn_export = QPushButton(tr("ediag.export"))
        self.btn_close = QPushButton(tr("ediag.close"))
        out.addWidget(self.btn_export)
        out.addWidget(self.btn_close)
        rv.addLayout(out)
        split.addWidget(right)
        split.setSizes([430, 620])

        self.set_items(items)
        self.btn_up.clicked.connect(lambda: self.move_row(-1))
        self.btn_down.clicked.connect(lambda: self.move_row(1))
        self.btn_renumber.clicked.connect(self.renumber)
        self.btn_export.clicked.connect(lambda: self.export())
        self.btn_close.clicked.connect(self.accept)
        self.table.itemChanged.connect(lambda _it: self.redraw())
        for w in (self.spin_dec, self.spin_w, self.spin_h, self.spin_font):
            w.valueChanged.connect(lambda _v: self.redraw())
        self.combo_conn.currentIndexChanged.connect(lambda _i: self.redraw())
        for w in (self.chk_axis, self.chk_values, self.chk_ts):
            w.toggled.connect(lambda _b: self.redraw())
        for w in (self.ed_quantity, self.ed_title):
            w.textChanged.connect(lambda _t: self.redraw())
        self.resize(1100, 560)
        self.redraw()

    # ------------------------------------------------------------------ levels
    def set_items(self, items) -> None:
        self._filling = True
        self.table.setRowCount(len(items))
        self._ts = []
        for row, (label, energy, is_ts) in enumerate(items):
            self._ts.append(bool(is_ts))
            use = QTableWidgetItem()
            use.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            use.setCheckState(Qt.CheckState.Checked)
            self.table.setItem(row, 0, use)
            self.table.setItem(row, 1, QTableWidgetItem(label))
            e = QTableWidgetItem(f"{energy:.2f}")
            e.setData(Qt.ItemDataRole.UserRole, float(energy))
            self.table.setItem(row, 2, e)
            self.table.setItem(row, 3, QTableWidgetItem(str(row + 1)))
            self.table.setItem(row, 4, QTableWidgetItem("1"))
        self._filling = False

    def set_series(self, series: list[Series]) -> None:
        """Levels that already have a place and a route (a reaction project)."""
        rows = [(s.name, lv) for s in series for lv in s.levels]
        self.set_items([(lv.label, lv.energy, lv.kind == "ts") for _n, lv in rows])
        self._filling = True
        for row, (name, lv) in enumerate(rows):
            self.table.item(row, 3).setText(str((lv.position or 0) + 1))
            self.table.item(row, 4).setText(name or "1")
        self._filling = False
        self.redraw()

    def _row(self, row: int) -> list[QTableWidgetItem]:
        return [self.table.takeItem(row, c) for c in range(len(COLS))]

    def move_row(self, step: int) -> None:
        row = self.table.currentRow()
        dest = row + step
        if row < 0 or not 0 <= dest < self.table.rowCount():
            return
        self._filling = True
        a, b = self._row(row), self._row(dest)
        for c in range(len(COLS)):
            self.table.setItem(row, c, b[c])
            self.table.setItem(dest, c, a[c])
        self._ts[row], self._ts[dest] = self._ts[dest], self._ts[row]
        self._filling = False
        self.renumber()
        self.table.selectRow(dest)

    def renumber(self) -> None:
        """Positions 1, 2, 3 … in table order, counted separately for each route."""
        self._filling = True
        count: dict[str, int] = {}
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0).checkState() != Qt.CheckState.Checked:
                continue
            route = (self.table.item(row, 4).text() or "1").strip()
            count[route] = count.get(route, 0) + 1
            self.table.item(row, 3).setText(str(count[route]))
        self._filling = False
        self.redraw()

    def series(self) -> list[Series]:
        routes: dict[str, list[Level]] = {}
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0).checkState() != Qt.CheckState.Checked:
                continue
            route = (self.table.item(row, 4).text() or "1").strip()
            try:
                pos = max(1, int(self.table.item(row, 3).text())) - 1
            except ValueError:
                pos = None
            energy = self.table.item(row, 2).data(Qt.ItemDataRole.UserRole)
            routes.setdefault(route, []).append(Level(self.table.item(row, 1).text(), float(energy), pos,
                                                      "ts" if self._ts[row] else ""))
        out = []
        for name, levels in routes.items():
            levels.sort(key=lambda lv: lv.position if lv.position is not None else 0)
            shown = tr("ediag.route", name=name) if name.isdigit() else name
            out.append(Series(shown if len(routes) > 1 else "", levels))
        return out

    def style(self) -> DiagramStyle:
        return DiagramStyle(unit=self.ed_unit.text(), decimals=self.spin_dec.value(), quantity=self.ed_quantity.text(),
                            connector=self.combo_conn.currentData(), show_values=self.chk_values.isChecked(),
                            width_in=self.spin_w.value(), height_in=self.spin_h.value(),
                            font_pt=self.spin_font.value(), ts_color="#dc2626" if self.chk_ts.isChecked() else "",
                            title=self.ed_title.text(), y_axis=self.chk_axis.isChecked())

    def redraw(self) -> None:
        if self._filling:
            return
        draw(self.series(), self.style(), figure=self.figure)
        self._fit_preview()

    def _fit_preview(self, *_a) -> None:
        """draw() lays the figure out for the export size; the preview is the canvas's size, so lay
        it out again for that (otherwise the y-axis title falls off the left edge)."""
        dpi = self.figure.dpi or 100
        w, h = self.canvas.width(), self.canvas.height()
        if w > 50 and h > 50:
            self.figure.set_size_inches(w / dpi, h / dpi, forward=False)
            try:
                self.figure.tight_layout()
            except (ValueError, RuntimeError):     # nothing drawn yet
                pass
        self.canvas.draw_idle()

    # ------------------------------------------------------------------ export
    def export(self, path: str | None = None, flt: str = "") -> Path | None:
        from orcanvas.gui.panels.spectrum import export_figure

        if path is None:
            path, flt = QFileDialog.getSaveFileName(self, tr("ediag.export"),
                                                    str(Path(self.start_dir or ".") / "energy_diagram.png"),
                                                    tr("ediag.filter"))
            if not path:
                return None
        try:
            fig = draw(self.series(), self.style())          # its own figure at the chosen size
            p = export_figure(fig, path, flt or "")
        except Exception as exc:                              # noqa: BLE001 - shown to the user
            QMessageBox.warning(self, tr("app.save_error_title"), tr("app.save_error_body", path=path, error=exc))
            return None
        self.lbl_status.setText(tr("app.exported_file", filename=p.name))
        return p
