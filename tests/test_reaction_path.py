"""IRC and NEB reaction paths (fixtures: HCN -> HNC with GFN2-xTB, made by paths/make_path_fixtures.sh)."""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

from orcanvas.core.bonds import perceive_bonds
from orcanvas.io.reaction_path import load_reaction_path, parse_irc_summary, parse_neb_summary, read_interp
from orcanvas.io.registry import load_file

DATA = Path(__file__).parent / "data" / "orca611" / "paths"
KCAL = 627.5094740631


def _h_partner(frame) -> str:
    """Element the hydrogen of HCN/HNC is bonded to."""
    m = frame.molecule
    for i, j, o in perceive_bonds(m.symbols, m.coords):
        if o >= 1.0 and "H" in (m.symbols[i], m.symbols[j]):
            return m.symbols[j] if m.symbols[i] == "H" else m.symbols[i]
    return "-"


# ----------------------------------------------------------------------------- IRC
def test_irc_summary_table():
    e, ts = parse_irc_summary((DATA / "hcn_irc.out").read_text())
    assert len(e) == 50 and ts == 23
    assert (e[ts] - e[0]) * KCAL == pytest.approx(73.22, abs=0.01)   # ORCA prints -73.219637


def test_irc_full_path_with_structures():
    doc = load_file(DATA / "hcn_irc.out")
    rp = doc.reaction_path
    assert rp is not None and rp.kind == "irc" and not rp.sparse
    assert len(rp.x) == len(doc.frames) == 50
    assert rp.x[rp.ts_point] == 0 and rp.x[0] == -23 and rp.x[-1] == 26
    assert rp.frame_labels == {0: "IRC-B", 23: "TS", 49: "IRC-F"}
    assert doc.frames_source == "irc"
    # the two ends are the two isomers
    assert {_h_partner(doc.frames[0]), _h_partner(doc.frames[-1])} == {"C", "N"}
    # the document's structure is the TS
    assert np.allclose(doc.molecule.coords, doc.frames[23].molecule.coords)
    assert any(n.code == "reaction_path" for n in doc.notes)


def test_irc_without_trajectory_files_keeps_ts_and_ends(tmp_path):
    # the TS comes from the input (xtb outputs print no coordinate block)
    for name in ("hcn_irc.out", "hcn_irc.inp", "hcn_nebts_NEB-TS_converged.xyz",
                 "hcn_irc_IRC_B.xyz", "hcn_irc_IRC_F.xyz"):
        shutil.copy(DATA / name, tmp_path / name)
    doc = load_file(tmp_path / "hcn_irc.out")
    rp = doc.reaction_path
    assert rp.sparse and len(rp.x) == 50                       # the profile is complete
    assert len(doc.frames) == 3 and list(rp.frame_x) == [-23.0, 0.0, 26.0]
    assert [rp.frame_labels[k] for k in range(3)] == ["IRC-B", "TS", "IRC-F"]
    assert {_h_partner(doc.frames[0]), _h_partner(doc.frames[2])} == {"C", "N"}
    assert any(n.code == "irc_sparse" for n in doc.notes)


def test_irc_trajectory_opened_on_its_own():
    doc = load_file(DATA / "hcn_irc_IRC_Full_trj.xyz")
    assert doc.reaction_path is not None and doc.reaction_path.kind == "irc"
    assert doc.reaction_path.ts_point == 23


# ----------------------------------------------------------------------------- NEB
def test_neb_summary_tables():
    s = parse_neb_summary((DATA / "hcn_nebts.out").read_text())
    assert len(s["energies"]) == 10 and s["ci"] == 4
    assert s["dist"][1] == pytest.approx(0.433) and s["dist"][-1] == pytest.approx(2.268)
    assert s["ts_energy"] == pytest.approx(-5.38737) and s["ts_after"] == 4


def test_interp_file():
    its = read_interp(DATA / "hcn_nebts.final.interp")
    assert len(its) == 1
    x, de = its[0]["images"]
    assert len(x) == 10 and x[1] == pytest.approx(0.433, abs=1e-3)      # Bohr converted to Å
    assert de[4] * KCAL == pytest.approx(73.23, abs=0.01)
    assert len(its[0]["interp"][0]) > 50
    assert len(read_interp(DATA / "hcn_nebts.interp")) > 5             # every iteration


