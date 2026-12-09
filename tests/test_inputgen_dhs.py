"""ORCA 7 DHS-TS (Dewar-Healy-Stewart transition-state search):
builder (incl. auxiliary product file), validate, read-back, and dialog tests.
"""

from __future__ import annotations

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
    keyword_line,
    validate,
)
from orcanvas.inputgen.catalog import TASKS
from orcanvas.inputgen.from_input import spec_from_input_text
from orcanvas.inputgen.templates import TEMPLATE_FIELDS
from orcanvas.runtime.orca_installs import OrcaInstall
from orcanvas.runtime.tools import ToolConfig

HCN = Molecule(
    ["H", "C", "N"],
    np.array([[0.0, 0.0, -1.066], [0.0, 0.0, 0.0], [0.0, 0.0, 1.156]]),
)
HNC = Molecule(
    ["H", "C", "N"],
    np.array([[0.0, 0.0, 2.156], [0.0, 0.0, 0.0], [0.0, 0.0, 1.156]]),
)
_HCN_GEO = "* xyz 0 1\nH 0.0 0.0 -1.066\nC 0.0 0.0 0.0\nN 0.0 0.0 1.156\n*\n"


def _bang_words(text: str) -> list[str]:
    words: list[str] = []
    for ln in text.splitlines():
        code = ln.split("#", 1)[0].strip()
        if code.startswith("!"):
            words.extend(code[1:].split())
    return words


# ----------------------------------------------------------------- catalog & templates
def test_dhs_ts_in_catalog_and_defaults():
    assert TASKS["dhs_ts"] == ("DHS-TS",)
    spec = JobSpec()
    assert spec.dhs_preopt_ends is False
    assert "dhs_preopt_ends" not in TEMPLATE_FIELDS


# ----------------------------------------------------------------- builder & aux files
def test_builder_dhs_ts_basic_and_aux_file():
    spec = JobSpec(
        task="dhs_ts",
        method="B3LYP",
        basis="def2-SVP",
        dispersion="none",
        nprocs=2,
        maxcore_mb=2000,
        neb_product=HNC,
        neb_ts_guess=HCN.copy(),
        orca_version="7.0.0",
    )
    text = build_input(spec, HCN, stem="dhs_ts")
    assert _bang_words(text) == ["B3LYP", "def2-SVP", "DHS-TS"]
    assert "%dhs\n  product \"dhs_ts_dhs_end.xyz\"\nend\n" in text
    assert "%neb" not in text.lower()
    assert "OptimizeInitials" not in text
    assert "Freq" not in _bang_words(text)

    aux = auxiliary_files(spec, "dhs_ts")
    assert list(aux) == ["dhs_ts_dhs_end.xyz"]
    lines = aux["dhs_ts_dhs_end.xyz"].splitlines()
    assert lines[0] == "3"
    assert lines[2].strip().startswith("H")
    assert "2.15600000" in lines[2]


def test_builder_dhs_ts_optimize_initials_true():
    spec = JobSpec(
        task="dhs_ts",
        method="B3LYP",
        basis="def2-SVP",
        dispersion="none",
        nprocs=2,
        maxcore_mb=2000,
        neb_product=HNC,
        dhs_preopt_ends=True,
        orca_version="7.0.0",
    )
    text = build_input(spec, HCN, stem="hcn_dhs")
    assert (
        "%dhs\n"
        '  product "hcn_dhs_dhs_end.xyz"\n'
        "  OptimizeInitials true\n"
        "end\n"
    ) in text
    assert "%neb" not in text.lower()


def test_builder_dhs_merges_extra_dhs_block_and_other_tasks_unchanged():
    spec = JobSpec(
        task="dhs_ts",
        method="B3LYP",
        basis="def2-SVP",
        dispersion="none",
        neb_product=HNC,
        extra_blocks="%dhs\n  MaxIter 80\nend",
        orca_version="7.0.0",
    )
    text = build_input(spec, HCN, stem="job")
    assert text.lower().count("%dhs") == 1
    assert '  product "job_dhs_end.xyz"\n  MaxIter 80\nend\n' in text
    issues = validate(spec, HCN)
    assert any(i.level == "info" and i.code == "blocks_merged" and i.params == {"name": "dhs"} for i in issues)

    # Other tasks are unaffected by dhs_preopt_ends
    for task in ("sp", "opt_freq", "neb_ts", "neb_ci"):
        base = JobSpec(task=task, method="B3LYP", basis="def2-SVP", neb_product=HNC, orca_version="7.0.0")
        with_flag = JobSpec(
            task=task, method="B3LYP", basis="def2-SVP", neb_product=HNC, dhs_preopt_ends=True, orca_version="7.0.0"
        )
        assert build_input(with_flag, HCN, stem="j") == build_input(base, HCN, stem="j")
        assert auxiliary_files(with_flag, "j") == auxiliary_files(base, "j")


