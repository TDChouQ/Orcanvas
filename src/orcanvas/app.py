"""Orcanvas GUI application entry point and CLI screenshot/smoke mode."""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path
import sys
import threading
from typing import Sequence

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from orcanvas.gui import paths
from orcanvas.gui.icons import make_app_icon
from orcanvas.runtime import software_gl

# The main window pulls in VTK and PyVista (about 1 s): it is imported only after the splash screen is
# up, so a double-click answers at once. These names are looked up on first use.
# Plain ``from ... import`` statements (not importlib) so PyInstaller still finds the modules.
_LAZY = ("MainWindow", "SettingsDialog", "set_language", "Settings")

default_log_path = paths.default_log_path
default_settings_path = paths.default_settings_path


def __getattr__(name: str):
    if name == "MainWindow":
        from orcanvas.gui import main_window as mod
    elif name == "SettingsDialog":
        from orcanvas.gui.dialogs import settings as mod
    elif name == "set_language":
        from orcanvas.gui import i18n as mod
    elif name == "Settings":
        from orcanvas.runtime import settings as mod
    else:
        raise AttributeError(name)
    value = getattr(mod, name)
    globals()[name] = value
    return value


def _g(name: str):
    """A lazily imported name (a value set on the module, e.g. by a test, wins)."""
    return globals()[name] if name in globals() else __getattr__(name)


def _preload_libraries() -> None:
    """Load the big libraries on another thread while Qt starts and the splash screen is drawn."""
    def work() -> None:
        try:
            import numpy  # noqa: F401
            import vtkmodules.vtkRenderingOpenGL2  # noqa: F401
            import vtkmodules.vtkRenderingVolumeOpenGL2  # noqa: F401
            import vtkmodules.vtkChartsCore  # noqa: F401
            import vtkmodules.vtkInteractionWidgets  # noqa: F401
        except Exception:  # noqa: BLE001 - the normal import reports it
            pass

    threading.Thread(target=work, name="orcanvas-preload", daemon=True).start()


def _make_splash(app: QApplication):
    """A small window with the icon and the version, shown while the main window is built."""
    from PySide6.QtCore import QRect, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
    from PySide6.QtWidgets import QLabel

    from orcanvas import __version__
    from orcanvas.gui.icons import app_icon_pixmap

    ratio = app.devicePixelRatio() if hasattr(app, "devicePixelRatio") else 1.0
    w, h = 420, 200
    pm = QPixmap(int(w * ratio), int(h * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(QColor("#f8fafc"))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QColor("#cbd5e1"))
    p.drawRect(QRectF(0.5, 0.5, w - 1, h - 1))
    p.drawPixmap(QRect(32, 52, 96, 96), app_icon_pixmap(int(round(96 * ratio))))
    f = QFont()
    f.setPointSize(22)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("#0f172a"))
    p.drawText(QRectF(150, 58, 260, 40), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "Orcanvas")
    f.setPointSize(10)
    f.setBold(False)
    p.setFont(f)
    p.setPen(QColor("#475569"))
    p.drawText(QRectF(152, 100, 260, 24), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
               f"{__version__} · GUI for ORCA")
    p.drawText(QRectF(152, 124, 260, 24), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
               "正在启动… / Starting…")
    p.end()
    # not QSplashScreen: with Qt 6 on Windows its show() waits a full second
    splash = QLabel()
    splash.setWindowFlags(Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
    splash.setPixmap(pm)
    splash.setFixedSize(w, h)
    splash.move(app.primaryScreen().availableGeometry().center() - splash.rect().center())
    splash.show()
    app.processEvents()
    return splash


def _configure_logging() -> None:
    log_path = default_log_path()
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(log_path, encoding="utf-8")
        formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        handler.setFormatter(formatter)
        root_logger = logging.getLogger("orcanvas")
        root_logger.setLevel(logging.INFO)
        if not root_logger.handlers:
            root_logger.addHandler(handler)
    except OSError:
        pass


def _parse_size(spec: str) -> tuple[int, int]:
    parts = spec.lower().split("x")
    if len(parts) != 2:
        raise argparse.ArgumentTypeError(f"Invalid size {spec!r}; expected WIDTHxHEIGHT (e.g. 1400x900)")
    w, h = int(parts[0]), int(parts[1])
    if w < 320 or h < 240:
        raise argparse.ArgumentTypeError(f"Window size too small: {w}x{h}")
    return w, h


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orcanvas",
        description="Orcanvas — cross-platform GUI for ORCA quantum chemistry.",
    )
    from orcanvas import __version__

    parser.add_argument("--version", action="version", version=f"Orcanvas {__version__}")
    # the packaged Windows program has no console: write the version to a file instead (package checks)
    parser.add_argument("--version-file", metavar="OUT.txt", default=None, help=argparse.SUPPRESS)
    parser.add_argument("file", nargs="?", help="Optional file to open (.out, .log, .fchk, .molden, .hess, .xyz, .allxyz, .inp, .gjf, .mol, .sdf, .mol2, .pdb)")
    parser.add_argument("--screenshot", metavar="OUT.png", help="Render and save a screenshot, then exit")
    parser.add_argument(
        "--tab",
        choices=["info", "trajectory", "vibrations", "spectra", "orbitals", "build", "jobs"],
        default=None,
        help="Initial right-dock tab to activate",
    )
    parser.add_argument("--mode", type=int, default=None, help="Vibrational mode index to select")
    parser.add_argument("--frame", type=int, default=None, help="Trajectory frame index (0-based) to select")
    parser.add_argument("--plot", metavar="WHAT", default=None,
                        help="With --screenshot: draw an orbital first (homo, lumo or its number), eldens, spindens or esp")
    parser.add_argument("--size", type=_parse_size, default=(1400, 900), help="Window size WxH (default 1400x900)")
    parser.add_argument("--settings", action="store_true", help="Open the Settings dialog (for screenshot/smoke mode)")
    parser.add_argument(
        "--settings-tab",
        choices=["general", "tools"],
        default="tools",
        help="Initial tab inside the Settings dialog when --settings is passed",
    )
    parser.add_argument("--lang", choices=["auto", "zh_CN", "en"], default=None, help="Override UI language")
    parser.add_argument("--software-gl", action="store_true",
                        help="Draw the 3-D view on the processor (Mesa) instead of the graphics card")
    parser.add_argument("--smiles", metavar="SMILES", default=None,
                        help="Build a new structure from SMILES (needs RDKit) instead of opening a file")
    parser.add_argument("--job-setup", action="store_true",
                        help="Open the calculation setup dialog for FILE (for screenshot/smoke mode)")
    return parser


