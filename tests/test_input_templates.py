"""Free % blocks, input templates, and reading settings back from an existing .inp."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from orcanvas.core.molecule import Molecule
from orcanvas.inputgen import Constraint, JobSpec, ScanCoordinate, build_input, validate
from orcanvas.inputgen.blocks import split_blocks
from orcanvas.inputgen.catalog import METHODS, TASKS
from orcanvas.inputgen.from_input import spec_from_input_text
from orcanvas.inputgen.templates import (
    BUILTIN_TEMPLATES,
    InputTemplate,
    apply_template,
    load_templates,
    save_templates,
    template_from_spec,
)


def _hcn() -> Molecule:
    return Molecule(["C", "N", "H"], np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 1.19], [1.13, 0.0, 0.62]]))


def _codes(spec, mol=None):
    return {(i.level, i.code) for i in validate(spec, mol or _hcn())}


# ---------------------------------------------------------------- splitting blocks
def test_split_blocks_nesting_and_one_liners():
    text = """%scf MaxIter 500 end
%maxcore 3000
%geom
  Constraints
    { B 0 1 C }
  end
  Scan B 0 1 = 1.0, 2.0, 10 end
  MaxIter 200
end
%basis
  NewGTO Fe "def2-TZVP" end
end
%irc
  MaxIter 5 end
%weird
  Foo
    1 2 3
  end
  bar 1
