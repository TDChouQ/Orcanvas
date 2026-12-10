"""ORCA installations without a version (settings from 0.6) get it detected in the background."""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from orcanvas.core.molecule import Molecule
from orcanvas.gui.dialogs.job_setup import JobSetupDialog
from orcanvas.gui.i18n import set_language, tr
from orcanvas.runtime import tools as tools_mod
from orcanvas.runtime.orca_installs import OrcaInstall, detect_missing_versions, needs_version
from orcanvas.runtime.settings import Settings
from orcanvas.runtime.tools import ToolConfig

WATER = Molecule(symbols=["O", "H", "H"], coords=np.array([[0.0, 0.0, 0.0], [0.96, 0.0, 0.0], [-0.24, 0.93, 0.0]]))

#: a settings file written by Orcanvas 0.6.x: one ORCA in tools, no list of installations
SETTINGS_06 = {
    "version": 1,
    "tools": {"orca": {"mode": "wsl", "path": "/home/user/orca_6_1_1/orca", "distro": "Ubuntu",
                       "env_setup": "source ~/env/orca.sh"}},
}


def test_needs_version_and_detect_missing_versions():
    a = OrcaInstall(id="a", tool=ToolConfig(path="/a/orca"))
    b = OrcaInstall(id="b", tool=ToolConfig(path="/b/orca"), version="7.0.0")
    c = OrcaInstall(id="c", tool=ToolConfig(path=""))
    d = OrcaInstall(id="d", tool=ToolConfig(path="/d/orca"))
    e = OrcaInstall(id="e", tool=ToolConfig(path="/e/orca"))
    assert needs_version(a) and not needs_version(b) and not needs_version(c)
    asked = []

    def fake(cfg):
        asked.append(cfg.path)
        if cfg.path == "/d/orca":
            return None                    # could not run
        if cfg.path == "/e/orca":
            raise OSError("boom")
        return "6.1.1"

    assert detect_missing_versions([a, b, c, d, e], fake) == {"a": "6.1.1"}
    assert asked == ["/a/orca", "/d/orca", "/e/orca"]


def _wait(qtbot, cond, timeout=5.0):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        qtbot.wait(20)
    return cond()


def test_main_window_detects_migrated_installation(qtbot, tmp_path, monkeypatch):
    from orcanvas.gui.main_window import MainWindow

    calls = []

    def fake_version(cfg, timeout=30.0):
        calls.append(cfg.path)
        return "6.1.1"

    monkeypatch.setattr(tools_mod, "orca_version", fake_version)
    s = Settings.from_dict(SETTINGS_06)
    assert len(s.orca_installs) == 1 and s.orca_installs[0].version == ""
    path = tmp_path / "settings.json"
    win = MainWindow(settings=s, settings_path=path, restore_state=False)
    qtbot.addWidget(win)
    assert win.detect_orca_versions()
    assert _wait(qtbot, lambda: s.orca_installs[0].version == "6.1.1")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["orca_installs"][0]["version"] == "6.1.1"
    set_language("en")
    msg = win.statusBar().currentMessage()
    assert "ORCA 6.1.1" in msg and "6.1.1 6.1.1" not in msg     # migrated installs are named "ORCA"
    # tried once per session: nothing left to do
    assert not win.detect_orca_versions()
    assert calls == ["/home/user/orca_6_1_1/orca"]


