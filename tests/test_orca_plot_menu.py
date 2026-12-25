"""Tests for ORCA 6 / ORCA 7 orca_plot menu parsing, probing, caching, and runaway guards."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

from orcanvas.gui.i18n import TRANSLATIONS
from orcanvas.runtime import orca_plot
from orcanvas.runtime.orca_plot import (
    DEFAULT_MENU,
    EXPECTED_MENU,
    OrcaPlotError,
    cis_answers,
    clear_menu_cache,
    density_answers,
    get_menu,
    menu_mismatch,
    mo_answers,
    parse_menu,
    plot_cis_density,
    plot_density_cube,
    plot_mo_cube,
)
from orcanvas.runtime.tools import ToolConfig, ToolOutputLimitExceeded, run_tool

DATA = Path(__file__).parent / "data" / "orca611"

MENU_611 = """\
Current-settings:
       1 - Enter type of plot
       2 - Enter no of orbital to plot
       3 - Enter operator of orbital (0=alpha,1=beta)
       4 - Enter number of grid intervals
       5 - Select output file format
       6 - Plot CIS/TD-DFT difference densities
       7 - Plot CIS/TD-DFT transition densities
       8 - Set AO(=1) vs MO(=0) to plot
       9 - List all available densities
      10 - Perform Density Algebraic Operations

      11 - Generate the plot
      12 - exit this program
Enter a number: """

MENU_700 = """\
Current-settings:
       1 - Enter type of plot
       2 - Enter no of orbital to plot
       3 - Enter operator of orbital (0=alpha,1=beta)
       4 - Enter number of grid intervals
       5 - Enter grid boundaries
       6 - Select output file format
       7 - Plot CIS/TD-DFT difference densities
       8 - Plot CIS/TD-DFT transition densities
       9 - Set AO(=1) vs MO(=0) to plot
      10 - List all available densities
      11 - Perform Density Algebraic Operations

      12 - Generate the plot
      13 - exit this program
Enter a number: """

PLOT_TYPE_SUBMENU = """\
       1 - molecular orbital
       2 - (scf) electron density
       3 - (scf) spin density
       4 - natural orbitals
       5 - corresponding orbitals
       6 - atomic orbital
       7 - mdci electron density
       8 - mdci spin density
       9 - oo-ri-mp2 density
      10 - oo-ri-mp2 spin density
      11 - mp2 relaxed density
      12 - mp2 unrelaxed density
      13 - mp2 relaxed spin density