def _set_windows_app_id() -> None:
    """Windows groups taskbar buttons by the process: without its own ID a run from source shows
    Python's icon in the taskbar instead of Orcanvas's."""
    if sys.platform != "win32" or getattr(sys, "frozen", False):
        # the packaged Orcanvas.exe has its own icon, which the taskbar uses without an ID; with an
        # ID the taskbar took the icon of the first native window (a VTK one) and showed a blank one
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TDChouQ.Orcanvas")
    except (AttributeError, OSError):
        pass


def main(argv: Sequence[str] | None = None) -> int:
    """Launch the Orcanvas GUI application."""
    parser = build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.version_file:
        from orcanvas import __version__

        Path(args.version_file).write_text(f"Orcanvas {__version__}\n", encoding="utf-8")
        return 0

    if args.file:
        args.file = str(Path(args.file).absolute())       # WSL refuses a relative working folder
    if sys.platform == "win32":
        os.environ.setdefault("WSL_UTF8", "1")            # wsl.exe writes its own messages in UTF-16 otherwise
    _set_windows_app_id()
    app = QApplication.instance()
    created_app = app is None
    paths.name_program()
    settings_path = default_settings_path()
    paths.keep_matplotlib_cache()
    if app is None:
        # before Qt or VTK load an OpenGL library
        if software_gl.requested(settings_path, args.software_gl):
            software_gl.activate(settings_path.parent)
        _preload_libraries()                              # VTK brings OpenGL: not before software_gl
        app = QApplication([sys.argv[0]])
    assert isinstance(app, QApplication)

    app.setStyle("Fusion")
    app.setWindowIcon(make_app_icon())
    screenshot_mode = args.screenshot is not None
    splash = _make_splash(app) if created_app and not screenshot_mode else None

    _configure_logging()
    if software_gl.last_error():
        logging.getLogger("orcanvas").warning("Software rendering is off: %s", software_gl.last_error())
    reporter = None
    if created_app and not screenshot_mode:
        from orcanvas.gui.error_report import ErrorReporter

        reporter = ErrorReporter(app)
        reporter.install(default_log_path().with_name("crash.log"))

    settings = _g("Settings").load(settings_path)
    _g("set_language")(args.lang if args.lang is not None else settings.language)

    win = _g("MainWindow")(
        settings=settings,
        settings_path=settings_path,
        restore_state=not screenshot_mode,
    )
    if created_app:
        from orcanvas.gui.diagnostics import capture_vtk_messages

        capture_vtk_messages()
    if reporter is not None:
        reporter.window = win
    if screenshot_mode:
        from PySide6.QtCore import Qt

        w, h = args.size
        win.resize(w, h)
        win.resizeDocks([win.dock], [max(460, int(w * 0.36))], Qt.Orientation.Horizontal)

    # A plain "orcanvas FILE" (file association, double-click, drag onto the exe) opens the file
    # after the window is up, in the background with a progress dialog, so a huge trajectory
    # never freezes start-up. Options that act on the loaded document keep the synchronous path.
    async_open = bool(args.file) and not screenshot_mode and args.tab is None and args.frame is None \
        and args.mode is None and not args.job_setup
    if args.file and not async_open:
        ok = win.load_document(args.file, show_error_dialog=not screenshot_mode)
        if not ok and screenshot_mode:
            win.close()
            return 2

    if args.smiles and not args.file:
        if not win.new_from_smiles(args.smiles, show_errors=not screenshot_mode) and screenshot_mode:
            win.close()
            return 2

    if args.tab:
        if not win.select_tab_by_name(args.tab) and screenshot_mode:
            logging.getLogger("orcanvas").error("Requested tab %r is not enabled for %s", args.tab, args.file)
            win.close()
            return 3

    if args.frame is not None and win.document is not None and win.document.frames:
        win.trajectory_panel.set_frame(args.frame)

    if args.mode is not None and win.document is not None and win.document.vibrations is not None:
        # In screenshot mode show displacement arrows clearly at equilibrium without racey timer drift
        win.vibrations_panel.select_mode(
            args.mode,
            start_animation=not screenshot_mode,
            show_arrows=True,
        )

    if screenshot_mode:
        return _run_screenshot_mode(app, win, args)

    win.show()
    if splash is not None:
        splash.close()
    if created_app:
        from orcanvas.gui.tray import install_tray

        win.tray = install_tray(win)   # icon at the bottom right; closing the window still quits
        win.enable_view_check()
        QTimer.singleShot(3000, win.enable_update_check)
    # ORCA installations without a known version (settings from 0.6) are detected in the background
    win.enable_version_detection()
    if async_open:
        QTimer.singleShot(0, lambda: win.open_file_async(args.file))
    if args.settings:
        tab_idx = 0 if args.settings_tab == "general" else 1
        QTimer.singleShot(50, lambda: win.open_settings_dialog(initial_tab=tab_idx))

    return int(app.exec()) if created_app else 0


