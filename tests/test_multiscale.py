"""Multiscale models (QM/QM2 ONIOM, QM/MM): input generation, read-back and reading outputs.

The outputs under tests/data/orca611/qmmm are ORCA 6.1.1 runs made for this (water dimer,
H3O+ + water; GFN2-xTB as the low level; a force field from orca_mm -makeff).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from orcanvas.core.molecule import Molecule
from orcanvas.inputgen.builder import JobSpec, build_input, validate
from orcanvas.inputgen.from_input import spec_from_input_text
from orcanvas.inputgen.multiscale import format_ranges, format_user_ranges, parse_ranges, parse_user_ranges
from orcanvas.io.orca_inp import read_orca_input
from orcanvas.io.orca_out import parse_orca_output
from orcanvas.io.registry import load_file

DATA = Path(__file__).parent / "data" / "orca611" / "qmmm"
WD = Molecule(["O", "H", "H", "O", "H", "H"], np.array([
    [-1.551007, -0.114520, 0.0], [-1.934259, 0.762503, 0.0], [-0.599677, 0.040712, 0.0],
    [1.350625, 0.111469, 0.0], [1.680398, -0.373741, -0.758561], [1.680398, -0.373741, 0.758561]]))


def test_atom_lists():
    assert format_ranges([5, 0, 1, 2, 7, 8]) == "0:2 5 7:8"
    assert parse_ranges("{0:2 5} {7:8}") == [0, 1, 2, 5, 7, 8]
    assert format_user_ranges([0, 1, 2, 5]) == "1-3, 6"
    assert parse_user_ranges("1-3, 6") == [0, 1, 2, 5] == parse_user_ranges("1:3 6")
    for bad in ("0", "a-b", "1-"):
        with pytest.raises(ValueError):
            parse_user_ranges(bad)
    # numbering from 0 (Orcanvas's default, as ORCA)
    assert format_user_ranges([0, 1, 2, 5], base=0) == "0-2, 5"
    assert parse_user_ranges("3-5", base=0) == [3, 4, 5] == parse_user_ranges("4-6", base=1)
    for base in (0, 1):
        for atoms in ([0], [3, 4, 5], [0, 1, 2, 5, 7, 8, 9]):
            assert parse_user_ranges(format_user_ranges(atoms, base), base) == atoms
    with pytest.raises(ValueError):
        parse_user_ranges("-1", base=0)


@pytest.mark.parametrize("base", [0, 1])
def test_job_setup_numbers_as_on_screen(qtbot, tmp_path, base):
    """REVIEW_FABLE_4 B1: the QM atom field counts like the labels on screen."""
    from orcanvas.gui.dialogs.job_setup import JobSetupDialog

    dlg = JobSetupDialog(WD, default_dir=tmp_path, default_stem="wd", index_base=base,
                         selected_atoms=lambda: [3, 4, 5])
    qtbot.addWidget(dlg)
    dlg.combo_ms.setCurrentIndex(dlg.combo_ms.findData("qm2"))
    dlg.edit_qm_atoms.setText(f"{3 + base}-{5 + base}")    # the second water, as labelled on screen
    assert dlg.spec().qm_atoms == [3, 4, 5]
    assert "QMAtoms {3:5} end" in dlg.input_text()
    assert f"O{3 + base} H{4 + base} H{5 + base}" in dlg.lbl_ms.text()
    dlg.edit_qm_atoms.clear()
    dlg.btn_qm_sel.click()
    assert dlg.edit_qm_atoms.text() == f"{3 + base}-{5 + base}"
    assert f"{base}-" in dlg.edit_qm_atoms.placeholderText()


def test_qm_part_parity():
    """REVIEW_FABLE_4 S5: the QM part's electrons must fit its multiplicity (link H counted)."""
    def codes(**kw):
        spec = JobSpec(task="opt", method="B3LYP", basis="def2-SVP", multiscale="qm2", **kw)
        return {i.code: i.level for i in validate(spec, WD)}

    assert codes(qm_atoms=[0, 1, 2]).get("ms_qm_parity") is None            # a whole water
    assert codes(qm_atoms=[0, 1]).get("ms_qm_parity") is None               # O-H + one link H: 10 e
    wd_far = Molecule(WD.symbols, WD.coords.copy())
    wd_far.bonds = [(0, 1, 1.0), (3, 4, 1.0), (3, 5, 1.0)]                    # H2 not bonded to O0
    spec = JobSpec(task="opt", method="B3LYP", basis="def2-SVP", multiscale="qm2", qm_atoms=[0, 1])
    assert {i.code: i.level for i in validate(spec, wd_far)}["ms_qm_parity"] == "error"   # OH radical, mult 1
    spec.multiplicity = 2
    spec.mult_total = 1
    assert "ms_qm_parity" not in {i.code for i in validate(spec, wd_far)}


