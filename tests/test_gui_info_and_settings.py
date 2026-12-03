"""Info panel (failure reasons, orbitals, notes), settings round trips and asynchronous opening."""

from __future__ import annotations

from pathlib import Path
import sys

from PySide6.QtWidgets import QLabel

from orcanvas.gui.dialogs.settings import SettingsDialog, _ToolConfigGroup
from orcanvas.gui.i18n import set_language, tr
from orcanvas.gui.panels.info import InfoPanel
from orcanvas.gui.panels.trajectory import TrajectoryPanel
from orcanvas.gui.panels.vibrations import VibrationsPanel
from orcanvas.io.registry import load_file
from orcanvas.runtime.settings import Settings
from orcanvas.runtime.tools import ToolConfig

DATA = Path(__file__).parent / "data" / "orca611"


def _summary_text(panel: InfoPanel) -> str:
    return panel.summary_plain_text


def test_failed_run_shows_reason(qtbot):
    set_language("zh_CN")
    panel = InfoPanel()
    qtbot.addWidget(panel)
    panel.set_document(load_file(DATA / "h2o_scf_fail.out"))
    assert panel.abnormal_banner.isVisibleTo(panel)
    assert "SCF 未收敛" in panel.abnormal_banner.text()


def test_unfinished_opt_says_not_finished(qtbot, tmp_path):
    set_language("zh_CN")
    text = (DATA / "benzene_optfreq.out").read_text(encoding="utf-8")
    cut = tmp_path / "running.out"
    cut.write_text(text[: len(text) // 3], encoding="utf-8")
    panel = InfoPanel()
    qtbot.addWidget(panel)
    panel.set_document(load_file(cut))
    summary = _summary_text(panel)
    assert tr("info.opt_status.incomplete") in summary
    assert tr("info.banner_incomplete") == panel.abnormal_banner.text()


def test_info_shows_orbitals_thermo_and_notes(qtbot):
    set_language("en")
    panel = InfoPanel()
    qtbot.addWidget(panel)
    panel.set_document(load_file(DATA / "h2o_optfreq.out"))
    s = _summary_text(panel)
    assert "HOMO–LUMO gap: 9.139 eV" in s
    assert "298.15 K / 1.00 atm" in s
    panel.set_document(load_file(DATA / "hcn_optts_freq.out"))
    assert "showing the last one" in _summary_text(panel)
    set_language("zh_CN")


def test_imaginary_mode_without_ir_shows_dash(qtbot):
    panel = VibrationsPanel()
    qtbot.addWidget(panel)
    panel.set_document(load_file(DATA / "nh3_planar_freq.out"))
    first = panel.table.item(0, 2)
    assert first.text() == "—"
    assert first.toolTip()


def test_convergence_plot_toggle(qtbot):
    panel = TrajectoryPanel()
    qtbot.addWidget(panel)
    panel.set_document(load_file(DATA / "c20h42_opt.out"))
    assert panel.chk_conv.isEnabled()
    panel.chk_conv.setChecked(True)
    assert len(panel.figure.axes) == 2
    panel.set_document(load_file(DATA / "h2o2_scan.out"))
    assert not panel.chk_conv.isEnabled()


def test_settings_dialog_keeps_mount_root_and_round_trips(qtbot, tmp_path):
    s = Settings()
    s.tools["orca"] = ToolConfig(mode="wsl", path="/opt/orca/orca", distro="Ubuntu",
                                 env_setup="source ~/env/orca.sh", mount_root="/")
    dlg = SettingsDialog(s)
    qtbot.addWidget(dlg)
    out = dlg.to_settings()
    assert out.tools["orca"].mount_root == "/"
    path = tmp_path / "settings.json"
    out.save(path)
    again = Settings.load(path)
    expected = s.tools["orca"].to_dict()
    if sys.platform != "win32":  # WSL mode only exists on Windows; elsewhere it becomes native
        expected["mode"] = "native"
    assert again.tools["orca"].to_dict() == expected
    groups = [g for g in dlg.findChildren(_ToolConfigGroup) if g.tool_key == "orca"]
    assert groups and groups[0].edit_env.text() == "source ~/env/orca.sh"


def test_status_text_is_translated(qtbot):
    from orcanvas.gui.dialogs.settings import _translated_check

    set_language("zh_CN")
    ok, msg = _translated_check(ToolConfig(mode="native", path=""))
    assert not ok and msg == "程序路径为空。"


def test_async_open(qtbot):
    from orcanvas.gui.main_window import MainWindow

    win = MainWindow(settings=Settings(), settings_path=Path("unused.json"), restore_state=False)
    qtbot.addWidget(win)
    win.open_file_async(DATA / "h2o_optfreq.out")
    qtbot.waitUntil(lambda: win.document is not None, timeout=10000)
    assert win.document.path.name == "h2o_optfreq.out"
    assert isinstance(win.statusBar().findChildren(QLabel), list)
