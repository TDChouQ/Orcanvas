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
    # same major: the oldest one not older than the output, never an older one when a newer exists
    six = [OrcaInstall(id=v, version=v, tool=ToolConfig(path=f"/{v}/orca")) for v in ("6.0.0", "6.1.1", "6.2.0")]
    assert pick_install(six, "6.0.5").id == "6.1.1"
    assert pick_install(six, "6.1.1").id == "6.1.1"
    assert pick_install(six[:1], "6.1.1").id == "6.0.0"            # only an older 6 left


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


@pytest.mark.parametrize("written", [r"D:\ORCA_6_1_1\orca_plot", r'"D:\ORCA_6_1_1\orca_plot.exe"',
                                     r"D:\ORCA_6_1_1\sub\..\orca_plot.exe", "D://ORCA_6_1_1//orca_plot.exe"])
def test_windows_spellings_of_the_same_program_are_automatic(written: str):
    """Review G: no .exe, quotes, '..' and doubled slashes are the same program."""
    inst = OrcaInstall(id="w", version="6.1.1", tool=ToolConfig(mode="native", path=r"D:\ORCA_6_1_1\orca.exe"))
    s = Settings(orca_installs=[inst], default_orca="w")
    s.tools["orca_plot"] = ToolConfig(mode="native", path=written)
    assert not is_manual(s, "orca_plot")


def test_wsl_spellings_distribution_and_case():
    s = _settings(orca_plot=ToolConfig(mode="wsl", path="/home/user/apps//orca_7_0_0/./orca_plot", distro="Ubuntu"))
    assert not is_manual(s, "orca_plot")
    # another named distribution is another program, even at the same path
    s = _settings(orca_plot=ToolConfig(mode="wsl", path="/home/user/apps/orca_7_0_0/orca_plot", distro="Debian"))
    assert is_manual(s, "orca_plot")
    # empty = default distribution (what older settings wrote for the tools): still automatic
    s = _settings(orca_plot=ToolConfig(mode="wsl", path="/home/user/apps/orca_7_0_0/orca_plot"))
    assert not is_manual(s, "orca_plot")
    # case matters in WSL
    s = _settings(orca_plot=ToolConfig(mode="wsl", path="/home/user/apps/ORCA_7_0_0/orca_plot", distro="Ubuntu"))
    assert is_manual(s, "orca_plot")


@pytest.mark.skipif(__import__("sys").platform == "win32", reason="Linux native paths")
def test_linux_native_paths_keep_their_case():
    inst = OrcaInstall(id="l", version="7.0.0", tool=ToolConfig(mode="native", path="/opt/orca/orca"))
    s = Settings(orca_installs=[inst], default_orca="l")
    s.tools["orca_plot"] = ToolConfig(mode="native", path="/opt/ORCA/orca_plot")
    assert is_manual(s, "orca_plot")
    s.tools["orca_plot"] = ToolConfig(mode="native", path="/opt//orca/orca_plot")
    assert not is_manual(s, "orca_plot")


def test_bare_orca_command_gives_bare_tool_names():
    """'orca' on the PATH (WSL or native) must not become './orca_plot' in the result folder."""
    from orcanvas.runtime.companion import derive_companion_tool_path

    assert derive_companion_tool_path("orca", "orca_plot", "wsl") == "orca_plot"
    assert derive_companion_tool_path("orca", "orca_vpot", "native") == "orca_vpot"
    assert derive_companion_tool_path("orca.exe", "orca_plot", "native") == "orca_plot.exe"
    assert derive_companion_tool_path("/opt/orca/orca", "orca_plot", "wsl") == "/opt/orca/orca_plot"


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


#: what ORCA 7.0.0's orca_plot printed for an ORCA 6.1.1 .gbw: the same warning, then a normal plot
WARNING_THEN_PLOT_700_ON_611 = MISMATCH_611_ON_700.split("[file")[0].replace(
    "988912, 980912", "980912, 988912").replace("h2o7.gbw", "h2o.gbw") + """... the gbw file was successfully read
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
Enter a number: *** PLOTTING FINISHED ***
Output file: h2o.mo4a.cube
"""