Enter a number: """


@pytest.fixture(autouse=True)
def _clean_menu_cache():
    clear_menu_cache()
    yield
    clear_menu_cache()


def _make_wrapper(tmp_path: Path, name: str, script_body: str) -> ToolConfig:
    script = tmp_path / f"{name}.py"
    script.write_text(script_body, encoding="utf-8")
    if sys.platform == "win32":
        exe = tmp_path / f"{name}.bat"
        exe.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        exe = tmp_path / name
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        exe.chmod(0o755)
    return ToolConfig(mode="native", path=str(exe))


# --------------------------------------------------------------------------- parsing & mismatch
def test_parse_menu_orca6_and_orca7():
    assert set(EXPECTED_MENU) == {
        "type", "orbital", "operator", "grid", "diff", "trans", "generate", "exit",
    }
    m6 = parse_menu(MENU_611)
    assert m6 == DEFAULT_MENU == {
        "type": 1,
        "orbital": 2,
        "operator": 3,
        "grid": 4,
        "diff": 6,
        "trans": 7,
        "generate": 11,
        "exit": 12,
    }
    m7 = parse_menu(MENU_700)
    assert m7 == {
        "type": 1,
        "orbital": 2,
        "operator": 3,
        "grid": 4,
        "diff": 7,
        "trans": 8,
        "generate": 12,
        "exit": 13,
    }


def test_parse_menu_ignores_submenus_and_repeated_menus():
    combined_6 = MENU_611 + "\n1\n" + PLOT_TYPE_SUBMENU + "\n" + MENU_611
    combined_7 = MENU_700 + "\n1\n" + PLOT_TYPE_SUBMENU + "\n" + MENU_700
    assert parse_menu(combined_6) == DEFAULT_MENU
    assert parse_menu(combined_7)["generate"] == 12
    assert parse_menu(combined_7)["exit"] == 13
    assert menu_mismatch(combined_6) == ""
    assert menu_mismatch(combined_7) == ""


def test_menu_mismatch_accepts_both_versions_and_flags_missing_roles():
    assert menu_mismatch(MENU_611) == ""
    assert menu_mismatch(MENU_700) == ""
    assert menu_mismatch("") == ""
    assert menu_mismatch("no menu printed here") == ""

    no_gen = MENU_700.replace("12 - Generate the plot\n", "")
    msg = menu_mismatch(no_gen)
    assert "generate" in msg


def test_parse_menu_missing_generate_raises_with_menu_text():
    no_gen = MENU_700.replace("12 - Generate the plot\n", "")
    with pytest.raises(OrcaPlotError) as err:
        parse_menu(no_gen)
    assert err.value.code == "menu"
    assert "generate" in err.value.detail
    assert "enter type of plot" in err.value.detail
    assert "exit this program" in err.value.detail


def test_parse_menu_empty_raises():
    with pytest.raises(OrcaPlotError) as err:
        parse_menu("nothing here")
    assert err.value.code == "menu"


# --------------------------------------------------------------------------- answer builders
def test_answers_for_orca7_and_orca6():
    m6 = parse_menu(MENU_611)
    m7 = parse_menu(MENU_700)

    # Default (no menu passed) and explicit 6.1.1 match the exact historic strings
    assert mo_answers(7, "beta", 80) == "2\n7\n3\n1\n4\n80\n11\n12\n"
    assert mo_answers(7, "beta", 80, m6) == "2\n7\n3\n1\n4\n80\n11\n12\n"
    assert density_answers("eldens", 60) == "1\n2\ny\n4\n60\n11\n12\n"
    assert density_answers("eldens", 60, m6) == "1\n2\ny\n4\n60\n11\n12\n"
    assert density_answers("spindens", 50) == "1\n3\ny\n4\n50\n11\n12\n"
    assert cis_answers("diff", 1, 60) == "4\n60\n6\ny\n1\n12\n"
    assert cis_answers("diff", 1, 60, m6) == "4\n60\n6\ny\n1\n12\n"
    assert cis_answers("trans", 3, 40) == "4\n40\n7\ny\n3\n12\n"
    assert cis_answers("trans", 3, 40, m6) == "4\n40\n7\ny\n3\n12\n"

    # ORCA 7.0.0 mapping uses 2, 3, 4, 12, 13 and 7/8
    assert mo_answers(4, "alpha", 60, m7) == "2\n4\n3\n0\n4\n60\n12\n13\n"
    assert mo_answers(7, "beta", 80, m7) == "2\n7\n3\n1\n4\n80\n12\n13\n"
    assert density_answers("eldens", 60, m7) == "1\n2\ny\n4\n60\n12\n13\n"
    assert density_answers("spindens", 50, m7) == "1\n3\ny\n4\n50\n12\n13\n"
    assert cis_answers("diff", 1, 60, m7) == "4\n60\n7\ny\n1\n13\n"
    assert cis_answers("trans", 3, 40, m7) == "4\n40\n8\ny\n3\n13\n"


# --------------------------------------------------------------------------- probe cache & dispatch
def test_probe_cache_called_once_per_tool_config(tmp_path, monkeypatch):
    m7 = parse_menu(MENU_700)
    calls: list[tuple[str, str, str, str]] = []

    def fake_probe(cfg: ToolConfig, gbw: Path, *, timeout: float = 30.0, cancel=None):
        calls.append((cfg.mode, cfg.path, cfg.distro, cfg.env_setup))
        return dict(m7)

    monkeypatch.setattr(orca_plot, "probe_menu", fake_probe)

    gbw = tmp_path / "h2o.gbw"
    gbw.write_bytes(b"gbw")
    cfg_a = ToolConfig(mode="native", path="/opt/orca7/orca_plot")
    cfg_a_same = ToolConfig(mode="native", path="/opt/orca7/orca_plot")
    cfg_b = ToolConfig(mode="native", path="/opt/orca6/orca_plot")
    cfg_wsl = ToolConfig(mode="wsl", path="/opt/orca7/orca_plot", distro="Ubuntu", env_setup="source ~/e")

    assert get_menu(cfg_a, gbw) == m7
    assert get_menu(cfg_a_same, gbw) == m7
    assert len(calls) == 1

    assert get_menu(cfg_b, gbw) == m7
    assert len(calls) == 2

    assert get_menu(cfg_wsl, gbw) == m7
    assert get_menu(cfg_wsl, gbw) == m7
    assert len(calls) == 3


def test_plot_functions_use_probed_orca7_menu_and_cache(tmp_path, monkeypatch):
    m7 = parse_menu(MENU_700)
    probe_calls = 0
    sent_inputs: list[str] = []

    def fake_probe(cfg: ToolConfig, gbw: Path, *, timeout: float = 30.0, cancel=None):
        nonlocal probe_calls
        probe_calls += 1
        return dict(m7)

    sample_cube = (DATA / "h2o_homo.mo4a.cube").read_bytes()

    def fake_run_tool(cfg, args, cwd, *, input_text=None, timeout=600.0, cancel=None,
                      low_priority=True, max_output_bytes=None):
        assert max_output_bytes is not None and max_output_bytes > 0
        sent_inputs.append(input_text or "")
        tokens = (input_text or "").split()
        cwd_p = Path(cwd)
        stem = Path(args[0]).stem
        if "1" in tokens and tokens[0] == "1":
            (cwd_p / f"{stem}.eldens.cube").write_bytes(sample_cube)
        elif "7" in tokens and tokens[0] == "4":
            (cwd_p / f"{stem}.cisdp01.cube").write_bytes(sample_cube)
        elif "8" in tokens and tokens[0] == "4":
            (cwd_p / f"{stem}.cistp02.cube").write_bytes(sample_cube)
        else:
            (cwd_p / f"{stem}.mo4a.cube").write_bytes(sample_cube)
        return subprocess.CompletedProcess([cfg.path, *args], 0, MENU_700, "")

    monkeypatch.setattr(orca_plot, "probe_menu", fake_probe)
    monkeypatch.setattr(orca_plot, "run_tool", fake_run_tool)

    gbw = tmp_path / "h2o.gbw"
    gbw.write_bytes(b"gbw")
    (tmp_path / "h2o.densities").write_text("x")
    (tmp_path / "h2o.densitiesinfo").write_text("x")
    (tmp_path / "h2o.cis").write_bytes(b"cis")
    cfg = ToolConfig(mode="native", path="/fake/orca7/orca_plot")

    plot_mo_cube(cfg, gbw, 4, "alpha", grid=30, reuse=False)
    plot_density_cube(cfg, gbw, "eldens", grid=30, reuse=False)
    plot_cis_density(cfg, gbw, 1, "diff", grid=30, reuse=False)
    plot_cis_density(cfg, gbw, 2, "trans", grid=30, reuse=False)

    assert probe_calls == 1
    assert sent_inputs[0] == "2\n4\n3\n0\n4\n30\n12\n13\n13\n13\n"
    assert sent_inputs[1] == "1\n2\ny\n4\n30\n12\n13\n13\n13\n"
    assert sent_inputs[2] == "4\n30\n7\ny\n1\n13\n13\n13\n"
    assert sent_inputs[3] == "4\n30\n8\ny\n2\n13\n13\n13\n"


# --------------------------------------------------------------------------- end-to-end stand-in & runaway guard
def test_standin_orca7_probe_and_plot_end_to_end(tmp_path):
    """A stand-in ORCA 7.0.0 binary: probe sends 13\\n12\\n once, plot uses 12/13 and writes cube."""
    sample_cube = DATA / "h2o_homo.mo4a.cube"
    log = tmp_path / "invocations.log"
    script = f"""\