def _run_screenshot_mode(app: QApplication, win, args: argparse.Namespace) -> int:
    """Show the window (or settings dialog), wait for full VTK+Qt render, save PNG, exit."""
    out_path = Path(args.screenshot)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    exit_code = [0]

    if args.settings or args.job_setup:
        if args.job_setup:
            win.open_job_setup()
            dlg = getattr(win, "_job_dialog", None)
            if dlg is None:
                return 6
            dlg.resize(1080, 720)
        else:
            tab_idx = 0 if args.settings_tab == "general" else 1
            dlg = _g("SettingsDialog")(win._settings, initial_tab=tab_idx, parent=None)
            dlg.resize(680, 680)
        dlg.show()

        def _capture_dlg() -> None:
            try:
                app.processEvents()
                pm = dlg.grab()
                if not pm.save(str(out_path), "PNG"):
                    exit_code[0] = 4
            except Exception:
                logging.getLogger("orcanvas").exception("Failed to capture settings screenshot")
                exit_code[0] = 5
            finally:
                dlg.close()
                win.close()
                app.quit()

        QTimer.singleShot(350, _capture_dlg)
        app.exec()
        return exit_code[0]

    win.show()

    def _capture_win() -> None:
        try:
            app.processEvents()
            win.viewer.plotter.render()
            app.processEvents()
            pm = win.grab_composited_pixmap()
            if pm.isNull() or not pm.save(str(out_path), "PNG"):
                exit_code[0] = 4
        except Exception:
            logging.getLogger("orcanvas").exception("Failed to capture window screenshot")
            exit_code[0] = 5
        finally:
            win.close()
            app.quit()

    def _wait_for_plot(left: int = 600) -> None:
        """Up to five minutes for orca_plot / orca_vpot, then the picture (exit code 7: nothing was drawn)."""
        panel = win.orbitals_panel
        if panel.busy and left > 0:
            QTimer.singleShot(500, lambda: _wait_for_plot(left - 1))
            return
        if panel.busy or not panel.has_surface:
            print(panel.lbl_orb_status.text(), file=sys.stderr) if sys.stderr else None
            exit_code[0] = 7
        QTimer.singleShot(500, _capture_win)

    def _start_plot() -> None:
        if not win.orbitals_panel.plot_named(args.plot):
            exit_code[0] = 7
        _wait_for_plot()

    QTimer.singleShot(500, _start_plot if args.plot else _capture_win)
    app.exec()
    return exit_code[0]
