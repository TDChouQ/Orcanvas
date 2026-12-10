"""orca_plot / orca_vpot follow the ORCA version of the output (ORCA 6.1.1 tools cannot read 7.0.0 files)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from orcanvas.gui.i18n import set_language, tr
from orcanvas.runtime import orca_plot
from orcanvas.runtime.companion import (
    companion_config,
    gbw_version_mismatch,
    is_manual,
    pick_install,
    resolve_plot_tools,
    resolve_tool,
)
from orcanvas.runtime.orca_installs import OrcaInstall
from orcanvas.runtime.orca_plot import OrcaPlotError, esp_on_points, plot_mo_cube
from orcanvas.runtime.settings import Settings
from orcanvas.runtime.tools import ToolConfig

DATA = Path(__file__).parent / "data"

#: what ORCA 6.1.1's orca_plot printed for an ORCA 7.0.0 .gbw (Orcanvas_review, 2026-12-10)
MISMATCH_611_ON_700 = """\
-----------------------------------------------------------------------
Entering interactive generation of plots ...
GBW-file   : h2o7.gbw


WARNING!!!!!!!
Your GBWFile is either corrupt or from a different ORCA version!
Please be VERY careful with your calculation results!!!

Data_size, sizeof( TOrcaInfo ): 988912, 980912
[file orca_tools/qcmem.cpp, line 957]:  OUT OF MEMORY ERROR!
"""

ENV6, ENV7 = "source ~/env/orca.sh", "source ~/env/orca7.sh"


def _installs() -> list[OrcaInstall]:
    return [
        OrcaInstall(id="i6", name="ORCA 6.1.1", version="6.1.1",
                    tool=ToolConfig(mode="wsl", path="/home/user/apps/orca.6.1.1/orca", distro="Ubuntu", env_setup=ENV6)),
        OrcaInstall(id="i7", name="ORCA 7.0.0", version="7.0.0",
                    tool=ToolConfig(mode="wsl", path="/home/user/apps/orca_7_0_0/orca", distro="Ubuntu", env_setup=ENV7)),
        OrcaInstall(id="i7g", name="ORCA 7.0.0 GPU", version="7.0.0",
                    tool=ToolConfig(mode="wsl", path="/home/user/apps/orca_7_0_0_gpu/orca", distro="Ubuntu")),
    ]


def _settings(default: str = "i6", **tools: ToolConfig) -> Settings:
    s = Settings(orca_installs=_installs(), default_orca=default)
    for k, v in tools.items():
        s.tools[k] = v
    return s


def test_pick_install_by_output_version():
    inst = _installs()
    assert pick_install(inst, "7.0.0", "i6").id == "i7"         # exact version, first one listed
    assert pick_install(inst, "6.1.1", "i7").id == "i6"
    assert pick_install(inst, "6.0.1", "i7").id == "i6"         # same major
    assert pick_install(inst, "7.1.0", "i6").id == "i7"         # same major, newest
    assert pick_install(inst, "8.0.0", "i6").id == "i7"         # newest reads older files
    assert pick_install(inst, "5.0.4", "i6").id == "i7"
    assert pick_install(inst, None, "i6").id == "i6"            # unknown: the default
    assert pick_install(inst, "", "i7g").id == "i7g"
    assert pick_install([], "7.0.0") is None
    unknown_only = [OrcaInstall(id="u", tool=ToolConfig(path="/o/orca"))]
    assert pick_install(unknown_only, "7.0.0").id == "u"


def test_resolve_follows_output_version_with_default_611():
    s = _settings(default="i6")
    plot, vpot = resolve_plot_tools(s, "7.0.0")
    assert plot.cfg.path == "/home/user/apps/orca_7_0_0/orca_plot" and plot.cfg.env_setup == ENV7
    assert plot.cfg.mode == "wsl" and plot.cfg.distro == "Ubuntu"
    assert vpot.cfg.path == "/home/user/apps/orca_7_0_0/orca_vpot" and vpot.version == "7.0.0"
    plot6, vpot6 = resolve_plot_tools(s, "6.1.1")
    assert plot6.cfg.path == "/home/user/apps/orca.6.1.1/orca_plot" and plot6.cfg.env_setup == ENV6
    assert vpot6.cfg.path.endswith("orca.6.1.1/orca_vpot") and not plot6.manual
    assert resolve_tool(s, "orca_2mkl", "7.0.0").cfg.path == "/home/user/apps/orca_7_0_0/orca_2mkl"


def test_resolve_with_default_700_still_uses_611_for_611_outputs():
    s = _settings(default="i7")
    assert resolve_plot_tools(s, "6.1.1")[0].cfg.path.endswith("orca.6.1.1/orca_plot")
    assert resolve_plot_tools(s, "7.0.0")[0].cfg.path.endswith("orca_7_0_0/orca_plot")


def test_paths_filled_in_from_an_installation_stay_automatic():
    """The settings dialog fills orca_plot from the default ORCA; that is not a manual choice."""
    derived6 = companion_config(_installs()[0].tool, "orca_plot")
    s = _settings(default="i6", orca_plot=derived6)
    assert not is_manual(s, "orca_plot")
    assert resolve_plot_tools(s, "7.0.0")[0].cfg.path.endswith("orca_7_0_0/orca_plot")


def test_manual_path_is_used_for_every_file_and_vpot_follows_it():
    s = _settings(orca_plot=ToolConfig(mode="wsl", path="/opt/my_orca/orca_plot", env_setup="module load orca"))
    assert is_manual(s, "orca_plot")
    plot, vpot = resolve_plot_tools(s, "7.0.0")
    assert plot.manual and plot.cfg.path == "/opt/my_orca/orca_plot" and plot.version == ""
    assert vpot.manual and vpot.cfg.path == "/opt/my_orca/orca_vpot" and vpot.cfg.env_setup == "module load orca"


def test_native_paths_compare_without_case_or_slash_differences():
    inst = OrcaInstall(id="w", version="6.1.1", tool=ToolConfig(mode="native", path=r"D:\ORCA_6_1_1\orca.exe"))
    s = Settings(orca_installs=[inst], default_orca="w")
    s.tools["orca_plot"] = ToolConfig(mode="native", path="d:/orca_6_1_1/ORCA_PLOT.exe")
    assert not is_manual(s, "orca_plot")


def test_empty_paths_and_no_installation_use_legacy_orca_or_nothing():
    s = Settings()
    assert resolve_plot_tools(s, "7.0.0")[0].cfg.path == ""
    s.tools["orca"] = ToolConfig(mode="wsl", path="/home/user/orca_6_1_1/orca")
    s.orca_installs = []
    assert resolve_tool(s, "orca_plot", "6.1.1").cfg.path == "/home/user/orca_6_1_1/orca_plot"


def test_gbw_version_mismatch_markers():
    assert gbw_version_mismatch(MISMATCH_611_ON_700)
    assert gbw_version_mismatch("Data_size, sizeof( TOrcaInfo ): 1, 2")
    assert not gbw_version_mismatch("Enter a number:")
    assert not gbw_version_mismatch("")


def _fake_tool(stdout: str):
    def run(cfg, args, cwd, *, input_text=None, timeout=600.0, cancel=None, low_priority=True, max_output_bytes=None):
        return subprocess.CompletedProcess([cfg.path, *args], 12, stdout, "")
    return run


def test_orca_plot_reports_gbw_from_another_version(tmp_path, monkeypatch):
    orca_plot.clear_menu_cache()
    monkeypatch.setattr(orca_plot, "run_tool", _fake_tool(MISMATCH_611_ON_700))
    gbw = tmp_path / "h2o7.gbw"
    gbw.write_bytes(b"gbw")
    with pytest.raises(OrcaPlotError) as exc:
        plot_mo_cube(ToolConfig(mode="native", path="/fake/orca611/orca_plot"), gbw, 4, reuse=False)
    assert exc.value.code == "gbw_version"
    assert not list(tmp_path.glob("*.cube"))
    orca_plot.clear_menu_cache()


def test_orca_vpot_reports_gbw_from_another_version(tmp_path, monkeypatch):
    monkeypatch.setattr(orca_plot, "run_tool", _fake_tool(MISMATCH_611_ON_700.replace("plots", "potential")))
    gbw = tmp_path / "h2o7.gbw"
    gbw.write_bytes(b"gbw")
    (tmp_path / "h2o7.densitiesinfo").write_text("x")
    with pytest.raises(OrcaPlotError) as exc:
        esp_on_points(ToolConfig(mode="native", path="/fake/orca611/orca_vpot"), gbw, [[0.0, 0.0, 0.0]])
    assert exc.value.code == "gbw_version"
    assert not list(tmp_path.glob("*orcanvas_vpot*"))


@pytest.mark.parametrize("lang", ["en", "zh_CN"])
def test_gbw_version_message(lang):
    set_language(lang)
    msg = tr("orb.err.gbw_version", gbw="7.0.0", tool="6.1.1")
    assert "7.0.0" in msg and "6.1.1" in msg and "orca_plot" in msg
    assert tr("settings.companion_auto_note") != "settings.companion_auto_note"
    set_language("en")


def test_orbitals_panel_picks_tools_per_output(qtbot, tmp_path):
    from orcanvas.gui.panels.orbitals import OrbitalsPanel
    from orcanvas.io.registry import load_file

    shutil.copy(DATA / "orca700" / "h2o_optfreq.out", tmp_path / "h7.out")
    shutil.copy(DATA / "orca611" / "h2o_optfreq.out", tmp_path / "h6.out")
    for stem in ("h7", "h6"):
        (tmp_path / f"{stem}.gbw").write_bytes(b"x")
    s = _settings(default="i6")
    panel = OrbitalsPanel()
    qtbot.addWidget(panel)
    panel.set_tool_resolver(lambda ver: resolve_plot_tools(s, ver))
    panel.set_document(load_file(tmp_path / "h7.out"))
    assert panel._tool.path.endswith("orca_7_0_0/orca_plot") and panel._vpot.path.endswith("orca_7_0_0/orca_vpot")
    assert panel.btn_plot.isEnabled() and "7.0.0" in panel.btn_plot.toolTip()
    panel.set_document(load_file(tmp_path / "h6.out"))
    assert panel._tool.path.endswith("orca.6.1.1/orca_plot")
    # a failure from a version mismatch names both versions
    set_language("en")
    panel.set_document(load_file(tmp_path / "h7.out"))
    panel._tool_version = "6.1.1"
    panel._on_plot_failed("gbw_version", "OUT OF MEMORY ERROR")
    text = panel.lbl_orb_status.text()
    assert "ORCA 7.0.0" in text and "ORCA 6.1.1" in text and "OUT OF MEMORY" not in text
    # fixed tools still work as before
    panel.set_tool_config(ToolConfig(path="/x/orca_plot"))
    panel.set_document(load_file(tmp_path / "h7.out"))
    assert panel._tool.path == "/x/orca_plot"
