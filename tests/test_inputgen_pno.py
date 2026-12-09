"""DLPNO accuracy presets (LoosePNO, NormalPNO, TightPNO, NormalPNO/2026, TightPNO/2026):
builder, validate (incl. open shell and multiscale), read-back, and dialog.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFormLayout

from orcanvas.core.molecule import Molecule
from orcanvas.gui.dialogs.job_setup import JobSetupDialog
from orcanvas.gui.i18n import set_language, tr
from orcanvas.inputgen.builder import JobSpec, build_input, keyword_line, validate
from orcanvas.inputgen.catalog import PNO_2026_PRESETS, PNO_PRESETS
from orcanvas.inputgen.from_input import spec_from_input_text
from orcanvas.inputgen.templates import TEMPLATE_FIELDS
from orcanvas.runtime.orca_installs import OrcaInstall
from orcanvas.runtime.tools import ToolConfig

WATER = Molecule(
    ["O", "H", "H"],
    np.array([[0.0, 0.0, 0.1173], [0.0, 0.7572, -0.4692], [0.0, -0.7572, -0.4692]]),
)
OH_RADICAL = Molecule(
    ["O", "H"],
    np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 0.97]]),
)
_GEO = "* xyz 0 1\nO 0.0 0.0 0.1173\nH 0.0 0.7572 -0.4692\nH 0.0 -0.7572 -0.4692\n*\n"


def _bang_words(text: str) -> list[str]:
    words: list[str] = []
    for ln in text.splitlines():
        code = ln.split("#", 1)[0].strip()
        if code.startswith("!"):
            words.extend(code[1:].split())
    return words


# ----------------------------------------------------------------- catalog & templates
def test_pno_presets_catalog_and_not_in_template_fields():
    assert PNO_PRESETS == (
        "",
        "LoosePNO",
        "NormalPNO",
        "TightPNO",
        "NormalPNO/2026",
        "TightPNO/2026",
    )
    assert PNO_2026_PRESETS == ("NormalPNO/2026", "TightPNO/2026")
    assert JobSpec().pno_preset == ""
    assert "pno_preset" not in TEMPLATE_FIELDS


# ----------------------------------------------------------------- builder
def test_default_pno_preset_is_byte_identical():
    coord_block = (
        "* xyz 0 1\n"
        "  O       0.00000000     0.00000000     0.11730000\n"
        "  H       0.00000000     0.75720000    -0.46920000\n"
        "  H       0.00000000    -0.75720000    -0.46920000\n"
        "*\n"
    )
    for ver in ("6.1.1", "6", "7.0.0", "7", ""):
        spec = JobSpec(
            task="sp",
            method="DLPNO-CCSD(T)",
            basis="def2-SVP",
            dispersion="none",
            nprocs=2,
            maxcore_mb=2000,
            orca_version=ver,
        )
        assert spec.pno_preset == ""
        expected = "! DLPNO-CCSD(T) def2-SVP def2-SVP/C\n%pal nprocs 2 end\n%maxcore 2000\n" + coord_block
        assert build_input(spec, WATER) == expected


@pytest.mark.parametrize("preset", ["LoosePNO", "NormalPNO", "TightPNO"])
@pytest.mark.parametrize("ver", ["6.1.1", "6", "7.0.0", "7", ""])
@pytest.mark.parametrize("method", ["DLPNO-CCSD(T)", "DLPNO-MP2", "dlpno-ccsd(t1)"])
def test_builder_emits_standard_pno_presets_for_dlpno_on_all_versions(preset: str, ver: str, method: str):
    spec = JobSpec(task="sp", method=method, basis="def2-SVP", pno_preset=preset, orca_version=ver)
    words = _bang_words(build_input(spec, WATER))
    assert words.count(preset) == 1


@pytest.mark.parametrize("preset", ["NormalPNO/2026", "TightPNO/2026"])
@pytest.mark.parametrize("ver", ["7.0.0", "7", ""])
def test_builder_emits_pno2026_only_for_orca7(preset: str, ver: str):
    spec = JobSpec(task="sp", method="DLPNO-CCSD(T)", basis="def2-SVP", pno_preset=preset, orca_version=ver)
    words = _bang_words(build_input(spec, WATER))
    assert words.count(preset) == 1

    spec6 = JobSpec(task="sp", method="DLPNO-CCSD(T)", basis="def2-SVP", pno_preset=preset, orca_version="6.1.1")
    txt6 = build_input(spec6, WATER)
    assert preset not in txt6
    assert keyword_line(spec6) == keyword_line(
        JobSpec(task="sp", method="DLPNO-CCSD(T)", basis="def2-SVP", orca_version="6.1.1")
    )


@pytest.mark.parametrize("method", ["B3LYP", "RI-MP2", "HF", "r2SCAN-3c", "XTB"])
@pytest.mark.parametrize("preset", ["LoosePNO", "TightPNO", "NormalPNO/2026", "TightPNO/2026"])
def test_builder_omits_pno_preset_for_non_dlpno_methods(method: str, preset: str):
    base = JobSpec(task="sp", method=method, basis="def2-SVP", orca_version="7.0.0")
    with_pno = JobSpec(task="sp", method=method, basis="def2-SVP", pno_preset=preset, orca_version="7.0.0")
    assert build_input(with_pno, WATER) == build_input(base, WATER)


# ----------------------------------------------------------------- validate
@pytest.mark.parametrize("preset", ["NormalPNO/2026", "TightPNO/2026"])
def test_validate_pno2026_on_orca7_closed_shell_is_info(preset: str):
    spec = JobSpec(
        task="sp",
        method="DLPNO-CCSD(T)",
        basis="def2-SVP",
        pno_preset=preset,
        multiplicity=1,
        orca_version="7.0.0",
    )
    issues = validate(spec, WATER)
    assert not any(i.level in ("error", "warning") for i in issues), issues
    infos = [i for i in issues if i.level == "info" and i.code == "pno2026_note"]
    assert len(infos) == 1
    for lang in ("en", "zh_CN"):
        set_language(lang)
        msg = tr("iss." + infos[0].code, **infos[0].params)
        assert "2–4" in msg


@pytest.mark.parametrize("preset", ["NormalPNO/2026", "TightPNO/2026"])
def test_validate_pno2026_on_orca6_is_error_without_duplicate_syntax_warning(preset: str):
    spec = JobSpec(
        task="sp",
        method="DLPNO-CCSD(T)",
        basis="def2-SVP",
        pno_preset=preset,
        multiplicity=1,
        orca_version="6.1.1",
    )
    issues = validate(spec, WATER)
    errs = [i for i in issues if i.level == "error" and i.code == "pno2026_needs_orca7"]
    assert len(errs) == 1
    assert not any(i.code == "orca7_syntax_on_orca6" for i in issues)
    for lang in ("en", "zh_CN"):
        set_language(lang)
        msg = tr("iss." + errs[0].code, **errs[0].params)
        assert "ORCA 7" in msg


@pytest.mark.parametrize("preset", ["NormalPNO/2026", "TightPNO/2026"])
def test_validate_pno2026_open_shell_blocked_with_reason(preset: str):
    spec = JobSpec(
        task="sp",
        method="DLPNO-CCSD(T)",
        basis="def2-SVP",
        pno_preset=preset,
        multiplicity=2,
        orca_version="7.0.0",
    )
    issues = validate(spec, OH_RADICAL)
    errs = [i for i in issues if i.level == "error" and i.code == "pno2026_closed_shell_only"]
    assert len(errs) == 1
    set_language("en")
    msg_en = tr("iss." + errs[0].code, **errs[0].params).lower()
    assert "closed-shell" in msg_en and "manual" in msg_en and "hung" in msg_en
    set_language("zh_CN")
    msg_zh = tr("iss." + errs[0].code, **errs[0].params)
    assert "闭壳层" in msg_zh and "手册" in msg_zh and "卡死" in msg_zh
    set_language("en")


@pytest.mark.parametrize("preset", ["NormalPNO/2026", "TightPNO/2026"])
def test_validate_pno2026_multiscale_open_shell_total_blocked(preset: str):
    spec = JobSpec(
        task="sp",
        method="DLPNO-CCSD(T)",
        basis="def2-SVP",
        pno_preset=preset,
        multiplicity=1,
        multiscale="qm2",
        qm_atoms=[0, 1],
        mult_total=2,
        orca_version="7.0.0",
    )
    issues = validate(spec, WATER)
    assert any(i.level == "error" and i.code == "pno2026_closed_shell_only" for i in issues)


def test_validate_pno2026_orca6_and_open_shell_reports_both_errors():
    spec = JobSpec(
        task="sp",
        method="DLPNO-CCSD(T)",
        basis="def2-SVP",
        pno_preset="NormalPNO/2026",
        multiplicity=2,
        orca_version="6.1.1",
    )
    issues = validate(spec, OH_RADICAL)
    err_codes = {i.code for i in issues if i.level == "error"}
    assert {"pno2026_needs_orca7", "pno2026_closed_shell_only"} <= err_codes


@pytest.mark.parametrize("preset", ["LoosePNO", "NormalPNO", "TightPNO"])
@pytest.mark.parametrize("ver", ["6.1.1", "7.0.0"])
def test_validate_standard_pno_presets_ok_on_open_shell_and_both_versions(preset: str, ver: str):
    spec = JobSpec(
        task="sp",
        method="DLPNO-CCSD(T)",
        basis="def2-SVP",
        pno_preset=preset,
        multiplicity=2,
        orca_version=ver,
    )
    issues = validate(spec, OH_RADICAL)
    assert not any(i.level == "error" for i in issues), issues
    assert not any(i.code == "pno2026_note" for i in issues)


def test_validate_invalid_pno_preset():
    spec = JobSpec(
        task="sp",
        method="DLPNO-CCSD(T)",
        basis="def2-SVP",
        pno_preset="UltraPNO/2026",
        orca_version="7.0.0",
    )
    issues = validate(spec, WATER)
    assert any(i.level == "error" and i.code == "bad_pno_preset" for i in issues)


# ----------------------------------------------------------------- read-back
@pytest.mark.parametrize(
    "token, expected",
    [
        ("LoosePNO", "LoosePNO"),
        ("loosepno", "LoosePNO"),
        ("NormalPNO", "NormalPNO"),
        ("NORMALPNO", "NormalPNO"),
        ("TightPNO", "TightPNO"),
        ("tightpno", "TightPNO"),
        ("NormalPNO/2026", "NormalPNO/2026"),
        ("normalpno/2026", "NormalPNO/2026"),
        ("TightPNO/2026", "TightPNO/2026"),
        ("TIGHTPNO/2026", "TightPNO/2026"),
    ],
)
def test_read_back_five_pno_presets_removed_from_extra(token: str, expected: str):
    inp = f"! DLPNO-CCSD(T) def2-SVP def2-SVP/C {token}\n%pal nprocs 2 end\n%maxcore 2000\n{_GEO}"
    rb = spec_from_input_text(inp)
    assert rb.spec.method == "DLPNO-CCSD(T)"
    assert rb.spec.pno_preset == expected
    assert rb.spec.extra_keywords == ""
    rebuilt = build_input(rb.spec, WATER)
    assert _bang_words(rebuilt).count(expected) == 1


def test_read_back_pno_before_custom_dlpno_method():
    inp = f"! TightPNO DLPNO-MP2 def2-TZVP def2-TZVP/C\n%pal nprocs 2 end\n%maxcore 2000\n{_GEO}"
    rb = spec_from_input_text(inp)
    assert rb.spec.method == "DLPNO-MP2"
    assert rb.spec.pno_preset == "TightPNO"
    assert "TightPNO" not in rb.spec.extra_keywords
    assert _bang_words(build_input(rb.spec, WATER)).count("TightPNO") == 1


def test_read_back_unknown_pno_word_or_non_dlpno_method_stays_in_extra():
    inp_other = f"! DLPNO-CCSD(T) def2-SVP def2-SVP/C VeryTightPNO\n%pal nprocs 2 end\n%maxcore 2000\n{_GEO}"
    rb_other = spec_from_input_text(inp_other)
    assert rb_other.spec.pno_preset == ""
    assert "VeryTightPNO" in rb_other.spec.extra_keywords.split()

    inp_dft = f"! B3LYP def2-SVP TightPNO/2026\n%pal nprocs 2 end\n%maxcore 2000\n{_GEO}"
    rb_dft = spec_from_input_text(inp_dft)
    assert rb_dft.spec.pno_preset == ""
    assert "TightPNO/2026" in rb_dft.spec.extra_keywords.split()
    assert _bang_words(build_input(rb_dft.spec, WATER)).count("TightPNO/2026") == 1


# ----------------------------------------------------------------- dialog
def _pno_item_enabled(dlg: JobSetupDialog, preset: str) -> bool:
    idx = dlg.combo_pno_preset.findData(preset)
    assert idx >= 0
    return bool(dlg.combo_pno_preset.model().item(idx).isEnabled())


def _pno_item_tooltip(dlg: JobSetupDialog, preset: str) -> str:
    idx = dlg.combo_pno_preset.findData(preset)
    assert idx >= 0
    return str(dlg.combo_pno_preset.itemData(idx, Qt.ItemDataRole.ToolTipRole) or "")


def test_dialog_pno_visibility_enablement_open_shell_and_labels(qtbot, tmp_path: Path):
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
            initial_spec=JobSpec(task="sp", method="B3LYP", basis="def2-SVP"),
        )
        qtbot.addWidget(dlg)

        # Hidden & disabled for non-DLPNO methods
        assert dlg.combo_pno_preset.isHidden()
        assert dlg.lbl_pno_preset.isHidden()
        assert not dlg.combo_pno_preset.isEnabled()
        assert dlg.spec().pno_preset == ""

        # Switch to DLPNO-CCSD(T) -> visible & enabled, right under Method
        dlg.combo_method.setCurrentText("DLPNO-CCSD(T)")
        assert not dlg.combo_pno_preset.isHidden()
        assert not dlg.lbl_pno_preset.isHidden()
        assert dlg.combo_pno_preset.isEnabled()

        form = dlg.combo_method.parentWidget().layout()
        assert isinstance(form, QFormLayout)
        row_method, _ = form.getWidgetPosition(dlg.combo_method)
        row_pno, _ = form.getWidgetPosition(dlg.combo_pno_preset)
        assert row_pno == row_method + 1
        assert form.itemAt(row_pno, QFormLayout.ItemRole.LabelRole).widget().text() == "DLPNO accuracy:"
        assert [dlg.combo_pno_preset.itemText(i) for i in range(dlg.combo_pno_preset.count())] == [
            "Default (NormalPNO)",
            "LoosePNO",
            "NormalPNO",
            "TightPNO",
            "NormalPNO/2026",
            "TightPNO/2026",
        ]

        # On ORCA 7 singlet: all items enabled, tooltip empty
        for p in ("LoosePNO", "NormalPNO", "TightPNO", "NormalPNO/2026", "TightPNO/2026"):
            assert _pno_item_enabled(dlg, p)
        assert dlg.combo_pno_preset.toolTip() == ""

        # Pick NormalPNO/2026 -> preview updated, 2-4x info shown, Save/Run enabled
        dlg.combo_pno_preset.setCurrentIndex(dlg.combo_pno_preset.findData("NormalPNO/2026"))
        assert dlg.spec().pno_preset == "NormalPNO/2026"
        assert _bang_words(dlg.input_text()).count("NormalPNO/2026") == 1
        assert "2–4" in dlg.lbl_issues.text()
        assert dlg.btn_save.isEnabled() and dlg.btn_run.isEnabled()

        # Switch to ORCA 6 -> /2026 items disabled with tooltip, selection resets to default, keyword gone
        dlg.combo_orca.setCurrentIndex(0)
        assert dlg.combo_pno_preset.currentIndex() == 0
        assert dlg.spec().pno_preset == ""
        assert "NormalPNO/2026" not in dlg.input_text()
        for p in ("NormalPNO/2026", "TightPNO/2026"):
            assert not _pno_item_enabled(dlg, p)
            assert "ORCA 7" in _pno_item_tooltip(dlg, p)
        assert "ORCA 7" in dlg.combo_pno_preset.toolTip()
        # Standard presets still enabled on ORCA 6
        for p in ("LoosePNO", "NormalPNO", "TightPNO"):
            assert _pno_item_enabled(dlg, p)
        dlg.combo_pno_preset.setCurrentIndex(dlg.combo_pno_preset.findData("TightPNO"))
        assert _bang_words(dlg.input_text()).count("TightPNO") == 1
        assert dlg.btn_save.isEnabled() and dlg.btn_run.isEnabled()

        # Back to ORCA 7 -> /2026 items re-enabled and tooltips cleared
        dlg.combo_orca.setCurrentIndex(1)
        for p in ("NormalPNO/2026", "TightPNO/2026"):
            assert _pno_item_enabled(dlg, p)
            assert _pno_item_tooltip(dlg, p) == ""
        assert dlg.combo_pno_preset.toolTip() == ""

        # Select TightPNO/2026, then change multiplicity to 2 -> /2026 disabled + tooltip + reset
        dlg.combo_pno_preset.setCurrentIndex(dlg.combo_pno_preset.findData("TightPNO/2026"))
        assert _bang_words(dlg.input_text()).count("TightPNO/2026") == 1
        dlg.spin_mult.setValue(2)
        assert dlg.combo_pno_preset.currentIndex() == 0
        assert dlg.spec().pno_preset == ""
        assert "TightPNO/2026" not in dlg.input_text()
        for p in ("NormalPNO/2026", "TightPNO/2026"):
            assert not _pno_item_enabled(dlg, p)
            tip = _pno_item_tooltip(dlg, p).lower()
            assert "closed-shell" in tip and "hung" in tip
        assert "closed-shell" in dlg.combo_pno_preset.toolTip().lower()
        assert _pno_item_enabled(dlg, "TightPNO")

        # Back to singlet, select TightPNO/2026, then multiscale mult_total=2 -> /2026 disabled + reset
        dlg.spin_mult.setValue(1)
        dlg.combo_pno_preset.setCurrentIndex(dlg.combo_pno_preset.findData("TightPNO/2026"))
        assert dlg.spec().pno_preset == "TightPNO/2026"
        dlg.combo_ms.setCurrentIndex(dlg.combo_ms.findData("qm2"))
        dlg.chk_total.setChecked(True)
        dlg.spin_mult_total.setValue(2)
        assert dlg.combo_pno_preset.currentIndex() == 0
        assert not _pno_item_enabled(dlg, "TightPNO/2026")
        assert "closed-shell" in dlg.combo_pno_preset.toolTip().lower()

        # Turn off multiscale and test custom DLPNO-MP2 + non-DLPNO RI-MP2
        dlg.combo_ms.setCurrentIndex(dlg.combo_ms.findData(""))
        dlg.combo_method.setCurrentText("DLPNO-MP2")
        assert not dlg.combo_pno_preset.isHidden() and dlg.combo_pno_preset.isEnabled()
        dlg.combo_method.setCurrentText("RI-MP2")
        assert dlg.combo_pno_preset.isHidden() and not dlg.combo_pno_preset.isEnabled()
        assert dlg.spec().pno_preset == ""

        # Read back an .inp with TightPNO/2026 into the dialog
        inp_file = tmp_path / "dlpno2026.inp"
        inp_file.write_text(
            "! DLPNO-CCSD(T) def2-SVP def2-SVP/C TightPNO/2026\n%pal nprocs 2 end\n%maxcore 2000\n" + _GEO,
            encoding="utf-8",
        )
        dlg.read_settings_from(inp_file)
        assert not dlg.combo_pno_preset.isHidden()
        assert dlg.spec().pno_preset == "TightPNO/2026"
        assert dlg.edit_extra.text().strip() == ""
        assert _bang_words(dlg.input_text()).count("TightPNO/2026") == 1

        # Chinese labels
        set_language("zh_CN")
        dlg_zh = JobSetupDialog(
            WATER,
            default_dir=tmp_path,
            default_stem="water",
            orca_installs=[i6, i7],
            default_orca=i6.id,
            last_orca=i6.id,
            initial_spec=JobSpec(task="sp", method="DLPNO-CCSD(T)", basis="def2-SVP"),
        )
        qtbot.addWidget(dlg_zh)
        assert dlg_zh.lbl_pno_preset.text() == "DLPNO 精度："
        assert dlg_zh.combo_pno_preset.itemText(0) == "默认（NormalPNO）"
        assert not _pno_item_enabled(dlg_zh, "NormalPNO/2026")
        assert "ORCA 7" in _pno_item_tooltip(dlg_zh, "NormalPNO/2026")
    finally:
        set_language("en")
