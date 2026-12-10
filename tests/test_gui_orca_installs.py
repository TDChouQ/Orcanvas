"""GUI tests for multiple ORCA installations across SettingsDialog, JobSetupDialog, MainWindow, and RemoteProfilesDialog."""

from __future__ import annotations

from pathlib import Path
import subprocess

from PySide6.QtWidgets import QFileDialog

from orcanvas.gui.dialogs import settings as settings_mod
from orcanvas.gui.dialogs.job_setup import JobSetupDialog
from orcanvas.gui.dialogs.remote import RemoteProfilesDialog
from orcanvas.gui.dialogs.settings import SettingsDialog
from orcanvas.gui.i18n import set_language
from orcanvas.gui.main_window import MainWindow
from orcanvas.io.xyz import read_xyz
from orcanvas.runtime.orca_installs import OrcaInstall
from orcanvas.runtime.remote import RemoteProfile
from orcanvas.runtime.settings import Settings
from orcanvas.runtime.tools import ToolConfig

DATA = Path(__file__).parent / "data" / "orca611"


def _water():
    return read_xyz(DATA / "h2o_optfreq.xyz")[0].molecule


# ------------------------------------------------------------------ SettingsDialog
def test_settings_dialog_two_installs_roundtrip_and_change_default(qtbot, tmp_path: Path):
    set_language("en")
    i6 = OrcaInstall(
        name="ORCA 6.1.1",
        tool=ToolConfig(mode="native", path="/opt/orca6/orca"),
        version="6.1.1",
    )
    i7 = OrcaInstall(
        name="ORCA 7.0.0",
        tool=ToolConfig(mode="native", path="/opt/orca7/orca", env_setup="source ~/orca7.sh"),
        version="7.0.0",
    )
    s = Settings(orca_installs=[i6, i7], default_orca=i6.id, last_orca=i7.id)
    dlg = SettingsDialog(s, distros=["Ubuntu"])
    qtbot.addWidget(dlg)

    assert dlg.orca_list.count() == 2
    assert "6.1.1" in dlg.orca_list.item(0).text() and "default" in dlg.orca_list.item(0).text()
    assert "7.0.0" in dlg.orca_list.item(1).text() and "default" not in dlg.orca_list.item(1).text()

    # Select second install and make it default
    dlg.orca_list.setCurrentRow(1)
    assert dlg.edit_orca_name.text() == "ORCA 7.0.0"
    assert dlg.tool_groups["orca"].edit_path.text() == "/opt/orca7/orca"
    assert dlg.btn_orca_default.isEnabled()
    dlg.btn_orca_default.click()

    assert "default" not in dlg.orca_list.item(0).text()
    assert "default" in dlg.orca_list.item(1).text()
    assert not dlg.btn_orca_default.isEnabled()

    out = dlg.to_settings()
    assert out.default_orca == i7.id
    assert out.last_orca == i7.id
    assert out.tools["orca"].path == "/opt/orca7/orca"
    assert len(out.orca_installs) == 2

    cfg_path = tmp_path / "settings.json"
    out.save(cfg_path)
    reloaded = Settings.load(cfg_path)
    assert reloaded.default_orca == i7.id
    assert reloaded.tools["orca"].path == "/opt/orca7/orca"
    assert [x.version for x in reloaded.orca_installs] == ["6.1.1", "7.0.0"]


def test_settings_dialog_check_stores_detected_version(qtbot, monkeypatch):
    set_language("en")
    monkeypatch.setattr(settings_mod, "check_tool_status", lambda cfg: (True, "ok_native", {"path": cfg.path}))
    monkeypatch.setattr(settings_mod, "orca_version", lambda cfg: "7.0.0")

    inst = OrcaInstall(name="ORCA 7", tool=ToolConfig(mode="native", path="/opt/orca7/orca"), version="")
    dlg = SettingsDialog(Settings(orca_installs=[inst], default_orca=inst.id), distros=[])
    qtbot.addWidget(dlg)

    assert "7.0.0" not in dlg.orca_list.item(0).text()
    orca_grp = dlg.tool_groups["orca"]
    orca_grp.btn_test.click()
    qtbot.waitUntil(lambda: orca_grp.btn_test.isEnabled(), timeout=10000)

    assert "7.0.0" in dlg.orca_list.item(0).text()
    out = dlg.to_settings()
    assert out.orca_installs[0].version == "7.0.0"