@pytest.mark.parametrize("kw, words, lines", [
    (dict(multiscale="qm2", qm2_method="XTB"), "! QM/XTB B3LYP def2-SVP D3BJ", ["QMAtoms {0:2} end"]),
    (dict(multiscale="qm2", qm2_method="HF-3C", active_atoms=[0, 1, 2, 3]), "! QM/HF-3C B3LYP",
     ["ActiveAtoms {0:3} end"]),
    (dict(multiscale="qm2", qm2_method="CUSTOM", qm2_custom_method="PBE D3BJ", qm2_custom_basis="def2-SVP def2/J"),
     "! QM/QM2 B3LYP", ['QM2CustomMethod "PBE D3BJ"', 'QM2CustomBasis "def2-SVP def2/J"']),
    (dict(multiscale="qm2", qm2_method="XTB", ff_file="/w/wd.ORCAFF.prms", qm2_atoms=[3, 4]), "! QM/XTB/MM B3LYP",
     ['ORCAFFFilename "wd.ORCAFF.prms"', "QM2Atoms {3:4} end"]),
    (dict(multiscale="qmmm", ff_file="C:\\w\\wd.ORCAFF.prms", embedding="mechanical", charge_total=0, mult_total=1),
     "! QMMM B3LYP", ['ORCAFFFilename "wd.ORCAFF.prms"', "Embedding Mechanical", "Charge_Total 0", "Mult_Total 1"]),
])
def test_inputs(kw, words, lines):
    spec = JobSpec(task="sp", method="B3LYP", basis="def2-SVP", qm_atoms=[0, 1, 2], **kw)
    text = build_input(spec, WD)
    assert text.splitlines()[0].startswith(words)
    block = text.split("%qmmm", 1)[1].split("\nend", 1)[0]
    for ln in lines:
        assert ln in block
    assert not [i for i in validate(spec, WD) if i.level == "error"]


def test_validation():
    def codes(**kw):
        spec = JobSpec(task="opt", method="B3LYP", basis="def2-SVP", **kw)
        return {i.code: i.level for i in validate(spec, WD)}

    assert codes(multiscale="qm2")["ms_no_qm_atoms"] == "error"
    assert codes(multiscale="qm2", qm_atoms=[0, 9])["ms_atoms_out_of_range"] == "error"
    assert codes(multiscale="qmmm", qm_atoms=[0])["ms_needs_ff"] == "error"
    assert codes(multiscale="qm2", qm_atoms=[0], ff_file="x.prms")["ms_needs_qm2_atoms"] == "error"
    assert codes(multiscale="qm2", qm_atoms=[0, 1], qm2_atoms=[1, 2], ff_file="x.prms")["ms_layers_overlap"] == "error"
    assert codes(multiscale="qm2", qm2_method="CUSTOM", qm_atoms=[0])["ms_custom_empty"] == "error"
    assert codes(multiscale="qm2", qm_atoms=list(range(6)))["ms_all_qm"] == "warning"
    assert codes(multiscale="qm2", qm_atoms=[0, 1, 2], active_atoms=[3, 4])["ms_qm_not_active"] == "warning"
    # the * xyz line is the QM part's: H3O+ in water is charge 1 with the whole system's charge 1
    h3o = Molecule(["O", "H", "H", "H", "O", "H", "H"], np.zeros((7, 3)))
    good = JobSpec(task="sp", method="B3LYP", basis="def2-SVP", multiscale="qm2", qm_atoms=[0, 1, 2, 3], charge=1,
                   charge_total=1, mult_total=1)
    assert not any(i.code == "charge_mult_mismatch" for i in validate(good, h3o))
    spec = JobSpec(task="sp", method="B3LYP", basis="def2-SVP", multiscale="qm2", qm_atoms=[0, 1, 2, 3], charge=1,
                   charge_total=0)
    assert any(i.code == "charge_mult_mismatch" for i in validate(spec, h3o))


@pytest.mark.parametrize("name", ["a_qmxtb", "d_cation", "e_active", "f_qmmm", "g_3layer"])
def test_read_back_the_inputs(name):
    p = DATA / f"{name}.inp"
    text = p.read_text(encoding="utf-8")
    rb = spec_from_input_text(text, base_dir=DATA)
    mol, _ = read_orca_input(p)
    assert rb.spec.multiscale and rb.spec.qm_atoms
    assert any(code == "rb.multiscale" for code, _ in rb.notes)
    again = build_input(rb.spec, mol)
    norm = lambda t: [ln.split() for ln in t.splitlines() if ln.strip() and not ln.startswith("%maxcore")]  # noqa: E731
    assert [[w if not w[0].isdigit() and w[0] != "-" else round(float(w), 4) for w in ln] for ln in norm(again)] == \
           [[w if not w[0].isdigit() and w[0] != "-" else round(float(w), 4) for w in ln] for ln in norm(text)]
    if name == "f_qmmm":
        assert rb.spec.ff_file == str(DATA / "wd.ORCAFF.prms")
    if name == "g_3layer":
        assert rb.spec.qm2_atoms == [3, 4, 5] and rb.spec.ff_file.endswith("wt.ORCAFF.prms")
    if name == "d_cation":
        assert (rb.spec.charge, rb.spec.charge_total, rb.spec.mult_total) == (1, 1, 1)


