"""ORCA 7.0 IRC reaction paths (extra cumulative-displacement column and Direction down)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from orcanvas.core.molecule import Molecule
from orcanvas.gui.i18n import TRANSLATIONS, get_language, set_language, tr
from orcanvas.gui.panels.trajectory import TrajectoryPanel
from orcanvas.io.reaction_path import (
    load_reaction_path,
    parse_irc_summary,
    parse_irc_summary_ex,
)
from orcanvas.io.registry import Document, load_file

DATA6 = Path(__file__).parent / "data" / "orca611" / "paths"
DATA7 = Path(__file__).parent / "data" / "orca700" / "paths"


def test_parse_irc_summary_ex_orca6_and_orca7():
    s6 = parse_irc_summary_ex((DATA6 / "hcn_irc.out").read_text(encoding="utf-8"))
    assert len(s6.energies) == 50 and s6.ts == 23
    assert s6.displacement is None and s6.disp_kind is None

    text7 = (DATA7 / "hcn_irc.out").read_text(encoding="utf-8")
    e7, ts7 = parse_irc_summary(text7)
    s7 = parse_irc_summary_ex(text7)
    assert len(e7) == 27 and ts7 == 12
    assert np.array_equal(e7, s7.energies) and s7.ts == 12
    assert s7.disp_kind == "SDispl."
    assert s7.displacement is not None and len(s7.displacement) == 27
    assert s7.displacement[0] == pytest.approx(-2.161902)
    assert s7.displacement[12] == pytest.approx(0.0)
    assert s7.displacement[-1] == pytest.approx(2.523122)


def test_orca7_irc_both_directions():
    doc = load_file(DATA7 / "hcn_irc.out")
    rp = doc.reaction_path
    assert rp is not None and rp.kind == "irc" and not rp.sparse
    assert rp.x_unit == "bohr"
    assert len(rp.x) == len(doc.frames) == 27
    assert rp.ts_point == 12
    assert rp.x[0] == pytest.approx(-2.161902)
    assert rp.x[12] == pytest.approx(0.0)
    assert rp.x[-1] == pytest.approx(2.523122)
    assert np.allclose(rp.frame_x, rp.x)

    table_e, table_ts = parse_irc_summary((DATA7 / "hcn_irc.out").read_text(encoding="utf-8"))
    assert table_ts == 12
    assert np.allclose(rp.energies, table_e)

    assert "hcn_irc_IRC_Full_trj.xyz" in rp.sources
    assert rp.frame_labels == {0: "IRC-B", 12: "TS", 26: "IRC-F"}
    assert doc.frames[0].comment == "IRC step -12"
    assert doc.frames[12].comment == "IRC step +0"
    assert doc.frames[-1].comment == "IRC step +14"
    assert np.allclose(doc.molecule.coords, doc.frames[12].molecule.coords)


def test_orca7_irc_forward_only():
    doc = load_file(DATA7 / "hcn_irc_fwd.out")
    rp = doc.reaction_path
    assert rp is not None and rp.kind == "irc" and not rp.sparse
    assert rp.x_unit == "bohr"
    assert len(rp.x) == len(doc.frames) == 15
    assert rp.ts_point == 0
    assert rp.x[0] == pytest.approx(0.0)
    assert rp.x[-1] == pytest.approx(2.311311)
    assert np.allclose(rp.frame_x, rp.x)
    assert rp.frame_labels == {0: "TS", 14: "IRC-F"}
    assert "hcn_irc_fwd_IRC_F_trj.xyz" in rp.sources
    assert doc.frames[0].comment == "IRC step +0"
    assert doc.frames[-1].comment == "IRC step +14"


def test_orca7_irc_trajectory_opened_on_its_own():
    doc = load_file(DATA7 / "hcn_irc_IRC_Full_trj.xyz")
    rp = doc.reaction_path
    assert rp is not None and rp.kind == "irc"
    assert len(rp.x) == len(doc.frames) == 27
    assert rp.ts_point == 12
    assert rp.x_unit == "step"


def test_orca7_irc_mass_weighted_displacement(tmp_path):
    rows = [
        (1, -5.504066, -73.225634, 0.000006, 0.000004, -3.412500, ""),
        (2, -5.427242, -25.018059, 0.058528, 0.035975, -1.105200, ""),
        (3, -5.387373, 0.000000, 0.000102, 0.000054, 0.000000, " <= TS"),
        (4, -5.417815, -19.102332, 0.028184, 0.019394, 1.425800, ""),
        (5, -5.472160, -53.204145, 0.000092, 0.000063, 3.987654, ""),
    ]
    lines = [
        "",
        "                       IRC PATH SUMMARY",
        "-" * 72,
        "All gradients are in Eh/Bohr.",
        "",
        "Step        E(Eh)      dE(kcal/mol)  max(|G|)   RMS(G)   SMW-Displ.",
    ]
    for step, e, de, mg, rg, disp, tag in rows:
        lines.append(f"  {step:3d}      {e:.6f}   {de:.6f}    {mg:.6f}  {rg:.6f}  {disp:.6f}{tag}")
    out = tmp_path / "mw_irc.out"
    out.write_text("\n".join(lines + ["", "-" * 10]), encoding="utf-8")

    summary = parse_irc_summary_ex(out.read_text(encoding="utf-8"))
    assert summary.disp_kind == "SMW-Displ."
    assert summary.ts == 2

    rp, frames = load_reaction_path(out)
    assert rp.kind == "irc" and rp.x_unit == "bohr_mw"
    assert rp.ts_point == 2 and frames == []
    assert rp.x == pytest.approx([-3.4125, -1.1052, 0.0, 1.4258, 3.987654])


def test_orca7_irc_direction_down_no_ts(tmp_path, qtbot):
    rows = [
        (1, -5.388000, 0.000000, 0.020000, 0.011000, 0.000000),
        (2, -5.405000, -10.667661, 0.015000, 0.008000, 0.250000),
        (3, -5.440000, -32.630493, 0.009000, 0.004000, 0.750000),
        (4, -5.470000, -51.455777, 0.001000, 0.000500, 1.250000),
        (5, -5.472160, -52.811197, 0.000010, 0.000005, 1.420000),
    ]
    lines = [
        "",
        "                       IRC PATH SUMMARY",
        "-" * 72,
        "All gradients are in Eh/Bohr.",
        "",
        "Step        E(Eh)      dE(kcal/mol)  max(|G|)   RMS(G)   SDispl.",
    ]
    for step, e, de, mg, rg, disp in rows:
        lines.append(f"  {step:3d}      {e:.6f}   {de:.6f}    {mg:.6f}  {rg:.6f}  {disp:.6f}")
    out = tmp_path / "down_irc.out"
    out.write_text("\n".join(lines + ["", "-" * 10]), encoding="utf-8")

    # Without starting geometry (sparse, 0 frames)
    rp_empty, frames_empty = load_reaction_path(out)
    assert rp_empty.kind == "irc" and rp_empty.x_unit == "bohr"
    assert rp_empty.ts_point is None and frames_empty == []
    assert rp_empty.x == pytest.approx([0.0, 0.25, 0.75, 1.25, 1.42])

    # With a starting geometry: row 0 is labelled "start", not "TS"
    start_mol = Molecule(symbols=["H", "H"], coords=np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 0.74]]))
    rp, frames = load_reaction_path(out, ts_geometry=start_mol)
    assert rp.ts_point is None
    assert len(frames) == 1
    assert rp.frame_labels == {0: "start"}
    assert list(rp.frame_x) == [0.0]

    # Plots in the GUI without error and without drawing a TS label
    panel = TrajectoryPanel()
    qtbot.addWidget(panel)
    panel.set_document(Document(path=out, kind="orca_out", molecule=start_mol, frames=frames, reaction_path=rp))
    assert not any("TS" in t.get_text() for t in panel.ax.texts)


def test_orca7_irc_axis_labels_bilingual_and_csv(tmp_path, qtbot, monkeypatch):
    prev_lang = get_language()
    try:
        for lang in ("en", "zh_CN"):
            assert "traj.xlabel_irc_bohr" in TRANSLATIONS[lang]
            assert "traj.xlabel_irc_bohr_mw" in TRANSLATIONS[lang]
            assert TRANSLATIONS[lang]["traj.xlabel_irc_bohr"].strip()
            assert TRANSLATIONS[lang]["traj.xlabel_irc_bohr_mw"].strip()

        doc = load_file(DATA7 / "hcn_irc.out")
        panel = TrajectoryPanel()
        qtbot.addWidget(panel)

        for lang in ("en", "zh_CN"):
            set_language(lang)
            panel.set_document(doc)
            assert panel.ax.get_xlabel() == tr("traj.xlabel_irc_bohr")
            assert "Bohr" in panel.ax.get_xlabel()

            csv_path = tmp_path / f"irc_{lang}.csv"
            monkeypatch.setattr(
                "orcanvas.gui.panels.trajectory.QFileDialog.getSaveFileName",
                lambda *a, **k: (str(csv_path), ""),
            )
            panel._export_csv()
            header = csv_path.read_text(encoding="utf-8").splitlines()[0]
            assert tr("traj.xlabel_irc_bohr") in header

        # Mass-weighted unit label in both languages
        mw_rp = doc.reaction_path
        mw_rp.x_unit = "bohr_mw"
        for lang in ("en", "zh_CN"):
            set_language(lang)
            panel.set_document(doc)
            assert panel.ax.get_xlabel() == tr("traj.xlabel_irc_bohr_mw")
            assert "amu" in panel.ax.get_xlabel()
    finally:
        set_language(prev_lang)
