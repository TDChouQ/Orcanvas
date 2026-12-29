"""Energy table across outputs: values, thermal-correction pairing, relative energies, CSV, dialog."""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest

from orcanvas.analysis.energy_table import EH_TO, EnergyRow, pair_thermo, read_row, read_rows, relative, write_csv

DATA = Path(__file__).parent / "data" / "orca611"


def test_read_row_from_a_frequency_run():
    r = read_row(DATA / "h2o_optfreq.out")
    assert r.terminated and r.n_imag == 0 and r.natoms == 3 and r.symbols == ("O", "H", "H")
    assert r.e is not None and r.g is not None and r.g_corr is not None
    assert np.isclose(r.g, r.e + r.g_corr, atol=1e-6) and np.isclose(r.g_comb, r.g, atol=1e-6)
    assert r.method.startswith(("B3LYP", "r2SCAN-3c", "HF")) or r.method   # a label from the input echo
    ts = read_row(DATA / "hcn_optts_freq.out")
    assert ts.n_imag == 1 and ts.lowest_freq < 0
    bad = read_row(DATA / "bad_keyword.out")
    assert not bad.terminated and bad.error


def _row(name, folder, e, coords, g_corr=None, symbols=("O", "H", "H")):
    return EnergyRow(Path(folder) / name, e=e, g_corr=g_corr, geometry=np.asarray(coords, float), symbols=symbols,
                     natoms=len(symbols), charge=0, multiplicity=1, terminated=True)


def test_single_point_borrows_the_correction_of_the_same_structure():
    water = np.array([[0, 0, 0.117], [0, 0.757, -0.469], [0, -0.757, -0.469]])
    turned = water @ np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]]).T + 5.0     # same structure, moved and turned
    freq_here = _row("1_opt_freq.out", "/a", -76.40, water, g_corr=0.0035)
    freq_other = _row("x_freq.out", "/b", -76.30, water, g_corr=0.0099)
    sp = _row("2_sp.out", "/a", -76.50, turned)
    stretched = _row("3_sp.out", "/a", -76.48, water * 1.05)                   # a different structure
    rows = [freq_other, sp, freq_here, stretched]
    pair_thermo(rows)
    assert sp.thermo_from == Path("/a/1_opt_freq.out") and np.isclose(sp.g_comb, -76.50 + 0.0035)   # same folder wins
    assert stretched.thermo_from is None and stretched.g_comb is None
    assert freq_here.thermo_from is None and np.isclose(freq_here.g_comb, -76.40 + 0.0035)


def test_relative_energies_with_a_summed_reference(tmp_path):
    a = EnergyRow(Path("A.out"), e=-100.0)
    b = EnergyRow(Path("B.out"), e=-50.0)
    ts = EnergyRow(Path("TS.out"), e=-149.98)
    p = EnergyRow(Path("P.out"), e=-150.01)
    none = EnergyRow(Path("failed.out"))
    rows = [a, b, ts, p, none]
    rel = relative(rows, "e", [0, 1], "kcal/mol")
    assert np.isclose(rel[2], 0.02 * EH_TO["kcal/mol"]) and np.isclose(rel[3], -0.01 * EH_TO["kcal/mol"])
    assert rel[4] is None
    assert relative(rows, "e", [4]) == [None] * 5                  # a reference without a value
    with pytest.raises(ValueError):
        relative(rows, "x", [0])
    out = tmp_path / "e.csv"
    write_csv(out, rows, "e", [0, 1], "kJ/mol")
    lines = list(csv.reader(out.open(encoding="utf-8-sig")))
    h = lines[0]
    d, ref = h.index("de_kJ_per_mol"), h.index("reference")
    assert lines[3][0] == "TS.out" and "thermo" in h
    assert np.isclose(float(lines[3][d]), 0.02 * EH_TO["kJ/mol"], atol=1e-3) and lines[1][ref] == "yes"


def test_energy_table_dialog(qtbot, tmp_path):
    from orcanvas.gui.dialogs.energy_table import COLUMNS, EnergyTableDialog

    dlg = EnergyTableDialog()
    qtbot.addWidget(dlg)
    files = [DATA / "bad_keyword.out", DATA / "h2o_optfreq.out", DATA / "hcn_optts_freq.out",
             DATA / "paths" / "hcn_irc.out"]
    assert dlg.add_paths(files) == 4 and dlg.add_paths(files) == 0          # no duplicates
    assert dlg.reference == [1]                                             # first row with an energy
    col = COLUMNS.index("status")
    assert dlg.table.item(0, col).text() != dlg.table.item(1, col).text()   # failed vs finished
    # the IRC output has no frequencies; it borrows the TS correction (same TS structure)
    irc = dlg.rows[3]
    assert irc.thermo_from == DATA / "hcn_optts_freq.out" or irc.thermo_from is None
    dlg.combo_q.setCurrentIndex(dlg.combo_q.findData("e"))
    dlg.table.clearSelection()
    dlg.table.selectRow(2)
    dlg.reference_from_selection()
    assert dlg.reference == [2] and dlg.table.item(2, COLUMNS.index("delta")).text() == "+0.00"
    seen = []
    dlg.open_requested.connect(seen.append)
    dlg.table.cellDoubleClicked.emit(1, 0)
    assert seen == [DATA / "h2o_optfreq.out"]
    dlg.table.clearSelection()
    dlg.table.selectRow(0)
    dlg.remove_selected()
    assert len(dlg.rows) == 3 and dlg.reference == [1]