import sys
from pathlib import Path

MENU = {MENU_700!r}
gbw = Path(sys.argv[1])
data = sys.stdin.read()
with open({str(log)!r}, "a", encoding="utf-8") as fh:
    fh.write(repr(data) + "\\n")
sys.stdout.write(MENU)
tokens = data.split()
mo = 0
op = 0
i = 0
while i < len(tokens):
    t = tokens[i]
    if t == "13":
        break
    if t == "2" and i + 1 < len(tokens):
        mo = int(tokens[i + 1]); i += 2; continue
    if t == "3" and i + 1 < len(tokens):
        op = int(tokens[i + 1]); i += 2; continue
    if t == "4" and i + 1 < len(tokens):
        i += 2; continue
    if t == "12":
        out = gbw.with_name(f"{{gbw.stem}}.mo{{mo}}{{'ab'[op]}}.cube")
        out.write_bytes(Path({str(sample_cube)!r}).read_bytes())
    i += 1
"""
    cfg = _make_wrapper(tmp_path, "fake_orca7_plot", script)
    work = tmp_path / "work"
    work.mkdir()
    gbw = work / "h2o.gbw"
    gbw.write_bytes(b"gbw")

    p1 = plot_mo_cube(cfg, gbw, 4, "alpha", grid=30, reuse=False)
    assert p1 == work / "h2o.mo4a.cube" and p1.is_file()
    p2 = plot_mo_cube(cfg, gbw, 5, "alpha", grid=30, reuse=False)
    assert p2 == work / "h2o.mo5a.cube" and p2.is_file()

    lines = log.read_text(encoding="utf-8").splitlines()
    # 1st call: probe ("13\n12\n"), 2nd call: MO 4, 3rd call: MO 5 (no second probe)
    assert len(lines) == 3
    assert lines[0] == repr("13\n12\n")
    assert lines[1] == repr("2\n4\n3\n0\n4\n30\n12\n13\n13\n13\n")
    assert lines[2] == repr("2\n5\n3\n0\n4\n30\n12\n13\n13\n13\n")


def test_runaway_output_is_capped_and_killed_quickly(tmp_path):
    """A runaway orca_plot that loops printing its menu on EOF is killed instead of exhausting RAM."""
    script = f"""\