def test_unrepresentable_multiscale_is_kept():
    rb = spec_from_input_text("! QM/XTB B3LYP def2-SVP\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n")
    assert rb.spec.multiscale == "" and "QM/XTB" in rb.spec.extra_keywords


def test_outputs_give_the_whole_system():
    r = parse_orca_output(DATA / "a_qmxtb.out")
    assert r.multiscale == "QM/QM2" and r.qm_atoms == [0, 1, 2]
    parts = r.multiscale_parts
    # subtractive ONIOM: E = E(QM, high) + E(all, low) - E(QM, low)
    assert r.final_energy == pytest.approx(parts["QM"] + parts["L-QM2"] - parts["S-QM2"], abs=1e-8)
    assert [g.natoms for g in r.geometries] == [6]                 # from the echoed input, not the QM part
    q = parse_orca_output(DATA / "d_cation.out")
    assert q.geometries[-1].natoms == 7 and q.geometries[-1].charge == 1 and q.qm_atoms == [0, 1, 2, 3]
    o = parse_orca_output(DATA / "e_active.out")
    assert o.opt_status == "converged" and all(g.natoms == 6 for g in o.geometries)
    assert all(e is not None and e < -80 for e in o.energies) and o.energies[-1] == o.final_energy
    m = parse_orca_output(DATA / "f_qmmm.out")
    assert m.multiscale == "QM/MM" and m.final_energy == pytest.approx(-75.492509779852)
    assert m.final_energy == pytest.approx(m.multiscale_parts["QM"] + m.multiscale_parts["MM"], abs=1e-8)
    t = parse_orca_output(DATA / "g_3layer.out")
    p3 = t.multiscale_parts
    assert t.multiscale == "QM/QM2/MM" and t.geometries[-1].natoms == 9
    assert t.final_energy == pytest.approx(p3["QM"] + p3["M-QM2"] - p3["S-QM2"] + p3["MM"], abs=1e-8)
    doc = load_file(DATA / "a_qmxtb.out")
    assert doc.molecule.natoms == 6 and any(n.code == "multiscale_out" for n in doc.notes)


def test_job_setup_group(qtbot, tmp_path):
    from orcanvas.gui.dialogs.job_setup import JobSetupDialog

    dlg = JobSetupDialog(WD, default_dir=tmp_path, default_stem="wd", selected_atoms=lambda: [0, 1, 2],
                         index_base=1)
    qtbot.addWidget(dlg)
    assert not dlg.edit_qm_atoms.isEnabled()
    dlg.combo_ms.setCurrentIndex(dlg.combo_ms.findData("qm2"))
    dlg.btn_qm_sel.click()
    assert dlg.edit_qm_atoms.text() == "1-3"
    text = dlg.input_text()
    assert "QM/XTB" in text.splitlines()[0] and "QMAtoms {0:2} end" in text
    dlg.combo_qm2.setCurrentIndex(dlg.combo_qm2.findData("CUSTOM"))
    assert dlg.edit_qm2_method.isVisible() or not dlg.isVisible()
    dlg.edit_qm2_method.setText("PBE")
    assert 'QM2CustomMethod "PBE"' in dlg.input_text() and "QM/QM2" in dlg.input_text()
    dlg.edit_active_atoms.setText("1-4")
    assert "ActiveAtoms {0:3} end" in dlg.input_text()
    dlg.chk_total.setChecked(True)
    dlg.spin_charge_total.setValue(0)
    assert "Charge_Total 0" in dlg.input_text()
    dlg.edit_qm_atoms.setText("x")
    assert not dlg.btn_save.isEnabled()                     # no QM atoms understood: an error
    dlg.edit_qm_atoms.setText("1-3")
    # QM/MM: the force field is copied next to the input when saving
    ff = tmp_path / "ff" / "wd.ORCAFF.prms"
    ff.parent.mkdir()
    ff.write_text((DATA / "wd.ORCAFF.prms").read_text())
    dlg.combo_ms.setCurrentIndex(dlg.combo_ms.findData("qmmm"))
    dlg.edit_ff.setText(str(ff))
    assert 'ORCAFFFilename "wd.ORCAFF.prms"' in dlg.input_text() and dlg.btn_save.isEnabled()
    out = tmp_path / "run" / "wd.inp"
    out.parent.mkdir()
    import orcanvas.gui.dialogs.job_setup as js

    js.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(out), ""))
    dlg._save(run=False)
    assert out.is_file() and (out.parent / "wd.ORCAFF.prms").is_file()
    assert js._LAST_SPEC.multiscale == "" and js._LAST_SPEC.qm_atoms == []


