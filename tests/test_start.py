"""What keeps the start short: heavy libraries and plots wait until they are needed."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys

import pytest

DATA = Path(__file__).parent / "data"


def _loaded(code: str, *names: str) -> dict[str, bool]:
    """Which modules are loaded after ``code`` in a new Python."""
    out = subprocess.run([sys.executable, "-c", f"import sys\n{code}\nprint([m in sys.modules for m in {names!r}])"],
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    return dict(zip(names, eval(out.stdout.strip().splitlines()[-1])))


def test_the_splash_needs_no_numpy():
    got = _loaded("import orcanvas.app", "numpy", "matplotlib", "pyvista", "orcanvas.runtime.settings")
    assert not any(got.values()), got


def test_the_main_window_leaves_the_plots_of_matplotlib_out():
    got = _loaded("import orcanvas.gui.main_window", "pyvista", "matplotlib.figure", "matplotlib.axes",
                  "matplotlib.backends.backend_agg", "matplotlib.backends.backend_qtagg", "rdkit")
    assert got.pop("pyvista") and not any(got.values()), got


def test_pyplot_and_agg_are_the_real_ones_when_somebody_asks():
    code = ("import orcanvas.gui.viewer3d, pyvista\n"
            "import matplotlib; matplotlib.use('Agg')\n"
            "import matplotlib.pyplot as plt\n"
            "from matplotlib.backends.backend_agg import FigureCanvasAgg\n"
            "fig, ax = plt.subplots(); ax.plot([0, 1]); assert isinstance(fig.canvas, FigureCanvasAgg)\n"
            "assert isinstance(FigureCanvasAgg, type)\n"
            "pyvista.ChartMPL(fig)\n"                      # PyVista's own chart still works
            "assert plt is sys.modules['matplotlib.pyplot'] is matplotlib.pyplot")
    assert _loaded(code, "matplotlib.axes") == {"matplotlib.axes": True}


def test_runtime_names_are_found_when_asked_for():
    import orcanvas.runtime as rt
    from orcanvas.runtime import Settings, ToolConfig, win_to_wsl
    from orcanvas.runtime.settings import Settings as real

    assert Settings is real and ToolConfig and win_to_wsl
    assert all(getattr(rt, n) is not None for n in rt.__all__)
    with pytest.raises(AttributeError):
        rt.nothing


def test_plot_is_made_when_the_page_is_shown_or_asked_for(qtbot):
    from orcanvas.gui.panels.trajectory import TrajectoryPanel
    from orcanvas.io.registry import load_file

    panel = TrajectoryPanel()
    qtbot.addWidget(panel)
    panel.set_document(load_file(DATA / "orca611" / "h2o_optfreq.out"))
    assert panel._canvas is None and panel._stale               # nothing drawn for a page nobody looks at
    panel.set_frame(0)
    assert panel._canvas is None
    assert panel.figure.axes and not panel._stale               # asking for the figure draws it
    first = panel.canvas
    panel.set_frame(1)
    assert panel._stale
    panel.resize(500, 700)
    panel.show()
    qtbot.waitExposed(panel)
    assert not panel._stale and panel.canvas is first
    assert first.parent() is panel.plot_box and first.width() > 200


def test_matplotlib_cache_is_kept_in_the_packaged_program(tmp_path, monkeypatch):
    from orcanvas.gui.paths import keep_matplotlib_cache

    monkeypatch.setenv("ORCANVAS_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("MPLCONFIGDIR", "before")
    import os

    keep_matplotlib_cache()
    assert os.environ["MPLCONFIGDIR"] == "before"               # from source: Matplotlib's own folder
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    made = tmp_path / "made_by_pyinstaller"
    made.mkdir()
    monkeypatch.setenv("MPLCONFIGDIR", str(made))
    keep_matplotlib_cache()
    assert Path(os.environ["MPLCONFIGDIR"]) == tmp_path / "matplotlib" and (tmp_path / "matplotlib").is_dir()
    assert not made.exists()
