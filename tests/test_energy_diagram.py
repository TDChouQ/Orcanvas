"""Reaction energy diagram from the energy table."""

from __future__ import annotations

from pathlib import Path

import pytest

from orcanvas.analysis.energy_diagram import DiagramStyle, Level, Series, draw, slots

DATA = Path(__file__).parent / "data" / "orca611"


def _texts(fig):
    return [t.get_text() for t in fig.axes[0].texts]


def test_draw_levels_connectors_and_values():
    s = Series("", [Level("R", 0.0), Level("TS1", 18.25, kind="ts"), Level("INT", -3.0), Level("P", -12.4)])
    fig = draw([s], DiagramStyle(decimals=1, ts_color="#dc2626"))
    ax = fig.axes[0]
    assert len(ax.lines) == 4 + 3 + 1                      # bars, connectors, the zero line
    texts = _texts(fig)
    assert "18.2" in texts or "18.3" in texts
    assert {"R", "TS1", "INT", "P"} <= set(texts)
    ts_value = next(t for t in ax.texts if t.get_text().startswith("18."))
    assert ts_value.get_color() == "#dc2626"
    lo, hi = ax.get_ylim()
    assert lo < -12.4 and hi > 18.25
    assert ax.get_ylabel() == "ΔG (kcal/mol)"


def test_two_routes_share_positions_and_label_once():
    a = Series("uncat.", [Level("R", 0.0), Level("TS", 30.0, kind="ts"), Level("P", -5.0)])
    b = Series("cat.", [Level("R", 0.0, 0), Level("TS-cat", 15.0, 1, "ts"), Level("P", -5.0, 2)])
    fig = draw([a, b], DiagramStyle(y_axis=False))
    assert slots([a, b]) == 3
    texts = _texts(fig)
    assert texts.count("R") == 1 and texts.count("P") == 1   # shared labels once
    assert "TS-cat" in texts                                   # a second route's own TS is named (S9)
    assert fig.axes[0].get_legend() is not None
    assert not fig.axes[0].get_yticks().size


def test_empty_diagram():
    fig = draw([])
    assert not fig.axes[0].axison


def test_dialog_from_the_energy_table(qtbot, tmp_path):
    from PIL import Image
    from PySide6.QtCore import Qt

    from orcanvas.gui.dialogs.energy_table import EnergyTableDialog

    et = EnergyTableDialog()
    qtbot.addWidget(et)
    et.add_paths([DATA / "benzene_optfreq.out", DATA / "hcn_optts_freq.out", DATA / "co2_optfreq.out"])
    et.set_reference([0])
    items = et.diagram_items()
    assert [i[0] for i in items][0].startswith("benzene") and items[0][1] == 0.0
    assert [i[2] for i in items] == [False, True, False]     # one imaginary mode: a TS
    dlg = et.open_diagram()
    qtbot.addWidget(dlg)
    assert dlg.table.rowCount() == 3 and len(dlg.series()[0].levels) == 3
    dlg.table.item(1, 1).setText("TS1")
    dlg.table.selectRow(2)
    dlg.move_row(-1)
    assert dlg.table.item(1, 1).text().startswith("co2") and dlg.table.item(2, 1).text() == "TS1"
    assert [lv.label for lv in dlg.series()[0].levels][2] == "TS1" and dlg.series()[0].levels[2].kind == "ts"
    dlg.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
    dlg.renumber()
    assert len(dlg.series()[0].levels) == 2 and dlg.table.item(1, 3).text() == "1"
    dlg.table.item(2, 4).setText("2")                        # a second route
    dlg.renumber()
    assert len(dlg.series()) == 2
    p = dlg.export(str(tmp_path / "d.png"), "PNG, transparent (*.png)")
    img = Image.open(p)
    assert img.mode == "RGBA" and img.getpixel((0, 0))[3] == 0
    p = dlg.export(str(tmp_path / "d.tif"), "TIFF, white (*.tif)")
    w, h = Image.open(p).size
    assert w > 2000 and h > 1000                              # 600 dpi
    assert dlg.export(str(tmp_path / "d.svg"), "").read_text(encoding="utf-8").startswith("<?xml")


def test_needs_two_levels(qtbot, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from orcanvas.gui.dialogs.energy_table import EnergyTableDialog

    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: shown.append(a[2]))
    et = EnergyTableDialog()
    qtbot.addWidget(et)
    et.add_paths([DATA / "h2o_optfreq.out"])
    assert et.open_diagram() is None and shown


def test_hcn_to_hnc_profile():
    """HF-3c minima made for this, with the repository's TS: a known barrier and reaction energy."""
    from orcanvas.analysis.energy_table import read_rows, relative

    rows = read_rows([DATA / "hcn_optfreq.out", DATA / "hcn_optts_freq.out", DATA / "hnc_optfreq.out"])
    assert [r.n_imag for r in rows] == [0, 1, 0]
    de = relative(rows, "e", [0])
    # HNC lies about 15 kcal/mol above HCN; HF-3c's minimal basis puts the TS at about 84
    # (larger than correlated values near 48 kcal/mol)
    assert de[0] == 0.0 and 70 < de[1] < 100 and 10 < de[2] < 20
    from orcanvas.analysis.energy_diagram import levels_from_rows

    levels = levels_from_rows(rows, de, ["HCN", "TS", "HNC"])
    assert [lv.kind for lv in levels] == ["", "ts", ""]


def test_a_level_of_several_routes_is_drawn_once():
    from orcanvas.analysis.energy_diagram import NEUTRAL, Level, Series, draw

    routes = [Series(n, [Level("R", 0.0, 0), Level(f"TS {n}", e, 1, "ts"), Level("P", -5.0, 2)])
              for n, e in (("a", 20.0), ("b", 10.0))]
    ax = draw(routes).axes[0]
    texts = [t.get_text() for t in ax.texts]
    assert sorted(texts) == sorted(["0.0", "R", "20.0", "TS a", "10.0", "TS b", "−5.0", "P"])
    assert next(t for t in ax.texts if t.get_text() == "0.0").get_color() == NEUTRAL
