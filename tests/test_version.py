"""The version is set in one place (src/orcanvas/__init__.py) and read by the build."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import orcanvas

ROOT = Path(__file__).resolve().parents[1]


def test_version_has_a_single_source():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'^dynamic = \["version"\]', text, re.MULTILINE)
    assert not re.search(r"^version\s*=", text, re.MULTILINE)
    assert 'path = "src/orcanvas/__init__.py"' in text
    assert re.fullmatch(r"\d+\.\d+\.\d+((a|b|rc)\d+)?(\.dev\d+)?", orcanvas.__version__)


def test_hatchling_reads_the_same_version():
    if sys.version_info < (3, 11):
        return
    import tomllib

    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    path = ROOT / data["tool"]["hatch"]["version"]["path"]
    m = re.search(r'^__version__ = "([^"]+)"', path.read_text(encoding="utf-8"), re.MULTILINE)
    assert m and m.group(1) == orcanvas.__version__


def test_one_project_url_everywhere():
    """REVIEW_FABLE_4 B8: the About box and Help menu point to the project's own page."""
    from orcanvas.gui import i18n

    for lang in ("zh_CN", "en"):
        i18n.set_language(lang)
        body = i18n.tr("about.body", version="x", deps="", url=orcanvas.__url__)
        assert orcanvas.__url__ in body and "LGPL" in body
    i18n.set_language("en")
    for f in (ROOT / "src").rglob("*.py"):
        assert "github.com/orcanvas/orcanvas" not in f.read_text(encoding="utf-8"), f


def test_help_menu(qtbot, tmp_path, monkeypatch):
    from PySide6.QtGui import QDesktopServices

    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime import locations
    from orcanvas.runtime.settings import Settings

    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(lambda u: opened.append(u.toString()) or True))
    win = MainWindow(settings=Settings(), settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    texts = [a.text() for a in win.menuBar().actions()[-1].menu().actions()]
    assert len([t for t in texts if t]) == 8
    win.report_issue()
    win.open_guide()
    assert opened[0] == orcanvas.__url__ + "/issues" and opened[1].startswith(orcanvas.__url__)
    lic = win.show_licences()
    assert lic.endswith("THIRD_PARTY_LICENSES.md")
    assert locations.install_root() == ROOT


def test_release_files_name_the_version():
    """REVIEW_FABLE_4 S13: CITATION.cff, CHANGELOG.md and the README agree with __version__."""
    base = re.match(r"\d+\.\d+\.\d+", orcanvas.__version__).group(0)
    cff = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    assert re.search(rf'^version: "{re.escape(base)}"$', cff, re.MULTILINE)
    log = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    # an "## Unreleased" section may sit above the latest release; the first numbered one must match
    released = [h for h in re.findall(r"^## (\S+)", log, re.MULTILINE) if h.lower() != "unreleased"]
    assert released[0] == base
    major_minor = ".".join(base.split(".")[:2])
    for readme in ("README.md", "README.zh-CN.md"):
        assert re.search(rf"[(（]{re.escape(major_minor)}[)）]", (ROOT / readme).read_text(encoding="utf-8"))


def test_docs_link_to_existing_files():
    """Relative links in the README, guide and examples page point to files that exist."""
    for doc in ["README.md", "README.zh-CN.md", "CONTRIBUTING.md", "docs/guide/README.md",
                "docs/guide/README.zh-CN.md", "docs/guide/tutorial.md", "docs/guide/tutorial.zh-CN.md",
                "docs/guide/tutorial2.md", "docs/guide/tutorial2.zh-CN.md",
                "examples/README.md"]:
        p = ROOT / doc
        for target in re.findall(r"\]\(([^)#]+)\)", p.read_text(encoding="utf-8")):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            assert (p.parent / target).exists(), f"{doc}: {target}"


def test_public_check_passes_on_code_and_docs():
    import subprocess

    out = subprocess.run([sys.executable, str(ROOT / "tools" / "check_public.py"), "src", "README.md",
                          "README.zh-CN.md", "docs/guide", "CHANGELOG.md", "CITATION.cff", "CONTRIBUTING.md",
                          "packaging", "tools", "pyproject.toml", "examples/README.md"],
                         capture_output=True, text=True, cwd=ROOT)
    assert out.returncode == 0, out.stdout


def test_application_icon():
    """The packages carry the Orcanvas icon (0.6.0 shipped with PyInstaller's default)."""
    from PIL import Image

    ico = ROOT / "packaging" / "orcanvas.ico"
    sizes = Image.open(ico).info["sizes"]
    assert {(16, 16), (32, 32), (48, 48), (256, 256)} <= set(sizes)
    assert Image.open(ROOT / "packaging" / "orcanvas.png").size == (256, 256)
    recipe = (ROOT / "packaging" / "orcanvas.spec").read_text(encoding="utf-8")
    assert "icon=" in recipe and "orcanvas.ico" in recipe and "orcanvas.png" in recipe
    for script in ("build_windows.ps1", "build_linux.sh"):
        assert "orcanvas.spec" in (ROOT / "packaging" / script).read_text(encoding="utf-8")


def test_app_icon_has_every_size(qapp):
    from orcanvas.gui.icons import APP_ICON_SIZES, make_app_icon

    have = {s.width() for s in make_app_icon().availableSizes()}
    assert set(APP_ICON_SIZES) <= have


def test_packaged_exe_keeps_its_own_taskbar_icon(monkeypatch):
    """An explicit AppUserModelID made the taskbar show a blank icon for the frozen exe."""
    import sys

    from orcanvas import app as app_mod

    calls = []
    fake = type("W", (), {"shell32": type("S", (), {
        "SetCurrentProcessExplicitAppUserModelID": staticmethod(lambda i: calls.append(i))})()})()
    import ctypes

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", fake, raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    app_mod._set_windows_app_id()
    assert calls == []
    monkeypatch.delattr(sys, "frozen")
    app_mod._set_windows_app_id()
    assert calls == ["TDChouQ.Orcanvas"]


def test_app_module_does_not_import_the_main_window_up_front():
    """The heavy GUI modules load after the splash screen, so a double-click answers at once."""
    import subprocess
    import sys

    code = ("import sys, orcanvas.app; "
            "print(any(m in sys.modules for m in ('orcanvas.gui.main_window', 'pyvista', 'vtk')))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert out.stdout.strip() == "False", out.stderr


def test_splash_screen(qapp):
    from orcanvas import __version__
    from orcanvas.app import _make_splash

    splash = _make_splash(qapp)
    try:
        assert splash.pixmap().width() >= 420
    finally:
        splash.close()
    assert __version__


def test_lazy_gui_imports_are_visible_to_pyinstaller():
    """PyInstaller follows only import statements: importlib.import_module("...") left the main
    window out of the 0.6.2 build ("No module named 'orcanvas.gui.main_window'")."""
    import ast
    from pathlib import Path

    import orcanvas.app as app_mod

    tree = ast.parse(Path(app_mod.__file__).read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found.update(f"{node.module}.{a.name}" for a in node.names)
    for mod in ("orcanvas.gui.main_window", "orcanvas.gui.dialogs.settings", "orcanvas.gui.i18n",
                "orcanvas.runtime.settings"):
        assert mod in found, mod
    assert "import_module" not in Path(app_mod.__file__).read_text(encoding="utf-8")