end
%tddft
  nroots 5"""
    blocks, stray = split_blocks(text)
    assert [(b.name, b.closed, len(b.lines)) for b in blocks] == [
        ("scf", True, 1), ("maxcore", True, 1), ("geom", True, 7), ("basis", True, 3), ("irc", True, 2),
        ("weird", True, 6), ("tddft", False, 2)]
    assert stray == []
    assert split_blocks("nroots 5\n%scf end")[1] == ["nroots 5"]


# ---------------------------------------------------------------- extra blocks in the generator
def test_extra_blocks_placement_merge_and_override():
    spec = JobSpec(task="optts_freq", method="XTB", nprocs=2,
                   extra_blocks="%geom\n  Recalc_Hess 5\nend\n%pal nprocs 8 end\n"
                                "%eprnmr\n  Nuclei = all H { shift }\nend\n%scf MaxIter 300 end")
    text = build_input(spec, _hcn())
    assert text.count("%geom") == 1 and "  Calc_Hess true\n  Recalc_Hess 5\nend" in text   # merged, form first
    assert text.count("%pal") == 1 and "%pal nprocs 8 end" in text                          # replaced
    head, tail = text.split("\n*\n", 1)
    assert "%eprnmr" in tail and "%eprnmr" not in head and "%scf MaxIter 300 end" in head   # after the coords
    codes = _codes(spec)
    assert ("info", "blocks_merged") in codes and ("warning", "blocks_overrides_form") in codes
    assert not any(level == "error" for level, _ in codes)


def test_extra_block_errors():
    assert ("error", "blocks_unclosed") in _codes(JobSpec(extra_blocks="%scf\n  MaxIter 5"))
    assert ("error", "blocks_stray_text") in _codes(JobSpec(extra_blocks="MaxIter 5\n%scf end"))


def test_opt_convergence_and_unknown_method():
    t = build_input(JobSpec(task="opt_freq", method="XTB", opt_convergence="TightOpt"), _hcn())
    assert t.splitlines()[0] == "! XTB TightOpt Freq"
    t = build_input(JobSpec(task="optts_freq", method="XTB", opt_convergence="TightOpt"), _hcn())
    assert "OptTS" in t.splitlines()[0] and "TightOpt" not in t          # TS searches keep OptTS
    t = build_input(JobSpec(task="sp", method="wB97X-D3", basis="def2-TZVP"), _hcn())
    assert t.splitlines()[0] == "! wB97X-D3 def2-TZVP"
    assert ("warning", "no_method") in _codes(JobSpec(method=""))


# ---------------------------------------------------------------- templates
def test_templates_store_method_settings_only(tmp_path):
    spec = JobSpec(task="opt_freq", method="B3LYP", basis="def2-TZVP", solvation="SMD", solvent="ethanol",
                   nprocs=6, extra_keywords="RIJCOSX", extra_blocks="%scf MaxIter 300 end",
                   charge=-1, multiplicity=2, scans=[ScanCoordinate((0, 1), 1.0, 2.0, 5)],
                   constraints=[Constraint((0, 1))], title="my molecule")
    tpl = template_from_spec("B3LYP SMD", spec)
    path = tmp_path / "cfg" / "input_templates.json"
    save_templates(path, [tpl, BUILTIN_TEMPLATES[0]])                 # built-ins are never stored
    loaded = load_templates(path)
    assert [t.name for t in loaded] == ["B3LYP SMD"]
    target = JobSpec(charge=1, multiplicity=1, constraints=[Constraint((2,))], title="other")
    out = apply_template(target, loaded[0])
    assert (out.method, out.solvation, out.solvent, out.nprocs, out.extra_blocks) == \
        ("B3LYP", "SMD", "ethanol", 6, "%scf MaxIter 300 end")
    assert (out.charge, out.multiplicity, out.title, out.constraints, out.scans) == (1, 1, "other", [Constraint((2,))], [])


def test_damaged_template_file_and_bad_values(tmp_path):
    p = tmp_path / "t.json"
    p.write_text("{not json", encoding="utf-8")
    assert load_templates(p) == []
    p.write_text('{"templates": [{"name": "x", "values": {"nprocs": "many", "task": "opt", "evil": 1}}]}',
                 encoding="utf-8")
    t = load_templates(p)[0]
    out = apply_template(JobSpec(nprocs=3), t)
    assert out.task == "opt" and out.nprocs == JobSpec().nprocs        # wrong type falls back to the default


@pytest.mark.parametrize("tpl", BUILTIN_TEMPLATES, ids=lambda t: t.name)
def test_builtin_templates_are_valid(tpl):
    spec = apply_template(JobSpec(), tpl)
    assert not [i for i in validate(spec, _hcn()) if i.level == "error"]
    build_input(spec, _hcn())


# ---------------------------------------------------------------- reading an input back
def _same(t1: str, t2: str) -> bool:
    first = lambda t: sorted(t.splitlines()[0][1:].split())
    return first(t1) == first(t2) and t1.splitlines()[1:] == t2.splitlines()[1:]


def test_every_generated_input_reads_back_to_itself():
    mol, prod = _hcn(), _hcn()
    prod.coords = prod.coords + 0.1
    for task in TASKS:
        for m in METHODS:
            for extra, oc, blocks in (("", "default", ""), ("RIJCOSX def2/J", "TightOpt", "%scf\n  MaxIter 300\nend"),
                                      ("TightOpt", "default", ""), ("", "VeryTightOpt", "%geom MaxIter 50 end")):
                spec = JobSpec(task=task, method=m.keyword, basis="def2-SVP", extra_keywords=extra,
                               opt_convergence=oc, extra_blocks=blocks, nprocs=2, maxcore_mb=1500, nroots=7,
                               triplets=True, tda=False,
                               scans=[ScanCoordinate((0, 1), 1.1, 1.5, 5)] if task == "scan" else [],
                               constraints=[Constraint((1, 2))] if task in ("opt", "opt_freq") else [],
                               irc_direction="forward", irc_maxiter=33, neb_product=prod, neb_images=6,
                               md_thermostat="Berendsen", md_steps=77)
                t1 = build_input(spec, mol, stem="j")
                rb = spec_from_input_text(t1, read_structure=lambda p: prod)
                assert _same(t1, build_input(rb.spec, mol, stem="j")), (task, m.keyword, extra, oc, blocks)


HAND_WRITTEN = {
    # constrained optimisation with an extra MaxIter, SMD through %cpcm
    "constr": ("""# step 1: constrained optimisation
