"""Tests for runtime.jobs (command construction everywhere; real ORCA runs only when configured)."""

from __future__ import annotations

import os
from pathlib import Path, PureWindowsPath
import subprocess
import sys
import time

import pytest

from orcanvas.inputgen import JobSpec, build_input
from orcanvas.io.xyz import read_xyz
from orcanvas.runtime.jobs import JobError, build_job_command, start_job, wsl_launcher_text
from orcanvas.runtime.tools import ToolConfig

DATA = Path(__file__).parent / "data" / "orca611"


def test_wsl_job_command_uses_setsid_and_launcher_script():
    cfg = ToolConfig(mode="wsl", path="/opt/orca/orca", distro="Ubuntu", env_setup="source ~/env/orca.sh")
    inp = PureWindowsPath(r"E:\calc\水 分子\h2o_opt.inp")
    cmd = build_job_command(cfg, inp)
    assert cmd == ["wsl.exe", "-d", "Ubuntu", "--cd", "/mnt/e/calc/水 分子", "--exec",
                   "setsid", "-w", "bash", "-l", ".h2o_opt.orcanvas.sh"]
    text = wsl_launcher_text(cfg, inp)
    assert text.splitlines() == ["#!/bin/bash", "source ~/env/orca.sh", "echo $$ > .h2o_opt.orcanvas.pid",
                                 "exec /opt/orca/orca h2o_opt.inp"]


def test_native_job_command():
    cfg = ToolConfig(mode="native", path=r"C:\orca\orca.exe")
    assert build_job_command(cfg, PureWindowsPath(r"D:\w\job.inp")) == [r"C:\orca\orca.exe", "job.inp"]


def test_unsafe_name_is_refused(tmp_path):
    f = tmp_path / "h2 test.inp"
    f.write_text("! HF\n", encoding="utf-8")
    with pytest.raises(JobError) as e:
        start_job(f, ToolConfig(mode="native", path="orca"))
    assert e.value.code == "unsafe_name"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")
def test_cancel_kills_children_posix(tmp_path):
    fake = tmp_path / "fakeorca"
    fake.write_text("#!/bin/bash\nsleep 60 &\nsleep 60\n", encoding="utf-8")
    fake.chmod(0o755)
    inp = tmp_path / "job.inp"
    inp.write_text("! HF\n", encoding="utf-8")
    job = start_job(inp, ToolConfig(mode="native", path=str(fake)))
    time.sleep(0.5)
    job.cancel(grace_s=1)
    assert job.state == "cancelled"
    time.sleep(0.3)
    out = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
    assert "sleep 60" not in out


def _wsl_cfg() -> ToolConfig:
    return ToolConfig(mode="wsl", path=os.environ["ORCANVAS_WSL_ORCA"],
                      distro=os.environ.get("ORCANVAS_WSL_DISTRO", ""),
                      env_setup=os.environ.get("ORCANVAS_WSL_ENV", ""))


needs_wsl = pytest.mark.skipif(
    os.environ.get("ORCANVAS_TEST_WSL") != "1" or not os.environ.get("ORCANVAS_WSL_ORCA"),
    reason="needs ORCA in WSL (ORCANVAS_TEST_WSL=1, ORCANVAS_WSL_ORCA)",
)


@needs_wsl
def test_wsl_job_runs_to_completion(tmp_path):
    mol = read_xyz(DATA / "h2o_optfreq.xyz")[0].molecule
    inp = tmp_path / "水 分子" / "h2o_sp.inp"
    inp.parent.mkdir()
    inp.write_text(build_input(JobSpec(task="sp", method="HF-3c", nprocs=2), mol), encoding="utf-8", newline="\n")
    job = start_job(inp, _wsl_cfg())
    assert job.wait(timeout=120) == "finished"
    assert "FINAL SINGLE POINT ENERGY" in job.out_path.read_text(encoding="utf-8")
    assert not job.pid_file.exists() and not job.launcher_file.exists()


