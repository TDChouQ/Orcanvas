"""New-version notice: version comparison, once a day, silent failure, skipping (never touches the network)."""

import io
import json
from datetime import date

import pytest

from orcanvas.runtime import updates
from orcanvas.runtime.settings import Settings


@pytest.mark.parametrize("new, now, expected", [
    ("0.8.0", "0.7.0", True), ("v0.10.0", "0.9.9", True), ("0.7.0", "0.7.0", False), ("0.6.4", "0.7.0", False),
    ("0.8.0", "0.8.0.dev0", True), ("0.7.9", "0.8.0.dev0", False), ("1.0.0-rc1", "0.7.0", False), ("junk", "0.7.0", False),
])
def test_is_newer(new, now, expected):
    assert updates.is_newer(new, now) is expected


def test_request_and_answer(monkeypatch):
    seen = {}

    def fake(request, timeout):
        seen["url"], seen["headers"] = request.full_url, dict(request.header_items())
        return io.BytesIO(json.dumps({"tag_name": "v9.1.0", "html_url": "https://evil.example/x"}).encode())

    monkeypatch.setattr(updates.urllib.request, "urlopen", fake)
    r = updates.latest_release()
    assert r.version == "9.1.0" and r.url == updates.__url__ + "/releases/tag/v9.1.0"
    assert seen["url"] == "https://api.github.com/repos/TDChouQ/Orcanvas/releases/latest"
    assert seen["headers"]["User-agent"] == "Orcanvas"
    monkeypatch.setattr(updates.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b'{"tag_name": "nightly"}'))
    with pytest.raises(updates.UpdateCheckError):
        updates.latest_release()


def test_once_a_day():
    today = date(2027, 1, 5)
    assert updates.due("", today) and updates.due("2027-01-04", today) and not updates.due("2027-01-05", today)


def _window(qtbot, tmp_path, settings):
    from orcanvas.gui.main_window import MainWindow

    win = MainWindow(settings=settings, settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    return win


def test_notice_in_the_status_bar(qtbot, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(updates, "latest_release", lambda: calls.append(1) or updates.Release("99.0.0", "https://x"))
    win = _window(qtbot, tmp_path, Settings())
    win.enable_update_check()
    qtbot.waitUntil(lambda: getattr(win, "update_notice", None) is not None, timeout=5000)
    assert "99.0.0" in win.update_notice.text()
    win.update_notice.linkActivated.emit("skip")
    assert win._settings.skipped_version == "99.0.0"
    win.enable_update_check()                            # asked today already
    assert calls == [1]
    win._settings.last_update_check, win.update_notice = "", None
    win.enable_update_check()
    qtbot.waitUntil(lambda: win._update_checker is None, timeout=5000)
    assert calls == [1, 1] and win.update_notice is None


def test_failure_is_silent_and_switch_is_kept(qtbot, tmp_path, monkeypatch):
    def fail():
        raise updates.UpdateCheckError("offline")

    monkeypatch.setattr(updates, "latest_release", fail)
    win = _window(qtbot, tmp_path, Settings())
    win.enable_update_check()
    qtbot.waitUntil(lambda: win._update_checker is None, timeout=5000)
    assert getattr(win, "update_notice", None) is None and win._settings.last_update_check == ""
    monkeypatch.setattr(updates, "latest_release", lambda: pytest.fail("asked although switched off"))
    win._settings.check_updates = False
    win.enable_update_check()
    assert win._update_checker is None
    assert Settings.from_dict(Settings(check_updates=False, skipped_version="1.2.3").to_dict()).check_updates is False