def test_neb_ts_path():
    doc = load_file(DATA / "hcn_nebts.out")
    rp = doc.reaction_path
    assert rp.kind == "neb" and not rp.sparse
    assert len(rp.x) == 10 and rp.ts_point == 4
    # images + the refined TS, inserted after the climbing image
    assert len(doc.frames) == 11 and doc.frames[5].comment == "NEB-TS"
    assert rp.frame_labels[0] == "reactant" and rp.frame_labels[10] == "product"
    assert rp.frame_labels[4] == "CI" and rp.frame_labels[5] == "TS"
    assert rp.ts_refined[1] == pytest.approx(-5.3873734609)
    assert rp.x[4] <= rp.ts_refined[0] <= rp.x[5]
    assert np.all(np.diff(rp.frame_x) >= 0)
    assert rp.curve is not None and rp.history
    assert {_h_partner(doc.frames[0]), _h_partner(doc.frames[-1])} == {"C", "N"}
    assert np.allclose(doc.molecule.coords, doc.frames[5].molecule.coords)


def test_neb_without_image_file(tmp_path):
    for name in ("hcn_nebts.out", "hcn_nebts.final.interp", "hcn_nebts_NEB-TS_converged.xyz"):
        shutil.copy(DATA / name, tmp_path / name)
    rp, frames = load_reaction_path(tmp_path / "hcn_nebts.out")
    assert rp.sparse and len(rp.x) == 10 and len(frames) == 1
    assert rp.frame_labels == {0: "TS"}
    doc = load_file(tmp_path / "hcn_nebts.out")
    assert any(n.code == "neb_no_images" for n in doc.notes)


def test_plain_outputs_have_no_path():
    assert load_file(DATA.parent / "benzene_optfreq.out").reaction_path is None


# ----------------------------------------------------------------------------- GUI
def _win(qtbot):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    win = MainWindow(settings=Settings(), settings_path=Path("unused.json"), restore_state=False)
    qtbot.addWidget(win)
    return win


def test_gui_irc_profile_and_bonds_follow_the_path(qtbot, tmp_path, monkeypatch):
    win = _win(qtbot)
    assert win.load_document(DATA / "hcn_irc.out", show_error_dialog=False)
    panel = win.trajectory_panel
    assert win.tabs.currentWidget() is panel
    assert panel.current_frame_index == 23                     # opens on the TS
    assert panel.combo_ref.isVisibleTo(panel)

    def h_bond():
        sym = win.viewer.molecule.symbols
        return {sym[j] if sym[i] == "H" else sym[i]
                for i, j, o in win.viewer._bonds if o >= 1.0 and "H" in (sym[i], sym[j])}

    panel.set_frame(0)
    first = h_bond()
    panel.set_frame(49)
    last = h_bond()
    assert first and last and first != last                    # H moved from C to N (or back)

    for code in ("ts", "min", "start"):
        panel.combo_ref.setCurrentIndex(panel.combo_ref.findData(code))
    ts_y = panel._path_frame_y(23)
    assert ts_y == pytest.approx(73.22, abs=0.05)              # kcal/mol above the start

    out = tmp_path / "irc.csv"
    monkeypatch.setattr("orcanvas.gui.panels.trajectory.QFileDialog.getSaveFileName",
                        lambda *a, **k: (str(out), ""))
    panel._export_csv()
    rows = out.read_text(encoding="utf-8").splitlines()
    assert len(rows) == 51 and rows[24].startswith("23,0.000000")


def test_gui_neb_profile(qtbot):
    win = _win(qtbot)
    assert win.load_document(DATA / "hcn_nebts.out", show_error_dialog=False)
    panel = win.trajectory_panel
    assert panel.current_frame_index == 5 and panel.chk_history.isVisibleTo(panel)
    panel.chk_history.setChecked(True)
    panel.set_frame(0)
    assert panel._path_frame_y(0) == pytest.approx(0.0)
    assert panel._path_frame_y(5) == pytest.approx(73.23, abs=0.05)