@needs_wsl
def test_wsl_cancel_stops_orca_inside_linux(tmp_path):
    mol = read_xyz(DATA / "benzene_optfreq.xyz")[0].molecule
    inp = tmp_path / "long_job.inp"
    inp.write_text(build_input(JobSpec(task="opt_freq", method="B3LYP", basis="def2-TZVP", nprocs=2), mol),
                   encoding="utf-8", newline="\n")
    cfg = _wsl_cfg()
    job = start_job(inp, cfg)
    time.sleep(6)
    assert job.poll() == "running"
    job.cancel(grace_s=3)
    assert job.state == "cancelled"
    time.sleep(1)
    # --exec: no second shell parse, so the pipe really runs inside Linux
    wsl = ["wsl.exe", *(["-d", cfg.distro] if cfg.distro else []), "--exec", "bash", "-c",
           "ps -eo args | grep -c '[l]ong_job' || true"]
    left = subprocess.run(wsl, capture_output=True, text=True).stdout.strip()
    assert left == "0", f"{left} ORCA processes still running"


def test_low_priority_launcher_and_command():
    from orcanvas.runtime.jobs import wsl_launcher_text
    from orcanvas.runtime.tools import WSL_LOW_PRIORITY, build_command

    cfg = ToolConfig(mode="wsl", path="/opt/orca/orca", env_setup="source ~/env/orca.sh")
    text = wsl_launcher_text(cfg, PureWindowsPath(r"E:\calc\h2o.inp"), low_priority=True)
    lines = text.splitlines()
    assert lines.index(WSL_LOW_PRIORITY) < next(i for i, ln in enumerate(lines) if ln.startswith("exec "))
    assert WSL_LOW_PRIORITY not in wsl_launcher_text(cfg, PureWindowsPath(r"E:\calc\h2o.inp"))
    plot = build_command(ToolConfig(mode="wsl", path="/opt/orca/orca_plot"), ["h2o.gbw", "-i"], r"E:\calc",
                         low_priority=True)
    assert plot[plot.index("-lc") + 1].splitlines()[0] == WSL_LOW_PRIORITY


def test_settings_remember_low_priority():
    from orcanvas.runtime.settings import Settings

    assert Settings().low_priority_jobs is True
    assert Settings.from_dict({"low_priority_jobs": False}).low_priority_jobs is False
    assert Settings.from_dict(Settings().to_dict()).low_priority_jobs is True


def test_memory_and_core_warnings():
    from orcanvas.core.molecule import Molecule
    from orcanvas.inputgen.builder import JobSpec, validate

    mol = Molecule(["O", "H", "H"], [[0, 0, 0], [0, 0.76, 0.59], [0, -0.76, 0.59]])
    spec = JobSpec(nprocs=8, maxcore_mb=1500)
    codes = {i.code: i for i in validate(spec, mol, cores=16, memory_mb=16 * 1024)}
    assert "memory_high" in codes and codes["memory_high"].params["suggest"] <= 1200
    assert "memory_high" not in {i.code for i in validate(spec, mol, cores=16, memory_mb=32 * 1024)}
    assert "too_many_cores" in {i.code for i in validate(JobSpec(nprocs=32), mol, cores=16)}
    assert not {i.code for i in validate(spec, mol)} & {"memory_high", "too_many_cores"}