! r2SCAN-3c Opt CPCM(Ethanol)
%pal nprocs 8 end
%maxcore 1500
%cpcm
  smd true
  SMDsolvent "ethanol"
end
%geom
  MaxIter 200
  Constraints
    { B 0 5 C }
    { B 0 4 C }
  end
end
* xyzfile 0 1 guess.xyz
""", dict(task="opt", method="r2SCAN-3c", nprocs=8, maxcore_mb=1500, solvation="CPCM", solvent="Ethanol",
          n_constraints=2, kept_blocks=("%geom", "%cpcm"))),
    # TS search with extra Hessian options and a %freq temperature
    "optts": ("""! r2SCAN-3c OptTS Freq CPCM(Water)
%pal nprocs 8 end
%maxcore 1500
%geom
  Calc_Hess true
  Recalc_Hess 5
  MaxIter 200
end
%freq Temp 433.15 end
* xyzfile 0 1 ts.xyz
""", dict(task="optts_freq", kept_blocks=("%geom",))),          # %freq Temp is a form field now
    # IRC without Direction (ORCA's default is both)
    "irc": ("""! r2SCAN-3c IRC
%pal nprocs 4 end
%maxcore 1500
%irc
  MaxIter 100
  InitHess read
  Hess_Filename "ts.hess"
end
* xyzfile 0 1 ts.xyz
""", dict(task="irc", irc_maxiter=100, irc_direction="both", hess="ts.hess")),
    # a functional the catalogue does not list, TightOpt standing for Opt
    "tightopt": ("""! wB97X-D3 def2-TZVP TightOpt Freq
%pal nprocs 8 end
%maxcore 1500
* xyz 0 1
H 0 0 0
H 0 0 0.74
*
""", dict(task="opt_freq", method="wB97X-D3", basis="def2-TZVP", opt_convergence="TightOpt")),
    # NMR couplings: %eprnmr after the coordinates, a special basis, AutoAux
    "jcoup": ("""! PBE0 pcJ-2 AutoAux CPCM(Methanol)
%pal nprocs 8 end
%maxcore 1500
* xyzfile -1 1 opt.xyz
%eprnmr
  Nuclei = all F { ssall }
  Nuclei = all P { ssall }
end
""", dict(task="sp", method="PBE0", basis="pcJ-2", extra="AutoAux", kept_blocks=("%eprnmr",), charge=-1)),
    # NEB-TS + Freq has no form task: kept as written
    "nebfreq": ("""! r2SCAN-3c NEB-TS Freq
%pal nprocs 8 end
%maxcore 2000
%neb
  NEB_End_XYZFile "prod.xyz"
  NImages 10
  PreOpt_Ends true
