"""RI-JK without GPU (including ORCA 7 analytic frequencies): builder, validate, read-back, and dialog tests."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtWidgets import QFormLayout

from orcanvas.core.molecule import Molecule
from orcanvas.gui.dialogs.job_setup import JobSetupDialog
from orcanvas.gui.i18n import set_language, tr
from orcanvas.inputgen.blocks import split_blocks
from orcanvas.inputgen.builder import (
    JobSpec,
    block_body,
    build_input,
    keyword_line,
    validate,
)
from orcanvas.inputgen.catalog import INTEGRAL_APPROXIMATIONS
from orcanvas.inputgen.from_input import spec_from_input_text
from orcanvas.inputgen.templates import TEMPLATE_FIELDS
from orcanvas.runtime.orca_installs import OrcaInstall
from orcanvas.runtime.tools import ToolConfig

GPU_DATA = Path(__file__).parent / "data" / "orca700" / "gpu"
WATER = Molecule(
    ["O", "H", "H"],
    np.array([[0.0, 0.0, 0.1173], [0.0, 0.7572, -0.4692], [0.0, -0.7572, -0.4692]]),
)
_GEO = "* xyz 0 1\nO 0.0 0.0 0.1173\nH 0.0 0.7572 -0.4692\nH 0.0 -0.7572 -0.4692\n*\n"


def _bang_words(text: str) -> list[str]:
    words: list[str] = []
    for ln in text.splitlines():
        code = ln.split("#", 1)[0].strip()
        if code.startswith("!"):
            words.extend(code[1:].split())
    return words


def _blocks_dict(text: str) -> dict[str, list[list[str]]]:
    head: list[str] = []
    for ln in text.splitlines():
        code = ln.split("#", 1)[0].strip()
        if code.startswith("*"):
            break
        if code.startswith("!"):
            continue
        head.append(ln)
    blocks, _ = split_blocks("\n".join(head))
    out: dict[str, list[list[str]]] = {}
    for b in blocks:
        if b.name == "maxcore":
            body = [" ".join(b.text.split())]
        else:
            body = [" ".join(x.split()) for x in block_body(b)]
        out.setdefault(b.name, []).append(body)
    return out


# ----------------------------------------------------------------- catalog & templates
def test_integral_catalog_default_and_not_in_template_fields():
    assert INTEGRAL_APPROXIMATIONS == ("", "RI-JK")
    assert JobSpec().integral == ""
    assert "integral" not in TEMPLATE_FIELDS


# ----------------------------------------------------------------- builder
def test_default_integral_is_byte_identical_across_targets():
    coord_block = (
        "* xyz 0 1\n"
        "  O       0.00000000     0.00000000     0.11730000\n"
        "  H       0.00000000     0.75720000    -0.46920000\n"
        "  H       0.00000000    -0.75720000    -0.46920000\n"
        "*\n"
    )
    for ver in ("6.1.1", "6", "7.0.0", "7", ""):
        spec = JobSpec(
            task="opt_freq",
            method="B3LYP",
            basis="def2-SVP",
            dispersion="none",
            nprocs=2,
            maxcore_mb=2000,
            orca_version=ver,
        )
        assert spec.integral == "" and spec.use_gpu is False
        expected = "! B3LYP def2-SVP Opt Freq\n%pal nprocs 2 end\n%maxcore 2000\n" + coord_block
        assert build_input(spec, WATER) == expected


@pytest.mark.parametrize("ver", ["6.1.1", "6", "7.0.0", "7", ""])
def test_builder_emits_rijk_and_auxjk_on_any_target_without_gpu(ver: str):
    spec = JobSpec(
        task="sp",
        method="B3LYP",
        basis="def2-SVP",
        dispersion="none",
        integral="RI-JK",
        nprocs=2,
        maxcore_mb=2000,
        orca_version=ver,
    )
    txt = build_input(spec, WATER)
    assert _bang_words(txt) == ["B3LYP", "def2-SVP", "RI-JK"]
    blocks = _blocks_dict(txt)
    assert blocks["basis"] == [['AUXJK "def2/JKsmall"']]
    assert "method" not in blocks
    assert "UseGPU" not in txt


def test_builder_water_b3lyp_svp_optfreq_rijk_for_orca7():
    """Program-written input for water B3LYP/def2-SVP Opt+Freq RI-JK (ORCA 7.0.0)."""
    spec = JobSpec(
        task="opt_freq",
        method="B3LYP",
        basis="def2-SVP",
        dispersion="none",
        integral="RI-JK",
        nprocs=2,
        maxcore_mb=2000,
        orca_version="7.0.0",
    )
    issues = validate(spec, WATER)
    assert not [i for i in issues if i.level in ("error", "warning")], issues

    txt = build_input(spec, WATER)
    assert _bang_words(txt) == ["B3LYP", "def2-SVP", "RI-JK", "Opt", "Freq"]
    blocks = _blocks_dict(txt)
    assert blocks["basis"] == [['AUXJK "def2/JKsmall"']]
    assert "method" not in blocks
    assert "UseGPU" not in txt
    assert "RIJCOSX" not in txt.upper()


def test_builder_auxjk_default_and_override_without_gpu():
    tz = build_input(
        JobSpec(task="sp", method="PBE0", basis="def2-TZVP", integral="RI-JK", orca_version="7.0.0"),
        WATER,
    )
    assert tz.count('AUXJK "def2/JK"') == 1
    assert "def2/JKsmall" not in tz

    custom = build_input(
        JobSpec(task="sp", method="PBE0", basis="def2-SVP", integral="RI-JK", auxjk="def2/JK", orca_version="7.0.0"),
        WATER,
    )
    assert custom.count('AUXJK "def2/JK"') == 1
    assert "def2/JKsmall" not in custom


def test_integral_rijk_and_use_gpu_do_not_duplicate_keywords_or_blocks():
    spec = JobSpec(
        task="sp",
        method="PBE0",
        basis="def2-SVP",
        integral="RI-JK",
        use_gpu=True,
        extra_keywords="RIJCOSX RI-JK Pmodel",
        orca_version="7.0.0",
    )
    txt = build_input(spec, WATER)
    words = _bang_words(txt)
    assert words.count("RI-JK") == 1
    assert "Pmodel" in words
    assert "RIJCOSX" not in [w.upper() for w in words]
    blocks = _blocks_dict(txt)
    assert blocks["basis"] == [['AUXJK "def2/JKsmall"']]
    assert blocks["method"] == [["UseGPU true"]]

    issues = validate(spec, WATER)
    dropped = [i for i in issues if i.level == "warning" and i.code == "gpu_dropped_ri"]
    assert len(dropped) == 1
    assert dropped[0].params["words"] == "RIJCOSX"


def test_rijk_strips_conflicting_ri_keywords_and_warns_without_gpu():
    spec = JobSpec(
        task="sp",
        method="B3LYP",
        basis="def2-SVP",
        integral="RI-JK",
        extra_keywords="RIJCOSX COSX26 RIJONX RI-J NoRI RIJK Pmodel",
        orca_version="7.0.0",
    )
    words = _bang_words(keyword_line(spec))
    assert words.count("RI-JK") == 1
    assert "RIJK" not in words
    assert "Pmodel" in words
    for bad in ("RIJCOSX", "COSX26", "RIJONX", "RI-J", "NORI"):
        assert bad not in [w.upper() for w in words]

    issues = validate(spec, WATER)
    dropped = [i for i in issues if i.level == "warning" and i.code == "gpu_dropped_ri"]
    assert len(dropped) == 1
    for bad in ("RIJCOSX", "COSX26", "RIJONX", "RI-J", "NoRI"):
        assert bad in dropped[0].params["words"]
    assert "RIJK" not in dropped[0].params["words"]
    assert not any(i.code == "gpu_note" for i in issues)


def test_rijk_merges_user_basis_block_without_touching_method_block():
    spec = JobSpec(
        task="sp",
        method="B3LYP",
        basis="def2-SVP",
        integral="RI-JK",
        orca_version="7.0.0",
        extra_blocks=(
            '%basis\n  NewGTO O "def2-TZVP" end\nend\n'
            "%method\n  FrozenCore FC_NONE\nend"
        ),
    )
    txt = build_input(spec, WATER)
    blocks = _blocks_dict(txt)
    assert blocks["basis"] == [['AUXJK "def2/JKsmall"', 'NewGTO O "def2-TZVP" end']]
    assert blocks["method"] == [["FrozenCore FC_NONE"]]

    issues = validate(spec, WATER)
    merged_names = {i.params["name"] for i in issues if i.level == "info" and i.code == "blocks_merged"}
    assert merged_names == {"basis"}


# ----------------------------------------------------------------- validate
@pytest.mark.parametrize("task", ["opt_freq", "freq", "optts_freq", "irc"])
def test_validate_rejects_rijk_hessian_tasks_on_orca6(task: str):
    spec = JobSpec(task=task, method="B3LYP", basis="def2-SVP", integral="RI-JK", orca_version="6.1.1")
    issues = validate(spec, WATER)
    errs = [i for i in issues if i.level == "error" and i.code == "rijk_freq_needs_orca7"]
    assert len(errs) == 1, issues

    set_language("en")
    en_msg = tr("iss." + errs[0].code, **errs[0].params)
    assert en_msg == "ORCA 6 has no analytic frequencies with RI-JK; use ORCA 7 or RIJCOSX"

    set_language("zh_CN")
    zh_msg = tr("iss." + errs[0].code, **errs[0].params)
    assert "ORCA 6" in zh_msg and "RI-JK" in zh_msg and "ORCA 7" in zh_msg and "RIJCOSX" in zh_msg
    set_language("en")


@pytest.mark.parametrize(
    "task, kwargs",
    [
        ("sp", {}),
        ("opt", {}),
        ("irc", {"irc_hess_file": "ts.hess"}),
    ],
)
def test_validate_allows_rijk_non_hessian_tasks_on_orca6(task: str, kwargs: dict):
    spec = JobSpec(task=task, method="B3LYP", basis="def2-SVP", integral="RI-JK", orca_version="6.1.1", **kwargs)
    issues = validate(spec, WATER)
    assert not [i for i in issues if i.level == "error"], issues
    assert not any(i.code == "orca7_syntax_on_orca6" for i in issues)


@pytest.mark.parametrize("task", ["sp", "opt", "opt_freq", "freq", "optts_freq", "irc"])
def test_validate_allows_rijk_hessian_tasks_on_orca7(task: str):
    spec = JobSpec(task=task, method="B3LYP", basis="def2-SVP", integral="RI-JK", orca_version="7.0.0")
    issues = validate(spec, WATER)
    assert not [i for i in issues if i.level == "error"], issues


@pytest.mark.parametrize(
    "method",
    ["HF", "B3LYP", "PBE0", "TPSSh", "M062X", "wB97X-D4", "wB97M-V", "CAM-B3LYP"],
)
def test_validate_allows_methods_with_exact_exchange_with_cpu_rijk(method: str):
    spec = JobSpec(task="opt_freq", method=method, basis="def2-SVP", integral="RI-JK", orca_version="7.0.0")
    issues = validate(spec, WATER)
    assert not [i for i in issues if i.level == "error"], issues


@pytest.mark.parametrize(
    "method",
    [
        "XTB",
        "r2SCAN-3c",
        "B97-3c",
        "PBEh-3c",
        "HF-3c",
        "wB97X-3c",
        "RI-MP2",
        "DLPNO-CCSD(T)",
        "B2PLYP",
        "PBE",
        "BP86",
        "r2SCAN",
        "TPSS",
        "DLPNO-MP2",
        "BLYP",
    ],
)
def test_validate_rejects_unsupported_method_families_with_cpu_rijk(method: str):
    spec = JobSpec(task="sp", method=method, basis="def2-SVP", integral="RI-JK", orca_version="7.0.0")
    issues = validate(spec, WATER)
    errs = [i for i in issues if i.level == "error" and i.code == "rijk_unsupported_method"]
    assert len(errs) == 1, issues
    for lang in ("en", "zh_CN"):
        set_language(lang)
        msg = tr("iss." + errs[0].code, **errs[0].params)
        assert "RI-JK" in msg and method in msg
    set_language("en")


def test_validate_rejects_unknown_integral_value():
    spec = JobSpec(task="sp", method="B3LYP", basis="def2-SVP", integral="BogusRI", orca_version="7.0.0")
    issues = validate(spec, WATER)
    assert any(i.level == "error" and i.code == "bad_integral" for i in issues)


# ----------------------------------------------------------------- read-back & round-trip
def test_read_back_cpu_rijk_and_round_trip():
    inp = (
        "! B3LYP def2-SVP RI-JK Opt Freq\n"
        '%basis AUXJK "def2/JKsmall" end\n'
        "%pal nprocs 2 end\n"
        "%maxcore 2000\n"
        + _GEO
    )
    rb = spec_from_input_text(inp)
    assert rb.spec.integral == "RI-JK"
    assert rb.spec.auxjk == "def2/JKsmall"
    assert rb.spec.use_gpu is False
    assert rb.spec.task == "opt_freq"
    assert rb.spec.extra_keywords == ""
    assert rb.spec.extra_blocks == ""

    rebuilt = build_input(rb.spec, WATER)
    assert _bang_words(rebuilt).count("RI-JK") == 1
    assert _blocks_dict(rebuilt)["basis"] == [['AUXJK "def2/JKsmall"']]
    assert "method" not in _blocks_dict(rebuilt)
    assert build_input(spec_from_input_text(rebuilt).spec, WATER) == rebuilt


def test_read_back_rijk_spelling_with_extra_basis_lines_no_gpu():
    inp = (
        "! wB97X-D4 def2-TZVP Opt Freq RIJK\n"
        "%basis\n"
        '  AUXJK "def2/JK"\n'
        '  NewGTO O "def2-TZVPP" end\n'
        "end\n"
        "%pal nprocs 4 end\n"
        "%maxcore 2000\n"
        + _GEO
    )
    rb = spec_from_input_text(inp)
    assert rb.spec.integral == "RI-JK"
    assert rb.spec.auxjk == "def2/JK"
    assert rb.spec.use_gpu is False
    assert rb.spec.extra_keywords == ""
    assert "AUXJK" not in rb.spec.extra_blocks
    assert "NewGTO" in rb.spec.extra_blocks

    rebuilt = build_input(rb.spec, WATER)
    assert _bang_words(rebuilt).count("RI-JK") == 1
    assert "RIJK" not in _bang_words(rebuilt)
    assert _blocks_dict(rebuilt)["basis"] == [['AUXJK "def2/JK"', 'NewGTO O "def2-TZVPP" end']]
    assert build_input(spec_from_input_text(rebuilt).spec, WATER) == rebuilt


def test_read_back_gpu_sets_both_use_gpu_and_integral_rijk():
    ref_text = (GPU_DATA / "caf_rijk_gpu.inp").read_text(encoding="utf-8")
    rb = spec_from_input_text(ref_text)
    assert rb.spec.use_gpu is True
    assert rb.spec.integral == "RI-JK"
    assert rb.spec.auxjk == "def2/JKsmall"
    assert rb.spec.extra_keywords == ""
    assert rb.spec.extra_blocks == ""

    rebuilt = build_input(rb.spec, WATER)
    assert _bang_words(rebuilt).count("RI-JK") == 1
    assert _blocks_dict(rebuilt)["basis"] == [['AUXJK "def2/JKsmall"']]
    assert _blocks_dict(rebuilt)["method"] == [["UseGPU true"]]


def test_read_back_rijk_without_auxjk_block_stays_verbatim():
    inp = "! HF def2-SVP def2/JK RIJK\n%pal nprocs 2 end\n%maxcore 1000\n" + _GEO
    rb = spec_from_input_text(inp)
    assert rb.spec.integral == ""
    assert rb.spec.use_gpu is False
    assert "RIJK" in rb.spec.extra_keywords.split()
    assert "def2/JK" in rb.spec.extra_keywords.split()
    rebuilt = build_input(rb.spec, WATER)
    assert _bang_words(rebuilt).count("RIJK") == 1
    assert "basis" not in _blocks_dict(rebuilt)


# ----------------------------------------------------------------- dialog (pytest-qt)
def test_dialog_integral_combo_auxjk_gpu_interaction_and_labels(qtbot, tmp_path: Path):
    i6 = OrcaInstall(name="ORCA 6.1.1", tool=ToolConfig(path="/opt/orca6/orca"), version="6.1.1")
    i7 = OrcaInstall(name="ORCA 7.0.0", tool=ToolConfig(path="/opt/orca7/orca"), version="7.0.0")
    try:
        set_language("en")
        dlg = JobSetupDialog(
            WATER,
            default_dir=tmp_path,
            default_stem="water",
            orca_installs=[i6, i7],
            default_orca=i7.id,
            last_orca=i7.id,
            initial_spec=JobSpec(task="opt_freq", method="B3LYP", basis="def2-SVP"),
        )
        qtbot.addWidget(dlg)

        # Position under SCF solver / SCF convergence and English labels
        form = dlg.combo_scf.parentWidget().layout()
        assert isinstance(form, QFormLayout)
        row_solver, _ = form.getWidgetPosition(dlg.combo_scf_solver)
        row_int, _ = form.getWidgetPosition(dlg.combo_integral)
        assert row_int == row_solver + 1
        assert form.itemAt(row_int, QFormLayout.ItemRole.LabelRole).widget().text() == "Integral approximation:"
        assert [dlg.combo_integral.itemText(i) for i in range(dlg.combo_integral.count())] == ["Default", "RI-JK"]

        # Default: combo enabled at Default, AuxJK disabled, no RI-JK in preview
        assert dlg.combo_integral.isEnabled()
        assert dlg.combo_integral.currentData() == ""
        assert not dlg.combo_auxjk.isEnabled()
        assert "RI-JK" not in dlg.input_text()

        # Choose RI-JK without GPU -> AuxJK enabled, preview has RI-JK + AUXJK, no UseGPU, Save/Run enabled on ORCA 7
        dlg.combo_integral.setCurrentIndex(dlg.combo_integral.findData("RI-JK"))
        assert dlg.combo_auxjk.isEnabled()
        assert dlg.combo_auxjk.currentText() == "def2/JKsmall"
        assert not dlg.chk_use_gpu.isChecked()
        txt = dlg.input_text()
        assert _bang_words(txt).count("RI-JK") == 1
        assert txt.count('AUXJK "def2/JKsmall"') == 1
        assert "UseGPU" not in txt
        assert dlg.btn_save.isEnabled() and dlg.btn_run.isEnabled()

        # Switch to ORCA 6 with opt_freq + RI-JK -> error shown, Save/Run disabled
        dlg.combo_orca.setCurrentIndex(0)
        assert "ORCA 6 has no analytic frequencies with RI-JK; use ORCA 7 or RIJCOSX" in dlg.lbl_issues.text()
        assert not dlg.btn_save.isEnabled()
        assert not dlg.btn_run.isEnabled()

        # Switch task to single point on ORCA 6 -> RI-JK allowed again
        dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("sp"))
        assert dlg.btn_save.isEnabled() and dlg.btn_run.isEnabled()

        # Back to ORCA 7 + Default integral; checking GPU forces RI-JK & disables combo_integral, enables AuxJK
        dlg.combo_orca.setCurrentIndex(1)
        dlg.combo_integral.setCurrentIndex(dlg.combo_integral.findData(""))
        assert not dlg.combo_auxjk.isEnabled()
        dlg.chk_use_gpu.setChecked(True)
        assert dlg.combo_integral.currentData() == "RI-JK"
        assert not dlg.combo_integral.isEnabled()
        assert dlg.combo_integral.toolTip().strip() != ""
        assert dlg.combo_auxjk.isEnabled()
        gpu_txt = dlg.input_text()
        assert _bang_words(gpu_txt).count("RI-JK") == 1
        assert gpu_txt.count('AUXJK "def2/JKsmall"') == 1
        assert gpu_txt.count("UseGPU true") == 1

        # Unchecking GPU re-enables combo_integral and restores previous Default choice
        dlg.chk_use_gpu.setChecked(False)
        assert dlg.combo_integral.isEnabled()
        assert dlg.combo_integral.currentData() == ""
        assert not dlg.combo_auxjk.isEnabled()
        assert "RI-JK" not in dlg.input_text()

        # Choosing RI-JK first, then toggling GPU on/off keeps RI-JK
        dlg.combo_integral.setCurrentIndex(dlg.combo_integral.findData("RI-JK"))
        dlg.chk_use_gpu.setChecked(True)
        assert not dlg.combo_integral.isEnabled()
        dlg.chk_use_gpu.setChecked(False)
        assert dlg.combo_integral.isEnabled()
        assert dlg.combo_integral.currentData() == "RI-JK"
        assert dlg.combo_auxjk.isEnabled()

        # Read back CPU RI-JK input into dialog
        cpu_inp = tmp_path / "water_rijk.inp"
        cpu_inp.write_text(
            '! B3LYP def2-SVP RI-JK Opt Freq\n%basis AUXJK "def2/JK" end\n%pal nprocs 2 end\n%maxcore 2000\n' + _GEO,
            encoding="utf-8",
        )
        dlg.read_settings_from(cpu_inp)
        assert not dlg.chk_use_gpu.isChecked()
        assert dlg.combo_integral.isEnabled()
        assert dlg.combo_integral.currentData() == "RI-JK"
        assert dlg.combo_auxjk.isEnabled()
        assert dlg.combo_auxjk.currentText() == "def2/JK"
        assert _bang_words(dlg.input_text()).count("RI-JK") == 1
        assert dlg.input_text().count('AUXJK "def2/JK"') == 1

        # Chinese labels
        set_language("zh_CN")
        dlg_zh = JobSetupDialog(
            WATER,
            default_dir=tmp_path,
            default_stem="water",
            orca_installs=[i6, i7],
            default_orca=i7.id,
            last_orca=i7.id,
            initial_spec=JobSpec(task="opt_freq", method="B3LYP", basis="def2-SVP"),
        )
        qtbot.addWidget(dlg_zh)
        form_zh = dlg_zh.combo_scf.parentWidget().layout()
        row_int_zh, _ = form_zh.getWidgetPosition(dlg_zh.combo_integral)
        assert form_zh.itemAt(row_int_zh, QFormLayout.ItemRole.LabelRole).widget().text() == "积分近似："
        assert [dlg_zh.combo_integral.itemText(i) for i in range(dlg_zh.combo_integral.count())] == ["默认", "RI-JK"]
    finally:
        set_language("en")