@pytest.mark.skipif(os.environ.get("ORCANVAS_TEST_WSL") != "1", reason="needs WSL")
def test_wsl_job_really_runs_at_low_priority(tmp_path):
    cfg = _wsl_cfg()
    inp = tmp_path / "slow.inp"
    inp.write_text("! HF def2-TZVP\n* xyz 0 1\nC 0 0 0\nC 0 0 1.53\nH 1 0 -0.36\nH -0.5 0.87 -0.36\n"
                   "H -0.5 -0.87 -0.36\nH 1 0 1.89\nH -0.5 0.87 1.89\nH -0.5 -0.87 1.89\n*\n", newline="\n")
    job = start_job(inp, cfg)
    try:
        for _ in range(100):
            if job.pid_file.is_file():
                break
            time.sleep(0.1)
        sid = job.pid_file.read_text().strip()
        wsl = ["wsl.exe", *(["-d", cfg.distro] if cfg.distro else []), "--exec", "ps", "-o", "ni=", "-p", sid]
        nice = ""
        for _ in range(5):            # the small job can end before ps looks (it did on an idle machine)
            nice = subprocess.run(wsl, capture_output=True, text=True, timeout=20).stdout.strip()
            if nice or job.poll() != "running":
                break
            time.sleep(0.2)
        # skip only when the job really ran and ended too quickly; one that failed (wrong path, input
        # refused) must fail the test (review G)
        if not nice and job.poll() == "finished":
            pytest.skip("the ORCA job ended before its priority could be read")
        assert nice == "19"
    finally:
        job.cancel()


# ----------------------------------------------------------------------------- existing results
def _py_orca(tmp_path: Path, body: str = "print('fake ORCA run')") -> ToolConfig:
    """A stand-in for ORCA that runs on every platform (python script, native mode)."""
    script = tmp_path / "fake_orca.py"
    script.write_text(f"import sys, time\n{body}\nprint('****ORCA TERMINATED NORMALLY****')\n",
                      encoding="utf-8")
    return ToolConfig(mode="native", path=sys.executable, extra_args=[str(script)])


def test_existing_output_is_never_overwritten_silently(tmp_path):
    from orcanvas.runtime.jobs import backup_output, existing_output

    inp = tmp_path / "job.inp"
    inp.write_text("! HF\n", encoding="utf-8")
    old = tmp_path / "job.out"
    old.write_text("hours of results\n", encoding="utf-8")
    cfg = _py_orca(tmp_path)
    with pytest.raises(JobError) as e:
        start_job(inp, cfg)
    assert e.value.code == "output_exists" and old.read_text(encoding="utf-8") == "hours of results\n"
    # backup keeps the old results next to the input, under a time-stamped name
    kept = backup_output(inp)
    assert kept is not None and kept.parent == tmp_path and kept.suffix == ".out"
    assert kept.name.startswith("job.") and kept.read_text(encoding="utf-8") == "hours of results\n"
    assert existing_output(inp) is None
    assert start_job(inp, cfg).wait(timeout=60) == "finished"
    assert "fake ORCA run" in old.read_text(encoding="utf-8")
    # a second backup in the same second gets a different name
    old.write_text("second\n", encoding="utf-8")
    import os as _os
    _os.utime(old, (kept.stat().st_mtime, kept.stat().st_mtime))
    kept2 = backup_output(inp)
    assert kept2 != kept and kept2.read_text(encoding="utf-8") == "second\n"
    # an empty .out (e.g. a run that never started) is not worth keeping
    old.write_text("", encoding="utf-8")
    assert existing_output(inp) is None and start_job(inp, cfg).wait(timeout=60)


def test_jobs_panel_asks_before_overwriting(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from orcanvas.gui.panels.jobs import JobsPanel

    panel = JobsPanel()
    qtbot.addWidget(panel)
    inp = tmp_path / "job.inp"
    inp.write_text("! HF\n", encoding="utf-8")
    (tmp_path / "job.out").write_text("old results\n", encoding="utf-8")
    cfg = _py_orca(tmp_path, "time.sleep(1.5)\nprint('new run')")
    choice = {}

    def fake_exec(box):
        texts = {b.text(): b for b in box.buttons()}
        box._clicked = texts.get(choice["text"]) or box.button(QMessageBox.StandardButton.Cancel)
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda box: box._clicked)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warnings.append(a))

    from orcanvas.gui.i18n import tr

    choice["text"] = "Cancel"
    assert panel.submit(inp, cfg) is None
    assert (tmp_path / "job.out").read_text(encoding="utf-8") == "old results\n"

    choice["text"] = tr("jobs.exists_backup")
    job = panel.submit(inp, cfg)
    assert job is not None
    backups = [p for p in tmp_path.glob("job.*.out")]
    assert len(backups) == 1 and backups[0].read_text(encoding="utf-8") == "old results\n"
    # the same input cannot be started twice at once
    assert panel.submit(inp, cfg) is None and warnings
    job.wait(timeout=60)
    panel._tick()
    choice["text"] = tr("jobs.exists_overwrite")
    job2 = panel.submit(inp, cfg)
    assert job2 is not None and job2.wait(timeout=60) == "finished"
    assert len(list(tmp_path.glob("job.*.out"))) == 1          # overwrite made no new backup