# ----------------------------------------------------------------- validate
@pytest.mark.parametrize("ver", ["7.0.0", "7", ""])
def test_validate_dhs_ts_on_orca7_ok_with_freq_info(ver: str):
    spec = JobSpec(
        task="dhs_ts",
        method="B3LYP",
        basis="def2-SVP",
        neb_product=HNC,
        orca_version=ver,
    )
    issues = validate(spec, HCN)
    assert not any(i.level in ("error", "warning") for i in issues), issues
    infos = [i for i in issues if i.level == "info" and i.code == "dhs_freq_note"]
    assert len(infos) == 1
    try:
        for lang in ("en", "zh_CN"):
            set_language(lang)
            msg = tr("iss." + infos[0].code, **infos[0].params)
            assert "Freq" in msg
    finally:
        set_language("en")


@pytest.mark.parametrize("ver", ["6", "6.1.1"])
def test_validate_dhs_ts_on_orca6_is_error_without_duplicate_syntax_warning(ver: str):
    spec = JobSpec(
        task="dhs_ts",
        method="B3LYP",
        basis="def2-SVP",
        neb_product=HNC,
        orca_version=ver,
    )
    issues = validate(spec, HCN)
    errs = [i for i in issues if i.level == "error" and i.code == "dhs_needs_orca7"]
    assert len(errs) == 1
    assert not any(i.code == "orca7_syntax_on_orca6" for i in issues)
    try:
        for lang in ("en", "zh_CN"):
            set_language(lang)
            assert "ORCA 7" in tr("iss." + errs[0].code, **errs[0].params)
    finally:
        set_language("en")

    # Unrelated ORCA 7 extra keyword still triggers orca7_syntax_on_orca6 warning
    spec_extra = JobSpec(
        task="dhs_ts",
        method="B3LYP",
        basis="def2-SVP",
        neb_product=HNC,
        extra_keywords="COSX26",
        orca_version=ver,
    )
    issues_extra = validate(spec_extra, HCN)
    assert any(i.level == "error" and i.code == "dhs_needs_orca7" for i in issues_extra)
    warns = [i for i in issues_extra if i.level == "warning" and i.code == "orca7_syntax_on_orca6"]
    assert len(warns) == 1 and warns[0].params["words"] == "COSX26"


def test_validate_dhs_ts_missing_product_and_atom_mismatch():
    missing = validate(JobSpec(task="dhs_ts", method="B3LYP", basis="def2-SVP", orca_version="7.0.0"), HCN)
    assert any(i.level == "error" and i.code == "dhs_no_product" for i in missing)
    try:
        for lang in ("en", "zh_CN"):
            set_language(lang)
            assert "DHS-TS" in tr("iss.dhs_no_product")
    finally:
        set_language("en")

    # Different atom count
    two_atoms = Molecule(["H", "C"], np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 1.1]]))
    issues_cnt = validate(
        JobSpec(task="dhs_ts", method="B3LYP", basis="def2-SVP", neb_product=two_atoms, orca_version="7.0.0"),
        HCN,
    )
    assert any(i.level == "error" and i.code == "neb_atoms_differ" and i.params == {"which": "product"} for i in issues_cnt)

    # Different element order
    reordered = HNC.copy()
    reordered.symbols = ["N", "C", "H"]
    issues_ord = validate(
        JobSpec(task="dhs_ts", method="B3LYP", basis="def2-SVP", neb_product=reordered, orca_version="7.0.0"),
        HCN,
    )
    assert any(i.level == "error" and i.code == "neb_atoms_differ" and i.params == {"which": "product"} for i in issues_ord)

    # Invalid NEB-only fields (neb_ts_guess mismatch, neb_images=1) do not error on DHS-TS
    spec_ok = JobSpec(
        task="dhs_ts",
        method="B3LYP",
        basis="def2-SVP",
        neb_product=HNC,
        neb_ts_guess=two_atoms,
        neb_images=1,
        orca_version="7.0.0",
    )
    assert not any(i.level == "error" for i in validate(spec_ok, HCN))