def test_newer_orca_plot_reading_an_older_gbw_is_not_an_error(tmp_path, monkeypatch):
    """The warning alone must not stop a plot that works (regression found in review E)."""
    orca_plot.clear_menu_cache()
    cube = (DATA / "orca611" / "h2o_homo.mo4a.cube").read_bytes()

    def run(cfg, args, cwd, *, input_text=None, timeout=600.0, cancel=None, low_priority=True,
            max_output_bytes=None):
        if "12" in (input_text or "").split() and not (input_text or "").startswith("13"):
            (Path(cwd) / "h2o.mo4a.cube").write_bytes(cube)
        return subprocess.CompletedProcess([cfg.path, *args], 0, WARNING_THEN_PLOT_700_ON_611, "")

    monkeypatch.setattr(orca_plot, "run_tool", run)
    gbw = tmp_path / "h2o.gbw"
    gbw.write_bytes(b"gbw")
    got = plot_mo_cube(ToolConfig(mode="native", path="/fake/orca700/orca_plot"), gbw, 4, grid=30, reuse=False)
    assert got == tmp_path / "h2o.mo4a.cube" and got.read_bytes() == cube
    orca_plot.clear_menu_cache()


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


def test_orca_vpot_reports_gbw_from_another_version_and_cleans_up(tmp_path, monkeypatch):
    """orca_vpot needs the same version (7.0.0's fails on a 6.1.1 .gbw) and leaves <stem>.SHARKINP.tmp,
    which makes the next orca_vpot fail. It runs in its own folder, so that file goes with the folder and
    the result folder's own files (a running job's SHARKINP.tmp included) stay untouched."""
    seen = {}

    def run(cfg, args, cwd, *, input_text=None, timeout=600.0, cancel=None, low_priority=True,
            max_output_bytes=None):
        seen["cwd"] = Path(cwd)
        seen["files"] = sorted(p.name for p in Path(cwd).iterdir())
        (Path(cwd) / "h2o.SHARKINP.tmp").write_text("x")
        return subprocess.CompletedProcess([cfg.path, *args], 126, MISMATCH_611_ON_700.replace("plots", "potential")
                                           + "Error (SharkBasis): The shell pair pointer for this basis set is zero.", "")

    monkeypatch.setattr(orca_plot, "run_tool", run)
    gbw = tmp_path / "h2o.gbw"
    gbw.write_bytes(b"gbw")
    (tmp_path / "h2o.densities").write_text("x")
    (tmp_path / "h2o.densitiesinfo").write_text("x")
    (tmp_path / "h2o.tmp0").write_text("a running ORCA job's file")   # not ours: must stay
    (tmp_path / "h2o.SHARKINP.tmp").write_text("running job")         # nor this one
    with pytest.raises(OrcaPlotError) as exc:
        esp_on_points(ToolConfig(mode="native", path="/fake/orca700/orca_vpot"), gbw, [[0.0, 0.0, 0.0]])
    assert exc.value.code == "gbw_version_vpot"
    assert seen["cwd"].parent == tmp_path and seen["cwd"].name.startswith(".orcanvas_vpot_")
    assert seen["files"] == ["h2o.densities", "h2o.densitiesinfo", "h2o.gbw", "points.txt"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["h2o.SHARKINP.tmp", "h2o.densities", "h2o.densitiesinfo", "h2o.gbw", "h2o.tmp0"]
    assert (tmp_path / "h2o.SHARKINP.tmp").read_text() == "running job"
    assert gbw.read_bytes() == b"gbw"


def test_orca_vpot_timeout_and_missing_program_leave_no_scratch_files(tmp_path, monkeypatch):
    gbw = tmp_path / "job.gbw"
    gbw.write_bytes(b"gbw")
    (tmp_path / "job.densities").write_text("x")
    (tmp_path / "job.densitiesinfo").write_text("x")

    def timeout(cfg, args, cwd, **kw):
        (Path(cwd) / args[3]).write_text("partial")
        raise subprocess.TimeoutExpired(args, 1)

    for fake, code in ((timeout, "timeout"), (lambda *a, **k: (_ for _ in ()).throw(OSError("nope")), "failed")):
        monkeypatch.setattr(orca_plot, "run_tool", fake)
        with pytest.raises(OrcaPlotError) as exc:
            esp_on_points(ToolConfig(mode="native", path="/x/orca_vpot"), gbw, [[0.0, 0.0, 0.0]])
        assert exc.value.code == code
        assert sorted(p.name for p in tmp_path.iterdir()) == ["job.densities", "job.densitiesinfo", "job.gbw"]


@pytest.mark.parametrize("lang", ["en", "zh_CN"])
def test_gbw_version_message(lang):
    set_language(lang)
    msg = tr("orb.err.gbw_version", gbw="7.0.0", tool="6.1.1")
    assert "7.0.0" in msg and "6.1.1" in msg and "orca_plot" in msg
    vmsg = tr("orb.err.gbw_version_vpot", gbw="6.1.1", tool="7.0.0")
    assert "6.1.1" in vmsg and "7.0.0" in vmsg and "orca_vpot" in vmsg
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
    # the electrostatic potential names the orca_vpot's version
    panel._vpot_version = "6.0.4"
    panel._on_plot_failed("gbw_version_vpot", "Error (SharkBasis)")
    assert "6.0.4" in panel.lbl_orb_status.text() and "orca_vpot" in panel.lbl_orb_status.text()
    # fixed tools still work as before
    panel.set_tool_config(ToolConfig(path="/x/orca_plot"))
    panel.set_document(load_file(tmp_path / "h7.out"))
    assert panel._tool.path == "/x/orca_plot"


# ------------------------------------------------------------------ paths filled in by older settings (review E)
SETTINGS_06_NATIVE = {
    "version": 1,
    "tools": {"orca": {"mode": "native", "path": r"C:\ORCA_6.1.1\orca.exe"},
              "orca_plot": {"mode": "native", "path": r"C:\ORCA_6.1.1\orca_plot.exe"},
              "orca_vpot": {"mode": "native", "path": r"C:\ORCA_6.1.1\orca_vpot.exe"},
              "orca_2mkl": {"mode": "native", "path": r"D:\my_tools\orca_2mkl.exe"}},
}


def test_upgrade_from_06_then_change_the_installation_to_orca7():
    """Settings from 0.6 carry auto-filled paths; after the ORCA path changes they must not pin 6.1.1."""
    s = Settings.from_dict(SETTINGS_06_NATIVE)
    assert s.tools["orca_plot"].path == "" and s.tools["orca_vpot"].path == ""     # automatic now
    assert s.tools["orca_2mkl"].path == r"D:\my_tools\orca_2mkl.exe"               # set by hand: kept
    inst = s.orca_installs[0]
    inst.tool = ToolConfig(mode="native", path=r"C:\ORCA_7.0.0\orca.exe")
    inst.version = "7.0.0"
    plot, vpot = resolve_plot_tools(s, "7.0.0")
    assert not plot.manual and plot.cfg.path.lower() == r"c:\orca_7.0.0\orca_plot.exe"
    assert vpot.cfg.path.lower() == r"c:\orca_7.0.0\orca_vpot.exe"
    again = Settings.from_dict(s.to_dict())
    assert again.tools["orca_plot"].path == "" and again.tools["orca_2mkl"].path == r"D:\my_tools\orca_2mkl.exe"


def test_settings_dialog_keeps_tool_paths_empty_after_removing_an_installation(qtbot):
    from orcanvas.gui.dialogs.settings import SettingsDialog

    # native installations: the run-mode list offers WSL on Windows only
    native = [OrcaInstall(id=i.id, name=i.name, version=i.version,
                          tool=ToolConfig(mode="native", path=i.tool.path)) for i in _installs()]
    s = Settings(orca_installs=native, default_orca="i6")
    s.tools["orca_plot"] = companion_config(native[0].tool, "orca_plot")          # as older dialogs wrote it
    s = Settings.from_dict(s.to_dict())
    dlg = SettingsDialog(s, initial_tab=1)
    qtbot.addWidget(dlg)
    assert dlg.tool_groups["orca_plot"].edit_path.text() == ""
    assert dlg.tool_groups["orca_plot"].edit_path.placeholderText() == tr("settings.tool.companion_auto_placeholder")
    dlg.orca_list.setCurrentRow(0)
    dlg._remove_orca_install()
    out = dlg.to_settings()
    assert all(i.version != "6.1.1" for i in out.orca_installs)
    for name in ("orca_plot", "orca_vpot", "orca_2mkl"):
        assert out.tools[name].path == ""
    # native paths: Windows writes them with backslashes
    assert resolve_plot_tools(out, "7.0.0")[0].cfg.path.replace("\\", "/").endswith("orca_7_0_0/orca_plot")