def test_settings_dialog_forgets_version_when_env_command_changes(qtbot):
    """Review G: "orca" + "source ~/env/orca7.sh" is another ORCA than "orca" alone, so a changed
    environment command (like a changed path) drops the stored version; an unchanged one keeps it."""
    set_language("en")
    inst = OrcaInstall(name="ORCA", tool=ToolConfig(mode="native", path="/opt/orca/orca",
                                                     env_setup="source ~/env/orca6.sh"), version="6.1.1")
    dlg = SettingsDialog(Settings(orca_installs=[inst], default_orca=inst.id), distros=[])
    qtbot.addWidget(dlg)
    assert dlg.to_settings().orca_installs[0].version == "6.1.1"
    dlg.edit_orca_name.setText("ORCA renamed")
    assert dlg.to_settings().orca_installs[0].version == "6.1.1"
    dlg.tool_groups["orca"].edit_env.setText("source ~/env/orca7.sh")
    assert dlg.to_settings().orca_installs[0].version == ""


def test_settings_dialog_add_and_remove_installs(qtbot):
    set_language("zh_CN")
    dlg = SettingsDialog(Settings(), distros=[])
    qtbot.addWidget(dlg)
    assert dlg.orca_list.count() == 0

    dlg.btn_orca_add.click()
    dlg.edit_orca_name.setText("ORCA 6")
    dlg.tool_groups["orca"].edit_path.setText("/opt/orca6/orca")
    dlg.btn_orca_add.click()
    dlg.edit_orca_name.setText("ORCA 7")
    dlg.tool_groups["orca"].edit_path.setText("/opt/orca7/orca")
    assert dlg.orca_list.count() == 2

    # Remove the default (row 0) -> row 1 becomes default
    dlg.orca_list.setCurrentRow(0)
    dlg.btn_orca_remove.click()
    assert dlg.orca_list.count() == 1
    assert "默认" in dlg.orca_list.item(0).text()
    out = dlg.to_settings()
    assert len(out.orca_installs) == 1
    assert out.orca_installs[0].name == "ORCA 7"
    assert out.tools["orca"].path == "/opt/orca7/orca"


# ------------------------------------------------------------------ JobSetupDialog
def test_job_setup_dialog_zero_installs_uses_target_version(qtbot, tmp_path: Path):
    set_language("en")
    dlg = JobSetupDialog(_water(), default_dir=tmp_path, default_stem="h2o")
    qtbot.addWidget(dlg)

    assert dlg.combo_orca.isHidden()
    assert not dlg.combo_target_version.isHidden()
    assert dlg.combo_target_version.isEnabled()
    assert dlg.combo_target_version.currentData() == "7"
    assert dlg.lbl_orca_version.text() == "Input written for ORCA 7"
    assert dlg.spec().orca_version == "7"

    dlg.combo_target_version.setCurrentIndex(dlg.combo_target_version.findData("6"))
    assert dlg.lbl_orca_version.text() == "Input written for ORCA 6"
    assert dlg.spec().orca_version == "6"

    # Chinese wording check
    set_language("zh_CN")
    dlg_zh = JobSetupDialog(_water(), default_dir=tmp_path, default_stem="h2o")
    qtbot.addWidget(dlg_zh)
    assert dlg_zh.lbl_orca_version.text() == "按 ORCA 7 生成"