end
* xyzfile 0 1 int.xyz
""", dict(task="sp", extra="NEB-TS Freq", kept_blocks=("%neb",))),
}


@pytest.mark.parametrize("key", HAND_WRITTEN)
def test_hand_written_inputs_read_back(key):
    text, want = HAND_WRITTEN[key]
    rb = spec_from_input_text(text)
    s = rb.spec
    for field in ("task", "method", "basis", "nprocs", "maxcore_mb", "solvation", "solvent", "irc_maxiter",
                  "irc_direction", "opt_convergence", "charge"):
        if field in want:
            assert getattr(s, field) == want[field], field
    if "n_constraints" in want:
        assert len(s.constraints) == want["n_constraints"]
    if "hess" in want:
        assert s.irc_hess_file == want["hess"]
    if "extra" in want:
        assert s.extra_keywords == want["extra"]
    for name in want.get("kept_blocks", ()):
        assert name in s.extra_blocks
    # regenerated input says the same thing: same ! words, same lines in every block
    regen = build_input(s, Molecule(["H"], np.zeros((1, 3))), stem="x")
    assert _signature(regen) == _signature(text)


def _signature(text: str):
    """! words and, per block name, the lines inside (ORCA-default lines and %pal/%maxcore ignored)."""
    from collections import Counter

    from orcanvas.inputgen.builder import block_body
    from orcanvas.inputgen.from_input import _ORCA_DEFAULTS, _key

    words, pre, post, seen, in_c = Counter(), [], [], False, False
    for ln in text.splitlines():
        code = ln.split("#", 1)[0].strip()
        if in_c:
            in_c = not code.startswith("*")
            continue
        if code.startswith("*"):
            seen = True
            in_c = code.lstrip("*").split()[0].lower() == "xyz"
        elif code.startswith("!"):
            words.update(w.upper() for w in code[1:].split())
        elif code:
            (post if seen else pre).append(ln)

    def blocks(lines):
        out = {}
        for blk in split_blocks("\n".join(lines))[0]:
            if blk.name not in ("pal", "maxcore"):
                out.setdefault(blk.name, Counter()).update(
                    k for k in (_key(x) for x in block_body(blk)) if k not in _ORCA_DEFAULTS)
        return out
    return words, blocks(pre), blocks(post)


def test_readback_keeps_an_unknown_method_and_resolves_files(tmp_path):
    irc = '%irc\n  MaxIter 20\n  InitHess read\n  Hess_Filename "a.hess"\n  Direction forward\nend\n'
    rb = spec_from_input_text("! IRC XTB2\n" + irc + "*xyz 0 1\nH 0 0 0\n*\n", base_dir=tmp_path)
    assert rb.spec.method == "XTB2" and rb.spec.task == "irc"
    assert rb.spec.irc_hess_file == str(tmp_path / "a.hess") and rb.spec.irc_direction == "forward"
    assert ("rb.maxcore_default", {"mb": JobSpec().maxcore_mb}) in rb.notes
    # without MaxIter ORCA uses its own default: the form must not take the block over (it would write 100)
    rb = spec_from_input_text("! IRC XTB2\n" + irc.replace("  MaxIter 20\n", "") + "*xyz 0 1\nH 0 0 0\n*\n")
    assert rb.spec.task == "sp" and rb.spec.extra_keywords == "IRC" and "Hess_Filename" in rb.spec.extra_blocks


# ---------------------------------------------------------------- the dialog
def _dialog(qtbot, tmp_path, **kw):
    from orcanvas.gui.dialogs.job_setup import JobSetupDialog

    dlg = JobSetupDialog(_hcn(), default_dir=tmp_path, default_stem="hcn",
                         templates_path=tmp_path / "cfg" / "input_templates.json", **kw)
    qtbot.addWidget(dlg)
    return dlg


def test_dialog_templates(qtbot, tmp_path):
    dlg = _dialog(qtbot, tmp_path)
    assert dlg.apply_template_named(dlg.combo_tpl.itemText(2))           # the second built-in
    assert dlg.spec().method == "r2SCAN-3c" and dlg.spec().task == "opt_freq"
    assert not dlg.btn_tpl_delete.isEnabled()                              # built-ins cannot be deleted
    dlg.combo_solv.setCurrentIndex(dlg.combo_solv.findData("SMD"))
    dlg.edit_blocks.setPlainText("%scf\n  MaxIter 400\nend")
    dlg.save_template_as("mine")
    assert dlg.combo_tpl.currentText() == "mine" and dlg.btn_tpl_delete.isEnabled()
    assert [t.name for t in load_templates(tmp_path / "cfg" / "input_templates.json")] == ["mine"]
    dlg2 = _dialog(qtbot, tmp_path)                                         # a new dialog sees it
    assert dlg2.apply_template_named("mine")
    assert dlg2.spec().solvation == "SMD" and "MaxIter 400" in dlg2.input_text()


def test_dialog_extra_blocks_and_opt_convergence(qtbot, tmp_path):
    dlg = _dialog(qtbot, tmp_path)
    dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("opt"))
    dlg.combo_method.setCurrentText("XTB")
    dlg.combo_optconv.setCurrentIndex(dlg.combo_optconv.findData("VeryTightOpt"))
    dlg.edit_blocks.setPlainText("%scf\n  MaxIter 400")
    assert not dlg.btn_save.isEnabled() and "end" in dlg.lbl_issues.text()          # unclosed block
    dlg.edit_blocks.setPlainText("%scf\n  MaxIter 400\nend")
    assert dlg.btn_save.isEnabled()
    assert dlg.input_text().splitlines()[0] == "! XTB VeryTightOpt" and "MaxIter 400" in dlg.input_text()
    dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("sp"))
    assert not dlg.combo_optconv.isEnabled() and "VeryTightOpt" not in dlg.input_text()


def test_dialog_direct_text_editing(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    dlg = _dialog(qtbot, tmp_path)
    dlg.combo_method.setCurrentText("XTB")
    dlg.chk_edit_text.setChecked(True)
    assert not dlg.preview.isReadOnly() and not dlg._form_host.isEnabled()
    dlg.preview.setPlainText(dlg.input_text().replace("! XTB", "! XTB LooseOpt # my own line"))
    out = tmp_path / "manual.inp"
    monkeypatch.setattr("orcanvas.gui.dialogs.job_setup.QFileDialog.getSaveFileName", lambda *a, **k: (str(out), ""))
    dlg._save(run=False)
    assert "! XTB LooseOpt # my own line" in out.read_text(encoding="utf-8")
    dlg.preview.setPlainText("! XTB\n* xyz 0 1\nH 0 0 0\n")                            # structure not closed
    assert not dlg.btn_save.isEnabled()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    dlg.chk_edit_text.setChecked(False)                                               # refused: stays on
    assert dlg.chk_edit_text.isChecked()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    dlg.chk_edit_text.setChecked(False)
    assert dlg.preview.isReadOnly() and dlg._form_host.isEnabled() and dlg.input_text().startswith("! XTB")


def test_dialog_reads_settings_from_an_input(qtbot, tmp_path):
    inp = tmp_path / "old.inp"
    inp.write_text(HAND_WRITTEN["constr"][0], encoding="utf-8")
    dlg = _dialog(qtbot, tmp_path)
    dlg.read_settings_from(inp)
    s = dlg.spec()
    assert (s.method, s.task, s.nprocs, s.solvent) == ("r2SCAN-3c", "opt", 8, "Ethanol")
    assert s.constraints == [] and "%cpcm" in s.extra_blocks             # atom-specific parts not taken
    assert "old.inp" in dlg.lbl_notes.text() and "%cpcm" in dlg.lbl_notes.text()


def test_setup_opened_on_an_inp_starts_from_its_settings(qtbot, tmp_path, monkeypatch):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    inp = tmp_path / "ts_irc.inp"
    inp.write_text(HAND_WRITTEN["irc"][0].replace("* xyzfile 0 1 ts.xyz", "* xyz 0 1\nC 0 0 0\nN 0 0 1.19\nH 1.13 0 0.62\n*"),
                   encoding="utf-8")
    win = MainWindow(settings=Settings(), settings_path=tmp_path / "settings.json", restore_state=False)
    qtbot.addWidget(win)
    assert win.load_document(inp, show_error_dialog=False)
    win.open_job_setup()
    dlg = win._job_dialog
    s = dlg.spec()
    assert (s.task, s.method, s.nprocs, s.irc_maxiter) == ("irc", "r2SCAN-3c", 4, 100)
    assert dlg.edit_irc_hess.text() == str(tmp_path / "ts.hess")
    assert "ts_irc.inp" in dlg.lbl_notes.text()
    dlg.close()
