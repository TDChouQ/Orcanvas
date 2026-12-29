"""The second tutorial (docs/guide/tutorial2*.md): numbers, file names and button names match the example and the program."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from orcanvas.analysis import reaction as rx
from orcanvas.io.registry import load_file

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "examples" / "15_tutorial_reaction"
DOCS = {"en": ROOT / "docs/guide/tutorial2.md", "zh_CN": ROOT / "docs/guide/tutorial2.zh-CN.md"}
LABELS = ("menu.help.examples", "job.task", "job.task.optts_freq", "tab.vibrations", "vib.play", "menu.tools.reaction",
          "rx.add_folder", "rx.combine", "rx.add_species", "rx.up", "rx.down", "rx.set_ref", "rx.details", "rx.route",
          "rx.save", "rx.relocate", "rx.quantity", "rx.diagram", "rx.export_si", "tab.trajectory", "menu.calc.restart",
          "rs.orbitals", "rs.displaced", "rs.task.opt_freq", "rs.save_run", "rs.side.minus", "rx.count", "rx.thermo")


def test_numbers_in_the_text():
    ev = rx.evaluate(rx.load(DATA / "tautomerisation.orcrxn"))
    assert not ev.issues
    dg, dh = ([f"{v:.2f}".replace("-", "\u2212") for v in ev.relative(q)] for q in ("g", "h"))
    assert dg == ["0.00", "55.27", "32.22", "\u221212.76"]
    for doc in DOCS.values():
        text = doc.read_text(encoding="utf-8")
        for g, h in zip(dg, dh):
            assert f"| {g} | {h} |" in text, (doc.name, g, h)


@pytest.mark.parametrize("name, mode", [("ts_direct", 2072), ("ts_water", 1669)])
def test_imaginary_modes(name, mode):
    r = load_file(DATA / f"{name}.out").result
    negative = [f for f in r.vibrations.frequencies if f < 0]
    assert len(negative) == 1 and round(-negative[0]) == mode
    assert all(f"{mode}i cm" in d.read_text(encoding="utf-8") for d in DOCS.values())


def test_the_path_joins_the_two_molecules():
    frames = load_file(DATA / "ts_direct_irc.out").result
    traj = load_file(DATA / "ts_direct_irc_IRC_Full_trj.xyz")
    assert frames.terminated_normally and traj is not None
    blocks = (DATA / "ts_direct_irc_IRC_Full_trj.xyz").read_text().splitlines()
    n = int(blocks[0]) + 2

    def distance(lines, i, j):
        a, b = ([float(x) for x in lines[2 + k].split()[1:4]] for k in (i, j))
        return round(sum((p - q) ** 2 for p, q in zip(a, b)) ** 0.5, 2)

    first, last = blocks[:n], blocks[-n:]
    assert (distance(first, 2, 4), distance(first, 0, 1)) == (0.97, 1.33)           # O-H and C=C of the enol
    assert (distance(last, 1, 2), distance(last, 0, 4)) == (1.21, 1.09)             # C=O and the new C-H


def test_folder_step(qtbot, monkeypatch):
    """Step 3 as written: Add Folder, Combine, Add Species."""
    from PySide6.QtWidgets import QFileDialog

    from orcanvas.gui.dialogs.reaction import ReactionDialog

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(DATA))
    d = ReactionDialog()
    qtbot.addWidget(d)
    try:
        d._ask_folder()
        assert sorted(s.name for s in d.reaction.states) == ["acetaldehyde", "ts_direct", "ts_water",
                                                             "vinyl_alcohol_syn", "water"]
        assert "ts_direct_irc.out" in d.lbl_status.text()

        def pick(*names):
            d.tree.clearSelection()
            for i, s in enumerate(d.reaction.states):
                d.tree.topLevelItem(i).setSelected(s.name in names)

        water = next(s for s in d.reaction.all_species() if s.name == "water")
        pick("vinyl_alcohol_syn", "water")
        d.btn_combine.click()
        for n in ("ts_direct", "acetaldehyde"):
            pick(n)
            d.add_species(water)
        pick("vinyl_alcohol_syn + water")
        d.btn_ref.click()
        assert {s.name: round(v, 2) for s, v in zip(d.reaction.states, d.evaluation.relative("g"))} == {
            "vinyl_alcohol_syn + water": 0.0, "ts_direct + water": 55.27, "ts_water": 32.22,
            "acetaldehyde + water": -12.76}
        assert not d.evaluation.issues
        # "Try it": without its water the direct transition state has no number and an error
        i = next(i for i, s in enumerate(d.reaction.states) if s.name == "ts_direct + water")
        d.select(i, 1)
        d.btn_remove.click()
        assert d.evaluation.relative("g")[i] is None and any(x.code == "unbalanced" for x in d.evaluation.issues)
    finally:
        d._dirty = False
        d.close()


@pytest.mark.parametrize("lang", DOCS)
def test_names_of_buttons_and_files(qapp, lang):
    from orcanvas.gui.i18n import get_language, set_language, tr

    old = get_language()
    text = DOCS[lang].read_text(encoding="utf-8")
    try:
        set_language(lang)
        missing = [tr(k) for k in LABELS if tr(k).rstrip("….:： ") not in " ".join(text.split())]
    finally:
        set_language(old)
    assert not missing
    for link in re.findall(r"\]\(((?:\.\./)+[^)#]+)\)", text):
        assert (DOCS[lang].parent / link).exists(), link