def test_cancel_does_not_block_the_window(qtbot, tmp_path, monkeypatch):
    from orcanvas.gui.i18n import tr
    from orcanvas.gui.panels.jobs import JobsPanel
    from orcanvas.runtime import jobs as jobs_mod

    panel = JobsPanel()
    qtbot.addWidget(panel)
    inp = tmp_path / "slow.inp"
    inp.write_text("! HF\n", encoding="utf-8")
    job = panel.submit(inp, _py_orca(tmp_path, "time.sleep(30)"))
    assert job is not None
    real_cancel = jobs_mod.Job.cancel

    def slow_cancel(self, grace_s=5.0):   # like a WSL cancel: several slow wsl.exe calls
        time.sleep(1.5)
        real_cancel(self, grace_s)

    monkeypatch.setattr(jobs_mod.Job, "cancel", slow_cancel)
    t0 = time.monotonic()
    panel.cancel_job(job)
    assert time.monotonic() - t0 < 0.3                       # returned at once
    assert panel.table.item(0, 1).text() == tr("jobs.state.cancelling")
    assert not panel.btn_cancel.isEnabled()
    qtbot.waitUntil(lambda: not panel._cancelling, timeout=20000)
    assert job.state == "cancelled" and job._proc.poll() is not None
    assert panel.table.item(0, 1).text() == tr("jobs.state.cancelled")


def test_cancel_all_waits_for_the_processes(qtbot, tmp_path):
    from orcanvas.gui.panels.jobs import JobsPanel

    panel = JobsPanel()
    qtbot.addWidget(panel)
    started = []
    for k in range(2):
        inp = tmp_path / f"j{k}.inp"
        inp.write_text("! HF\n", encoding="utf-8")
        started.append(panel.submit(inp, _py_orca(tmp_path, "time.sleep(30)")))
    panel.cancel_all()
    assert all(j.state == "cancelled" and j._proc.poll() is not None for j in started)


@needs_wsl
def test_run_tool_cancel_stops_the_linux_process(tmp_path):
    """orca_plot / orca_vpot are started through run_tool; cancelling must not leave them in WSL."""
    import threading

    from orcanvas.runtime.tools import ToolCancelled, run_tool

    cfg = ToolConfig(mode="wsl", path="sleep", distro=os.environ.get("ORCANVAS_WSL_DISTRO", ""))
    tag = "4242.5"  # unusual duration so pgrep finds only this one
    stop = threading.Event()
    threading.Timer(2.0, stop.set).start()
    t0 = time.monotonic()
    with pytest.raises(ToolCancelled):
        run_tool(cfg, [tag], tmp_path, timeout=60, cancel=stop.is_set)
    assert time.monotonic() - t0 < 30
    prefix = ["wsl.exe", *(["-d", cfg.distro] if cfg.distro else []), "--exec"]
    left = subprocess.run([*prefix, "pgrep", "-f", f"sleep {tag}"], capture_output=True, text=True)
    assert left.returncode == 1, left.stdout                # no such process any more
    assert not list(tmp_path.glob(".orcanvas_tool_*"))
    # a normal run still returns the output
    res = run_tool(ToolConfig(mode="wsl", path="echo", distro=cfg.distro), ["hello"], tmp_path, timeout=60)
    assert res.returncode == 0 and res.stdout.strip() == "hello"


