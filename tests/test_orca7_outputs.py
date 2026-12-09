"""ORCA 7.0.0 output reading: version status, integral approximation and GPU."""

from __future__ import annotations

from pathlib import Path

import pytest

from orcanvas import orca_versions
from orcanvas.io.orca_out import parse_orca_output
from orcanvas.io.registry import load_file
from orcanvas.report.facts import facts_from_file, facts_from_text

DATA6 = Path(__file__).parent / "data" / "orca611"
DATA7 = Path(__file__).parent / "data" / "orca700"


# ---------------------------------------------------------------- D1-1: tested versions
def test_orca7_version_is_tested_and_orca8_is_noted(tmp_path):
    assert orca_versions.is_tested("6.1.1")
    assert orca_versions.is_tested("7.0.0")
    assert not orca_versions.is_tested("8.0.0")
    assert orca_versions.TESTED_LABEL == "6.0 / 6.1 / 7.0"

    doc7 = load_file(DATA7 / "h2o_optfreq.out")
    assert not any(n.code == "orca_version_untested" for n in doc7.notes)

    doc6 = load_file(DATA6 / "h2o_optfreq.out")
    assert not any(n.code == "orca_version_untested" for n in doc6.notes)

    text = (DATA7 / "h2o_optfreq.out").read_text(encoding="utf-8")
    p8 = tmp_path / "h2o_v8.out"
    p8.write_text(text.replace("Program Version 7.0.0", "Program Version 8.0.0", 1), encoding="utf-8")
    doc8 = load_file(p8)
    note = next(n for n in doc8.notes if n.code == "orca_version_untested")
    assert note.params["v"] == "8.0.0"
    assert note.params["tested"] == "6.0 / 6.1 / 7.0"


# ---------------------------------------------------------------- D1-2: integral approx & GPU
@pytest.mark.parametrize(
    "path, approx, gpu, ri_j, cosx, ri_jk",
    [
        (DATA7 / "h2o_optfreq.out", "RIJCOSX", False, True, True, False),
        (DATA6 / "h2o_optfreq.out", "RIJCOSX", False, True, True, False),
        (DATA7 / "gpu" / "caf_rijcosx.out", "RIJCOSX", False, True, True, False),
        (DATA7 / "gpu" / "caf_rijk_cpu.out", "RI-JK", False, False, False, True),
        (DATA7 / "gpu" / "caf_rijk_gpu.out", "RI-JK", True, False, False, True),
        (DATA7 / "gpu" / "caf_engrad_gpu.out", "RI-JK", True, False, False, True),
        (DATA6 / "benzene_optfreq.out", "", False, False, False, False),
        (DATA6 / "methods" / "m7_pbe_freq.out", "RI-J", False, True, False, False),
    ],
    ids=[
        "orca7_h2o_rijcosx",
        "orca6_h2o_rijcosx",
        "orca7_caf_rijcosx",
        "orca7_caf_rijk_cpu",
        "orca7_caf_rijk_gpu",
        "orca7_caf_engrad_gpu",
        "orca6_benzene_hf3c",
        "orca6_pbe_rij_only",
    ],
)
def test_integral_approx_and_gpu(path, approx, gpu, ri_j, cosx, ri_jk):
    r = parse_orca_output(path)
    assert r.integral_approx == approx
    assert r.uses_gpu is gpu

    f = facts_from_file(path)
    assert f.ri_j is ri_j
    assert f.cosx is cosx
    assert f.ri_jk is ri_jk
    assert f.gpu is gpu


def test_gpu_final_energies_and_engrad():
    r_cosx = parse_orca_output(DATA7 / "gpu" / "caf_rijcosx.out")
    assert r_cosx.final_energy == pytest.approx(-679.13745421033, abs=1e-12)

    r_cpu = parse_orca_output(DATA7 / "gpu" / "caf_rijk_cpu.out")
    assert r_cpu.final_energy == pytest.approx(-679.136724445587, abs=1e-12)

    r_gpu = parse_orca_output(DATA7 / "gpu" / "caf_rijk_gpu.out")
    assert r_gpu.final_energy == pytest.approx(-679.136724446696, abs=1e-12)

    r_grad = parse_orca_output(DATA7 / "gpu" / "caf_engrad_gpu.out")
    assert r_grad.final_energy == pytest.approx(-679.136726761923, abs=1e-12)
    assert "ENGRAD" in r_grad.job_types
    assert r_grad.terminated_normally is True
    assert r_grad.errors == []


def test_facts_gpu_from_method_block_case_insensitive():
    text_on = (
        "Program Version 7.0.0\n"
        "INPUT FILE\n"
        "==========\n"
        "|  1> ! PBE0 def2-SVP RI-JK\n"
        "|  2> %method usegpu TRUE end\n"
        "****END OF INPUT****\n"
    )
    assert facts_from_text(text_on).gpu is True

    text_off = text_on.replace("usegpu TRUE", "UseGPU false")
    assert facts_from_text(text_off).gpu is False
