"""ORCA 7.0.0 failure reasons (tests/data/orca700/failures): what the parser reports for each kind."""

from __future__ import annotations

from pathlib import Path

from orcanvas.gui.i18n import set_language
from orcanvas.gui.strings_extra import translate_error
from orcanvas.io.orca_out import parse_orca_output

DATA6 = Path(__file__).parent / "data" / "orca611"
DATA7 = Path(__file__).parent / "data" / "orca700"


def test_orca7_failure_bad_keyword():
    r = parse_orca_output(DATA7 / "failures" / "bad_keyword.out")
    assert r.terminated_normally is False
    assert any(e.code == "input_error" for e in r.errors)


def test_orca7_failure_scf_not_converged():
    r = parse_orca_output(DATA7 / "failures" / "h2o_scf_fail.out")
    assert r.terminated_normally is False
    assert any(e.code == "scf_not_converged" for e in r.errors)


def test_orca7_failure_xtb_missing():
    r = parse_orca_output(DATA7 / "failures" / "xtb_missing.out")
    assert r.terminated_normally is False
    assert [e.code for e in r.errors] == ["xtb_missing"]


def test_orca7_failure_killed_opt():
    r = parse_orca_output(DATA7 / "failures" / "killed_opt.out")
    assert r.terminated_normally is False
    assert r.errors == []
    assert r.opt_status == "incomplete"


def test_orca7_failure_intcheck_error():
    r = parse_orca_output(DATA7 / "failures" / "intcheck_error.out")
    assert r.terminated_normally is False
    assert len(r.errors) == 1
    assert r.errors[0].code == "orca_error"
    assert r.errors[0].detail == "ORCA_MAIN: Conventional integral mode not yet implemented for COSX!"

    # GUI error formatting works in both languages
    try:
        set_language("en")
        en = translate_error(r.errors[0].code, r.errors[0].detail)
        assert "ORCA error" in en and "Conventional integral mode not yet implemented for COSX!" in en
        set_language("zh_CN")
        zh = translate_error(r.errors[0].code, r.errors[0].detail)
        assert "ORCA 报错" in zh and "Conventional integral mode not yet implemented for COSX!" in zh
    finally:
        set_language("en")


def test_orca6_intcheck_error_unchanged():
    r = parse_orca_output(DATA6 / "intcheck_error.out")
    assert r.terminated_normally is False
    assert len(r.errors) == 1
    assert r.errors[0].code == "orca_error"
    assert "Incompatible choice for integral handling" in r.errors[0].detail