# ---------------------------------------------------------------- Linux / macOS native
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="native POSIX mode")


@posix_only
def test_native_posix_command_runs_the_environment_line(tmp_path):
    from orcanvas.runtime.tools import native_command, run_tool

    cfg = ToolConfig(mode="native", path="/opt/orca/orca", env_setup="source ~/env/orca.sh")
    cmd = native_command(cfg, ["/opt/orca/orca", "my job.inp"], low_priority=True)
    assert cmd[:2] == ["bash", "-lc"]
    assert cmd[2].startswith("source ~/env/orca.sh\nexec nice -n 19 /opt/orca/orca 'my job.inp'")
    assert native_command(ToolConfig(mode="native", path="/x"), ["/x", "a"]) == ["/x", "a"]
    # the environment really reaches the tool
    env_cfg = ToolConfig(mode="native", path="sh", env_setup="export ORCANVAS_ENV_PROBE=ok")
    r = run_tool(env_cfg, ["-c", "echo $ORCANVAS_ENV_PROBE"], tmp_path, timeout=30)
    assert r.stdout.strip() == "ok"


@posix_only
def test_native_posix_job_with_environment_and_cancel(tmp_path):
    """ORCA on a Linux desktop: env line sets what the run needs; cancel kills the whole group."""
    child_pid = tmp_path / "child.pid"
    script = tmp_path / "fake_orca.py"
    script.write_text(
        "import os, subprocess, sys, time\n"
        "assert os.environ.get('XTBEXE') == '/opt/xtb/bin/xtb', 'env line not applied'\n"
        "print('env ok', flush=True)\n"
        "if 'slow' in open(sys.argv[1]).read():\n"
        "    p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"    open({str(child_pid)!r}, 'w').write(str(p.pid))\n"
        "    time.sleep(60)\n"
        "print('****ORCA TERMINATED NORMALLY****')\n", encoding="utf-8")
    cfg = ToolConfig(mode="native", path=sys.executable, extra_args=[str(script)],
                     env_setup="export XTBEXE=/opt/xtb/bin/xtb")
    inp = tmp_path / "fast.inp"
    inp.write_text("! XTB\n", encoding="utf-8")
    assert start_job(inp, cfg, low_priority=True).wait(timeout=60) == "finished"
    assert "env ok" in inp.with_suffix(".out").read_text(encoding="utf-8")

    slow = tmp_path / "slow.inp"
    slow.write_text("! XTB slow\n", encoding="utf-8")
    job = start_job(slow, cfg, low_priority=True)
    for _ in range(100):
        if child_pid.is_file() and child_pid.read_text().strip():
            break
        time.sleep(0.1)
    pid = int(child_pid.read_text())
    job.cancel(grace_s=5)
    assert job.state == "cancelled"
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        try:                                   # reaped by init? a zombie still answers kill(0)
            with open(f"/proc/{pid}/stat") as fh:
                if fh.read().split()[2] == "Z":
                    break
        except OSError:
            break
        time.sleep(0.1)
    else:
        pytest.fail("a child of the cancelled job survived")


def _water():
    import numpy as np

    from orcanvas.core.molecule import Molecule

    return Molecule(["O", "H", "H"], np.array([[0, 0, 0.1173], [0, 0.7572, -0.4692], [0, -0.7572, -0.4692]]))


def test_followup_of_needs_both_markers(tmp_path):
    from orcanvas.inputgen import auxiliary_files
    from orcanvas.runtime.jobs import followup_of

    spec = JobSpec(task="opt", method="XTB", followup="HF-3c")
    inp = tmp_path / "w.inp"
    inp.write_text(build_input(spec, _water(), stem="w"), encoding="utf-8")
    for name, text in auxiliary_files(spec, "w").items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert followup_of(inp) == tmp_path / "w_sp.inp"
    inp.write_text(build_input(JobSpec(task="opt", method="XTB"), _water(), stem="w"), encoding="utf-8")
    assert followup_of(inp) is None                       # re-saved without a follow-up: stale file ignored
    (tmp_path / "x.inp").write_text("! HF\n* xyz 0 1\nH 0 0 0\n*\n", encoding="utf-8")
    (tmp_path / "x_sp.inp").write_text("! B3LYP\n", encoding="utf-8")
    assert followup_of(tmp_path / "x.inp") is None        # the user's own _sp.inp is never chained


