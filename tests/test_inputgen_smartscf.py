"""ORCA 7 SmartSCF / SmartSCF(AH) solver: builder, validate, read-back, dialog, and output reading."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtWidgets import QFormLayout

from orcanvas.core.molecule import Molecule
from orcanvas.gui.dialogs.job_setup import JobSetupDialog
from orcanvas.gui.i18n import set_language, tr
from orcanvas.inputgen.builder import JobSpec, build_input, keyword_line, validate
from orcanvas.inputgen.catalog import SCF_SOLVERS
from orcanvas.inputgen.from_input import spec_from_input_text
from orcanvas.inputgen.templates import TEMPLATE_FIELDS
from orcanvas.io.orca_out import parse_orca_output
from orcanvas.io.registry import load_file
from orcanvas.runtime.orca_installs import OrcaInstall
from orcanvas.runtime.tools import ToolConfig

SMARTSCF_OUT = Path(__file__).parent / "data" / "orca700" / "methods" / "water_smartscf.out"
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


# ----------------------------------------------------------------- catalog & templates
def test_scf_solvers_catalog_and_not_in_template_fields():
    assert SCF_SOLVERS == ("", "SmartSCF", "SmartSCF(AH)")
    assert JobSpec().scf_solver == ""
    assert "scf_solver" not in TEMPLATE_FIELDS


# ----------------------------------------------------------------- builder
def test_default_scf_solver_is_byte_identical():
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
            method="B3LYP",
            basis="def2-SVP",
            dispersion="none",
            nprocs=2,
            maxcore_mb=2000,
            orca_version=ver,
        )
        assert spec.scf_solver == ""
        expected = "! B3LYP def2-SVP\n%pal nprocs 2 end\n%maxcore 2000\n" + coord_block
        assert build_input(spec, WATER) == expected


@pytest.mark.parametrize("solver", ["SmartSCF", "SmartSCF(AH)"])
@pytest.mark.parametrize("ver", ["7.0.0", "7", ""])
def test_builder_emits_smartscf_only_for_orca7(solver: str, ver: str):
    spec = JobSpec(task="sp", method="B3LYP", basis="def2-SVP", scf_solver=solver, orca_version=ver)
    words = _bang_words(build_input(spec, WATER))
    assert words.count(solver) == 1

    spec6 = JobSpec(task="sp", method="B3LYP", basis="def2-SVP", scf_solver=solver, orca_version="6.1.1")
    txt6 = build_input(spec6, WATER)
    assert "SmartSCF" not in txt6
    assert keyword_line(spec6) == keyword_line(
        JobSpec(task="sp", method="B3LYP", basis="def2-SVP", orca_version="6.1.1")
    )


# ----------------------------------------------------------------- validate
@pytest.mark.parametrize("solver", ["SmartSCF", "SmartSCF(AH)"])
def test_validate_smartscf_on_orca7_is_info_not_warning(solver: str):
    spec = JobSpec(task="sp", method="B3LYP", basis="def2-SVP", scf_solver=solver, orca_version="7.0.0")
    issues = validate(spec, WATER)
    assert not any(i.level in ("error", "warning") for i in issues), issues
    infos = [i for i in issues if i.level == "info" and i.code == "smartscf_note"]
    assert len(infos) == 1
    for lang in ("en", "zh_CN"):
        set_language(lang)
        msg = tr("iss." + infos[0].code, **infos[0].params)
        assert "SmartSCF" in msg and len(msg.strip()) > 20


@pytest.mark.parametrize("solver", ["SmartSCF", "SmartSCF(AH)"])
def test_validate_smartscf_on_orca6_is_error_without_duplicate_syntax_warning(solver: str):
    spec = JobSpec(task="sp", method="B3LYP", basis="def2-SVP", scf_solver=solver, orca_version="6.1.1")
    issues = validate(spec, WATER)
    errs = [i for i in issues if i.level == "error" and i.code == "smartscf_needs_orca7"]
    assert len(errs) == 1
    assert not any(i.code == "orca7_syntax_on_orca6" for i in issues)
    for lang in ("en", "zh_CN"):
        set_language(lang)
        msg = tr("iss." + errs[0].code, **errs[0].params)
        assert "ORCA 7" in msg


def test_validate_default_and_invalid_scf_solver():
    assert not any(
        i.code in ("smartscf_note", "smartscf_needs_orca7", "bad_scf_solver")
        for i in validate(JobSpec(task="sp", method="B3LYP", basis="def2-SVP", orca_version="7.0.0"), WATER)
    )
    bad = validate(
        JobSpec(task="sp", method="B3LYP", basis="def2-SVP", scf_solver="BogusSolver", orca_version="7.0.0"),
        WATER,
    )
    assert any(i.level == "error" and i.code == "bad_scf_solver" for i in bad)


# ----------------------------------------------------------------- read-back
@pytest.mark.parametrize(
    "token, expected",
    [
        ("SmartSCF", "SmartSCF"),
        ("smartscf", "SmartSCF"),
        ("SMARTSCF", "SmartSCF"),
        ("SmartSCF(AH)", "SmartSCF(AH)"),
        ("smartscf(ah)", "SmartSCF(AH)"),
        ("SMARTSCF(Ah)", "SmartSCF(AH)"),
    ],
)
def test_read_back_smartscf_any_case_removed_from_extra(token: str, expected: str):
    inp = f"! B3LYP def2-SVP {token}\n%pal nprocs 2 end\n%maxcore 2000\n{_GEO}"
    rb = spec_from_input_text(inp)
    assert rb.spec.scf_solver == expected
    assert rb.spec.extra_keywords == ""
    rebuilt = build_input(rb.spec, WATER)
    assert _bang_words(rebuilt).count(expected) == 1


@pytest.mark.parametrize(
    "token",
    ["SmartSCF(BFGS)", "SmartSCF(DIIS)", "SmartSCF(NR)", "NoSmartSCF", "LeanSCFStart", "Lean2AH"],
)
def test_read_back_other_smartscf_variants_stay_in_extra_keywords(token: str):
    inp = f"! B3LYP def2-SVP {token}\n%pal nprocs 2 end\n%maxcore 2000\n{_GEO}"
    rb = spec_from_input_text(inp)
    assert rb.spec.scf_solver == ""
    assert token in rb.spec.extra_keywords.split()
    rebuilt = build_input(rb.spec, WATER)
    assert _bang_words(rebuilt).count(token) == 1


# ----------------------------------------------------------------- dialog
def test_dialog_scf_solver_position_enable_reset_and_labels(qtbot, tmp_path: Path):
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

        # Right under "SCF convergence" in the Advanced group
        form = dlg.combo_scf.parentWidget().layout()
        assert isinstance(form, QFormLayout)
        row_scf, _ = form.getWidgetPosition(dlg.combo_scf)
        row_solver, _ = form.getWidgetPosition(dlg.combo_scf_solver)
        assert row_solver == row_scf + 1
        assert form.itemAt(row_solver, QFormLayout.ItemRole.LabelRole).widget().text() == "SCF solver:"
        assert [dlg.combo_scf_solver.itemText(i) for i in range(dlg.combo_scf_solver.count())] == [
            "Default (LeanSCF)",
            "SmartSCF",
            "SmartSCF(AH)",
        ]

        # Enabled on ORCA 7, default selected
        assert dlg.combo_scf_solver.isEnabled()
        assert dlg.combo_scf_solver.toolTip() == ""
        assert dlg.spec().scf_solver == ""
        assert "SmartSCF" not in dlg.input_text()

        # Select SmartSCF(AH) -> preview updates, info line shown, Save/Run remain enabled
        dlg.combo_scf_solver.setCurrentIndex(dlg.combo_scf_solver.findData("SmartSCF(AH)"))
        assert dlg.spec().scf_solver == "SmartSCF(AH)"
        assert _bang_words(dlg.input_text()).count("SmartSCF(AH)") == 1
        assert "SmartSCF" in dlg.lbl_issues.text()
        assert dlg.btn_save.isEnabled()
        assert dlg.btn_run.isEnabled()

        # Switch target to ORCA 6 -> disabled, tooltip explains why, resets to default, keyword gone
        dlg.combo_orca.setCurrentIndex(0)
        assert not dlg.combo_scf_solver.isEnabled()
        assert dlg.combo_scf_solver.currentIndex() == 0
        assert dlg.spec().scf_solver == ""
        assert "ORCA 7" in dlg.combo_scf_solver.toolTip()
        assert "SmartSCF" not in dlg.input_text()

        # Switch back to ORCA 7 -> re-enabled, tooltip cleared, still at default
        dlg.combo_orca.setCurrentIndex(1)
        assert dlg.combo_scf_solver.isEnabled()
        assert dlg.combo_scf_solver.toolTip() == ""
        assert dlg.combo_scf_solver.currentIndex() == 0

        # Reading an .inp with SmartSCF updates the combo
        inp_file = tmp_path / "smart.inp"
        inp_file.write_text("! B3LYP def2-SVP SmartSCF\n%pal nprocs 2 end\n%maxcore 2000\n" + _GEO, encoding="utf-8")
        dlg.read_settings_from(inp_file)
        assert dlg.spec().scf_solver == "SmartSCF"
        assert _bang_words(dlg.input_text()).count("SmartSCF") == 1

        # Chinese labels
        set_language("zh_CN")
        dlg_zh = JobSetupDialog(
            WATER,
            default_dir=tmp_path,
            default_stem="water",
            orca_installs=[i6, i7],
            default_orca=i6.id,
            last_orca=i6.id,
            initial_spec=JobSpec(task="sp", method="B3LYP", basis="def2-SVP"),
        )
        qtbot.addWidget(dlg_zh)
        form_zh = dlg_zh.combo_scf.parentWidget().layout()
        row_solver_zh, _ = form_zh.getWidgetPosition(dlg_zh.combo_scf_solver)
        assert form_zh.itemAt(row_solver_zh, QFormLayout.ItemRole.LabelRole).widget().text() == "SCF 求解器："
        assert dlg_zh.combo_scf_solver.itemText(0) == "默认（LeanSCF）"
        assert not dlg_zh.combo_scf_solver.isEnabled()
        assert "ORCA 7" in dlg_zh.combo_scf_solver.toolTip()
    finally:
        set_language("en")


# ----------------------------------------------------------------- output reading
def test_output_read_smartscf_converged():
    raw = SMARTSCF_OUT.read_text(encoding="utf-8")
    assert "SMARTSCF CONVERGED AFTER" in raw
    assert "MACROITERATIONS" in raw
    assert SMARTSCF_OUT.stat().st_size < 1_000_000

    res = parse_orca_output(SMARTSCF_OUT)
    assert res.version == "7.0.0"
    assert res.terminated_normally is True
    assert res.errors == []
    assert res.final_energy == pytest.approx(-76.321089344196, abs=1e-12)
    assert res.charge == 0 and res.multiplicity == 1
    assert res.integral_approx == "RIJCOSX"
    assert res.uses_gpu is False
    assert res.orbitals is not None
    assert res.mulliken_charges is not None
    assert res.loewdin_charges is not None
    assert res.dipole_debye == pytest.approx(1.981593700, abs=1e-6)
    assert res.keywords == ["! B3LYP def2-SVP SmartSCF"]
    assert len(res.geometries) == 1 and res.geometries[0].symbols == ["O", "H", "H"]

    doc = load_file(SMARTSCF_OUT)
    assert doc.kind == "orca_out"
    assert not any(n.code in ("not_terminated", "orca_version_untested") for n in doc.notes)


def test_output_read_smartscf_not_converged_flagged(tmp_path: Path):
    fail = tmp_path / "smartscf_fail.out"
    fail.write_text(
        "Program Version 7.0.0  -  RELEASE   -\n"
        "*   SMARTSCF NOT CONVERGED AFTER 125 MACROITERATIONS   *\n"
        "ORCA finished by error termination in SCF\n",
        encoding="utf-8",
    )
    res = parse_orca_output(fail)
    assert res.terminated_normally is False
    assert any(e.code == "scf_not_converged" for e in res.errors)