# ----------------------------------------------------------------- read-back
def test_read_back_dhs_ts_with_product_and_optimize_initials(tmp_path: Path):
    seen_paths: list[Path] = []

    def reader(p: Path) -> Molecule | None:
        seen_paths.append(p)
        return HNC.copy() if p.name == "p.xyz" else None

    inp = (
        "! B3LYP def2-SVP DHS-TS\n"
        "%pal nprocs 2 end\n"
        "%maxcore 2000\n"
        "%dhs\n"
        '  product "p.xyz"\n'
        "end\n"
        + _HCN_GEO
    )
    rb = spec_from_input_text(inp, base_dir=tmp_path, read_structure=reader)
    assert rb.spec.task == "dhs_ts"
    assert rb.spec.method == "B3LYP"
    assert rb.spec.basis == "def2-SVP"
    assert rb.spec.dhs_preopt_ends is False
    assert rb.spec.neb_product is not None
    assert np.allclose(rb.spec.neb_product.coords, HNC.coords)
    assert seen_paths == [tmp_path / "p.xyz"]
    assert rb.spec.extra_keywords == ""
    assert rb.spec.extra_blocks == ""

    rebuilt = build_input(rb.spec, HCN, stem="dhs_ts")
    assert _bang_words(rebuilt) == ["B3LYP", "def2-SVP", "DHS-TS"]
    assert '  product "dhs_ts_dhs_end.xyz"\nend\n' in rebuilt
    assert "OptimizeInitials" not in rebuilt

    # With OptimizeInitials true
    inp_opt = (
        "! B3LYP def2-SVP DHS-TS\n"
        "%pal nprocs 2 end\n"
        "%maxcore 2000\n"
        "%dhs\n"
        '  product "p.xyz"\n'
        "  OptimizeInitials true\n"
        "end\n"
        + _HCN_GEO
    )
    rb_opt = spec_from_input_text(inp_opt, base_dir=tmp_path, read_structure=reader)
    assert rb_opt.spec.task == "dhs_ts"
    assert rb_opt.spec.dhs_preopt_ends is True
    assert rb_opt.spec.extra_keywords == ""
    assert rb_opt.spec.extra_blocks == ""
    assert "OptimizeInitials true" in build_input(rb_opt.spec, HCN, stem="dhs_ts")


def test_read_back_dhs_ts_missing_product_file_reports_note(tmp_path: Path):
    inp = '! B3LYP def2-SVP DHS-TS\n%pal nprocs 2 end\n%maxcore 2000\n%dhs\n  product "missing.xyz"\nend\n' + _HCN_GEO
    rb = spec_from_input_text(inp, base_dir=tmp_path, read_structure=lambda p: None)
    assert rb.spec.task == "dhs_ts"
    assert rb.spec.neb_product is None
    assert ("rb.dhs_file_missing", {"file": "missing.xyz"}) in rb.notes
    try:
        for lang in ("en", "zh_CN"):
            set_language(lang)
            assert "missing.xyz" in tr("rb.dhs_file_missing", file="missing.xyz")
    finally:
        set_language("en")


