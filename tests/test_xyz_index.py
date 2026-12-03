"""Indexed (lazy) reading of big XYZ trajectories."""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

from orcanvas.io import xyz_index
from orcanvas.io.registry import load_file
from orcanvas.io.xyz import read_xyz_ex
from orcanvas.io.xyz_index import LazyFrames, LoadCancelled, index_xyz, read_trajectory

DATA = Path(__file__).parent / "data" / "orca611"
MD_TRAJ = DATA / "md" / "zundel_md_traj.xyz"


def _write_md(path: Path, nframes: int, natoms: int = 5, *, crlf: bool = False, tail: str = "") -> None:
    rng = np.random.default_rng(1)
    nl = "\r\n" if crlf else "\n"
    out = []
    for k in range(nframes):
        out.append(str(natoms))
        out.append(f"# ORCA AIMD Position Step {k}, t={0.5 * k:.2f} fs, E_Pot={-1000.0 - k:.8f} kJ mol^-1, "
                   "Unit is Angstrom")
        for i in range(natoms):
            x, y, z = rng.normal(size=3)
            out.append(f"  {'OHHHH'[i % 5]}  {x:14.8f}  {y:14.8f}  {z:14.8f}")
    path.write_text(nl.join(out) + nl + tail, encoding="utf-8", newline="")


def test_index_matches_plain_reader_frame_by_frame(tmp_path):
    for crlf in (False, True):
        f = tmp_path / f"t{int(crlf)}.xyz"
        _write_md(f, 40, crlf=crlf)
        lazy = index_xyz(f)
        plain, trunc = read_xyz_ex(f)
        assert isinstance(lazy, LazyFrames) and len(lazy) == len(plain) == 40 and not trunc
        for k in (0, 1, 17, 39, -1):
            assert lazy[k].molecule.symbols == plain[k].molecule.symbols
            assert np.allclose(lazy[k].molecule.coords, plain[k].molecule.coords)
            assert lazy[k].comment == plain[k].comment
        assert lazy.md is not None and lazy.md["time"][-1] == pytest.approx(19.5)
        assert lazy.comments[3] == plain[3].comment and len(lazy.comments) == 40
        assert [f.comment for f in lazy[2:4]] == [plain[2].comment, plain[3].comment]
        lazy.close()


def test_real_orca_md_trajectory_indexed():
    lazy = index_xyz(MD_TRAJ)
    plain, _ = read_xyz_ex(MD_TRAJ)
    assert len(lazy) == len(plain) == 31
    assert all(np.allclose(lazy[k].molecule.coords, plain[k].molecule.coords) for k in range(31))
    assert lazy.md["step"][-1] == 60


def test_incomplete_last_frame_is_dropped(tmp_path):
    f = tmp_path / "running.xyz"
    _write_md(f, 10, tail="5\n# ORCA AIMD Position Step 10, t=5.00 fs, E_Pot=-1.0 kJ mol^-1\n  O 0 0 0\n")
    lazy, truncated = read_trajectory(f, force_lazy=True)
    assert isinstance(lazy, LazyFrames) and len(lazy) == 10 and truncated
    # the last complete frame still reads correctly
    assert lazy[-1].molecule.natoms == 5


def test_changing_atom_count_falls_back_to_plain_reader(tmp_path):
    f = tmp_path / "mixed.xyz"
    f.write_text("2\nfirst\nH 0 0 0\nH 0 0 0.74\n3\nsecond\nO 0 0 0\nH 0 0.76 0.5\nH 0 -0.76 0.5\n",
                 encoding="utf-8")
    with pytest.raises(xyz_index.XyzIndexError):
        index_xyz(f)
    frames, _ = read_trajectory(f, force_lazy=True)
    assert isinstance(frames, list) and [fr.molecule.natoms for fr in frames] == [2, 3]


