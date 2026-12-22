"""Software rendering for computers whose graphics driver does not draw the 3-D view."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QMessageBox
import pytest

from orcanvas.gui import diagnostics
from orcanvas.runtime import software_gl
from orcanvas.runtime.settings import Settings

ROOT = Path(__file__).resolve().parents[1]


def test_when_software_rendering_is_asked_for(tmp_path, monkeypatch):
    monkeypatch.delenv(software_gl.ENV_FLAG, raising=False)
    f = tmp_path / "settings.json"
    assert not software_gl.requested(f)                          # no file yet
    f.write_text("not json", encoding="utf-8")
    assert not software_gl.requested(f)
    Settings(software_rendering=True).save(f)
    assert software_gl.requested(f)
    monkeypatch.setenv(software_gl.ENV_FLAG, "0")                # the environment wins over the file
    assert not software_gl.requested(f)
    assert software_gl.requested(f, flag=True)                   # and the option over both
    monkeypatch.setenv(software_gl.ENV_FLAG, "1")
    assert software_gl.requested(None)


def test_setting_survives_a_round_trip_and_the_dialog(qtbot, tmp_path):
    from orcanvas.gui.dialogs.settings import SettingsDialog

    assert Settings.from_dict({}).software_rendering is False
    assert Settings.from_dict({"software_rendering": "yes"}).software_rendering is False
    s = Settings(software_rendering=True)
    assert Settings.from_dict(json.loads(json.dumps(s.to_dict()))).software_rendering is True
    dlg = SettingsDialog(s)
    qtbot.addWidget(dlg)
    assert dlg.to_settings().software_rendering is True
    dlg.chk_software_gl.setChecked(False)
    assert dlg.to_settings().software_rendering is False


@pytest.mark.skipif(sys.platform != "win32", reason="Qt's Mesa DLL is only shipped for Windows")
def test_the_program_draws_with_mesa(tmp_path):
    """A real start with --software-gl: the 3-D view is drawn by llvmpipe and shows the molecule."""
    code = (
        "import sys\n"
        "from orcanvas.gui import diagnostics\n"
        "import orcanvas.app as a\n"
        "from pathlib import Path\n"
        f"a.default_settings_path = lambda: Path({str(tmp_path / 's.json')!r})\n"
        f"a.default_log_path = lambda: Path({str(tmp_path / 'x.log')!r})\n"
        "orig = a._run_screenshot_mode\n"
        "def run(app, win, args):\n"
        "    rc = [0]\n"
        "    from PySide6.QtCore import QTimer\n"
        "    def look():\n"
        "        print('RENDERER', diagnostics.gl_info(win.viewer.plotter.render_window))\n"
        "        print('PROBLEM', repr(diagnostics.view_problem(win.viewer)))\n"
        "    QTimer.singleShot(400, look)\n"
        "    return orig(app, win, args)\n"
        "a._run_screenshot_mode = run\n"
        "sys.exit(a.main(sys.argv[1:]))\n"
    )
    shot = tmp_path / "shot.png"
    data = ROOT / "tests" / "data" / "orca611" / "benzene_optfreq.out"
    env = {k: v for k, v in os.environ.items() if k not in ("QT_QPA_PLATFORM", software_gl.ENV_FLAG)}
    p = subprocess.run([sys.executable, "-c", code, str(data), "--software-gl", "--screenshot", str(shot)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, env=env)
    assert p.returncode == 0, p.stderr
    assert "llvmpipe" in p.stdout, p.stdout + p.stderr
    assert "PROBLEM ''" in p.stdout
    assert shot.is_file()
    assert (tmp_path / "software_gl" / "opengl32.dll").is_file()


def test_a_missing_mesa_is_reported_not_fatal(monkeypatch, tmp_path):
    monkeypatch.setattr(software_gl, "_active", False)
    monkeypatch.setattr(software_gl, "_error", "")
    monkeypatch.setattr(software_gl.sys, "platform", "win32")
    monkeypatch.setattr(software_gl, "mesa_dll", lambda: None)
    assert software_gl.activate(tmp_path) is False
    assert "opengl32sw.dll" in software_gl.last_error()
    assert not software_gl.is_active()


# ------------------------------------------------------------------ recognising a broken view
def _picture(background: str, *, molecule: bool, axes: bool = True) -> QImage:
    c = QColor(background)
    a = np.empty((300, 400, 3), np.uint8)
    a[:] = (c.red(), c.green(), c.blue())
    if molecule:
        a[120:180, 160:240] = (200, 30, 30)
    if axes:
        a[250:280, 20:50] = (0, 0, 255)
    a = np.ascontiguousarray(a)
    return QImage(a.data, 400, 300, 1200, QImage.Format.Format_RGB888).copy()


def test_black_or_empty_views_are_recognised():
    bg = "#e8edf5"
    check = diagnostics.image_problem
    assert check(_picture(bg, molecule=True), bg, True) == ""
    assert check(_picture("#000000", molecule=False), bg, True) == "background"   # the reported case
    assert check(_picture(bg, molecule=False), bg, True) == "empty"
    assert check(_picture(bg, molecule=False), bg, False) == ""                    # nothing is loaded
    assert check(_picture("#000000", molecule=True), "#000000", True) == ""        # black was chosen
    assert check(QImage(), bg, True) == ""


def test_old_opengl_is_recognised():
    info = {"version": "3.0 Mesa 11.2.2"}
    assert diagnostics.gl_version(info) == (3, 0) < diagnostics.MIN_OPENGL
    assert diagnostics.gl_version({"version": "4.6.0 NVIDIA 573.24"}) == (4, 6)
    assert diagnostics.gl_version({}) is None


@pytest.fixture()
def window(qtbot, tmp_path):
    from orcanvas.gui.main_window import MainWindow

    win = MainWindow(settings=Settings(), settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    win._show_start_page(False)
    return win


def _press(monkeypatch, role):
    """Answer the next message box with the button of ``role``."""
    seen = []

    def fake_exec(box):
        seen.append(box.text())
        btn = next(b for b in box.buttons() if box.buttonRole(b) == role)
        monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: btn)
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    return seen


def test_switching_over_from_the_warning(window, monkeypatch, tmp_path):
    monkeypatch.setattr(diagnostics, "view_problem", lambda v: "background")
    restarted = []
    monkeypatch.setattr(window, "restart_program", lambda: restarted.append(1))
    seen = _press(monkeypatch, QMessageBox.ButtonRole.RejectRole)
    assert window.check_view() == "background"
    assert len(seen) == 1 and not restarted and not window._settings.software_rendering
    _press(monkeypatch, QMessageBox.ButtonRole.AcceptRole)
    window.check_view()
    assert restarted == [1]
    assert software_gl.requested(tmp_path / "s.json")            # what the next start reads


def test_a_working_view_says_nothing(window, monkeypatch):
    monkeypatch.setattr(diagnostics, "view_problem", lambda v: "")
    monkeypatch.setattr(QMessageBox, "exec", lambda self: pytest.fail("no message expected"))
    assert window.check_view() == ""


def test_view_check_runs_once(window, monkeypatch, qtbot):
    calls = []
    monkeypatch.setattr(window, "check_view", lambda: calls.append(1))
    window._schedule_view_check()
    window.enable_view_check(0)
    window._schedule_view_check()
    window._schedule_view_check()
    qtbot.wait(50)
    assert calls == [1]
