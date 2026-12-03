"""NMR: shieldings, couplings, chemical shifts against a reference, the NMR page.

Fixtures: CH3F and TMS, B3LYP/def2-SVP, made by nmr/make_nmr_fixtures.sh with ORCA 6.1.1.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from orcanvas.io.orca_out import parse_orca_output
from orcanvas.io.registry import load_file

DATA = Path(__file__).parent / "data" / "orca611" / "nmr"


def test_shielding_table():
    r = parse_orca_output(DATA / "ch3f_nmr.out")
    by_el = {}
    for s in r.nmr_shieldings:
        by_el.setdefault(s.element, []).append(s)
    assert sorted(by_el) == ["C", "F", "H"] and len(by_el["H"]) == 3
    assert [s.atom for s in by_el["H"]] == [2, 3, 4]
    h = [s.isotropic for s in by_el["H"]]
    assert max(h) - min(h) < 0.01                      # the three methyl H are equivalent
    assert 20 < h[0] < 35 and 100 < by_el["C"][0].isotropic < 200   # sane magnitudes (ppm)


def test_couplings():
    r = parse_orca_output(DATA / "ch3f_jcoup.out")
    j = r.nmr_couplings
    assert (0, 1) in j and all(i < k for i, k in j)
    assert j[(0, 1)] < 0 or j[(0, 1)] > 0               # C–F one-bond coupling present
    assert abs(j[(0, 1)]) > 100                         # ¹J(C,F) is large
    assert abs(j[(0, 2)]) > 80                          # ¹J(C,H) ~ 120–150 Hz
    assert not r.nmr_shieldings


def test_reference_and_merging():
    from orcanvas.gui.panels.nmr import merge_equivalent, reference_from_output

    ref_c = reference_from_output(DATA / "tms_nmr.out", "C")
    ref_h = reference_from_output(DATA / "tms_nmr.out", "H")
    assert ref_c is not None and ref_h is not None
    r = parse_orca_output(DATA / "ch3f_nmr.out")
    h = np.array([s.isotropic for s in r.nmr_shieldings if s.element == "H"])
    c = next(s.isotropic for s in r.nmr_shieldings if s.element == "C")
    # CH3F: experiment δH 4.3, δC 75 ppm; B3LYP/def2-SVP is rough but must land near them
    assert 3.0 < ref_h - h.mean() < 5.5
    assert 55 < ref_c - c < 95
    groups = merge_equivalent([2, 3, 4], h, 0.05)
    assert len(groups) == 1 and groups[0][1] == [2, 3, 4]
    assert len(merge_equivalent([2, 3, 4], np.array([1.0, 1.04, 1.08]), 0.05)) == 1   # chain-linked
    assert len(merge_equivalent([2, 3, 4], h, 0.0)) == 3


def _win(qtbot):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    win = MainWindow(settings=Settings(), settings_path=Path("unused.json"), restore_state=False)
    qtbot.addWidget(win)
    return win


def test_nmr_page(qtbot, tmp_path, monkeypatch):
    from orcanvas.gui.panels.nmr import reference_from_output

    win = _win(qtbot)
    assert win.load_document(DATA / "ch3f_nmr.out", show_error_dialog=False)
    assert win.tabs.isTabEnabled(3)
    sp = win.spectrum_panel
    sp.set_source("nmr")
    nmr = sp.nmr
    assert sp.stack.currentWidget() is nmr
    assert [nmr.combo_el.itemData(i) for i in range(nmr.combo_el.count())] == ["H", "C", "F"]
    assert nmr.table.rowCount() == 1 and nmr.table.item(0, 1).text() == "3"      # merged methyl
    assert "σ" in nmr.ax.get_xlabel()
    # reference from the TMS output → chemical shifts, remembered in the settings
    monkeypatch.setattr("orcanvas.gui.panels.nmr.QFileDialog.getOpenFileName",
                        lambda *a, **k: (str(DATA / "tms_nmr.out"), ""))
    nmr._reference_from_file()
    assert nmr.chk_ref.isChecked() and "δ" in nmr.ax.get_xlabel()
    assert win._settings.nmr_references["H"] == pytest.approx(reference_from_output(DATA / "tms_nmr.out", "H"))
    lo, hi = nmr.ax.get_xlim()
    assert lo > hi                                                             # high δ on the left
    # clicking a peak selects its atoms in the 3-D view
    nmr.table.selectRow(0)
    assert sorted(win.viewer.selected_atoms) == [2, 3, 4]
    out = tmp_path / "nmr.csv"
    nmr.write_csv(out)
    rows = out.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("atom,element,sigma_iso_ppm,delta_ppm") and len(rows) == 4
    # couplings file: the J table is shown
    assert win.load_document(DATA / "ch3f_jcoup.out", show_error_dialog=False)
    sp.set_source("nmr")
    assert not nmr.table_j.isHidden() and nmr.table_j.rowCount() > 0
    assert [nmr.combo_el.itemData(i) for i in range(nmr.combo_el.count())] == ["H", "C", "F"]
    nmr.combo_el.setCurrentIndex(2)                                   # F: J(C,F) and three J(F,H)
    assert nmr.table_j.rowCount() == 4 and nmr.table.rowCount() == 0


def test_isotope_label_avoids_unicode_superscripts():
    from orcanvas.gui.panels.nmr import isotope_mathtext

    assert isotope_mathtext("F") == "$^{19}$F" and isotope_mathtext("H") == "$^{1}$H"
    assert isotope_mathtext("Xx") == "Xx"


def test_switching_element_moves_the_highlight(qtbot):
    from orcanvas.gui.panels.nmr import NmrPanel

    r = parse_orca_output(DATA / "ch3f_nmr.out")
    panel = NmrPanel()
    qtbot.addWidget(panel)
    panel.set_data(r.nmr_shieldings, {}, ["C", "F", "H", "H", "H"])
    got = []
    panel.atoms_selected.connect(got.append)
    panel.table.selectRow(0)                                  # H group
    panel.combo_el.setCurrentIndex(panel.combo_el.findData("F"))
    panel.table.selectRow(0)                                  # same row index, different atoms
    assert got == [[2, 3, 4], [], [1]]