def test_irc_startup_points_above_the_ts_are_flagged(tmp_path, qtbot):
    # ORCA's first step from the TS can lie above it (seen in real r2SCAN-3c/SMD runs)
    rows = [(-869.0749, -0.94), (-869.0743, -0.53), (-869.0703, 1.98), (-869.073422, 0.0),
            (-869.0601, 8.3), (-869.0730, 0.27), (-869.0742, -0.51), (-869.0750, -0.99)]
    lines = ["", "                       IRC PATH SUMMARY", "-" * 64, "All gradients are in Eh/Bohr.", "",
             "Step        E(Eh)      dE(kcal/mol)  max(|G|)   RMS(G) "]
    for k, (e, de) in enumerate(rows, start=1):
        tag = " <= TS" if k == 4 else ""
        lines.append(f"  {k:3d}      {e:.6f}   {de:.6f}    0.001000  0.000500{tag}")
    out = tmp_path / "fake_irc.out"
    out.write_text("\n".join(lines + ["", "-" * 10]), encoding="utf-8")
    rp, frames = load_reaction_path(out)
    assert rp.ts_point == 3 and rp.overshoot == [2, 4, 5] and frames == []

    from orcanvas.gui.panels.trajectory import TrajectoryPanel
    from orcanvas.io.registry import Document

    panel = TrajectoryPanel()
    qtbot.addWidget(panel)
    panel.set_document(Document(path=out, kind="orca_out", molecule=None, reaction_path=rp))
    assert panel.chk_overshoot.isVisibleTo(panel)
    assert len(panel._path_points()[0]) == 5
    panel.chk_overshoot.setChecked(True)
    assert len(panel._path_points()[0]) == 8


def test_single_direction_irc_is_assembled_from_its_trajectory():
    # ORCA writes no _IRC_Full_trj.xyz for "Direction forward"; _IRC_F_trj.xyz lacks the TS
    doc = load_file(DATA / "hcn_irc_fwd.out")
    rp = doc.reaction_path
    assert rp is not None and not rp.sparse and rp.ts_point == 0
    assert len(rp.x) == len(doc.frames) == 23
    assert rp.frame_labels == {0: "TS", 22: "IRC-F"}
    assert "hcn_irc_fwd_IRC_F_trj.xyz" in rp.sources
    assert doc.frames[0].comment == "IRC step +0" and doc.frames[-1].comment == "IRC step +22"


@pytest.mark.parametrize("stem, label", [("hcn_neb", "HEI"), ("hcn_neb_ci", "CI")])
def test_plain_neb_and_neb_ci(stem, label):
    """Plain NEB marks the highest-energy image '<= HEI', NEB-CI the climbing image '<= CI'."""
    doc = load_file(DATA / f"{stem}.out")
    rp = doc.reaction_path
    assert rp is not None and rp.kind == "neb" and not rp.sparse
    assert len(rp.x) == len(doc.frames) == 10 and rp.ts_point == 4 and rp.ts_refined is None
    assert rp.frame_labels == {0: "reactant", 9: "product", 4: label}
    assert f"{stem}_MEP_trj.xyz" in rp.sources
    assert np.isclose(rp.energies[4] - rp.energies[0], (73.23 if label == "CI" else 72.82) / 627.5094740631,
                      atol=2e-5)


def test_outputs_are_read_once(monkeypatch):
    """The path tables come from the parser's single pass; no second full read of the .out."""
    from pathlib import Path as _P

    reads = []
    real = _P.read_text

    def spy(self, *a, **k):
        if self.suffix == ".out":
            reads.append(self.name)
        return real(self, *a, **k)

    monkeypatch.setattr(_P, "read_text", spy)
    for name in ("hcn_irc.out", "hcn_nebts.out", "hcn_neb_ci.out"):
        assert load_file(DATA / name).reaction_path is not None
    assert load_file(DATA.parent / "h2o_optfreq.out").reaction_path is None
    assert reads == []
