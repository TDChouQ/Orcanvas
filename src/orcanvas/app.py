"""Orcanvas GUI application entry point and CLI screenshot/smoke mode."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
import sys
from typing import Sequence

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from orcanvas.gui.dialogs.settings import SettingsDialog
from orcanvas.gui.i18n import set_language
from orcanvas.gui.icons import make_app_icon
from orcanvas.gui.main_window import MainWindow, default_log_path, default_settings_path
from orcanvas.runtime.settings import Settings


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
    parser.add_argument("file", nargs="?", help="Optional file to open (.out, .log, .hess, .xyz, .allxyz, .inp, .gjf, .mol, .sdf, .mol2, .pdb)")
    parser.add_argument("--screenshot", metavar="OUT.png", help="Render and save a screenshot, then exit")
    parser.add_argument(
        "--tab",
        choices=["info", "trajectory", "vibrations", "spectra", "orbitals", "build", "jobs"],
        default=None,
        help="Initial right-dock tab to activate",
    )
    parser.add_argument("--mode", type=int, default=None, help="Vibrational mode index to select")
    parser.add_argument("--frame", type=int, default=None, help="Trajectory frame index (0-based) to select")
    parser.add_argument("--size", type=_parse_size, default=(1400, 900), help="Window size WxH (default 1400x900)")
    parser.add_argument("--settings", action="store_true", help="Open the Settings dialog (for screenshot/smoke mode)")
    parser.add_argument(
        "--settings-tab",
        choices=["general", "tools"],
        default="tools",
        help="Initial tab inside the Settings dialog when --settings is passed",
    )
    parser.add_argument("--lang", choices=["auto", "zh_CN", "en"], default=None, help="Override UI language")
    parser.add_argument("--smiles", metavar="SMILES", default=None,
                        help="Build a new structure from SMILES (needs RDKit) instead of opening a file")
    parser.add_argument("--job-setup", action="store_true",
                        help="Open the calculation setup dialog for FILE (for screenshot/smoke mode)")
    return parser


def _set_windows_app_id() -> None:
    """Windows groups taskbar buttons by the process: without its own ID a run from source shows
    Python's icon in the taskbar instead of Orcanvas's."""
    if sys.platform != "win32":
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

    _set_windows_app_id()
    app = QApplication.instance()
    created_app = app is None
    if app is None:
        app = QApplication([sys.argv[0]])
    assert isinstance(app, QApplication)

    app.setOrganizationName("Orcanvas")
    app.setApplicationName("Orcanvas")
    app.setStyle("Fusion")
    app.setWindowIcon(make_app_icon())

    _configure_logging()

    settings_path = default_settings_path()
    settings = Settings.load(settings_path)
    set_language(args.lang if args.lang is not None else settings.language)

    screenshot_mode = args.screenshot is not None
    win = MainWindow(
        settings=settings,
        settings_path=settings_path,
        restore_state=not screenshot_mode,
    )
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
    if async_open:
        QTimer.singleShot(0, lambda: win.open_file_async(args.file))
    if args.settings:
        tab_idx = 0 if args.settings_tab == "general" else 1
        QTimer.singleShot(50, lambda: win.open_settings_dialog(initial_tab=tab_idx))

    return int(app.exec()) if created_app else 0


def _run_screenshot_mode(app: QApplication, win: MainWindow, args: argparse.Namespace) -> int:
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
            dlg = SettingsDialog(win._settings, initial_tab=tab_idx, parent=None)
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

    QTimer.singleShot(500, _capture_win)
    app.exec()
    return exit_code[0]