import sys
chunk = {MENU_700!r}
while True:
    sys.stdout.write(chunk)
    sys.stdout.flush()
"""
    cfg = _make_wrapper(tmp_path, "runaway_plot", script)
    t0 = time.monotonic()
    with pytest.raises(ToolOutputLimitExceeded) as err:
        run_tool(cfg, [], tmp_path, input_text="1\n", timeout=30.0, max_output_bytes=16384)
    elapsed = time.monotonic() - t0
    assert elapsed < 10.0
    assert "Enter type of plot" in err.value.stdout
    assert len(err.value.stdout.encode("utf-8")) <= 16384

    # In plot_mo_cube, a runaway binary still terminates cleanly with OrcaPlotError
    gbw = tmp_path / "h2o.gbw"
    gbw.write_bytes(b"gbw")
    t1 = time.monotonic()
    with pytest.raises(OrcaPlotError) as perr:
        plot_mo_cube(cfg, gbw, 4, grid=30, reuse=False)
    assert time.monotonic() - t1 < 15.0
    assert perr.value.code == "failed"


def test_i18n_menu_error_keys_exist():
    for lang in ("zh_CN", "en"):
        assert TRANSLATIONS[lang].get("orb.err.menu")
        assert TRANSLATIONS[lang].get("orb.err.menu_changed")
