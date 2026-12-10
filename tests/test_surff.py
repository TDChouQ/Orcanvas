"""ORCA 7 SURFF force field with L-Opt and optional .mol topology:
catalog, builder (inline & * MolFile + auxiliary .mol), validate, read-back,
dialog, and output coordinate fallback from sibling .xyz / _trj.xyz.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import Qt

from orcanvas.core.molecule import Molecule
from orcanvas.gui.dialogs.job_setup import JobSetupDialog
from orcanvas.gui.i18n import set_language, tr
from orcanvas.inputgen.builder import (
    JobSpec,
    auxiliary_files,
    build_input,
    is_surff_method,
    keyword_line,
    validate,
)
from orcanvas.inputgen.catalog import METHOD_BY_KEYWORD, METHODS, SURFF_TASKS, TASKS
from orcanvas.inputgen.from_input import spec_from_input_text
from orcanvas.inputgen.versions import needs_orca7
from orcanvas.io.orca_inp import read_orca_input
from orcanvas.io.orca_out import parse_orca_output
from orcanvas.io.registry import load_file
from orcanvas.io.structure_formats import read_mol
from orcanvas.runtime.orca_installs import OrcaInstall
from orcanvas.runtime.remote import referenced_files
from orcanvas.runtime.tools import ToolConfig

DATA_ORCA7 = Path(__file__).parent / "data" / "orca700"
DATA_ORCA6 = Path(__file__).parent / "data" / "orca611"
SURFF_DIR = DATA_ORCA7 / "surff"

WATER = Molecule(
    ["O", "H", "H"],
    np.array([[0.0, 0.0, 0.1173], [0.0, 0.7572, -0.4692], [0.0, -0.7572, -0.4692]]),
)


def _caffeine() -> Molecule:
    doc = load_file(SURFF_DIR / "surff_mol.xyz")
    assert doc.molecule is not None
    return doc.molecule.copy()


def _bang_words(text: str) -> list[str]:
    words: list[str] = []
    for ln in text.splitlines():
        code = ln.split("#", 1)[0].strip()
        if code.startswith("!"):
            words.extend(code[1:].split())
    return words


# ----------------------------------------------------------------- catalog
def test_surff_in_catalog_and_defaults():
    info = METHOD_BY_KEYWORD["SURFF"]
    assert info in METHODS
    assert info.keyword == "SURFF"
    assert info.family == "ff"
    assert info.composite is True
    assert info.default_dispersion == ""
    assert info.excited_states is False
    assert SURFF_TASKS == ("sp", "opt")
    assert JobSpec().topology_from_mol is False
    assert is_surff_method("SURFF") and is_surff_method(" surff ")
    assert not is_surff_method("QM/SURFF") and not is_surff_method("B3LYP")


# ----------------------------------------------------------------- builder & aux .mol
def test_builder_surff_inline_opt_and_sp():
    caffeine = _caffeine()
    spec_opt = JobSpec(
        task="opt",
        method="SURFF",
        basis="def2-TZVP",
        dispersion="D3BJ",
        solvation="CPCM",
        solvent="water",
        gsolv=True,
        nprocs=2,
        maxcore_mb=1500,
        extra_keywords="NoPop",
        orca_version="7.0.0",
    )
    text = build_input(spec_opt, caffeine, stem="caf")
    assert _bang_words(text) == ["SURFF", "L-Opt", "NoPop"]
    assert "def2-TZVP" not in text
    assert "D3BJ" not in text
    assert "CPCM" not in text
    assert "GSOLV" not in text
    assert "%pal nprocs 2 end" in text
    assert "%maxcore 1500" in text
    assert "* xyz 0 1" in text
    assert "* MolFile" not in text
    assert auxiliary_files(spec_opt, "caf", caffeine) == {}

    spec_sp = JobSpec(task="sp", method="SURFF", nprocs=1, maxcore_mb=2000, orca_version="7.0.0")
    text_sp = build_input(spec_sp, WATER, stem="w")
    assert _bang_words(text_sp) == ["SURFF"]
    assert "L-Opt" not in text_sp and "Opt" not in _bang_words(text_sp)


def test_builder_surff_topology_from_mol_and_aux_file(tmp_path: Path):
    caffeine = _caffeine()
    spec = JobSpec(
        task="opt",
        method="SURFF",
        charge=0,
        multiplicity=1,
        nprocs=1,
        maxcore_mb=2000,
        topology_from_mol=True,
        orca_version="7.0.0",
    )
    text = build_input(spec, caffeine, stem="caf_surff")
    assert _bang_words(text) == ["SURFF", "L-Opt"]
    assert "* MolFile 0 1 caf_surff.mol" in text
    assert "* xyz" not in text.lower()
    assert needs_orca7(text) == ["SURFF", "MolFile"]

    aux = auxiliary_files(spec, "caf_surff", caffeine)
    assert list(aux) == ["caf_surff.mol"]
    mol_text = aux["caf_surff.mol"]
    assert "V2000" in mol_text and "M  END" in mol_text

    # Write both files to disk and verify .mol bonds + read_orca_input round-trip + remote refs
    inp_path = tmp_path / "caf_surff.inp"
    mol_path = tmp_path / "caf_surff.mol"
    inp_path.write_text(text, encoding="utf-8")
    mol_path.write_text(mol_text, encoding="utf-8")
    assert referenced_files(inp_path) == [mol_path]

    mol_frames, _notes = read_mol(mol_path)
    assert len(mol_frames) == 1
    parsed_mol = mol_frames[0].molecule
    assert parsed_mol.natoms == 24
    assert parsed_mol.bonds is not None and len(parsed_mol.bonds) == 25

    loaded_mol, info = read_orca_input(inp_path)
    assert loaded_mol is not None and loaded_mol.natoms == 24
    assert info.coord_format == "molfile"
    assert info.charge == 0 and info.multiplicity == 1

    # Calling auxiliary_files without mol stays safe (backwards compatibility)
    assert auxiliary_files(spec, "caf_surff") == {}

    # Non-SURFF method ignores topology_from_mol
    other = JobSpec(task="opt", method="B3LYP", basis="def2-SVP", topology_from_mol=True, orca_version="7.0.0")
    other_text = build_input(other, WATER, stem="w")
    assert "* xyz 0 1" in other_text and "* MolFile" not in other_text
    assert auxiliary_files(other, "w", WATER) == {}


# ----------------------------------------------------------------- validate
@pytest.mark.parametrize("ver", ["7.0.0", "7", ""])
@pytest.mark.parametrize("task", ["sp", "opt"])
def test_validate_surff_orca7_ok_with_info(ver: str, task: str):
    spec = JobSpec(task=task, method="SURFF", orca_version=ver)
    issues = validate(spec, WATER)
    assert not any(i.level in ("error", "warning") for i in issues), issues
    info_codes = [i.code for i in issues if i.level == "info"]
    assert info_codes == ["surff_fixed_topology"]

    spec_mol = JobSpec(task=task, method="SURFF", topology_from_mol=True, orca_version=ver)
    issues_mol = validate(spec_mol, WATER)
    assert not any(i.level in ("error", "warning") for i in issues_mol), issues_mol
    info_codes_mol = [i.code for i in issues_mol if i.level == "info"]
    assert info_codes_mol == ["surff_fixed_topology", "surff_mol_bonds_note"]


@pytest.mark.parametrize("ver", ["6", "6.1.1"])
def test_validate_surff_rejected_on_orca6(ver: str):
    spec = JobSpec(task="opt", method="SURFF", topology_from_mol=True, orca_version=ver)
    issues = validate(spec, WATER)
    assert any(i.level == "error" and i.code == "surff_needs_orca7" for i in issues)
    # Must not emit a redundant orca7_syntax_on_orca6 warning for SURFF / MolFile alone
    assert not any(i.code == "orca7_syntax_on_orca6" for i in issues)

    # Extra ORCA 7 keyword still triggers the syntax warning
    spec_extra = JobSpec(task="opt", method="SURFF", extra_keywords="COSX26", orca_version=ver)
    issues_extra = validate(spec_extra, WATER)
    assert any(i.level == "error" and i.code == "surff_needs_orca7" for i in issues_extra)
    assert any(i.level == "warning" and i.code == "orca7_syntax_on_orca6" for i in issues_extra)


@pytest.mark.parametrize("task", [t for t in TASKS if t not in SURFF_TASKS])
def test_validate_surff_rejects_unsupported_tasks(task: str):
    spec = JobSpec(task=task, method="SURFF", orca_version="7.0.0")
    issues = validate(spec, WATER)
    assert any(
        i.level == "error" and i.code == "surff_unsupported_task" and i.params == {"task": task}
        for i in issues
    ), (task, issues)


def test_validate_surff_blocks_gpu_rijk_gsolv_and_translates():
    for kwargs, expected_code in (
        ({"use_gpu": True}, "gpu_unsupported_method"),
        ({"integral": "RI-JK"}, "rijk_unsupported_method"),
        ({"solvation": "CPCM", "solvent": "water", "gsolv": True}, "gsolv_no_surff"),
    ):
        spec = JobSpec(task="opt", method="SURFF", orca_version="7.0.0", **kwargs)
        issues = validate(spec, WATER)
        assert any(i.level == "error" and i.code == expected_code for i in issues), (kwargs, issues)

    # All new translation keys resolve in both English and Chinese
    keys = (
        ("job.surff.topology_mol", {}),
        ("job.surff.topology_mol_tip", {}),
        ("iss.surff_needs_orca7", {}),
        ("iss.surff_unsupported_task", {"task": "opt_freq"}),
        ("iss.surff_fixed_topology", {}),
        ("iss.surff_mol_bonds_note", {}),
        ("iss.surff_mol_too_large", {"n": 1200}),
        ("iss.gsolv_no_surff", {}),
    )
    try:
        for lang in ("en", "zh_CN"):
            set_language(lang)
            for key, params in keys:
                rendered = tr(key, **params)
                assert rendered != key and rendered.strip()
    finally:
        set_language("en")


# ----------------------------------------------------------------- read-back
def test_read_back_surff_variants():
    inp_inline = (
        "! SURFF L-Opt\n"
        "%pal nprocs 2 end\n"
        "%maxcore 2000\n"
        "* xyz 0 1\n"
        "  O 0.0 0.0 0.1173\n"
        "  H 0.0 0.7572 -0.4692\n"
        "  H 0.0 -0.7572 -0.4692\n"
        "*\n"
    )
    rb = spec_from_input_text(inp_inline)
    assert rb.spec.method == "SURFF"
    assert rb.spec.task == "opt"
    assert rb.spec.topology_from_mol is False
    assert rb.spec.extra_keywords == ""
    assert keyword_line(rb.spec) == "! SURFF L-Opt"

    # Reversed keyword order
    rb_rev = spec_from_input_text("! L-Opt SURFF\n%maxcore 2000\n* xyz 0 1\nH 0 0 0\n*\n")
    assert rb_rev.spec.method == "SURFF" and rb_rev.spec.task == "opt" and rb_rev.spec.extra_keywords == ""

    # Single point
    rb_sp = spec_from_input_text("! SURFF\n%maxcore 2000\n* xyz 0 1\nH 0 0 0\n*\n")
    assert rb_sp.spec.method == "SURFF" and rb_sp.spec.task == "sp" and rb_sp.spec.extra_keywords == ""

    # * MolFile read-back sets topology_from_mol=True and round-trips to * MolFile
    inp_mol = "! SURFF L-Opt\n%maxcore 2000\n* MolFile 0 1 caffeine.mol\n"
    rb_mol = spec_from_input_text(inp_mol)
    assert rb_mol.spec.method == "SURFF"
    assert rb_mol.spec.task == "opt"
    assert rb_mol.spec.topology_from_mol is True
    assert rb_mol.spec.charge == 0 and rb_mol.spec.multiplicity == 1
    assert rb_mol.spec.extra_keywords == ""
    assert not any(code == "rb.external_coords" for code, _ in rb_mol.notes)
    rebuilt = build_input(rb_mol.spec, WATER, stem="caffeine")
    assert _bang_words(rebuilt) == ["SURFF", "L-Opt"]
    assert "* MolFile 0 1 caffeine.mol" in rebuilt

    # Non-SURFF with L-Opt keeps L-Opt verbatim in extra_keywords
    rb_other = spec_from_input_text("! B3LYP def2-SVP L-Opt\n%maxcore 1000\n* xyz 0 1\nH 0 0 0\n*\n")
    assert rb_other.spec.method == "B3LYP"
    assert rb_other.spec.task == "sp"
    assert "L-Opt" in rb_other.spec.extra_keywords


# ----------------------------------------------------------------- dialog
def _make_dialog(tmp_path: Path, mol: Molecule, *, version: str) -> JobSetupDialog:
    inst = OrcaInstall(name=f"ORCA {version}", tool=ToolConfig(path="/opt/orca/orca"), version=version)
    return JobSetupDialog(
        mol,
        default_dir=tmp_path,
        default_stem="caffeine",
        orca_installs=[inst],
        default_orca=inst.id,
        last_orca=inst.id,
        initial_spec=JobSpec(task="opt", method="B3LYP", basis="def2-SVP", dispersion="none"),
    )


def test_dialog_surff_controls_and_save(qtbot, tmp_path: Path, monkeypatch):
    caffeine = _caffeine()
    dlg = _make_dialog(tmp_path, caffeine, version="7.0.0")
    qtbot.addWidget(dlg)

    surff_idx = dlg.combo_method.findText("SURFF", Qt.MatchFlag.MatchFixedString)
    assert surff_idx >= 0
    item7 = dlg.combo_method.model().item(surff_idx)
    assert item7.isEnabled()

    # Initially not SURFF: .mol checkbox hidden and disabled
    dlg.combo_method.setCurrentText("B3LYP")
    dlg.combo_solv.setCurrentIndex(dlg.combo_solv.findData("CPCM"))
    assert dlg.chk_topology_mol.isHidden()
    assert not dlg.chk_topology_mol.isEnabled()
    assert dlg.combo_basis.isEnabled()
    assert dlg.combo_disp.isEnabled()
    assert dlg.combo_solv.isEnabled()
    assert dlg.combo_solvent.isEnabled()

    # Select SURFF + opt: basis/disp/solvation/solvent/GSOLV/GPU disabled; .mol checkbox shown
    dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("opt"))
    dlg.combo_method.setCurrentText("SURFF")
    assert not dlg.chk_topology_mol.isHidden()
    assert dlg.chk_topology_mol.isEnabled()
    assert not dlg.combo_basis.isEnabled()
    assert not dlg.combo_disp.isEnabled()
    assert not dlg.combo_solv.isEnabled()
    assert not dlg.combo_solvent.isEnabled()
    assert not dlg.chk_gsolv.isEnabled()
    assert not dlg.chk_use_gpu.isEnabled()
    assert not dlg.combo_optconv.isEnabled()
    assert "! SURFF L-Opt" in dlg.preview.toPlainText()
    assert "CPCM" not in dlg.preview.toPlainText()
    assert dlg.btn_save.isEnabled()

    # Toggle .mol checkbox and save -> writes both .inp and .mol
    dlg.chk_topology_mol.setChecked(True)
    assert "* MolFile 0 1 caffeine_opt.mol" in dlg.preview.toPlainText()

    out_inp = tmp_path / "caf_run.inp"
    import orcanvas.gui.dialogs.job_setup as js

    monkeypatch.setattr(js.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(out_inp), "")))
    dlg._save(run=False)

    assert out_inp.is_file()
    out_mol = tmp_path / "caf_run.mol"
    assert out_mol.is_file()
    saved_inp = out_inp.read_text(encoding="utf-8")
    assert "! SURFF L-Opt" in saved_inp
    assert "* MolFile 0 1 caf_run.mol" in saved_inp
    loaded = load_file(out_inp)
    assert loaded.molecule is not None and loaded.molecule.natoms == 24

    # Switch back to B3LYP: .mol checkbox hidden and basis/disp/solvation re-enabled
    dlg.combo_method.setCurrentText("B3LYP")
    assert dlg.chk_topology_mol.isHidden()
    assert dlg.combo_basis.isEnabled()
    assert dlg.combo_disp.isEnabled()
    assert dlg.combo_solv.isEnabled()


def test_dialog_surff_disabled_on_orca6(qtbot, tmp_path: Path):
    dlg = _make_dialog(tmp_path, WATER, version="6.1.1")
    qtbot.addWidget(dlg)

    surff_idx = dlg.combo_method.findText("SURFF", Qt.MatchFlag.MatchFixedString)
    assert surff_idx >= 0
    item6 = dlg.combo_method.model().item(surff_idx)
    assert not item6.isEnabled()
    assert item6.toolTip() == tr("iss.surff_needs_orca7")

    # Even if typed manually, validation blocks saving
    dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("opt"))
    dlg.combo_method.setCurrentText("SURFF")
    assert not dlg.btn_save.isEnabled()
    assert not dlg.btn_run.isEnabled()


# ----------------------------------------------------------------- output fallback
def test_surff_output_fallback_loads_final_structure_and_trajectory():
    out_path = SURFF_DIR / "surff_mol.out"
    r = parse_orca_output(out_path)
    assert r.version == "7.0.0"
    assert r.terminated_normally is True
    assert r.opt_status == "converged"
    assert r.geometries == []
    assert r.final_energy == pytest.approx(-680.074741788972, abs=1e-9)
    assert len(r.step_energies) == 26
    assert r.charge == 0 and r.multiplicity == 1

    doc = load_file(out_path)
    assert doc.kind == "orca_out"
    assert doc.molecule is not None and doc.molecule.natoms == 24
    assert doc.molecule.charge == 0 and doc.molecule.multiplicity == 1
    assert len(doc.frames) == 26
    assert doc.frames_source == "trj"
    assert doc.frames[0].energy == pytest.approx(-680.054099217489, abs=1e-9)
    assert doc.frames[-1].energy == pytest.approx(-680.074741788972, abs=1e-9)
    assert not any(n.code in ("sibling_mismatch", "sibling_unreadable") for n in doc.notes)

    # Final molecule comes from the higher-precision .xyz file
    xyz_mol = load_file(SURFF_DIR / "surff_mol.xyz").molecule
    assert xyz_mol is not None
    assert np.max(np.abs(doc.molecule.coords - xyz_mol.coords)) < 1e-12


def test_surff_output_fallback_variants_and_mismatch(tmp_path: Path):
    # 1. Only .xyz next to .out (no _trj.xyz)
    d_xyz = tmp_path / "xyz_only"
    d_xyz.mkdir()
    shutil.copy(SURFF_DIR / "surff_mol.out", d_xyz / "job.out")
    shutil.copy(SURFF_DIR / "surff_mol.xyz", d_xyz / "job.xyz")
    doc_xyz = load_file(d_xyz / "job.out")
    assert doc_xyz.molecule is not None and doc_xyz.molecule.natoms == 24
    assert len(doc_xyz.frames) == 1 and doc_xyz.frames_source == "xyz"
    assert doc_xyz.frames[0].energy == pytest.approx(-680.074741788972, abs=1e-9)

    # 2. Only _trj.xyz next to .out (no .xyz)
    d_trj = tmp_path / "trj_only"
    d_trj.mkdir()
    shutil.copy(SURFF_DIR / "surff_mol.out", d_trj / "job.out")
    shutil.copy(SURFF_DIR / "surff_mol_trj.xyz", d_trj / "job_trj.xyz")
    doc_trj = load_file(d_trj / "job.out")
    assert doc_trj.molecule is not None and doc_trj.molecule.natoms == 24
    assert len(doc_trj.frames) == 26 and doc_trj.frames_source == "trj"

    # 3. Neither sibling file present: energy still read, no crash
    d_none = tmp_path / "none"
    d_none.mkdir()
    shutil.copy(SURFF_DIR / "surff_mol.out", d_none / "job.out")
    doc_none = load_file(d_none / "job.out")
    assert doc_none.molecule is None and doc_none.frames == []
    assert doc_none.result is not None
    assert doc_none.result.final_energy == pytest.approx(-680.074741788972, abs=1e-9)

    # 4. Mismatched sibling .xyz / _trj.xyz (from another run) is rejected
    d_bad = tmp_path / "mismatch"
    d_bad.mkdir()
    shutil.copy(SURFF_DIR / "surff_mol.out", d_bad / "job.out")
    shutil.copy(DATA_ORCA6 / "benzene_optfreq_trj.xyz", d_bad / "job_trj.xyz")
    doc_bad = load_file(d_bad / "job.out")
    assert doc_bad.molecule is None and doc_bad.frames == []
    assert any(n.code == "sibling_mismatch" for n in doc_bad.notes)


def test_outputs_with_coordinates_are_unaffected():
    for path in (DATA_ORCA6 / "h2o_optfreq.out", DATA_ORCA7 / "h2o_optfreq.out"):
        r = parse_orca_output(path)
        assert len(r.geometries) > 0
        assert r.step_energies == []
        doc = load_file(path)
        assert doc.molecule is not None and doc.molecule.natoms == 3
        assert len(doc.frames) >= 1


# --------------------------------------------------------------------------- force field: no SCF settings
def test_surff_writes_no_scf_grid_or_ri_settings():
    spec = JobSpec(task="opt", method="SURFF", scf="TightSCF", scf_solver="SmartSCF", integral="RI-JK",
                   grid="DefGrid3", opt_convergence="TightOpt", orca_version="7.0.0")
    text = build_input(spec, WATER)
    assert _bang_words(text) == ["SURFF", "L-Opt"]
    assert "%basis" not in text and "AUXJK" not in text.upper()


def test_surff_optimisation_refuses_internal_constraints_but_allows_fixed_atoms():
    """ORCA 7.0.0: "Non Cartesian constraint found - that is not allowed in COPT or L-OPT";
    { C n C } runs and keeps the atom in place (Orcanvas_review P5, 2026-12-10)."""
    from orcanvas.inputgen.builder import Constraint

    bad = JobSpec(task="opt", method="SURFF", orca_version="7.0.0", constraints=[Constraint((0, 1))])
    assert any(i.level == "error" and i.code == "surff_internal_constraints" for i in validate(bad, WATER))
    ok = JobSpec(task="opt", method="SURFF", orca_version="7.0.0", constraints=[Constraint((0,)), Constraint((2,))])
    assert not [i for i in validate(ok, WATER) if i.level == "error"]
    assert "{ C 0 C }" in build_input(ok, WATER)
    # other methods keep their internal constraints
    dft = JobSpec(task="opt", method="B3LYP", orca_version="7.0.0", constraints=[Constraint((0, 1))])
    assert not [i for i in validate(dft, WATER) if i.code == "surff_internal_constraints"]
    for lang in ("en", "zh_CN"):
        set_language(lang)
        assert "L-Opt" in tr("iss.surff_internal_constraints")
    set_language("en")


def test_dialog_greys_out_scf_settings_for_surff(qtbot, tmp_path):
    dlg = _make_dialog(tmp_path, WATER, version="7.0.0")
    qtbot.addWidget(dlg)
    dlg.combo_scf.setCurrentIndex(1)
    dlg.combo_grid.setCurrentIndex(1)
    combos = (dlg.combo_scf, dlg.combo_scf_solver, dlg.combo_integral, dlg.combo_grid, dlg.combo_optconv,
              dlg.combo_auxjk)
    dlg.combo_method.setCurrentText("SURFF")
    dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("opt"))
    for c in combos:
        assert not c.isEnabled()
    assert dlg.combo_scf.currentIndex() == 0 and dlg.combo_grid.currentIndex() == 0
    assert _bang_words(dlg.preview.toPlainText()) == ["SURFF", "L-Opt"]
    dlg.combo_method.setCurrentText("B3LYP")
    assert dlg.combo_scf.isEnabled() and dlg.combo_grid.isEnabled() and dlg.combo_integral.isEnabled()
    assert dlg.combo_scf.toolTip() == ""


def test_gpu_then_surff_then_back_keeps_controls_and_input_consistent(qtbot, tmp_path):
    """Review E ran this sequence as a script (r3); kept here as a test, with the tooltips coming back."""
    dlg = _make_dialog(tmp_path, WATER, version="7.0.0")
    qtbot.addWidget(dlg)
    tips = {c: c.toolTip() for c in (dlg.combo_auxjk, dlg.combo_optconv)}
    dlg.combo_method.setCurrentText("PBE0")
    dlg.chk_use_gpu.setChecked(True)
    assert "UseGPU true" in dlg.preview.toPlainText()
    dlg.combo_method.setCurrentText("SURFF")
    dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("opt"))
    assert not dlg.chk_use_gpu.isChecked() and not dlg.chk_use_gpu.isEnabled()
    text = dlg.preview.toPlainText()
    assert "UseGPU" not in text and "AUXJK" not in text.upper() and _bang_words(text) == ["SURFF", "L-Opt"]
    dlg.combo_method.setCurrentText("PBE0")
    assert dlg.chk_use_gpu.isEnabled() and dlg.combo_integral.isEnabled()
    assert "SURFF" not in dlg.preview.toPlainText()
    for combo, tip in tips.items():
        assert combo.toolTip() == tip