def test_read_back_dhs_ts_extra_keys_and_dhs_alone_stay_verbatim(tmp_path: Path):
    # Extra %dhs keys stay verbatim alongside task=dhs_ts
    inp_extra = (
        "! B3LYP def2-SVP DHS-TS\n"
        "%pal nprocs 2 end\n"
        "%maxcore 2000\n"
        "%dhs\n"
        '  product "p.xyz"\n'
        "  MaxIter 60\n"
        "  StepSize 0.05\n"
        "end\n"
        + _HCN_GEO
    )
    rb_extra = spec_from_input_text(inp_extra, base_dir=tmp_path, read_structure=lambda p: HNC.copy())
    assert rb_extra.spec.task == "dhs_ts"
    assert rb_extra.spec.neb_product is not None
    assert "MaxIter 60" in rb_extra.spec.extra_blocks
    assert "StepSize 0.05" in rb_extra.spec.extra_blocks
    rebuilt = build_input(rb_extra.spec, HCN, stem="dhs_ts")
    assert rebuilt.lower().count("%dhs") == 1
    assert 'product "dhs_ts_dhs_end.xyz"' in rebuilt
    assert "MaxIter 60" in rebuilt and "StepSize 0.05" in rebuilt

    # ! DHS alone stays verbatim (not promoted to dhs_ts)
    inp_dhs_only = (
        "! B3LYP def2-SVP DHS\n"
        "%pal nprocs 2 end\n"
        "%maxcore 2000\n"
        "%dhs\n"
        '  product "p.xyz"\n'
        "end\n"
        + _HCN_GEO
    )
    rb_only = spec_from_input_text(inp_dhs_only, base_dir=tmp_path, read_structure=lambda p: HNC.copy())
    assert rb_only.spec.task == "sp"
    assert "DHS" in rb_only.spec.extra_keywords.split()
    assert "%dhs" in rb_only.spec.extra_blocks.lower()
    assert 'product "p.xyz"' in rb_only.spec.extra_blocks
    rebuilt_only = build_input(rb_only.spec, HCN, stem="dhs_only")
    assert _bang_words(rebuilt_only).count("DHS") == 1
    assert "DHS-TS" not in rebuilt_only
    assert 'product "p.xyz"' in rebuilt_only

    # ! DHS-TS without product in %dhs stays verbatim
    inp_no_prod = "! B3LYP def2-SVP DHS-TS\n%pal nprocs 2 end\n%maxcore 2000\n%dhs\n  MaxIter 50\nend\n" + _HCN_GEO
    rb_np = spec_from_input_text(inp_no_prod)
    assert rb_np.spec.task == "sp"
    assert "DHS-TS" in rb_np.spec.extra_keywords.split()
    assert "MaxIter 50" in rb_np.spec.extra_blocks


# ----------------------------------------------------------------- dialog
def _task_item_enabled(dlg: JobSetupDialog, task: str) -> bool:
    idx = dlg.combo_task.findData(task)
    assert idx >= 0
    return bool(dlg.combo_task.model().item(idx).isEnabled())


def _task_item_tooltip(dlg: JobSetupDialog, task: str) -> str:
    idx = dlg.combo_task.findData(task)
    assert idx >= 0
    return str(dlg.combo_task.itemData(idx, Qt.ItemDataRole.ToolTipRole) or "")