def test_qm_only_coordinates_optimisation(tmp_path):
    """REVIEW_FABLE_4 B2: with HF-3C as the low level ORCA 6.1 prints only the QM part's
    coordinates; the optimised whole system must come from _trj.xyz / .xyz, never be the start."""
    r = parse_orca_output(DATA / "h_hf3c_active.out")
    assert r.whole_from_input and len(r.step_energies) == 6
    assert r.step_energies[-1] == pytest.approx(r.final_energy, abs=1e-10)
    final = load_file(DATA / "h_hf3c_active.xyz").molecule
    doc = load_file(DATA / "h_hf3c_active.out")
    assert doc.frames_source == "trj" and len(doc.frames) == 6
    assert np.max(np.abs(doc.frames[-1].molecule.coords - final.coords)) < 1e-6
    assert [f.energy for f in doc.frames] == pytest.approx(r.step_energies, abs=1e-9)
    assert not any(n.code == "sibling_mismatch" for n in doc.notes)
    # without the trajectory: the start and the final .xyz
    import shutil

    for ext in (".out", ".inp", ".xyz"):
        shutil.copy(DATA / f"h_hf3c_active{ext}", tmp_path / f"h{ext}")
    doc = load_file(tmp_path / "h.out")
    assert doc.frames_source == "xyz" and len(doc.frames) == 2
    assert np.max(np.abs(doc.frames[-1].molecule.coords - final.coords)) < 1e-6
    assert doc.frames[-1].energy == pytest.approx(r.final_energy)
    # with neither: the starting structure, with its own energy and a clear warning
    (tmp_path / "h.xyz").unlink()
    doc = load_file(tmp_path / "h.out")
    assert len(doc.frames) == 1 and doc.frames[0].energy == pytest.approx(r.step_energies[0])
    assert any(n.code == "multiscale_start_only" for n in doc.notes)


def test_followup_keeps_the_layers():
    """REVIEW_FABLE_4 S1: the follow-up single point of a multiscale optimisation is multiscale too."""
    from orcanvas.inputgen.builder import followup_input

    spec = JobSpec(task="opt", method="B3LYP", basis="def2-SVP", multiscale="qm2", qm2_method="XTB",
                   qm_atoms=[0, 1, 2], active_atoms=[0, 1, 2, 3], followup="DLPNO-CCSD(T) def2-TZVP def2-TZVP/C")
    text = followup_input(spec, "wd")
    assert text.splitlines()[1].startswith("! QM/XTB DLPNO-CCSD(T)")
    assert "QMAtoms {0:2} end" in text and "ActiveAtoms" not in text
    spec.followup = "QM/HF-3C PBE0 def2-TZVP"
    text = followup_input(spec, "wd")
    assert text.splitlines()[1] == "! QM/HF-3C PBE0 def2-TZVP" and "QMAtoms {0:2} end" in text


def test_external_program_energy():
    """REVIEW_FABLE_4 S4: ExtOpt prints "FINAL SINGLE POINT ENERGY (From external program)"."""
    r = parse_orca_output(DATA.parent / "ext" / "ext_sp.out")
    assert r.final_energy == pytest.approx(-5.123456789) and not r.multiscale
    assert r.energies[-1] == pytest.approx(-5.123456789) and not r.multiscale_parts.get("FROM EXTERNAL PROGRAM")


@pytest.mark.parametrize("qm", ["QMAtoms {0:2} end", "QMAtoms {0 1 2} end", "QMATOMS {0:1} {2} END",
                                "QMAtoms {0 1 2}\n  end"])
def test_read_back_any_atom_list_spelling(qm):
    """REVIEW_FABLE_4 S2: the manual's {0 1 2} keeps the task (it used to become a single point)."""
    t = (f"! QM/XTB B3LYP def2-SVP Opt\n%qmmm\n  {qm}\n  ActiveAtoms {{0 1 2 3}} end\nend\n* xyz 0 1\n"
         "O 0 0 0\nH 0 0 1\nH 0 1 0\nO 3 0 0\nH 3 0 1\nH 3 1 0\n*\n")
    rb = spec_from_input_text(t)
    assert rb.spec.task == "opt" and rb.spec.qm_atoms == [0, 1, 2] and rb.spec.active_atoms == [0, 1, 2, 3]
    assert rb.spec.extra_keywords == "" and rb.spec.extra_blocks == ""
