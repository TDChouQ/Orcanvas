"""Tools → Thermochemistry window."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

DATA = Path(__file__).parent / "data" / "orca611"
KCAL = 627.509474


@pytest.fixture
def win(qtbot, tmp_path):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    w = MainWindow(settings=Settings(), settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(w)
    return w


def _col(dlg, key, col=1):
    from orcanvas.gui.dialogs.thermo import ROWS

    t = dlg.table.item(ROWS.index(key), col).text()
    return float(t) if t else None


def test_dialog_reproduces_orca_and_follows_tabs(win, tmp_path):
    assert win.load_document(DATA / "benzene_optfreq.out")
    dlg = win.open_thermo()
    assert dlg.isVisible() and dlg.is_orca_setup()
    assert dlg.spin_sn.value() == 12 and dlg.spin_t.value() == pytest.approx(298.15)
    assert _col(dlg, "g") == pytest.approx(-229.11312047, abs=1e-6)
    assert _col(dlg, "g", 2) == pytest.approx(-229.11312047, abs=1e-9)
    assert abs(_col(dlg, "g", 3)) < 0.001                  # Δ in kcal/mol
    assert "D6h" in dlg.lbl_source.text()
    # 1 mol/L: G goes up by RT ln 24.46
    dlg.combo_state.setCurrentIndex(1)
    assert not dlg.is_orca_setup()
    assert _col(dlg, "g", 3) == pytest.approx(1.894, abs=0.002)
    # another temperature, then back to ORCA's settings
    g298 = _col(dlg, "g")
    dlg.spin_t.setValue(400.0)
    assert _col(dlg, "g") < g298 - 0.005
    dlg.reset()
    assert dlg.is_orca_setup() and dlg.combo_state.currentIndex() == 0
    # exports
    p = dlg.export_csv(str(tmp_path / "t.csv"))
    rows = list(csv.reader(open(p, encoding="utf-8")))
    assert rows[1] == ["term", "Eh", "kcal/mol"] and any(r[0] == "g" for r in rows)
    dlg.spin_from.setValue(250)
    dlg.spin_to.setValue(350)
    dlg.spin_step.setValue(50)
    p = dlg.export_scan(str(tmp_path / "s.csv"))
    rows = list(csv.reader(open(p, encoding="utf-8")))
    assert [r[0] for r in rows[1:]] == ["250", "300", "350"]
    dlg.copy_table()
    assert "g\t" in __import__("PySide6.QtWidgets").QtWidgets.QApplication.clipboard().text()
    # a second tab: the window follows it
    assert win.load_document(DATA / "co2_optfreq.out")
    assert dlg.source.name == "co2_optfreq.out" and dlg.spin_sn.value() == 2
    win.switch_tab(0)
    assert dlg.source.name == "benzene_optfreq.out"


def test_low_modes_and_no_frequencies(win):
    assert win.load_document(DATA / "ch2o_tddft.out")
    dlg = win.open_thermo()
    assert dlg.source is None and not dlg.table.isEnabled()
    assert win.load_document(DATA / "hcn_optts_freq.out")
    assert dlg.source is not None and "1" in dlg.lbl_source.text()
    assert dlg.result.n_imaginary == 1


def test_vibration_panel_button(win):
    assert win.load_document(DATA / "h2o_optfreq.out")
    win.vibrations_panel.btn_thermo.click()
    assert win._thermo is not None and win._thermo.isVisible()
    dlg = win._thermo
    dlg.spin_scale.setValue(0.95)
    assert _col(dlg, "zpe") == pytest.approx(0.02120201 * 0.95, abs=2e-7)
    dlg.chk_raise.setChecked(True)
    assert not dlg.lbl_low.isVisible()


def test_hess_file_gives_corrections_only(win):
    assert win.load_document(DATA / "h2o_optfreq.hess")
    dlg = win.open_thermo()
    assert dlg.source is not None and dlg.source.hess_only
    assert dlg.table.isColumnHidden(2)
    # with E(el) = 0 the corrections still match the output's
    assert _col(dlg, "zpe") == pytest.approx(0.02120201, abs=2e-7)
    assert _col(dlg, "e_el") == 0.0


def test_energy_table_thermo(win, monkeypatch):
    from orcanvas.analysis import thermo
    from orcanvas.gui.dialogs import thermo as tdlg
    from orcanvas.gui.dialogs.energy_table import COLUMNS

    assert win.load_document(DATA / "h2o_optfreq.out")
    et = win.open_energy_table([DATA / "co2_optfreq.out"])
    assert len(et.rows) == 2 and "ORCA" in et.lbl_thermo.text()
    col = COLUMNS.index("gcorr")
    before = float(et.table.item(0, col).text())
    assert et.set_thermo(thermo.ThermoOptions(concentration=1.0)) == 2
    after = float(et.table.item(0, col).text())
    assert (after - before) * KCAL == pytest.approx(1.894, abs=0.003)
    assert "mol/L" in et.lbl_thermo.text() and et.table.item(0, col).font().italic()
    # rows added later get the same treatment
    et.add_paths([DATA / "benzene_optfreq.out"])
    assert et.rows[2].recomputed
    # the options window: "ORCA's values" goes back
    seen = {}

    def fake_exec(self):
        seen["t"] = self.form.spin_t.value()
        self._orca()
        return True

    monkeypatch.setattr(tdlg.ThermoOptionsDialog, "exec", fake_exec)
    et.choose_thermo()
    assert seen["t"] == 298.15 and et.thermo_options is None and not any(r.recomputed for r in et.rows)

    def fake_exec2(self):
        self.form.spin_t.setValue(350.0)
        self.accept()
        return True

    monkeypatch.setattr(tdlg.ThermoOptionsDialog, "exec", fake_exec2)
    et.choose_thermo()
    assert et.thermo_options.temperature == 350.0 and all(r.temperature_k == 350.0 for r in et.rows)


def test_options_form_round_trip(qtbot):
    from orcanvas.analysis import thermo
    from orcanvas.gui.dialogs.thermo import ThermoOptionsForm, describe

    f = ThermoOptionsForm()
    qtbot.addWidget(f)
    o = thermo.ThermoOptions(temperature=310.0, pressure=0.5, scale=0.98, qrrho_entropy=False, qrrho_enthalpy=True,
                             omega0=50.0, raise_low=80.0, concentration=1.0)
    f.set_options(o)
    assert f.options() == o
    text = describe(o)
    assert "310 K" in text and "1 mol/L" in text and "RRHO" in text