def test_job_setup_dialog_one_and_two_installs_and_unknown_version(qtbot, tmp_path: Path):
    set_language("en")
    i6 = OrcaInstall(name="ORCA 6", tool=ToolConfig(path="/opt/orca6/orca"), version="6.1.1")
    i7 = OrcaInstall(name="ORCA 7 GPU", tool=ToolConfig(path="/opt/orca7/orca"), version="7.0.0")
    i_unk = OrcaInstall(name="Custom ORCA", tool=ToolConfig(path="/opt/custom/orca"), version="")

    # 1 install with unknown version -> Run with shown AND Target version enabled
    dlg1 = JobSetupDialog(
        _water(),
        default_dir=tmp_path,
        default_stem="h2o",
        orca_installs=[i_unk],
        default_orca=i_unk.id,
    )
    qtbot.addWidget(dlg1)
    assert not dlg1.combo_orca.isHidden()
    assert dlg1.combo_orca.count() == 1
    assert "Custom ORCA" in dlg1.combo_orca.itemText(0)
    assert "version unknown" in dlg1.combo_orca.itemText(0)
    assert not dlg1.combo_target_version.isHidden()
    assert dlg1.combo_target_version.isEnabled()
    assert "version unknown" in dlg1.lbl_orca_version.text()
    assert "ORCA 7" in dlg1.lbl_orca_version.text()
    assert dlg1.spec().orca_version == "7"

    # 2 installs with last_orca preselected
    dlg2 = JobSetupDialog(
        _water(),
        default_dir=tmp_path,
        default_stem="h2o",
        orca_installs=[i6, i7],
        default_orca=i6.id,
        last_orca=i7.id,
    )
    qtbot.addWidget(dlg2)
    assert dlg2.combo_orca.count() == 2
    assert dlg2.combo_orca.itemText(0) == "ORCA 6 (6.1.1)"
    assert dlg2.combo_orca.itemText(1) == "ORCA 7 GPU (7.0.0)"
    assert dlg2.selected_orca_id == i7.id
    assert dlg2.combo_target_version.isHidden()
    assert dlg2.lbl_orca_version.text() == "Input written for ORCA 7.0.0"
    assert dlg2.spec().orca_version == "7.0.0"

    # Switching to ORCA 6 updates label and spec
    dlg2.combo_orca.setCurrentIndex(0)
    assert dlg2.selected_orca_id == i6.id
    assert dlg2.lbl_orca_version.text() == "Input written for ORCA 6.1.1"
    assert dlg2.spec().orca_version == "6.1.1"


def test_job_setup_dialog_run_requested_carries_install_id(qtbot, tmp_path: Path, monkeypatch):
    set_language("en")
    i6 = OrcaInstall(name="ORCA 6", tool=ToolConfig(path="/opt/orca6/orca"), version="6.1.1")
    i7 = OrcaInstall(name="ORCA 7", tool=ToolConfig(path="/opt/orca7/orca"), version="7.0.0")
    dlg = JobSetupDialog(
        _water(),
        default_dir=tmp_path,
        default_stem="h2o",
        orca_installs=[i6, i7],
        default_orca=i6.id,
        last_orca=i7.id,
    )
    qtbot.addWidget(dlg)
    out_inp = tmp_path / "run_me.inp"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out_inp), "ORCA input (*.inp)"))

    received: list[tuple[str, str]] = []
    dlg.run_requested.connect(lambda path, iid: received.append((path, iid)))
    dlg.btn_run.click()

    assert len(received) == 1
    assert Path(received[0][0]) == out_inp
    assert received[0][1] == i7.id


def test_job_setup_dialog_remote_profile_version_and_unknown_target(qtbot, tmp_path: Path):
    set_language("en")
    i6 = OrcaInstall(name="Local 6", tool=ToolConfig(path="/opt/orca6/orca"), version="6.1.1")
    p_known = RemoteProfile(name="hpc7", host="hpc.example.org", orca_path="/opt/orca7/orca", orca_version="7.0.0")
    p_unk = RemoteProfile(name="hpc_old", host="old.example.org", orca_path="/opt/orca/orca", orca_version="")

    dlg = JobSetupDialog(
        _water(),
        default_dir=tmp_path,
        default_stem="h2o",
        orca_installs=[i6],
        default_orca=i6.id,
        remote_profiles=[p_known, p_unk],
    )
    qtbot.addWidget(dlg)
    assert dlg.combo_orca.count() == 3

    # Select remote with known version
    dlg.combo_orca.setCurrentIndex(1)
    assert dlg.selected_remote_profile == p_known
    assert dlg.lbl_orca_version.text() == "Input written for ORCA 7.0.0"
    assert dlg.spec().orca_version == "7.0.0"
    assert dlg.combo_target_version.isHidden()
    assert not dlg.btn_run.isEnabled()
    assert dlg.btn_remote.isEnabled()

    # Select remote with unknown version -> target combo shown and enabled
    dlg.combo_orca.setCurrentIndex(2)
    assert dlg.selected_remote_profile == p_unk
    assert not dlg.combo_target_version.isHidden()
    assert dlg.combo_target_version.isEnabled()
    assert "version unknown" in dlg.lbl_orca_version.text()
    dlg.combo_target_version.setCurrentIndex(dlg.combo_target_version.findData("6"))
    assert dlg.spec().orca_version == "6"