def test_cancel_and_progress(tmp_path):
    f = tmp_path / "t.xyz"
    _write_md(f, 30)
    with pytest.raises(LoadCancelled):
        index_xyz(f, cancel=lambda: True)
    seen = []
    index_xyz(f, progress=seen.append)
    assert seen[-1] == 1.0 and all(0 <= v <= 1 for v in seen)


def test_registry_uses_index_for_big_files_and_never_parses_every_frame(tmp_path, monkeypatch):
    monkeypatch.setattr(xyz_index, "LAZY_THRESHOLD_BYTES", 1000)
    f = tmp_path / "big_md_traj.xyz"
    _write_md(f, 200)
    parsed = []
    orig = LazyFrames.__getitem__

    def counting(self, i):
        parsed.append(i)
        return orig(self, i)

    monkeypatch.setattr(LazyFrames, "__getitem__", counting)
    doc = load_file(f)
    assert isinstance(doc.frames, LazyFrames) and doc.md is not None and len(doc.md.frame_time) == 200
    assert len(parsed) <= 2           # the document's structure (last frame), nothing else
    # an IRC trajectory name with an index: decided by name, frames read only for the path
    g = tmp_path / "x_IRC_Full_trj.xyz"
    shutil.copy(DATA / "paths" / "hcn_irc_IRC_Full_trj.xyz", g)
    doc = load_file(g)
    assert doc.reaction_path is not None and doc.reaction_path.ts_point == 23


def test_lazy_export_copies_bytes(tmp_path):
    f = tmp_path / "t.xyz"
    _write_md(f, 12)
    lazy = index_xyz(f)
    out = tmp_path / "copy.xyz"
    lazy.copy_to(out)
    assert out.read_bytes() == f.read_bytes()


def _win(qtbot):
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    win = MainWindow(settings=Settings(), settings_path=Path("unused.json"), restore_state=False)
    qtbot.addWidget(win)
    return win


def test_gui_background_open_can_be_cancelled(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(xyz_index, "LAZY_THRESHOLD_BYTES", 1000)
    f = tmp_path / "md_traj.xyz"
    _write_md(f, 300)
    win = _win(qtbot)
    # cancelled at once: nothing is loaded, the window stays usable
    monkeypatch.setattr("orcanvas.gui.main_window._LoadWorker.cancel", lambda self: None)
    orig_run = __import__("orcanvas.gui.main_window", fromlist=["_LoadWorker"])._LoadWorker.run

    def run_cancelled(self):
        self._cancel = True
        orig_run(self)

    monkeypatch.setattr("orcanvas.gui.main_window._LoadWorker.run", run_cancelled)
    win.open_file_async(f)
    qtbot.waitUntil(lambda: not win._load_workers, timeout=10000)
    assert win.document is None
    # normal background open of the same (indexed) file
    monkeypatch.setattr("orcanvas.gui.main_window._LoadWorker.run", orig_run)
    win.open_file_async(f)
    qtbot.waitUntil(lambda: win.document is not None, timeout=10000)
    assert isinstance(win.document.frames, LazyFrames) and win.document.md is not None
    panel = win.trajectory_panel
    panel.set_frame(150)
    assert win.viewer.molecule.natoms == 5


def test_command_line_file_opens_after_the_window_is_shown(monkeypatch, tmp_path):
    from orcanvas import app as app_mod

    calls = []
    monkeypatch.setattr(app_mod.MainWindow, "load_document", lambda self, *a, **k: calls.append("sync") or True)
    monkeypatch.setattr(app_mod.MainWindow, "open_file_async", lambda self, p: calls.append(("async", str(p))))
    monkeypatch.setattr(app_mod, "default_settings_path", lambda: tmp_path / "s.json")
    f = tmp_path / "x.xyz"
    f.write_text("1\n\nH 0 0 0\n", encoding="utf-8")
    app_mod.main([str(f)])
    assert calls == []                       # nothing is read before the window is up
    app_mod.QApplication.instance().processEvents()
    assert calls == [("async", str(f))]