def test_failed_detection_is_not_retried_and_keeps_manual_target(qtbot, tmp_path, monkeypatch):
    from orcanvas.gui.main_window import MainWindow

    calls = []
    monkeypatch.setattr(tools_mod, "orca_version", lambda cfg, timeout=30.0: calls.append(1) or None)
    s = Settings.from_dict(SETTINGS_06)
    win = MainWindow(settings=s, settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    assert win.detect_orca_versions()
    assert _wait(qtbot, lambda: win._version_thread is not None and not win._version_thread.is_alive())
    qtbot.wait(50)
    assert s.orca_installs[0].version == ""
    assert not win.detect_orca_versions() and calls == [1]
    # the calculation dialog still offers the target version by hand
    dlg = JobSetupDialog(WATER, default_dir=tmp_path, default_stem="w", orca_installs=s.orca_installs,
                         default_orca=s.default_orca)
    qtbot.addWidget(dlg)
    assert not dlg.combo_target_version.isHidden()


def test_new_installation_from_settings_is_detected_when_enabled(qtbot, tmp_path, monkeypatch):
    from orcanvas.gui.main_window import MainWindow

    monkeypatch.setattr(tools_mod, "orca_version", lambda cfg, timeout=30.0: "7.0.0")
    win = MainWindow(settings=Settings(), settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    win.enable_version_detection(delay_ms=0)
    new = Settings(orca_installs=[OrcaInstall(id="n", name="ORCA 7", tool=ToolConfig(path="/n/orca"))])
    win.apply_settings(new, save=True)
    assert _wait(qtbot, lambda: new.orca_installs[0].version == "7.0.0")
    # the dialog then writes for the detected version without asking
    dlg = JobSetupDialog(WATER, default_dir=tmp_path, default_stem="w", orca_installs=new.orca_installs,
                         default_orca="n")
    qtbot.addWidget(dlg)
    assert dlg.combo_target_version.isHidden()
    assert dlg.target_orca_version == "7.0.0"


def test_detection_message_in_both_languages():
    for lang in ("en", "zh_CN"):
        set_language(lang)
        assert "ORCA 6.1.1" in tr("app.orca_version_detected", what="ORCA 6.1.1")
    set_language("en")


def test_app_turns_detection_on():
    text = (Path(__file__).parents[1] / "src" / "orcanvas" / "app.py").read_text(encoding="utf-8")
    assert "win.enable_version_detection()" in text


# ------------------------------------------------------------------ settings changed while detecting (review E)
class _SlowVersion:
    """Stand-in for orca_version: blocks until released, answers by path."""

    def __init__(self, answers):
        import threading

        self.answers = answers
        self.release = threading.Event()
        self.asked = []

    def __call__(self, cfg, timeout=30.0):
        self.asked.append(cfg.path)
        self.release.wait(5)
        return self.answers.get(cfg.path)


def _one_install(path):
    return Settings(orca_installs=[OrcaInstall(id="x", name="ORCA", tool=ToolConfig(path=path))], default_orca="x")


def test_answer_for_an_old_path_is_not_written_to_a_changed_entry(qtbot, tmp_path, monkeypatch):
    slow = _SlowVersion({"/o611/orca": "6.1.1", "/o700/orca": "7.0.0"})
    monkeypatch.setattr(tools_mod, "orca_version", slow)
    from orcanvas.gui.main_window import MainWindow

    s = _one_install("/o611/orca")
    win = MainWindow(settings=s, settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    win.enable_version_detection(delay_ms=0)
    qtbot.waitUntil(lambda: slow.asked == ["/o611/orca"], timeout=3000)
    changed = _one_install("/o700/orca")              # the user points the same entry at ORCA 7
    win.apply_settings(changed, save=True)
    slow.release.set()
    assert _wait(qtbot, lambda: changed.orca_installs[0].version == "7.0.0")
    assert slow.asked == ["/o611/orca", "/o700/orca"]


def test_dialog_writing_back_an_old_copy_gets_the_detected_version(qtbot, tmp_path, monkeypatch):
    slow = _SlowVersion({"/o611/orca": "6.1.1"})
    monkeypatch.setattr(tools_mod, "orca_version", slow)
    from orcanvas.gui.main_window import MainWindow

    s = _one_install("/o611/orca")
    win = MainWindow(settings=s, settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    stale = Settings.from_dict(s.to_dict())           # what a settings dialog opened now would return
    win.enable_version_detection(delay_ms=0)
    slow.release.set()
    assert _wait(qtbot, lambda: s.orca_installs[0].version == "6.1.1")
    win.apply_settings(stale, save=True)              # dialog closed with OK after detection ended
    assert stale.orca_installs[0].version == "6.1.1"
    assert slow.asked == ["/o611/orca"]              # not asked again


def test_orbitals_tab_switches_tools_once_the_version_is_known(qtbot, tmp_path, monkeypatch):
    import shutil

    from orcanvas.gui.main_window import MainWindow

    slow = _SlowVersion({"/o700/orca": "7.0.0"})
    monkeypatch.setattr(tools_mod, "orca_version", slow)
    s = Settings(orca_installs=[
        OrcaInstall(id="a", name="ORCA 6.1.1", version="6.1.1", tool=ToolConfig(path="/o611/orca")),
        OrcaInstall(id="b", name="ORCA 7", tool=ToolConfig(path="/o700/orca")),
    ], default_orca="a")
    out = tmp_path / "h7.out"
    shutil.copy(Path(__file__).parent / "data" / "orca700" / "h2o_optfreq.out", out)
    out.with_suffix(".gbw").write_bytes(b"x")
    win = MainWindow(settings=s, settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    assert win.load_document(out, show_error_dialog=False)
    def tool():                                       # native paths come back with backslashes on Windows
        return win.orbitals_panel._tool.path.replace("\\", "/")

    assert tool() == "/o611/orca_plot"                 # 7 not known yet: the default
    win.enable_version_detection(delay_ms=0)
    slow.release.set()
    assert _wait(qtbot, lambda: tool() == "/o700/orca_plot")


def test_one_retry_chain_while_detection_runs(qtbot, tmp_path, monkeypatch):
    """Review G: every call while the detector ran added another 200 ms timer; now there is one."""
    from orcanvas.gui.main_window import MainWindow

    slow = _SlowVersion({"/o700/orca": "7.0.0"})
    monkeypatch.setattr(tools_mod, "orca_version", slow)
    s = _one_install("/o700/orca")
    win = MainWindow(settings=s, settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    win.enable_version_detection(delay_ms=0)
    qtbot.waitUntil(lambda: slow.asked == ["/o700/orca"], timeout=3000)
    retries = []
    orig = win._retry_detect_versions
    monkeypatch.setattr(win, "_retry_detect_versions", lambda: (retries.append(1), orig()))
    for _ in range(5):                                # settings applied five times in a row
        assert not win.detect_orca_versions()
    assert win._detect_retry_pending
    qtbot.wait(450)
    slow.release.set()
    assert _wait(qtbot, lambda: s.orca_installs[0].version == "7.0.0")
    qtbot.wait(300)
    assert not win._detect_retry_pending
    # one chain: at most one retry per 200 ms, not five at a time
    assert 1 <= len(retries) <= 4
