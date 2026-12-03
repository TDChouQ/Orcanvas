"""Periodic table picker and the fragment library (generated substituent templates)."""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path

import numpy as np

from orcanvas.builder import substitute
from orcanvas.builder.groups import CATEGORIES, GROUPS, SMILES, group_formula, group_names, groups_by_category

DATA = Path(__file__).parent / "data" / "orca611"


def test_generated_fragments_loaded():
    entries = json.loads(resources.files("orcanvas.builder").joinpath("fragments.json").read_text(encoding="utf-8"))
    assert len(entries) >= 100
    assert all(e["name"] in GROUPS for e in entries)
    assert len(GROUPS) >= 170
    cats = groups_by_category()
    assert list(cats)[0] == "common" and "heteroaryl" in cats and "p_si_b" in cats
    assert all(n in CATEGORIES for n in GROUPS)
    assert SMILES["OTf"] == "*OS(=O)(=O)C(F)(F)F"
    assert group_formula("OTf") == "CF3O3S" and group_formula("C6H5") == "C6H5" and group_formula("NO2") == "NO2"
    assert group_names()[:3] == ["CH3", "C6H5", "OH"]
    # template convention: attaching atom at the origin, nothing on the parent's side
    for name in ("9-carbazolyl", "Bpin", "OTBS", "EC-4-yl"):
        atoms = np.array([a[1:] for a in GROUPS[name]])
        assert np.allclose(atoms[0], 0.0)
        assert np.min(np.linalg.norm(atoms[1:] - [0, 0, -1.5], axis=1)) > 1.6


def test_every_group_substitutes_cleanly():
    from orcanvas.io.registry import load_file

    benzene = load_file(DATA / "benzene_optfreq.out").molecule
    h = benzene.symbols.index("H")
    for name in GROUPS:
        mol, new = substitute(benzene, h, name)
        assert len(new) == len(GROUPS[name])
        d = np.linalg.norm(mol.coords[:, None] - mol.coords[None], axis=-1) + 9 * np.eye(mol.natoms)
        assert d.min() > 0.85, name


def test_periodic_table_layout_and_names(qtbot):
    from orcanvas.gui.dialogs.periodic_table import ZH_NAMES, PeriodicTableDialog, category, position

    assert len(ZH_NAMES) == 118 and ZH_NAMES[25] == "铁"
    assert len({position(z) for z in range(1, 119)}) == 118
    assert position(26) == (3, 7) and position(57) == (8, 2) and position(118) == (6, 17)
    assert category(3) == "alkali" and category(26) == "transition" and category(9) == "halogen"
    dlg = PeriodicTableDialog("C")
    qtbot.addWidget(dlg)
    assert len(dlg.buttons) == 118
    got = []
    dlg.element_chosen.connect(got.append)
    dlg.buttons["Li"].click()
    assert got == ["Li"] and dlg.chosen == "Li"


def test_fragment_dialog_search_and_choose(qtbot):
    from orcanvas.gui.dialogs.fragments import FragmentDialog

    dlg = FragmentDialog("Bpin")
    qtbot.addWidget(dlg)
    assert dlg.current() == "Bpin"
    dlg.edit_search.setText("pyr")
    names = [dlg.list_groups.item(r).data(256) for r in range(dlg.list_groups.count())]
    assert "2-pyridyl" in names and "2-pyrimidinyl" in names and "pyrrolidino" in names
    dlg.edit_search.setText("CF3O3S")                     # by formula
    assert dlg.current() == "OTf"
    got = []
    dlg.group_chosen.connect(got.append)
    dlg._accept()
    assert got == ["OTf"]
