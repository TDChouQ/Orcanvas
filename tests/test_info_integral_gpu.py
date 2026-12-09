"""Info panel: integral approximation (RIJCOSX / RI-JK / RI-J) and GPU use in the summary (ORCA 6 and 7)."""

from __future__ import annotations

from pathlib import Path

import pytest

from orcanvas.gui.i18n import TRANSLATIONS, set_language, tr
from orcanvas.gui.panels.info import InfoPanel
from orcanvas.io.registry import load_file

DATA6 = Path(__file__).parent / "data" / "orca611"
DATA7 = Path(__file__).parent / "data" / "orca700"


@pytest.mark.parametrize("lang", ["zh_CN", "en"])
def test_integral_and_gpu_rows(qtbot, lang):
    set_language(lang)
    try:
        panel = InfoPanel()
        qtbot.addWidget(panel)
        cases = [
            # (file, integral text, gpu row text or None when there is no GPU row)
            (DATA6 / "h2o_optfreq.out", tr("info.integral.RIJCOSX"), None),
            (DATA6 / "methods" / "m7_pbe_freq.out", tr("info.integral.RI-J"), None),
            (DATA6 / "benzene_optfreq.out", None, None),
            (DATA7 / "h2o_optfreq.out", tr("info.integral.RIJCOSX"), tr("info.gpu.no")),
            (DATA7 / "gpu" / "caf_rijk_cpu.out", tr("info.integral.RI-JK"), tr("info.gpu.no")),
            (DATA7 / "gpu" / "caf_rijk_gpu.out", tr("info.integral.RI-JK"), tr("info.gpu.yes")),
            (DATA7 / "gpu" / "caf_engrad_gpu.out", tr("info.integral.RI-JK"), tr("info.gpu.yes")),
        ]
        for path, integral, gpu in cases:
            panel.set_document(load_file(path))
            text = panel.summary_plain_text
            if integral is None:
                assert f"{tr('info.integral')}:" not in text, path
            else:
                assert f"{tr('info.integral')}: {integral}" in text, path
            if gpu is None:
                assert f"{tr('info.gpu')}:" not in text, path
            else:
                assert f"{tr('info.gpu')}: {gpu}" in text, path
    finally:
        set_language("en")


def test_new_strings_in_both_languages():
    keys = ["info.integral", "info.integral.RIJCOSX", "info.integral.RI-JK", "info.integral.RI-J",
            "info.gpu", "info.gpu.yes", "info.gpu.no"]
    for lang in ("zh_CN", "en"):
        for k in keys:
            assert TRANSLATIONS[lang].get(k), (lang, k)