def test_jobs_panel_runs_the_followup_after_a_normal_end(qtbot, tmp_path):
    from orcanvas.gui.panels.jobs import JobsPanel

    panel = JobsPanel()
    qtbot.addWidget(panel)
    panel.chk_auto_open.setChecked(False)
    cfg = _py_orca(tmp_path, "text = open(sys.argv[-1]).read()\nif 'bad' in text:\n    sys.exit(3)\n"
                             "if 'noconv' in text:\n    print('The optimization did not converge but reached the maximum')\n"
                             "else:\n    print('***        THE OPTIMIZATION HAS CONVERGED     ***')")
    a, b = tmp_path / "a.inp", tmp_path / "a_sp.inp"
    a.write_text("! ok\n", encoding="utf-8")
    b.write_text("! ok second\n", encoding="utf-8")
    (tmp_path / "a_sp.out").write_text("old\n", encoding="utf-8")
    job = panel.submit(a, cfg, then=b)
    assert panel.pending_followup(job) == b.resolve()
    job.wait(timeout=60)
    panel._tick()
    names = [j.inp_path.name for j in panel.jobs]
    assert names == ["a_sp.inp", "a.inp"]
    assert panel.jobs[0].wait(timeout=60) == "finished"
    assert len(list(tmp_path.glob("a_sp.*.out"))) == 1     # the old follow-up output was kept
    # a failed first job does not start the follow-up
    c, d = tmp_path / "c.inp", tmp_path / "c_sp.inp"
    c.write_text("! bad\n", encoding="utf-8")
    d.write_text("! ok\n", encoding="utf-8")
    job = panel.submit(c, cfg, then=d)
    job.wait(timeout=60)
    panel._tick()
    assert [j.inp_path.name for j in panel.jobs].count("c_sp.inp") == 0
    # ORCA 6.1 ends "normally" after an optimisation that ran out of cycles: no follow-up then
    e, f = tmp_path / "e.inp", tmp_path / "e_sp.inp"
    e.write_text("! noconv\n", encoding="utf-8")
    f.write_text("! ok\n", encoding="utf-8")
    job = panel.submit(e, cfg, then=f)
    assert job.wait(timeout=60) == "finished"
    panel._tick()
    assert [j.inp_path.name for j in panel.jobs].count("e_sp.inp") == 0


def test_stale_followup_after_the_input_was_edited_is_not_run(tmp_path):
    from orcanvas.inputgen import auxiliary_files
    from orcanvas.runtime.jobs import followup_of, optimization_converged

    spec = JobSpec(task="opt", method="XTB", followup="HF-3c")
    inp = tmp_path / "w.inp"
    inp.write_text(build_input(spec, _water(), stem="w"), encoding="utf-8")
    for name, text in auxiliary_files(spec, "w").items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert followup_of(inp) == tmp_path / "w_sp.inp"
    inp.write_text(inp.read_text().replace("* xyz 0 1", "* xyz -1 2"), encoding="utf-8")   # edited by hand
    problems = []
    assert followup_of(inp, problems) is None and problems == ["followup_mismatch"]
    out = tmp_path / "w.out"
    out.write_text("The optimization did not converge but reached the maximum\n****ORCA TERMINATED NORMALLY****\n")
    assert not optimization_converged(out)
    out.write_text("***        THE OPTIMIZATION HAS CONVERGED     ***\n****ORCA TERMINATED NORMALLY****\n")
    assert optimization_converged(out)
