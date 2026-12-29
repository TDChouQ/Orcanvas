"""The calculation and settings dialogs fit a laptop screen (1920x1080 leaves about 1030 px usable)."""

from __future__ import annotations

import numpy as np
import pytest

from orcanvas.core.molecule import Molecule
from orcanvas.gui.dialogs.job_setup import JobSetupDialog
from orcanvas.gui.dialogs.settings import SettingsDialog
from orcanvas.inputgen.builder import JobSpec
from orcanvas.runtime.orca_installs import OrcaInstall
from orcanvas.runtime.settings import Settings
from orcanvas.runtime.tools import ToolConfig

#: the dialogs must work in this much height (1366x768 laptops, taskbar and title bar taken off)
MAX_MIN_HEIGHT = 700

WATER = Molecule(symbols=["O", "H", "H"], coords=np.array([[0.0, 0.0, 0.0], [0.96, 0.0, 0.0], [-0.24, 0.93, 0.0]]))


def _installs() -> list[OrcaInstall]:
    return [OrcaInstall(id=f"i{n}", name=f"ORCA {v}", version=v, tool=ToolConfig(mode="wsl", path=f"/o{n}/orca"))
            for n, v in enumerate(("6.1.1", "7.0.0", "7.0.0"))]


@pytest.mark.parametrize("spec", [
    JobSpec(task="opt_freq", method="B3LYP"),
    JobSpec(task="sp", method="DLPNO-CCSD(T)", basis="def2-TZVP"),     # extra DLPNO row
    JobSpec(task="opt", method="SURFF"),                              # extra SURFF row
    JobSpec(task="sp", method="PBE0", use_gpu=True),                  # GPU warning shown
])
def test_job_setup_dialog_fits_the_screen(qtbot, tmp_path, spec):
    dlg = JobSetupDialog(WATER, default_dir=tmp_path, default_stem="w", initial_spec=spec,
                         orca_installs=_installs(), default_orca="i1", last_orca="i1")
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.wait(20)
    assert dlg.minimumSizeHint().height() <= MAX_MIN_HEIGHT
    assert dlg.minimumSizeHint().width() <= 1366
    dlg.resize(1366, MAX_MIN_HEIGHT)
    qtbot.wait(20)
    assert dlg.height() <= MAX_MIN_HEIGHT + 1
    # the buttons stay inside the window, the form scrolls instead
    for btn in (dlg.btn_save, dlg.btn_run, dlg.btn_close):
        bottom = btn.mapTo(dlg, btn.rect().bottomLeft()).y()
        assert 0 < bottom <= dlg.height()
    assert dlg._form_scroll.widget() is dlg._form_host
    assert dlg._form_scroll.verticalScrollBar().maximum() > 0          # the form is taller than the view


def test_job_setup_dialog_default_size_is_not_larger_than_the_screen(qtbot, tmp_path):
    dlg = JobSetupDialog(WATER, default_dir=tmp_path, default_stem="w")
    qtbot.addWidget(dlg)
    avail = dlg.screen().availableGeometry()
    assert dlg.height() <= max(avail.height(), dlg.minimumSizeHint().height())
    assert dlg.width() <= max(avail.width(), dlg.minimumSizeHint().width())


@pytest.mark.parametrize("tab", [0, 1, 2])
def test_settings_dialog_fits_the_screen(qtbot, tab):
    s = Settings(orca_installs=_installs(), default_orca="i0")
    dlg = SettingsDialog(s, initial_tab=tab)
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.wait(20)
    assert dlg.minimumSizeHint().height() <= MAX_MIN_HEIGHT


@pytest.mark.parametrize("lang", ["en", "zh_CN"])
def test_reaction_windows_fit_the_screen(qtbot, lang):
    from pathlib import Path

    from orcanvas.gui.dialogs.export_si import ExportSIDialog
    from orcanvas.gui.dialogs.reaction import ReactionDialog
    from orcanvas.gui.dialogs.restart import RestartDialog
    from orcanvas.gui.i18n import get_language, set_language

    folder = Path(__file__).resolve().parents[1] / "examples" / "15_tutorial_reaction"
    old = get_language()
    set_language(lang)
    try:
        rx = ReactionDialog()
        qtbot.addWidget(rx)
        rx.add_paths(sorted(folder.glob("*.out")))             # with errors in the list, its tallest state
        si = ExportSIDialog(rx.reaction, rx.evaluation, start=folder / "x.orcrxn")
        rs = RestartDialog(path=folder / "ts_water.out")
        for d in (si, rs):
            qtbot.addWidget(d)
        for d in (rx, si, rs):
            d.show()
            qtbot.wait(20)
            hint = d.minimumSizeHint()
            assert hint.height() <= MAX_MIN_HEIGHT and hint.width() <= 1366, (type(d).__name__, hint)
        rx._dirty = False
    finally:
        set_language(old)