# ------------------------------------------------------------------ MainWindow.run_input_file
def test_main_window_run_input_file_picks_install_and_remembers_last(qtbot, tmp_path: Path, monkeypatch):
    i6 = OrcaInstall(name="ORCA 6", tool=ToolConfig(mode="native", path="/opt/orca6/orca"), version="6.1.1")
    i7 = OrcaInstall(name="ORCA 7", tool=ToolConfig(mode="wsl", path="/opt/orca7/orca", distro="Ubuntu"), version="7.0.0")
    settings_path = tmp_path / "settings.json"
    s = Settings(orca_installs=[i6, i7], default_orca=i6.id)
    win = MainWindow(settings=s, settings_path=settings_path, restore_state=False)
    qtbot.addWidget(win)

    submitted: list[tuple[str, ToolConfig]] = []

    def fake_submit(path, cfg, **kwargs):
        submitted.append((str(path), cfg))
        return object()

    monkeypatch.setattr(win.jobs_panel, "submit", fake_submit)

    inp = tmp_path / "test.inp"
    inp.write_text("! HF STO-3G\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n", encoding="utf-8")

    # Explicit install_id picks that install and stores last_orca
    win.run_input_file(str(inp), install_id=i7.id)
    assert len(submitted) == 1
    assert submitted[0][1] == i7.tool
    assert win._settings.last_orca == i7.id

    # File-dialog path with >1 installs invokes picker
    picked_calls: list[bool] = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(inp), "ORCA input (*.inp)"))
    monkeypatch.setattr(win, "_pick_orca_install", lambda: (picked_calls.append(True) or i6.id))
    win.run_input_file(None)
    assert picked_calls == [True]
    assert submitted[-1][1] == i6.tool
    assert win._settings.last_orca == i6.id

    # File-dialog path with 1 install does NOT invoke picker
    win._settings.remove_orca_install(i7.id)
    picked_calls.clear()
    win.run_input_file(None)
    assert picked_calls == []
    assert submitted[-1][1] == i6.tool


# ------------------------------------------------------------------ RemoteProfilesDialog
def test_remote_profiles_dialog_detects_and_stores_orca_version(qtbot):
    set_language("en")

    def fake_runner(argv, timeout, cwd=None, input_bytes=None):
        stdout = "\n".join([
            "@@login=ok",
            "@@orca=ok",
            "@@orca_ver_begin",
            "Program Version 7.0.0 - RELEASE -",
            "@@orca_ver_end",
            "@@scheduler=ok",
            "@@mpi=ok",
            "@@dir=ok",
        ]) + "\n"
        return subprocess.CompletedProcess(argv, 0, stdout, "")

    prof = RemoteProfile(name="hpc", host="hpc.example.org", user="alice", orca_path="/opt/orca7/orca")
    dlg = RemoteProfilesDialog([prof], runner=fake_runner)
    qtbot.addWidget(dlg)

    assert dlg.cb_orca_ver.currentData() == ""
    dlg.btn_test.click()
    qtbot.waitUntil(lambda: dlg.btn_test.isEnabled(), timeout=10000)

    assert "7.0.0" in dlg.lbl_status.text()
    assert "7.0.0" in dlg.lbl_orca_ver.text()
    dlg._accept()
    assert dlg.result() == 1
    assert dlg.profiles[0].orca_version == "7.0.0"

    # Manual override to ORCA 6 when user chooses it
    dlg2 = RemoteProfilesDialog(dlg.profiles, runner=fake_runner)
    qtbot.addWidget(dlg2)
    assert "7.0.0" in dlg2.lbl_orca_ver.text()
    dlg2.cb_orca_ver.setCurrentIndex(dlg2.cb_orca_ver.findData("6"))
    assert dlg2.lbl_orca_ver.isHidden()
    dlg2._accept()
    assert dlg2.profiles[0].orca_version == "6"


def test_settings_dialog_install_list_shows_several_rows(qtbot):
    """The installation list is tall enough for about four entries (three were cut to two before)."""
    set_language("en")
    installs = [OrcaInstall(name=f"ORCA {i}", tool=ToolConfig(mode="native", path=f"/opt/o{i}/orca"), version="7.0.0")
                for i in range(3)]
    dlg = SettingsDialog(Settings(orca_installs=installs, default_orca=installs[0].id), distros=["Ubuntu"],
                         initial_tab=1)
    qtbot.addWidget(dlg)
    row = dlg.orca_list.fontMetrics().height() + 8
    assert dlg.orca_list.minimumHeight() >= 4 * row
    assert dlg.orca_list.maximumHeight() >= dlg.orca_list.minimumHeight()