def test_dialog_dhs_ts_task_list_picker_orca6_guard_and_save(qtbot, tmp_path: Path, monkeypatch):
    i6 = OrcaInstall(name="ORCA 6.1.1", tool=ToolConfig(path="/opt/orca6/orca"), version="6.1.1")
    i7 = OrcaInstall(name="ORCA 7.0.0", tool=ToolConfig(path="/opt/orca7/orca"), version="7.0.0")
    try:
        set_language("en")
        dlg = JobSetupDialog(
            HCN,
            default_dir=tmp_path,
            default_stem="hcn",
            orca_installs=[i6, i7],
            default_orca=i7.id,
            last_orca=i7.id,
            initial_spec=JobSpec(task="sp", method="B3LYP", basis="def2-SVP", dispersion="none"),
        )
        qtbot.addWidget(dlg)

        # Appears in task list with expected label, enabled on ORCA 7
        dhs_idx = dlg.combo_task.findData("dhs_ts")
        assert dhs_idx >= 0
        assert dlg.combo_task.itemText(dhs_idx) == "TS search (DHS)"
        assert _task_item_enabled(dlg, "dhs_ts")
        assert _task_item_tooltip(dlg, "dhs_ts") == ""

        # Selecting dhs_ts shows product picker + DHS checkbox, hides NEB-only controls
        dlg.combo_task.setCurrentIndex(dhs_idx)
        assert not dlg.grp_neb.isHidden()
        assert dlg.grp_neb.title() == "DHS-TS"
        assert not dlg.btn_neb_product.isHidden()
        assert not dlg.chk_dhs_preopt.isHidden()
        assert not dlg.chk_dhs_preopt.isChecked()
        assert dlg.spin_neb_images.isHidden()
        assert dlg.chk_neb_preopt.isHidden()
        assert dlg.btn_neb_ts.isHidden()

        # Without product: cannot save, error + Freq info shown
        assert not dlg.btn_save.isEnabled()
        assert "product" in dlg.lbl_issues.text().lower()
        assert "Freq" in dlg.lbl_issues.text()

        # Set product -> preview updates, Save/Run enabled
        dlg.set_neb_structure("product", HNC, "hnc.xyz")
        assert dlg.btn_save.isEnabled() and dlg.btn_run.isEnabled()
        assert "DHS-TS" in _bang_words(dlg.input_text())
        assert "%dhs" in dlg.input_text()
        assert 'product "hcn_dhs_ts_dhs_end.xyz"' in dlg.input_text()
        assert "OptimizeInitials" not in dlg.input_text()

        # Toggle OptimizeInitials
        dlg.chk_dhs_preopt.setChecked(True)
        assert "OptimizeInitials true" in dlg.input_text()
        dlg.chk_dhs_preopt.setChecked(False)
        assert "OptimizeInitials" not in dlg.input_text()

        # Save writes both .inp and <stem>_dhs_end.xyz (and no follow-up _sp.inp)
        out_inp = tmp_path / "hcn_dhs.inp"
        monkeypatch.setattr(
            "orcanvas.gui.dialogs.job_setup.QFileDialog.getSaveFileName",
            lambda *a, **k: (str(out_inp), ""),
        )
        dlg._save(run=False)
        saved_text = out_inp.read_text(encoding="utf-8")
        assert "! B3LYP def2-SVP DHS-TS" in saved_text
        assert 'product "hcn_dhs_dhs_end.xyz"' in saved_text
        assert (tmp_path / "hcn_dhs_dhs_end.xyz").is_file()
        assert not (tmp_path / "hcn_dhs_sp.inp").exists()

        # Switch to ORCA 6 -> dhs_ts item disabled with tooltip, error shown, Save/Run/Remote disabled
        dlg.combo_orca.setCurrentIndex(0)
        assert not _task_item_enabled(dlg, "dhs_ts")
        assert "ORCA 7" in _task_item_tooltip(dlg, "dhs_ts")
        assert "ORCA 7" in dlg.lbl_issues.text()
        assert not dlg.btn_save.isEnabled()
        assert not dlg.btn_run.isEnabled()
        assert not dlg.btn_remote.isEnabled()

        # Back to ORCA 7 -> re-enabled and valid again
        dlg.combo_orca.setCurrentIndex(1)
        assert _task_item_enabled(dlg, "dhs_ts")
        assert dlg.btn_save.isEnabled() and dlg.btn_run.isEnabled()

        # Read settings from a DHS-TS .inp with OptimizeInitials true
        inp_read = tmp_path / "read_dhs.inp"
        inp_read.write_text(
            '! B3LYP def2-SVP DHS-TS\n%pal nprocs 2 end\n%maxcore 2000\n%dhs\n  product "p.xyz"\n  OptimizeInitials true\nend\n'
            + _HCN_GEO,
            encoding="utf-8",
        )
        dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("sp"))
        dlg.read_settings_from(inp_read)
        assert dlg.spec().task == "dhs_ts"
        assert dlg.spec().dhs_preopt_ends is True
        assert dlg.chk_dhs_preopt.isChecked()
        assert "OptimizeInitials true" in dlg.input_text()

        # Chinese labels and ORCA 6 tooltip
        set_language("zh_CN")
        dlg_zh = JobSetupDialog(
            HCN,
            default_dir=tmp_path,
            default_stem="hcn",
            orca_installs=[i6, i7],
            default_orca=i6.id,
            last_orca=i6.id,
            initial_spec=JobSpec(task="sp", method="B3LYP", basis="def2-SVP"),
        )
        qtbot.addWidget(dlg_zh)
        idx_zh = dlg_zh.combo_task.findData("dhs_ts")
        assert dlg_zh.combo_task.itemText(idx_zh) == "过渡态搜索（DHS）"
        assert not _task_item_enabled(dlg_zh, "dhs_ts")
        assert "ORCA 7" in _task_item_tooltip(dlg_zh, "dhs_ts")
    finally:
        set_language("en")
