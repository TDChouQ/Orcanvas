"""ORCA 7 GPU (RI-JK, NVIDIA cuEST) input generation, validation, round-trip, and dialog tests."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from orcanvas.core.molecule import Molecule
from orcanvas.gui.dialogs.job_setup import JobSetupDialog
from orcanvas.gui.i18n import set_language, tr
from orcanvas.inputgen.blocks import split_blocks
from orcanvas.inputgen.builder import (
    JobSpec,
    block_body,
    build_input,
    gpu_errors,
    keyword_line,
    validate,
)
from orcanvas.inputgen.from_input import spec_from_input_text
from orcanvas.inputgen.templates import TEMPLATE_FIELDS
from orcanvas.io.xyz import read_xyz
from orcanvas.runtime.orca_installs import OrcaInstall
from orcanvas.runtime.tools import ToolConfig

GPU_DATA = Path(__file__).parent / "data" / "orca700" / "gpu"
WATER = Molecule(
    ["O", "H", "H"],
    np.array([[0.0, 0.0, 0.1173], [0.0, 0.7572, -0.4692], [0.0, -0.7572, -0.4692]]),
)


def _caffeine() -> Molecule:
    return read_xyz(GPU_DATA / "caffeine.xyz")[0].molecule


def _bang_words(text: str) -> list[str]:
    words: list[str] = []
    for ln in text.splitlines():
        code = ln.split("#", 1)[0].strip()
        if code.startswith("!"):
            words.extend(code[1:].split())
    return words


def _blocks_dict(text: str) -> dict[str, list[list[str]]]:
    """Map block name -> list of normalized body-line lists for every ``%`` block before coordinates."""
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


# ----------------------------------------------------------------- template exclusion
def test_gpu_fields_not_in_template_fields():
    assert "use_gpu" not in TEMPLATE_FIELDS
    assert "auxjk" not in TEMPLATE_FIELDS


# ----------------------------------------------------------------- builder & reference comparison
def test_caffeine_pbe0_svp_matches_reference_gpu_input():
    caffeine = _caffeine()
    ref_text = (GPU_DATA / "caf_rijk_gpu.inp").read_text(encoding="utf-8")

    spec = JobSpec(
        task="sp",
        method="PBE0",
        basis="def2-SVP",
        dispersion="none",
        nprocs=2,
        maxcore_mb=2000,
        use_gpu=True,
        orca_version="7.0.0",
    )
    gen_text = build_input(spec, caffeine)

    assert _bang_words(gen_text).count("RI-JK") == 1
    assert gen_text.count('AUXJK "def2/JKsmall"') == 1
    assert gen_text.count("UseGPU true") == 1
    assert "RIJCOSX" not in gen_text.upper()

    # Exact same ! keywords and % blocks/directives as tests/data/orca700/gpu/caf_rijk_gpu.inp
    assert _bang_words(gen_text) == _bang_words(ref_text)
    assert _blocks_dict(gen_text) == _blocks_dict(ref_text)
    assert "* xyz 0 1" in gen_text


def test_auxjk_default_and_user_override():
    caffeine = _caffeine()
    spec_tz = JobSpec(
        task="sp",
        method="PBE0",
        basis="def2-TZVP",
        use_gpu=True,
        orca_version="7.0.0",
    )
    txt_tz = build_input(spec_tz, caffeine)
    assert txt_tz.count('AUXJK "def2/JK"') == 1
    assert "def2/JKsmall" not in txt_tz

    spec_custom = JobSpec(
        task="sp",
        method="PBE0",
        basis="def2-SVP",
        use_gpu=True,
        auxjk="def2/JK",
        orca_version="7.0.0",
    )
    txt_custom = build_input(spec_custom, caffeine)
    assert txt_custom.count('AUXJK "def2/JK"') == 1
    assert "def2/JKsmall" not in txt_custom

    spec_cc = JobSpec(
        task="sp",
        method="PBE0",
        basis="cc-pVTZ",
        use_gpu=True,
        auxjk="cc-pVTZ/JK",
        orca_version="7.0.0",
    )
    assert build_input(spec_cc, caffeine).count('AUXJK "cc-pVTZ/JK"') == 1


def test_gpu_strips_conflicting_ri_keywords_and_warns():
    spec = JobSpec(
        task="sp",
        method="PBE0",
        basis="def2-SVP",
        use_gpu=True,
        orca_version="7.0.0",
        extra_keywords="RIJCOSX COSX26 RIJONX NoRI RI-JK Pmodel",
    )
    line = keyword_line(spec)
    words = _bang_words(line)
    assert words.count("RI-JK") == 1
    assert "Pmodel" in words
    for bad in ("RIJCOSX", "COSX26", "RIJONX", "NORI"):
        assert bad not in [w.upper() for w in words]

    issues = validate(spec, WATER)
    dropped = [i for i in issues if i.level == "warning" and i.code == "gpu_dropped_ri"]
    assert len(dropped) == 1
    assert "RIJCOSX" in dropped[0].params["words"]
    assert "COSX26" in dropped[0].params["words"]
    assert "RIJONX" in dropped[0].params["words"]
    assert "NoRI" in dropped[0].params["words"]
    assert "RI-JK" not in dropped[0].params["words"]


def test_gpu_merges_user_basis_and_method_blocks_without_duplication():
    spec = JobSpec(
        task="sp",
        method="PBE0",
        basis="def2-SVP",
        use_gpu=True,
        orca_version="7.0.0",
        extra_blocks=(
            '%basis\n  NewGTO O "def2-TZVP" end\nend\n'
            "%method\n  FrozenCore FC_NONE\nend"
        ),
    )
    txt = build_input(spec, WATER)
    blocks = _blocks_dict(txt)
    assert len(blocks["basis"]) == 1
    assert blocks["basis"][0] == ['AUXJK "def2/JKsmall"', 'NewGTO O "def2-TZVP" end']
    assert len(blocks["method"]) == 1
    assert blocks["method"][0] == ["UseGPU true", "FrozenCore FC_NONE"]

    issues = validate(spec, WATER)
    merged_names = {i.params["name"] for i in issues if i.level == "info" and i.code == "blocks_merged"}
    assert merged_names == {"basis", "method"}


# ----------------------------------------------------------------- validation & ORCA 6 / unchanged output
@pytest.mark.parametrize("method", ["wB97X-D4", "CAM-B3LYP", "wB97M-V", "wB97X-3c"])
def test_validate_rejects_range_separated_hybrids_with_gpu(method: str):
    spec = JobSpec(task="sp", method=method, basis="def2-SVP", use_gpu=True, orca_version="7.0.0")
    issues = validate(spec, WATER)
    errs = [i for i in issues if i.level == "error" and i.code == "gpu_range_separated"]
    assert len(errs) == 1
    for lang in ("en", "zh_CN"):
        set_language(lang)
        msg = tr("iss." + errs[0].code, **errs[0].params)
        assert method in msg and "UseGPU" in msg


@pytest.mark.parametrize("method", ["r2SCAN-3c", "B97-3c", "XTB", "RI-MP2", "DLPNO-CCSD(T)", "B2PLYP", "DLPNO-MP2"])
def test_validate_rejects_unsupported_method_families_with_gpu(method: str):
    spec = JobSpec(task="sp", method=method, basis="def2-SVP", use_gpu=True, orca_version="7.0.0")
    issues = validate(spec, WATER)
    errs = [i for i in issues if i.level == "error" and i.code == "gpu_unsupported_method"]
    assert len(errs) == 1
    for lang in ("en", "zh_CN"):
        set_language(lang)
        msg = tr("iss." + errs[0].code, **errs[0].params)
        assert "RI-JK" in msg


@pytest.mark.parametrize("method", ["HF", "PBE0", "B3LYP", "TPSSh", "M062X"])
def test_validate_allows_hf_and_single_reference_dft_with_gpu(method: str):
    spec = JobSpec(task="sp", method=method, basis="def2-SVP", use_gpu=True, orca_version="7.0.0")
    issues = validate(spec, WATER)
    assert not [i for i in issues if i.level == "error"], issues
    notes = [i for i in issues if i.level == "warning" and i.code == "gpu_note"]
    assert len(notes) == 1


@pytest.mark.parametrize("method", ["PBE", "BP86", "r2SCAN", "TPSS", "BLYP", "SCAN"])
def test_validate_rejects_pure_functionals_with_gpu(method: str):
    """ORCA 7.0.0 drops RI-JK for a functional without exact exchange and then stops
    ("no AuxJ basis set in ORCA_GTOInt"), so the GPU switch is refused for these."""
    spec = JobSpec(task="sp", method=method, basis="def2-SVP", use_gpu=True, orca_version="7.0.0")
    issues = validate(spec, WATER)
    errs = [i for i in issues if i.level == "error" and i.code == "gpu_unsupported_method"]
    assert len(errs) == 1, issues
    assert gpu_errors(method, "7.0.0") == [("gpu_unsupported_method", {"method": method})]


def test_gpu_refuses_unchecked_hand_typed_methods_and_rijk_only_warns():
    """A wrong guess on the GPU gives wrong energies, not an error: unchecked names are refused."""
    spec = JobSpec(task="sp", method="MyHybrid", basis="def2-SVP", use_gpu=True, orca_version="7.0.0")
    errs = [i for i in validate(spec, WATER) if i.level == "error"]
    assert [e.code for e in errs] == ["gpu_unverified_method"]
    for lang in ("en", "zh_CN"):
        set_language(lang)
        msg = tr("iss.gpu_unverified_method", **errs[0].params)
        assert "MyHybrid" in msg and "B3PW91" in msg
    set_language("en")
    # CPU RI-JK with the same name: only the warning
    spec = JobSpec(task="sp", method="MyHybrid", basis="def2-SVP", integral="RI-JK", orca_version="7.0.0")
    issues = validate(spec, WATER)
    assert not [i for i in issues if i.level == "error"]
    assert [i.code for i in issues if i.code == "rijk_exchange_unknown"] == ["rijk_exchange_unknown"]


@pytest.mark.parametrize("method", ["B3PW91", "M06", "PW6B95", "BHandHLYP", "TPSS0", "r2SCAN0"])
def test_gpu_offered_for_checked_hand_typed_hybrids(method: str):
    """Checked on ORCA 7.0.0: GPU and CPU RI-JK agree to 5e-12 Eh, no range separation."""
    spec = JobSpec(task="sp", method=method, basis="def2-SVP", use_gpu=True, orca_version="7.0.0")
    issues = validate(spec, WATER)
    assert not [i for i in issues if i.level == "error"], issues
    assert not [i for i in issues if i.code == "rijk_exchange_unknown"]


@pytest.mark.parametrize("method", ["wr2SCAN", "wB2PLYP", "wB2GP-PLYP", "wB88PP86", "wPBEPP86", "RSX-QIDH", "RSX-0DH",
                                    "wPr2SCAN50", "COACH", "SCS-wB88PP86", "SOS-wPBEPP86", "SCS/SOS-wB2PLYP",
                                    "SCS-wB2GP-PLYP", "SCS-RSX-QIDH", "RI-wB2PLYP", "RI-RSX-QIDH", "RI-wB88PP86"])
def test_gpu_refuses_hand_typed_range_separated_functionals(method: str):
    """ORCA 7.0.0 ran wr2SCAN and wB2PLYP on the GPU to the end, 7.6 and 3.5 Eh off (review E)."""
    assert gpu_errors(method, "7.0.0") == [("gpu_range_separated", {"method": method})]
    spec = JobSpec(task="sp", method=method, basis="def2-SVP", use_gpu=True, orca_version="7.0.0")
    assert any(i.level == "error" and i.code == "gpu_range_separated" for i in validate(spec, WATER))


@pytest.mark.parametrize("method", ["BP", "HFS", "VWN3", "GLYP", "MPWLYP", "RPW86PBE", "PWP", "SCANfunc",
                                    "BNULL", "BVWN", "GP", "PW86PBE", "BPBE", "BPW", "OPBE", "LB94", "XHF"])
def test_more_pure_functional_names_are_refused(method: str):
    spec = JobSpec(task="sp", method=method, basis="def2-SVP", integral="RI-JK", orca_version="7.0.0")
    assert any(i.level == "error" and i.code == "rijk_unsupported_method" for i in validate(spec, WATER))


@pytest.mark.parametrize("method", ["PBE0", "B3LYP", "RI-MP2", "DLPNO-CCSD(T)", "RI-JK", "CAM", "LCAO"])
def test_prefix_stripping_does_not_make_other_names_range_separated(method: str):
    from orcanvas.inputgen.versions import is_range_separated

    assert not is_range_separated(method)


def test_text_mode_refuses_gpu_with_a_range_separated_hybrid():
    from orcanvas.gui.dialogs.job_setup import manual_text_issues

    text = "! wB97X-D4 def2-SVP RI-JK\n%basis AUXJK \"def2/JKsmall\" end\n%method\n  UseGPU true\nend\n" \
           "* xyz 0 1\nO 0 0 0\nH 0 0 0.96\nH 0 0.93 -0.24\n*\n"
    codes = [(i.level, i.code) for i in manual_text_issues(text, orca_version="7.0.0")]
    assert ("error", "gpu_range_separated") in codes
    assert ("error", "gpu_range_separated") not in [
        (i.level, i.code) for i in manual_text_issues(text.replace("wB97X-D4", "PBE0"), orca_version="7.0.0")]
    assert ("error", "gpu_range_separated") not in [
        (i.level, i.code) for i in manual_text_issues(text.replace("UseGPU true", "UseGPU false"), orca_version="7.0.0")]


def test_validate_rejects_target_6_and_builder_skips_gpu_for_orca6():
    spec = JobSpec(
        task="sp",
        method="PBE0",
        basis="def2-SVP",
        use_gpu=True,
        orca_version="6",
        extra_keywords="RIJCOSX",
    )
    issues = validate(spec, WATER)
    assert any(i.level == "error" and i.code == "gpu_needs_orca7" for i in issues)
    assert any(i.level == "warning" and i.code == "gpu_note" for i in issues)
    # Builder only emits GPU syntax when target major is 7
    txt = build_input(spec, WATER)
    assert "UseGPU" not in txt
    assert "AUXJK" not in txt
    assert "RI-JK" not in txt
    assert "RIJCOSX" in txt


def test_gpu_warning_text_in_en_and_zh():
    set_language("en")
    en_msg = tr("iss.gpu_note")
    assert "RI-JK" in en_msg
    assert "CPU" in en_msg
    assert "memory" in en_msg.lower()
    assert "ORCA 7" in en_msg and "GPU support" in en_msg

    set_language("zh_CN")
    zh_msg = tr("iss.gpu_note")
    assert "RI-JK" in zh_msg
    assert "CPU" in zh_msg
    assert "ORCA 7" in zh_msg


def test_use_gpu_false_is_byte_identical_to_baseline():
    samples = [
        (
            JobSpec(task="sp", method="PBE0", basis="def2-SVP", nprocs=2, maxcore_mb=1000, orca_version="7.0.0"),
            "! PBE0 def2-SVP D3BJ\n%pal nprocs 2 end\n%maxcore 1000\n",
        ),
        (
            JobSpec(
                task="opt_freq",
                method="B3LYP",
                basis="def2-TZVP",
                extra_keywords="RIJCOSX",
                nprocs=4,
                maxcore_mb=2000,
                orca_version="7.0.0",
            ),
            "! B3LYP def2-TZVP D3BJ Opt Freq RIJCOSX\n%pal nprocs 4 end\n%maxcore 2000\n",
        ),
        (
            JobSpec(
                task="sp",
                method="r2SCAN-3c",
                nprocs=4,
                maxcore_mb=2000,
                extra_blocks="%method\n  FrozenCore FC_NONE\nend",
                orca_version="6.1.1",
            ),
            "! r2SCAN-3c\n%pal nprocs 4 end\n%maxcore 2000\n%method\n  FrozenCore FC_NONE\nend\n",
        ),
    ]
    coord_block = (
        "* xyz 0 1\n"
        "  O       0.00000000     0.00000000     0.11730000\n"
        "  H       0.00000000     0.75720000    -0.46920000\n"
        "  H       0.00000000    -0.75720000    -0.46920000\n"
        "*\n"
    )
    for spec, expected_head in samples:
        assert spec.use_gpu is False
        assert build_input(spec, WATER) == expected_head + coord_block


# ----------------------------------------------------------------- round-trip via spec_from_input_text
def test_round_trip_reference_gpu_input():
    caffeine = _caffeine()
    ref_text = (GPU_DATA / "caf_rijk_gpu.inp").read_text(encoding="utf-8")

    rb = spec_from_input_text(ref_text)
    assert rb.spec.use_gpu is True
    assert rb.spec.auxjk == "def2/JKsmall"
    assert rb.spec.method == "PBE0"
    assert rb.spec.basis == "def2-SVP"
    assert rb.spec.extra_keywords == ""
    assert rb.spec.extra_blocks == ""

    rebuilt = build_input(rb.spec, caffeine)
    assert _bang_words(rebuilt) == _bang_words(ref_text)
    assert _blocks_dict(rebuilt) == _blocks_dict(ref_text)
    assert rebuilt.count("UseGPU true") == 1
    assert rebuilt.count('AUXJK "def2/JKsmall"') == 1
    assert _bang_words(rebuilt).count("RI-JK") == 1

    rb2 = spec_from_input_text(rebuilt)
    assert rb2.spec.use_gpu is True
    assert rb2.spec.auxjk == "def2/JKsmall"
    assert rb2.spec.extra_keywords == ""
    assert rb2.spec.extra_blocks == ""
    assert build_input(rb2.spec, caffeine) == rebuilt


def test_round_trip_rijk_spelling_and_extra_block_lines():
    inp = (
        "! PBE0 def2-TZVP Opt RIJK\n"
        "%basis\n"
        '  AUXJK "def2/JK"\n'
        '  NewGTO O "def2-TZVPP" end\n'
        "end\n"
        "%method\n"
        "  UseGPU true\n"
        "  FrozenCore FC_NONE\n"
        "end\n"
        "%pal nprocs 4 end\n"
        "%maxcore 2000\n"
        "* xyz 0 1\n"
        "  O 0.0 0.0 0.1173\n"
        "  H 0.0 0.7572 -0.4692\n"
        "  H 0.0 -0.7572 -0.4692\n"
        "*\n"
    )
    rb = spec_from_input_text(inp)
    assert rb.spec.use_gpu is True
    assert rb.spec.auxjk == "def2/JK"
    assert rb.spec.task == "opt"
    assert "RIJK" not in rb.spec.extra_keywords and "RI-JK" not in rb.spec.extra_keywords
    assert "UseGPU" not in rb.spec.extra_blocks
    assert "AUXJK" not in rb.spec.extra_blocks
    assert "NewGTO" in rb.spec.extra_blocks
    assert "FrozenCore" in rb.spec.extra_blocks

    rebuilt = build_input(rb.spec, WATER)
    blocks = _blocks_dict(rebuilt)
    assert len(blocks["basis"]) == 1
    assert blocks["basis"][0] == ['AUXJK "def2/JK"', 'NewGTO O "def2-TZVPP" end']
    assert len(blocks["method"]) == 1
    assert blocks["method"][0] == ["UseGPU true", "FrozenCore FC_NONE"]
    assert _bang_words(rebuilt).count("RI-JK") == 1
    assert "RIJK" not in _bang_words(rebuilt)


def test_round_trip_cpu_rijk_stays_non_gpu():
    cpu_text = (GPU_DATA / "caf_rijk_cpu.inp").read_text(encoding="utf-8")
    rb = spec_from_input_text(cpu_text)
    assert rb.spec.use_gpu is False
    assert rb.spec.integral == "RI-JK"
    assert rb.spec.auxjk == "def2/JKsmall"
    assert "RI-JK" not in rb.spec.extra_keywords
    assert "UseGPU false" in rb.spec.extra_blocks


# ----------------------------------------------------------------- dialog (pytest-qt)
def test_dialog_gpu_enable_tooltip_preview_and_auxjk(qtbot, tmp_path: Path):
    set_language("en")
    i6 = OrcaInstall(name="ORCA 6.1.1", tool=ToolConfig(path="/opt/orca6/orca"), version="6.1.1")
    i7 = OrcaInstall(name="ORCA 7.0.0 GPU", tool=ToolConfig(path="/opt/orca7/orca"), version="7.0.0")
    dlg = JobSetupDialog(
        _caffeine(),
        default_dir=tmp_path,
        default_stem="caf",
        orca_installs=[i6, i7],
        default_orca=i7.id,
        last_orca=i7.id,
        initial_spec=JobSpec(task="sp", method="PBE0", basis="def2-SVP"),
    )
    qtbot.addWidget(dlg)

    # Target 7 + PBE0 -> checkbox enabled, auxjk prefilled with def2/JKsmall, warning hidden while unchecked
    assert dlg.chk_use_gpu.isEnabled()
    assert not dlg.chk_use_gpu.isChecked()
    assert dlg.combo_auxjk.currentText() == "def2/JKsmall"
    assert not dlg.combo_auxjk.isEnabled()
    assert dlg.lbl_gpu_warn.isHidden()

    # Check GPU -> preview gains RI-JK, AUXJK, UseGPU true; warning visible under checkbox
    dlg.chk_use_gpu.setChecked(True)
    assert dlg.combo_auxjk.isEnabled()
    assert not dlg.lbl_gpu_warn.isHidden()
    assert "ORCA 7" in dlg.lbl_gpu_warn.text()
    txt = dlg.input_text()
    assert _bang_words(txt).count("RI-JK") == 1
    assert txt.count('AUXJK "def2/JKsmall"') == 1
    assert txt.count("UseGPU true") == 1

    # Changing basis updates AuxJK automatically until the user types/picks their own
    dlg.combo_basis.setCurrentText("def2-TZVP")
    assert dlg.combo_auxjk.currentText() == "def2/JK"
    assert 'AUXJK "def2/JK"' in dlg.input_text()
    dlg.combo_basis.setCurrentText("def2-SVP")
    assert dlg.combo_auxjk.currentText() == "def2/JKsmall"

    # User enters custom AuxJK -> preserved when basis changes
    dlg.combo_auxjk.setCurrentText("cc-pVTZ/JK")
    assert 'AUXJK "cc-pVTZ/JK"' in dlg.input_text()
    dlg.combo_basis.setCurrentText("def2-TZVP")
    assert dlg.combo_auxjk.currentText() == "cc-pVTZ/JK"
    assert 'AUXJK "cc-pVTZ/JK"' in dlg.input_text()

    # Switch to ORCA 6 -> checkbox disabled with non-empty tooltip, unchecked, GPU lines gone
    dlg.combo_orca.setCurrentIndex(0)
    assert not dlg.chk_use_gpu.isEnabled()
    assert not dlg.chk_use_gpu.isChecked()
    assert dlg.chk_use_gpu.toolTip().strip() != ""
    assert "ORCA 7" in dlg.chk_use_gpu.toolTip()
    assert dlg.lbl_gpu_warn.isHidden()
    assert "UseGPU" not in dlg.input_text()

    # Switch back to ORCA 7 and select CAM-B3LYP -> disabled with range-separated tooltip
    dlg.combo_orca.setCurrentIndex(1)
    assert dlg.chk_use_gpu.isEnabled()
    dlg.combo_method.setCurrentText("CAM-B3LYP")
    assert not dlg.chk_use_gpu.isEnabled()
    assert dlg.chk_use_gpu.toolTip().strip() != ""
    assert "UseGPU" in dlg.chk_use_gpu.toolTip()

    # Switch to r2SCAN-3c -> disabled with method-type tooltip
    dlg.combo_method.setCurrentText("r2SCAN-3c")
    assert not dlg.chk_use_gpu.isEnabled()
    assert dlg.chk_use_gpu.toolTip().strip() != ""
    assert "RI-JK" in dlg.chk_use_gpu.toolTip()


def test_dialog_gpu_zh_cn_and_read_settings_from(qtbot, tmp_path: Path):
    set_language("zh_CN")
    dlg = JobSetupDialog(
        _caffeine(),
        default_dir=tmp_path,
        default_stem="caf",
        initial_spec=JobSpec(task="sp", method="PBE0", basis="def2-TZVP"),
    )
    qtbot.addWidget(dlg)
    assert dlg.chk_use_gpu.text() == "使用 GPU（ORCA 7，仅 RI-JK）"

    dlg.read_settings_from(GPU_DATA / "caf_rijk_gpu.inp")
    assert dlg.chk_use_gpu.isChecked()
    assert dlg.combo_auxjk.currentText() == "def2/JKsmall"
    txt = dlg.input_text()
    assert _bang_words(txt).count("RI-JK") == 1
    assert txt.count('AUXJK "def2/JKsmall"') == 1
    assert txt.count("UseGPU true") == 1


def _text(bang: str, method_block: str) -> str:
    return (f"! {bang}\n%basis AUXJK \"def2/JKsmall\" end\n%method\n{method_block}\nend\n"
            "* xyz 0 1\nO 0 0 0\nH 0 0 0.96\nH 0 0.93 -0.24\n*\n")


def test_text_mode_gpu_checks_cover_usegpu_1_functional_keyword_and_unchecked_names():
    """Review G: ORCA 7.0.0 takes UseGPU 1 and %method functional wB97X (both checked); COACH is
    range-separated (5.95 Eh off on the GPU); unchecked names get a warning like in the form."""
    from orcanvas.gui.dialogs.job_setup import manual_text_issues

    def codes(text):
        return [(i.level, i.code) for i in manual_text_issues(text, orca_version="7.0.0")]

    assert ("error", "gpu_range_separated") in codes(_text("COACH def2-SVP RI-JK", "  UseGPU true"))
    assert ("error", "gpu_range_separated") in codes(_text("wB97X-D4 def2-SVP RI-JK", "  UseGPU 1"))
    assert ("error", "gpu_range_separated") in codes(_text("def2-SVP RI-JK", "  method dft\n  functional wB97X\n  UseGPU true"))
    assert ("warning", "gpu_text_unverified") in codes(_text("MyHybrid def2-SVP RI-JK", "  UseGPU true"))
    ok = codes(_text("PBE0 def2-SVP RI-JK", "  UseGPU 1"))
    assert not [c for c in ok if c[1].startswith("gpu_")]
    assert not [c for c in codes(_text("COACH def2-SVP RI-JK", "  UseGPU 0")) if c[1].startswith("gpu_")]
    for lang in ("en", "zh_CN"):
        set_language(lang)
        assert "UseGPU" in tr("iss.gpu_text_unverified")
    set_language("en")


def test_usegpu_1_is_recognised_everywhere():
    from orcanvas.inputgen.from_input import spec_from_input_text
    from orcanvas.runtime.remote import input_uses_gpu

    text = _text("PBE0 def2-SVP RI-JK", "  UseGPU 1")
    assert input_uses_gpu(text) and not input_uses_gpu(_text("PBE0 def2-SVP RI-JK", "  UseGPU 0"))
    assert spec_from_input_text(text).spec.use_gpu is True
