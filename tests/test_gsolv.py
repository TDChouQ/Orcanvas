"""ORCA 7 GSOLV solvation free energy (MOIST):
builder, validate, read-back, output parsing, Info panel, and Calculation Setup dialog tests.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from orcanvas.core.molecule import Molecule
from orcanvas.gui.dialogs.job_setup import JobSetupDialog
from orcanvas.gui.i18n import TRANSLATIONS, set_language, tr
from orcanvas.gui.panels.info import InfoPanel
from orcanvas.inputgen.builder import JobSpec, build_input, keyword_line, validate
from orcanvas.inputgen.from_input import spec_from_input_text
from orcanvas.inputgen.templates import TEMPLATE_FIELDS
from orcanvas.io.orca_out import parse_orca_output
from orcanvas.io.orca_types import OrcaResult
from orcanvas.io.registry import Document, load_file
from orcanvas.runtime.orca_installs import OrcaInstall
from orcanvas.runtime.tools import ToolConfig

DATA7 = Path(__file__).parent / "data" / "orca700"
WATER_GSOLV_OUT = DATA7 / "methods" / "water_gsolv.out"

WATER = Molecule(
    ["O", "H", "H"],
    np.array([[0.0, 0.0, 0.1173], [0.0, 0.7572, -0.4692], [0.0, -0.7572, -0.4692]]),
)
_WATER_GEO = "* xyz 0 1\nO 0.0 0.0 0.1173\nH 0.0 0.7572 -0.4692\nH 0.0 -0.7572 -0.4692\n*\n"


def _bang_words(text: str) -> list[str]:
    words: list[str] = []
    for ln in text.splitlines():
        code = ln.split("#", 1)[0].strip()
        if code.startswith("!"):
            words.extend(code[1:].split())
    return words


# ----------------------------------------------------------------- defaults & templates
def test_gsolv_default_and_not_in_template_fields():
    spec = JobSpec()
    assert spec.gsolv is False
    assert "gsolv" not in TEMPLATE_FIELDS


# ----------------------------------------------------------------- builder
@pytest.mark.parametrize("task, extra_words", [("sp", []), ("opt", ["Opt"]), ("opt_freq", ["Opt", "Freq"])])
def test_builder_gsolv_orca7_cpcm(task: str, extra_words: list[str]):
    spec = JobSpec(
        task=task,
        method="B3LYP",
        basis="def2-SVP",
        dispersion="none",
        solvation="CPCM",
        solvent="water",
        gsolv=True,
        nprocs=2,
        maxcore_mb=2000,
        orca_version="7.0.0",
    )
    text = build_input(spec, WATER)
    words = _bang_words(text)
    assert words == ["B3LYP", "def2-SVP", "CPCM(water)", "GSOLV", *extra_words]


def test_builder_gsolv_unchanged_when_inactive():
    base_kw = keyword_line(
        JobSpec(task="sp", method="B3LYP", basis="def2-SVP", solvation="CPCM", solvent="water", orca_version="7.0.0")
    )
    assert "GSOLV" not in base_kw

    # Target ORCA 6 -> GSOLV omitted, identical to gsolv=False
    spec6_on = JobSpec(
        task="sp", method="B3LYP", basis="def2-SVP", solvation="CPCM", solvent="water", gsolv=True, orca_version="6.1.1"
    )
    spec6_off = JobSpec(
        task="sp", method="B3LYP", basis="def2-SVP", solvation="CPCM", solvent="water", gsolv=False, orca_version="6.1.1"
    )
    assert build_input(spec6_on, WATER) == build_input(spec6_off, WATER)
    assert "GSOLV" not in build_input(spec6_on, WATER)

    # SMD or none -> GSOLV omitted, identical to gsolv=False
    for solv in ("none", "SMD"):
        on = JobSpec(task="sp", method="B3LYP", basis="def2-SVP", solvation=solv, solvent="water", gsolv=True, orca_version="7.0.0")
        off = JobSpec(task="sp", method="B3LYP", basis="def2-SVP", solvation=solv, solvent="water", gsolv=False, orca_version="7.0.0")
        assert build_input(on, WATER) == build_input(off, WATER)
        assert "GSOLV" not in build_input(on, WATER)


# ----------------------------------------------------------------- validate
@pytest.mark.parametrize("task", ["sp", "opt"])
def test_validate_gsolv_valid_sp_and_opt(task: str):
    spec = JobSpec(
        task=task,
        method="B3LYP",
        basis="def2-SVP",
        solvation="CPCM",
        solvent="water",
        gsolv=True,
        orca_version="7.0.0",
    )
    issues = validate(spec, WATER)
    assert not any(i.level in ("error", "warning") for i in issues), issues
    assert not any(i.code == "gsolv_opt_freq_numfreq" for i in issues)


def test_validate_gsolv_opt_freq_emits_numfreq_info():
    spec = JobSpec(
        task="opt_freq",
        method="B3LYP",
        basis="def2-SVP",
        solvation="CPCM",
        solvent="water",
        gsolv=True,
        orca_version="7.0.0",
    )
    issues = validate(spec, WATER)
    assert not any(i.level in ("error", "warning") for i in issues), issues
    infos = [i for i in issues if i.level == "info" and i.code == "gsolv_opt_freq_numfreq"]
    assert len(infos) == 1
    try:
        set_language("en")
        msg_en = tr("iss." + infos[0].code, **infos[0].params).lower()
        assert "numerical" in msg_en and "slower" in msg_en
        set_language("zh_CN")
        msg_zh = tr("iss." + infos[0].code, **infos[0].params)
        assert "数值频率" in msg_zh
    finally:
        set_language("en")


def test_validate_gsolv_orca6_error_without_duplicate_syntax_warning():
    spec = JobSpec(
        task="sp",
        method="B3LYP",
        basis="def2-SVP",
        solvation="CPCM",
        solvent="water",
        gsolv=True,
        orca_version="6.1.1",
    )
    issues = validate(spec, WATER)
    assert any(i.level == "error" and i.code == "gsolv_needs_orca7" for i in issues)
    assert not any(i.code == "orca7_syntax_on_orca6" for i in issues)


def test_validate_gsolv_smd_quotes_orca_error():
    spec = JobSpec(
        task="sp",
        method="B3LYP",
        basis="def2-SVP",
        solvation="SMD",
        solvent="water",
        gsolv=True,
        orca_version="7.0.0",
    )
    issues = validate(spec, WATER)
    errs = [i for i in issues if i.level == "error" and i.code == "gsolv_no_smd"]
    assert len(errs) == 1
    try:
        for lang in ("en", "zh_CN"):
            set_language(lang)
            msg = tr("iss." + errs[0].code, **errs[0].params)
            assert "Error (ORCA/MOIST): SMD is not available with moist" in msg
    finally:
        set_language("en")


def test_validate_gsolv_no_solvation_or_empty_solvent():
    spec_none = JobSpec(task="sp", method="B3LYP", basis="def2-SVP", solvation="none", gsolv=True, orca_version="7.0.0")
    assert any(i.level == "error" and i.code == "gsolv_needs_cpcm" for i in validate(spec_none, WATER))

    spec_blank = JobSpec(
        task="sp", method="B3LYP", basis="def2-SVP", solvation="CPCM", solvent="   ", gsolv=True, orca_version="7.0.0"
    )
    assert any(i.level == "error" and i.code == "gsolv_needs_cpcm" for i in validate(spec_blank, WATER))


def test_validate_gsolv_user_cpcm_block():
    spec = JobSpec(
        task="sp",
        method="B3LYP",
        basis="def2-SVP",
        solvation="CPCM",
        solvent="water",
        gsolv=True,
        extra_blocks="%cpcm\n  epsilon 80.4\nend",
        orca_version="7.0.0",
    )
    issues = validate(spec, WATER)
    assert any(i.level == "error" and i.code == "gsolv_no_cpcm_block" for i in issues)


def test_validate_gsolv_freq_without_opt_and_tddft():
    spec_freq = JobSpec(
        task="freq", method="B3LYP", basis="def2-SVP", solvation="CPCM", solvent="water", gsolv=True, orca_version="7.0.0"
    )
    assert any(i.level == "error" and i.code == "gsolv_freq_needs_opt" for i in validate(spec_freq, WATER))

    spec_td = JobSpec(
        task="tddft", method="B3LYP", basis="def2-SVP", solvation="CPCM", solvent="water", gsolv=True, orca_version="7.0.0"
    )
    assert any(i.level == "error" and i.code == "gsolv_no_tddft" for i in validate(spec_td, WATER))


@pytest.mark.parametrize("task", ["optts_freq", "scan", "nmr", "goat", "irc", "neb_ts", "neb_ci", "dhs_ts", "md"])
def test_validate_gsolv_other_unsupported_tasks(task: str):
    spec = JobSpec(
        task=task,
        method="B3LYP",
        basis="def2-SVP",
        solvation="CPCM",
        solvent="water",
        gsolv=True,
        orca_version="7.0.0",
    )
    issues = validate(spec, WATER)
    assert any(i.level == "error" and i.code == "gsolv_unsupported_task" for i in issues), (task, issues)


@pytest.mark.parametrize("ms", ["qm2", "qmmm"])
def test_validate_gsolv_multiscale_blocked(ms: str):
    spec = JobSpec(
        task="sp",
        method="B3LYP",
        basis="def2-SVP",
        solvation="CPCM",
        solvent="water",
        gsolv=True,
        multiscale=ms,
        qm_atoms=[0, 1],
        orca_version="7.0.0",
    )
    issues = validate(spec, WATER)
    assert any(i.level == "error" and i.code == "gsolv_no_multiscale" for i in issues)


@pytest.mark.parametrize("method", ["XTB", "XTB2", "GFN2-xTB"])
def test_validate_gsolv_xtb_blocked(method: str):
    spec = JobSpec(
        task="sp",
        method=method,
        basis="def2-SVP",
        solvation="CPCM",
        solvent="water",
        gsolv=True,
        orca_version="7.0.0",
    )
    issues = validate(spec, WATER)
    assert any(i.level == "error" and i.code == "gsolv_no_xtb" for i in issues)


# ----------------------------------------------------------------- read-back
@pytest.mark.parametrize(
    "line",
    [
        "! B3LYP def2-SVP CPCM(water) GSOLV",
        "! B3LYP def2-SVP CPCM(water) gsolv",
        "! GSOLV B3LYP def2-SVP CPCM(water)",
        "! B3LYP def2-SVP CPCM(methanol) Opt Freq Gsolv",
    ],
)
def test_read_back_gsolv_sets_flag_and_removes_from_extra(line: str):
    inp = f"{line}\n%pal nprocs 2 end\n%maxcore 2000\n{_WATER_GEO}"
    rb = spec_from_input_text(inp)
    assert rb.spec.solvation == "CPCM"
    assert rb.spec.gsolv is True
    assert "GSOLV" not in rb.spec.extra_keywords.upper()
    rebuilt = build_input(rb.spec, WATER)
    assert _bang_words(rebuilt).count("GSOLV") == 1


def test_read_back_gsolv_without_cpcm_kept_in_extra():
    inp = '! B3LYP def2-SVP GSOLV MOIST\n%moist\n  Solvent "water"\nend\n%maxcore 1000\n' + _WATER_GEO
    rb = spec_from_input_text(inp)
    assert rb.spec.solvation == "none"
    assert rb.spec.gsolv is False
    assert "GSOLV" in rb.spec.extra_keywords.split()
    rebuilt = build_input(rb.spec, WATER)
    assert _bang_words(rebuilt).count("GSOLV") == 1


# ----------------------------------------------------------------- output parsing
def test_parse_real_water_gsolv_output():
    res = parse_orca_output(WATER_GSOLV_OUT)
    assert res.version == "7.0.0"
    assert res.terminated_normally is True
    assert res.gsolv_gas_eh == pytest.approx(-76.321119597, abs=1e-9)
    assert res.gsolv_solution_eh == pytest.approx(-76.330020708, abs=1e-9)
    assert res.gsolv_eh == pytest.approx(-0.008901111, abs=1e-9)
    assert res.gsolv_thermal_eh is None
    assert res.final_energy == pytest.approx(-76.330020707878, abs=1e-9)


def test_parse_gsolv_with_thermal_dgsolv_t(tmp_path: Path):
    out = tmp_path / "optfreq_gsolv.out"
    out.write_text(
        "\n".join([
            "Program Version 7.0.0  -  RELEASE   -",
            "-------------------------------------------------------------------------------",
            "SOLVATION FREE ENERGY (GSOLV)",
            "-------------------------------------------------------------------------------",
            "Solvation                      : CPCM, SvdW-DROP cavity",
            "Solvent                        : WATER",
            "",
            "                                                   Eh       kcal/mol",
            "E(gas)                                  -76.321119597",
            "E(solution)                             -76.330020708",
            "dGsolv = E(solution) - E(gas)            -0.008901111         -5.586",
            "dGsolv(T) = G(solution) - G(gas)         -0.009123456         -5.725",
            "-------------------------------------------------------------------------------",
            "****ORCA TERMINATED NORMALLY****",
        ]) + "\n",
        encoding="utf-8",
    )
    res = parse_orca_output(out)
    assert res.gsolv_gas_eh == pytest.approx(-76.321119597, abs=1e-9)
    assert res.gsolv_solution_eh == pytest.approx(-76.330020708, abs=1e-9)
    assert res.gsolv_eh == pytest.approx(-0.008901111, abs=1e-9)
    assert res.gsolv_thermal_eh == pytest.approx(-0.009123456, abs=1e-9)


def test_parse_non_gsolv_output_has_none_fields():
    res = parse_orca_output(DATA7 / "h2o_optfreq.out")
    assert res.gsolv_eh is None
    assert res.gsolv_gas_eh is None
    assert res.gsolv_solution_eh is None
    assert res.gsolv_thermal_eh is None


# ----------------------------------------------------------------- Info panel
@pytest.mark.parametrize("lang", ["zh_CN", "en"])
def test_info_panel_shows_gsolv_eh_and_kcal(qtbot, lang: str):
    try:
        set_language(lang)
        panel = InfoPanel()
        qtbot.addWidget(panel)

        panel.set_document(load_file(WATER_GSOLV_OUT))
        text = panel.summary_plain_text
        expected_label = tr("info.gsolv")
        assert f"{expected_label}: -0.00890111 Eh  (-5.586 kcal/mol)" in text
        assert f"{tr('info.gsolv_thermal')}:" not in text

        # Non-GSOLV file has no GSOLV row
        panel.set_document(load_file(DATA7 / "h2o_optfreq.out"))
        assert f"{expected_label}:" not in panel.summary_plain_text

        # Thermal dGsolv(T) also displays in Eh and kcal/mol when present
        res_t = OrcaResult(
            version="7.0.0",
            terminated_normally=True,
            final_energy=-76.330020708,
            gsolv_eh=-0.008901111,
            gsolv_thermal_eh=-0.009123456,
        )
        panel.set_document(Document(path=Path("optfreq_gsolv.out"), kind="orca_out", molecule=WATER, result=res_t))
        text_t = panel.summary_plain_text
        assert f"{tr('info.gsolv')}: -0.00890111 Eh  (-5.586 kcal/mol)" in text_t
        assert f"{tr('info.gsolv_thermal')}: -0.00912346 Eh  (-5.725 kcal/mol)" in text_t
    finally:
        set_language("en")


# ----------------------------------------------------------------- Dialog
def test_dialog_gsolv_checkbox_enable_tooltip_and_preview(qtbot, tmp_path: Path):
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
            initial_spec=JobSpec(task="sp", method="B3LYP", basis="def2-SVP", solvation="none", solvent="water"),
        )
        qtbot.addWidget(dlg)
        assert dlg.chk_gsolv.text() == "Solvation free energy (GSOLV, ORCA 7)"

        # Disabled with solvation = none, tooltip explains why
        assert not dlg.chk_gsolv.isEnabled()
        assert tr("iss.gsolv_needs_cpcm") in dlg.chk_gsolv.toolTip()

        # Switch to SMD -> disabled, tooltip quotes ORCA error
        dlg.combo_solv.setCurrentIndex(dlg.combo_solv.findData("SMD"))
        assert not dlg.chk_gsolv.isEnabled()
        assert "Error (ORCA/MOIST): SMD is not available with moist" in dlg.chk_gsolv.toolTip()

        # Switch to CPCM -> enabled, empty tooltip, checking emits GSOLV
        dlg.combo_solv.setCurrentIndex(dlg.combo_solv.findData("CPCM"))
        assert dlg.chk_gsolv.isEnabled()
        assert dlg.chk_gsolv.toolTip() == ""
        dlg.chk_gsolv.setChecked(True)
        assert dlg.spec().gsolv is True
        assert "CPCM(water)" in _bang_words(dlg.input_text())
        assert _bang_words(dlg.input_text()).count("GSOLV") == 1
        assert dlg.btn_save.isEnabled()

        # Opt + Freq keeps checkbox enabled & checked and shows numerical-frequency info note
        dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("opt_freq"))
        assert dlg.chk_gsolv.isEnabled() and dlg.chk_gsolv.isChecked()
        assert tr("iss.gsolv_opt_freq_numfreq") in dlg.lbl_issues.text()
        assert dlg.btn_save.isEnabled()

        # Freq without Opt disables & unchecks it
        dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("freq"))
        assert not dlg.chk_gsolv.isEnabled()
        assert not dlg.chk_gsolv.isChecked()
        assert tr("iss.gsolv_freq_needs_opt") in dlg.chk_gsolv.toolTip()

        # Back to sp + re-check, then add %cpcm block -> disabled & unchecked
        dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("sp"))
        dlg.chk_gsolv.setChecked(True)
        assert dlg.chk_gsolv.isChecked()
        dlg.edit_blocks.setPlainText("%cpcm\n  epsilon 80.4\nend")
        assert not dlg.chk_gsolv.isEnabled()
        assert not dlg.chk_gsolv.isChecked()
        assert tr("iss.gsolv_no_cpcm_block") in dlg.chk_gsolv.toolTip()
        dlg.edit_blocks.setPlainText("")

        # Switch to ORCA 6 -> disabled with ORCA 7 reason
        dlg.chk_gsolv.setChecked(True)
        dlg.combo_orca.setCurrentIndex(0)
        assert not dlg.chk_gsolv.isEnabled()
        assert not dlg.chk_gsolv.isChecked()
        assert tr("iss.gsolv_needs_orca7") in dlg.chk_gsolv.toolTip()

        # Back to ORCA 7: XTB, TD-DFT, and multiscale also disable with tooltip
        dlg.combo_orca.setCurrentIndex(1)
        assert dlg.chk_gsolv.isEnabled()
        dlg.combo_method.setCurrentText("XTB")
        assert not dlg.chk_gsolv.isEnabled()
        assert "XTB" in dlg.chk_gsolv.toolTip()
        dlg.combo_method.setCurrentText("B3LYP")
        assert dlg.chk_gsolv.isEnabled()
        dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("tddft"))
        assert not dlg.chk_gsolv.isEnabled()
        assert tr("iss.gsolv_no_tddft") in dlg.chk_gsolv.toolTip()
        dlg.combo_task.setCurrentIndex(dlg.combo_task.findData("sp"))
        dlg.combo_ms.setCurrentIndex(dlg.combo_ms.findData("qm2"))
        assert not dlg.chk_gsolv.isEnabled()
        assert tr("iss.gsolv_no_multiscale") in dlg.chk_gsolv.toolTip()
        dlg.combo_ms.setCurrentIndex(0)
        assert dlg.chk_gsolv.isEnabled()

        # Read back a GSOLV .inp
        inp_file = tmp_path / "water_gsolv.inp"
        inp_file.write_text("! B3LYP def2-SVP CPCM(water) GSOLV\n%pal nprocs 2 end\n%maxcore 2000\n" + _WATER_GEO,
                            encoding="utf-8")
        dlg.read_settings_from(inp_file)
        assert dlg.chk_gsolv.isEnabled() and dlg.chk_gsolv.isChecked()
        assert dlg.spec().gsolv is True
        assert dlg.spec().extra_keywords == ""

        # Chinese label check
        set_language("zh_CN")
        dlg_zh = JobSetupDialog(
            WATER,
            default_dir=tmp_path,
            default_stem="water",
            orca_installs=[i7],
            default_orca=i7.id,
            last_orca=i7.id,
        )
        qtbot.addWidget(dlg_zh)
        assert dlg_zh.chk_gsolv.text() == "溶剂化自由能（GSOLV，ORCA 7）"
    finally:
        set_language("en")


def test_gsolv_i18n_keys_present_in_both_languages():
    keys = [
        "job.gsolv",
        "iss.gsolv_needs_orca7",
        "iss.gsolv_no_smd",
        "iss.gsolv_needs_cpcm",
        "iss.gsolv_no_cpcm_block",
        "iss.gsolv_freq_needs_opt",
        "iss.gsolv_no_tddft",
        "iss.gsolv_unsupported_task",
        "iss.gsolv_no_multiscale",
        "iss.gsolv_no_xtb",
        "iss.gsolv_opt_freq_numfreq",
        "info.gsolv",
        "info.gsolv_thermal",
    ]
    for lang in ("zh_CN", "en"):
        for k in keys:
            assert TRANSLATIONS[lang].get(k), (lang, k)
