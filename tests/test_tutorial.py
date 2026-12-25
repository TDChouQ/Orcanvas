"""The tutorial (docs/guide/tutorial*.md): its numbers and button names match the example files and the program."""
from __future__ import annotations

from pathlib import Path

import pytest

from orcanvas.analysis.energy_table import pair_thermo, read_row, relative
from orcanvas.io.registry import load_file

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "data" / "orca611" / "tutorial"
NAMES = ("acetaldehyde", "vinyl_alcohol_syn", "vinyl_alcohol_anti")
DOCS = {"en": ROOT / "docs/guide/tutorial.md", "zh_CN": ROOT / "docs/guide/tutorial.zh-CN.md"}

#: the menu entries and buttons the tutorial tells the reader to use
LABELS = ("menu.file.new_smiles", "menu.edit.build", "build.apply", "menu.calc.setup", "job.save_run", "tab.jobs",
          "tab.info", "info.imag_count", "tab.spectra", "menu.tools.energy_table", "etab.add_folder", "etab.q.g_comb",
          "etab.q.h", "etab.set_ref", "etab.diagram", "ediag.export", "tab.orbitals", "orb.plot", "orb.esp",
          "menu.file.export_image", "spec.export_plot", "spec.export_csv", "menu.tools.methods", "menu.help.examples")


def _relative(suffix: str, quantity: str) -> list[float]:
    rows = [read_row(DATA / f"{n}{s}.out") for n in NAMES for s in ("_sp", "")]
    pair_thermo(rows)
    ref = 0 if suffix == "_sp" else 1
    return relative(rows, quantity, [ref], "kcal/mol")[ref::2]


def test_energies_in_the_text():
    dg = [f"{v:.2f}" for v in _relative("_sp", "g_comb")]
    assert dg == ["0.00", "12.76", "13.92"]
    dh = f"{_relative('', 'h')[1]:.2f}"
    assert dh == "9.90"
    r = {n + s: load_file(DATA / f"{n}{s}.out").result for n in NAMES[:2] for s in ("", "_sp")}
    e = [r[n + "_sp"].final_energy + r[n].enthalpy - r[n].final_energy for n in NAMES[:2]]
    dh_sp = f"{(e[1] - e[0]) * 627.509474:.2f}"
    assert dh_sp == "12.29"
    for doc in DOCS.values():
        text = doc.read_text(encoding="utf-8")
        for value in (*dg, dh, dh_sp):
            assert f"| {value} |" in text, (doc.name, value)


@pytest.mark.parametrize("name", NAMES)
def test_runs_are_minima(name):
    r = load_file(DATA / f"{name}.out").result
    assert r.terminated_normally and r.opt_converged and (r.vibrations.frequencies >= 0).all()


def test_ir_lines_in_the_text():
    freqs = {round(float(f)) for f in load_file(DATA / "vinyl_alcohol_syn.out").result.vibrations.frequencies}
    assert {3796, 1692, 470} <= freqs


def test_orbital_without_orca():
    doc = load_file(DATA / "vinyl_alcohol_syn.molden.input")
    orbs = doc.result.orbitals
    assert orbs.first_number == 0 and orbs.occ_alpha[11] == 2 and orbs.occ_alpha[12] == 0      # HOMO is number 11
    cube = doc.wavefunction.orbital_cube(11, "alpha", points=25)
    assert abs(cube.volumes[0]).max() > 0.1


def test_energy_table_step(qapp, monkeypatch):
    """Step 4 as written, on the example folder: Add Folder, Compare, Use Selection as Reference."""
    from PySide6.QtWidgets import QFileDialog

    from orcanvas.gui.dialogs.energy_table import COLUMNS, EnergyTableDialog

    folder = ROOT / "examples" / "14_tutorial_vinyl_alcohol"
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(folder))
    dlg = EnergyTableDialog()
    try:
        dlg.btn_add_dir.click()
        names = [r.path.name for r in dlg.rows]
        assert len(names) == 6
        dlg.combo_q.setCurrentIndex(dlg.combo_q.findData("g_comb"))
        dlg.table.selectRow(names.index("acetaldehyde_sp.out"))
        dlg.btn_ref.click()
        col = COLUMNS.index("delta")
        shown = {n: dlg.table.item(i, col).text().lstrip("+") for i, n in enumerate(names)}
        assert [shown[f"{n}_sp.out"] for n in NAMES] == ["0.00", "12.76", "13.92"]
    finally:
        dlg.close()


@pytest.mark.parametrize("lang", DOCS)
def test_names_of_buttons_and_menus(qapp, lang):
    from orcanvas.gui.i18n import get_language, set_language, tr

    old = get_language()
    text = DOCS[lang].read_text(encoding="utf-8")
    try:
        set_language(lang)
        missing = [tr(k) for k in LABELS if tr(k).rstrip("….").split("（多")[0].split(" (several")[0] not in text]
    finally:
        set_language(old)
    assert not missing
