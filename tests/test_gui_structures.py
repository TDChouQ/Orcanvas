"""New structure from SMILES, other structure formats, save as."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QFileDialog

from orcanvas.core.smiles import molecule_from_smiles, smiles_available
from orcanvas.gui.i18n import set_language
from orcanvas.io.registry import load_file
from orcanvas.runtime.settings import Settings

DATA = Path(__file__).parent / "data" / "formats"
needs_rdkit = pytest.mark.skipif(not smiles_available(), reason="RDKit not installed")


def _win(qtbot):
    from orcanvas.gui.main_window import MainWindow

    win = MainWindow(settings=Settings(), settings_path=Path("unused.json"), restore_state=False)
    qtbot.addWidget(win)
    return win


@needs_rdkit
def test_smiles_geometry_charge_and_multiplicity():
    m = molecule_from_smiles("CC(=O)[O-]")
    assert m.formula() == "C2H3O2" and m.charge == -1 and m.multiplicity == 1
    assert 1.2 < m.distance(1, 2) < 1.3  # C=O after MMFF
    assert molecule_from_smiles("[CH3]").multiplicity == 2
    with pytest.raises(ValueError):
        molecule_from_smiles("C1CC")  # unclosed ring


@needs_rdkit
def test_new_from_smiles_then_job_setup(qtbot, tmp_path):
    set_language("zh_CN")
    win = _win(qtbot)
    assert win.new_from_smiles("c1ccccc1", show_errors=False)
    assert win.document.kind == "new" and win.document.molecule.formula() == "C6H6"
    assert "未保存" in win.windowTitle()
    assert win.tabs.currentIndex() == 0  # info tab, not the jobs tab
    assert not win._settings.recent_files  # a structure that has no file is not "recent"
    win.open_job_setup()
    dlg = win._job_dialog
    assert "* xyz 0 1" in dlg.input_text()
    dlg.close()


def test_smiles_without_rdkit_returns_false(qtbot, monkeypatch):
    import orcanvas.gui.main_window as mw

    monkeypatch.setattr(mw, "smiles_available", lambda: False)
    win = _win(qtbot)
    assert not win.new_from_smiles("C", show_errors=False)


@pytest.mark.parametrize("name", ["h2o2_zmat_vars.gjf", "three.sdf", "acetic_acid.mol2", "two_models.pdb"])
def test_formats_open_in_window(qtbot, name):
    win = _win(qtbot)
    assert win.load_document(DATA / name, show_error_dialog=False)
    assert win.viewer.molecule is not None


@pytest.mark.parametrize("flt, ext", [("MDL Molfile (*.mol)", ".mol"), ("PDB (*.pdb)", ".pdb")])
def test_save_as_uses_filter_extension(qtbot, tmp_path, monkeypatch, flt, ext):
    win = _win(qtbot)
    win.load_document(DATA / "h2o2_zmat_vars.gjf", show_error_dialog=False)
    target = tmp_path / "out"  # no extension typed: take it from the chosen filter
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), flt))
    win.save_current_xyz()
    saved = target.with_suffix(ext)
    assert saved.is_file()
    assert load_file(saved).molecule.symbols == ["O", "O", "H", "H"]