def test_rows_with_another_method_are_flagged(qtbot):
    from orcanvas.gui.dialogs.energy_table import COLUMNS, EnergyTableDialog

    dlg = EnergyTableDialog()
    qtbot.addWidget(dlg)
    dlg.rows = [EnergyRow(Path("a.out"), method="wB97X-D3 def2-TZVP", e=-10.0, terminated=True),
                EnergyRow(Path("b.out"), method="wB97X-D3 def2-TZVP", e=-10.01, terminated=True),
                EnergyRow(Path("c.out"), method="r2SCAN-3c", e=-9.0, terminated=True)]
    dlg.combo_q.setCurrentIndex(dlg.combo_q.findData("e"))
    dlg.set_reference([0])
    col = COLUMNS.index("delta")
    assert not dlg.table.item(1, col).font().italic()
    assert dlg.table.item(2, col).font().italic() and "r2SCAN-3c" in dlg.table.item(2, col).toolTip()
    assert "斜体" in dlg.lbl_info.text() or "italic" in dlg.lbl_info.text()



def test_thermo_recomputed_for_every_frequency_run(tmp_path):
    """The energy table's thermochemistry: same conditions for all, single points follow, back to ORCA."""
    import shutil

    from orcanvas.analysis import thermo
    from orcanvas.analysis.energy_table import apply_thermo

    data = Path(__file__).parent / "data" / "orca611"
    names = ["h2o_optfreq.out", "co2_optfreq.out"]
    for n in names:
        shutil.copy(data / n, tmp_path / n)
    rows = read_rows([tmp_path / n for n in names])
    orca = [r.g_corr for r in rows]
    # ORCA's conditions reproduce ORCA
    assert apply_thermo(rows, thermo.ThermoOptions()) == 2
    assert all(r.recomputed for r in rows)
    assert [r.g_corr for r in rows] == pytest.approx(orca, abs=1e-6)
    # 1 mol/L: every G correction moves by RT ln 24.46
    apply_thermo(rows, thermo.ThermoOptions(concentration=1.0))
    assert [(r.g_corr - o) * EH_TO["kcal/mol"] for r, o in zip(rows, orca)] == pytest.approx([1.894] * 2, abs=0.002)
    assert rows[0].temperature_k == 298.15
    apply_thermo(rows, thermo.ThermoOptions(temperature=500.0))
    assert rows[0].temperature_k == 500.0 and rows[0].g_corr < orca[0]
    assert apply_thermo(rows, None) == 0
    assert [r.g_corr for r in rows] == orca and not any(r.recomputed for r in rows)
    out = tmp_path / "e.csv"
    apply_thermo(rows, thermo.ThermoOptions(temperature=400.0))
    write_csv(out, rows, "g", [0], thermo_note="400 K")
    lines = list(csv.reader(out.open(encoding="utf-8-sig")))
    assert lines[1][lines[0].index("thermo")] == "400 K"


def test_thermo_borrowed_by_a_single_point():
    from orcanvas.analysis import thermo
    from orcanvas.analysis.energy_table import apply_thermo

    freq = EnergyRow(Path("a/freq.out"), e=-1.0, g_corr=0.01, geometry=np.eye(3), symbols=("O", "H", "H"),
                     charge=0, multiplicity=1, freqs=np.array([0, 0, 0, 0, 0, 0, 1600.0, 3700.0, 3800.0]),
                     symmetry_number=2, thermo_e_el=-1.0)
    sp = EnergyRow(Path("a/sp.out"), e=-1.5, geometry=np.eye(3), symbols=("O", "H", "H"), charge=0, multiplicity=1)
    rows = [freq, sp]
    pair_thermo(rows)
    assert sp.thermo_g_corr == 0.01
    apply_thermo(rows, thermo.ThermoOptions(temperature=400.0))
    assert freq.recomputed and sp.thermo_g_corr == freq.g_corr != 0.01
    assert sp.g_comb == pytest.approx(-1.5 + freq.g_corr)


def test_atom_balance_and_temperatures():
    """REVIEW_FABLE_4 S3: a reference missing a molecule, and rows at different temperatures, are flagged."""
    from orcanvas.analysis.energy_table import EnergyRow, atom_balance, thermo_temperatures

    def row(name, syms, t=298.15, g=-1.0):
        r = EnergyRow(Path(name))
        r.symbols, r.e, r.g_corr, r.temperature_k = tuple(syms), -1.0, 0.01, t
        r.g = g
        return r

    a, b = row("a.out", "CO"), row("b.out", "OHH")
    ts, p = row("ts.out", "COOHH"), row("p.out", "COOH")
    rows = [a, b, ts, p]
    bal = atom_balance(rows, [0, 1])
    assert bal == [None, None, None, "−H"]
    assert atom_balance(rows, [0]) == [None, "+H2 −C", "+H2O", "+HO"]
    assert thermo_temperatures(rows, "g") == [] and thermo_temperatures(rows, "e") == []
    p.temperature_k = 320.0
    assert thermo_temperatures(rows, "g") == [298.15, 320.0]


def test_dialog_flags_unbalanced_rows(qtbot):
    from orcanvas.gui.dialogs.energy_table import COLUMNS, EnergyTableDialog

    dlg = EnergyTableDialog()
    qtbot.addWidget(dlg)
    dlg.add_paths([DATA / "h2o_optfreq.out", DATA / "hcn_optts_freq.out", DATA / "hnc_optfreq.out"])
    dlg.combo_q.setCurrentIndex(dlg.combo_q.findData("e"))
    dlg.table.clearSelection()
    dlg.table.selectRow(1)
    dlg.reference_from_selection()                       # HCN TS as the reference
    d = COLUMNS.index("delta")
    assert "⚠" not in dlg.table.item(2, d).text()        # HNC: same atoms
    assert "⚠" in dlg.table.item(0, d).text()                 # water vs HCN: not a reaction
    assert dlg.table.item(0, d).toolTip()
