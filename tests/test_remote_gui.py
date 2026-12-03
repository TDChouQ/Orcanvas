"""Remote servers dialog, submit dialog and the Remote Jobs tab, against a fake cluster."""

from __future__ import annotations

from pathlib import Path
import time

import pytest

from test_remote import HAVE_BASH, FakeRemote

from orcanvas.runtime.remote import RemoteJob, RemoteProfile, load_jobs

pytestmark = pytest.mark.skipif(not HAVE_BASH, reason="the fake cluster needs bash")


def _prof(fake: FakeRemote, **kw) -> RemoteProfile:
    base = dict(name="lab", host="hpc.example.org", user="me", orca_path=str(fake.bin / "orca"))
    base.update(kw)
    return RemoteProfile(**base)


def _inp(folder: Path, name: str, extra: str = "") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    p.write_text(f"! XTB {extra}\n* xyz 0 1\nH 0 0 0\n*\n")
    return p


def test_profiles_dialog_edit_test_and_validate(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from orcanvas.gui.dialogs.remote import RemoteProfilesDialog
    from orcanvas.gui.i18n import tr

    fake = FakeRemote(tmp_path)
    dlg = RemoteProfilesDialog([], runner=fake)
    qtbot.addWidget(dlg)
    assert not dlg.form_box.isEnabled()
    dlg.btn_new.click()
    assert dlg.list.count() == 1 and dlg.form_box.isEnabled()
    dlg.ed_name.setText("lab")
    dlg.ed_host.setText("hpc.example.org")
    dlg.ed_user.setText("me")
    dlg.ed_orca.setText(str(fake.bin / "orca"))
    dlg.ed_wall.setText("2-00:00:00")
    dlg.ed_env.setPlainText("export A=1   # comments are fine")
    dlg.cb_sched.setCurrentIndex(dlg.cb_sched.findData("pbs"))
    dlg.btn_test.click()
    qtbot.waitUntil(lambda: dlg.btn_test.isEnabled(), timeout=20000)
    status = dlg.lbl_status.text()
    assert "ORCA" in status and "mpirun" in status
    assert tr("rem.test.ok_word") in status
    dlg.btn_copy.click()
    assert [p.name for p in dlg.profiles] == ["lab", "lab 2"]
    assert dlg.profiles[0].id != dlg.profiles[1].id                 # a copy is another server
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
    dlg.ed_orca.setText("orca")                       # "lab 2" now has a relative ORCA path
    dlg._accept()
    assert warned and dlg.result() == 0
    dlg.btn_del.click()
    dlg._accept()
    assert dlg.result() == 1 and len(dlg.profiles) == 1
    p = dlg.profiles[0]
    assert (p.scheduler, p.walltime, p.target) == ("pbs", "2-00:00:00", "me@hpc.example.org")


def test_submit_dialog_lists_files_and_stays_open_while_submitting(qtbot, tmp_path):
    from orcanvas.gui.dialogs.remote import RemoteSubmitDialog

    fake = FakeRemote(tmp_path)
    (fake.home / "hold").touch()
    work = tmp_path / "w"
    work.mkdir()
    (work / "guess.gbw").write_bytes(b"x")
    inp = work / "mol.inp"
    inp.write_text('! XTB MORead\n%pal nprocs 4 end\n%maxcore 2000\n%moinp "guess.gbw"\n'
                   '%geom InHessName "lost.hess" end\n* xyz 0 1\nH 0 0 0\n*\n')
    dlg = RemoteSubmitDialog(inp, [_prof(fake)], runner=fake)
    qtbot.addWidget(dlg)
    text = dlg.script.toPlainText()
    assert "#SBATCH --ntasks=4" in text and "#SBATCH --mem=10000M" in text
    info = dlg.lbl_info.text()
    assert "guess.gbw" in info and "lost.hess" in info              # uploaded / named but missing
    dlg.script.setPlainText(text.replace("#SBATCH --nodes=1", "#SBATCH --nodes=1\n#SBATCH --comment=edited"))
    got = []
    dlg.submitted.connect(got.append)
    dlg.btn_submit.click()
    dlg.reject()                                      # ignored while the submission runs
    assert dlg.isVisible() or not got
    qtbot.waitUntil(lambda: bool(got), timeout=20000)
    assert "--comment=edited" in (Path(got[0].remote_dir) / "job.sh").read_text()


def _panel(qtbot, tmp_path, fake, profiles, store=None):
    from orcanvas.gui.panels.remote_jobs import RemoteJobsPanel

    panel = RemoteJobsPanel(lambda: profiles, store or tmp_path / "store" / "remote_jobs.json", runner=fake)
    qtbot.addWidget(panel)
    return panel


def test_remote_tab_round_trip_and_restart(qtbot, tmp_path):
    from orcanvas.runtime.remote import RemoteSession

    fake = FakeRemote(tmp_path)
    prof = _prof(fake)
    job = RemoteSession(prof, runner=fake).submit(_inp(tmp_path / "w", "mol.inp"))
    panel = _panel(qtbot, tmp_path, fake, [prof])
    fetched, opened = [], []
    panel.result_fetched.connect(fetched.append)
    panel.open_result.connect(opened.append)
    panel.add_job(job)
    assert panel.table.rowCount() == 1 and panel._timer.isActive()
    panel.refresh()
    qtbot.waitUntil(lambda: bool(fetched), timeout=20000)          # finished -> fetched (not opened here)
    assert Path(fetched[0]) == tmp_path / "w" / "mol.out" and panel.jobs[0].fetched and not opened
    assert panel.jobs[0].state == "finished" and not panel._timer.isActive()
    assert "✓" in panel.table.item(0, 0).text()
    again = _panel(qtbot, tmp_path, fake, [prof])                  # the list survives a restart
    assert again.jobs == panel.jobs
    panel.table.selectRow(0)
    panel._tail()
    qtbot.waitUntil(lambda: "TERMINATED" in panel.output.toPlainText(), timeout=20000)
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=5000)
    panel._open()                                     # fetched: opens directly
    assert opened == [str(tmp_path / "w" / "mol.out")]


def test_jobs_ending_in_the_same_refresh_are_all_fetched(qtbot, tmp_path):
    from orcanvas.runtime.remote import RemoteSession

    fake = FakeRemote(tmp_path)
    prof = _prof(fake)
    sess = RemoteSession(prof, runner=fake)
    jobs = [sess.submit(_inp(tmp_path / f"w{k}", f"m{k}.inp")) for k in range(3)]
    panel = _panel(qtbot, tmp_path, fake, [prof])
    fetched = []
    panel.result_fetched.connect(fetched.append)
    for j in jobs:
        panel.add_job(j)
    panel.refresh()
    qtbot.waitUntil(lambda: len(fetched) == 3, timeout=30000)
    assert all(j.fetched for j in panel.jobs)


def test_server_renamed_after_submission(qtbot, tmp_path):
    from orcanvas.runtime.remote import RemoteSession

    fake = FakeRemote(tmp_path)
    prof = _prof(fake)
    job = RemoteSession(prof, runner=fake).submit(_inp(tmp_path / "w", "m.inp"))
    prof.name = "renamed"                             # same id
    panel = _panel(qtbot, tmp_path, fake, [prof])
    panel.add_job(job)
    panel.refresh()
    qtbot.waitUntil(lambda: panel.jobs[0].final, timeout=20000)
    assert panel.jobs[0].state == "finished"


def test_two_windows_share_the_job_list(qtbot, tmp_path):
    from orcanvas.runtime.remote import RemoteSession

    fake = FakeRemote(tmp_path)
    (fake.home / "hold").touch()
    prof = _prof(fake)
    sess = RemoteSession(prof, runner=fake)
    store = tmp_path / "store" / "remote_jobs.json"
    a = _panel(qtbot, tmp_path, fake, [prof], store)
    b = _panel(qtbot, tmp_path, fake, [prof], store)
    a.add_job(sess.submit(_inp(tmp_path / "w", "a.inp")))
    b.add_job(sess.submit(_inp(tmp_path / "w", "b.inp")))        # b had loaded the empty list
    names = sorted(Path(j.local_input).name for j in load_jobs(store))
    assert names == ["a.inp", "b.inp"]
    a._reload()
    assert sorted(Path(j.local_input).name for j in a.jobs) == ["a.inp", "b.inp"]


def test_big_fetch_asks_first(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from orcanvas.gui.i18n import tr
    from orcanvas.gui.panels import remote_jobs as rj
    from orcanvas.runtime.remote import RemoteSession

    fake = FakeRemote(tmp_path)
    prof = _prof(fake)
    job = RemoteSession(prof, runner=fake).submit(_inp(tmp_path / "w", "m.inp"))
    (Path(job.remote_dir) / "m.densities").write_bytes(b"0" * 5000)
    monkeypatch.setattr(rj, "ASK_FETCH_TOTAL", 1000)
    monkeypatch.setattr(rj, "AUTO_FETCH_MAX", 2000)
    asked = []

    def fake_exec(box):
        asked.append(box.text())
        box._clicked = next(b for b in box.buttons() if b.text() == tr("rem.fetch_small"))
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda box: box._clicked)
    panel = _panel(qtbot, tmp_path, fake, [prof])
    panel.chk_auto.setChecked(False)
    panel.add_job(job)
    panel.refresh()
    qtbot.waitUntil(lambda: panel.jobs[0].final and not panel.is_busy(), timeout=20000)
    panel.fetch(panel.jobs[0])
    qtbot.waitUntil(lambda: panel.jobs[0].fetched, timeout=20000)
    assert asked and "m.densities" in asked[0]
    assert panel.jobs[0].skipped == ["m.densities"] and not (tmp_path / "w" / "m.densities").exists()


def test_busy_panel_ignores_double_clicks_and_shutdown_stops_the_step(qtbot, tmp_path):
    fake = FakeRemote(tmp_path)
    stub = tmp_path / "slow_ssh"
    stub.write_text("#!/bin/bash\nsleep 30\n")
    stub.chmod(0o755)
    prof = _prof(fake, ssh_command=str(stub))
    job = RemoteJob("lab", str(tmp_path / "x.inp"), "/r/x", "1", "slurm", profile_id=prof.id, inputs=["x.inp"])
    panel = _panel(qtbot, tmp_path, None, [prof])
    panel._runner = None                              # the real runner, so abort() works
    panel.add_job(job)
    panel.refresh()
    qtbot.waitUntil(panel.is_busy, timeout=5000)
    panel.table.selectRow(0)
    panel._open()
    panel._tail()
    assert len(panel._tasks) == 1                     # nothing else was started meanwhile
    t0 = time.time()
    panel.shutdown()
    assert time.time() - t0 < 12 and not any(t.isRunning() for t in panel._tasks)


def test_settings_keep_remote_profiles(tmp_path):
    from orcanvas.runtime.settings import Settings

    s = Settings(remote_profiles=[RemoteProfile(name="a", host="h", orca_path="/o/orca", scheduler="direct")])
    s.save(tmp_path / "s.json")
    back = Settings.load(tmp_path / "s.json")
    assert back.remote_profiles == s.remote_profiles and back.remote_profiles[0].id == s.remote_profiles[0].id
    assert Settings.from_dict({"remote_profiles": [{"name": "x", "bogus": 1}, "junk"]}).remote_profiles[0].name == "x"


def test_batch_submit_one_job_per_input(qtbot, tmp_path):
    from orcanvas.gui.dialogs.remote import RemoteBatchSubmitDialog

    fake = FakeRemote(tmp_path)
    (fake.home / "hold").touch()
    work = tmp_path / "confs"
    inputs = [_inp(work, f"conf{i}.inp", "%pal nprocs 2 end" if i == 1 else "") for i in range(3)]
    bad = work / "ps.inp"                               # saved by PowerShell: ORCA cannot read it
    bad.write_bytes(b"\xff\xfe" + "! XTB\n* xyz 0 1\nH 0 0 0\n*\n".encode("utf-16-le"))
    broken = _inp(work, "bad name.inp")                  # a space: refused by the submit step
    dlg = RemoteBatchSubmitDialog([*inputs, inputs[0], bad, broken], [_prof(fake)], runner=fake)
    qtbot.addWidget(dlg)
    assert dlg.table.rowCount() == 5                    # the duplicate is listed once
    assert dlg.to_submit() == [0, 1, 2, 4]               # the UTF-16 one is skipped
    assert "2" in dlg.table.item(1, 1).text()
    got = []
    dlg.submitted.connect(got.append)
    dlg.btn_submit.click()
    qtbot.waitUntil(lambda: dlg._task is None and dlg.lbl_status.text() != "", timeout=30000)
    assert [Path(j.local_input).name for j in got] == ["conf0.inp", "conf1.inp", "conf2.inp"]
    assert len({j.remote_dir for j in got}) == 3
    assert 4 in dlg.errors and dlg.to_submit() == [4]    # the bad name can be retried after renaming
    assert dlg.btn_submit.isEnabled()


def test_batch_submit_stops_on_a_server_problem(qtbot, tmp_path):
    import subprocess

    from orcanvas.gui.dialogs.remote import RemoteBatchSubmitDialog

    calls = []

    def refuse(argv, timeout, cwd=None, input_bytes=None):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 255, "", "me@x: Permission denied (publickey).")

    fake = FakeRemote(tmp_path)
    inputs = [_inp(tmp_path / "w", f"m{i}.inp") for i in range(3)]
    dlg = RemoteBatchSubmitDialog(inputs, [_prof(fake)], runner=refuse)
    qtbot.addWidget(dlg)
    dlg.btn_submit.click()
    qtbot.waitUntil(lambda: dlg._task is None and dlg.lbl_status.text() != "", timeout=20000)
    assert list(dlg.errors) == [0] and len(calls) == 1   # not three logins refused in a row
    assert dlg.table.item(1, 3).text() == dlg.table.item(2, 3).text()


def test_browse_remote_folders_and_download(qtbot, tmp_path):
    from orcanvas.gui.dialogs.remote import RemoteBrowserDialog

    fake = FakeRemote(tmp_path)
    jobs = fake.home / "orcanvas_jobs"
    (jobs / "own_run").mkdir(parents=True)
    (jobs / "own_run" / "mol.out").write_text("****ORCA TERMINATED NORMALLY****\n")
    (jobs / "own_run" / "mol.gbw").write_bytes(b"x" * 2048)
    (jobs / "notes.txt").write_text("hi")
    local = tmp_path / "local"
    dlg = RemoteBrowserDialog([_prof(fake)], local_dir=local, runner=fake)
    qtbot.addWidget(dlg)
    qtbot.waitUntil(lambda: dlg._task is None and bool(dlg.entries), timeout=20000)
    assert dlg.where == str(jobs) and [e[0] for e in dlg.entries] == ["own_run", "notes.txt"]
    dlg._double_clicked(0, 0)                            # into the folder
    qtbot.waitUntil(lambda: dlg._task is None and dlg.where.endswith("own_run"), timeout=20000)
    assert [(e[0], e[2]) for e in dlg.entries] == [("mol.gbw", 2048), ("mol.out", 33)]
    opened = []
    dlg.open_file.connect(opened.append)
    dlg.table.selectAll()
    assert len(dlg.selected_files()) == 2 and dlg.btn_download.isEnabled()
    dlg.download_selected()
    qtbot.waitUntil(lambda: dlg._task is None and bool(dlg.downloaded), timeout=20000)
    assert sorted(p.name for p in local.iterdir()) == ["mol.gbw", "mol.out"]   # no temp folder left
    assert opened == [str(local / "mol.out")]                                 # results open, .gbw does not
    # files already here: asked first; "no" leaves them alone
    (local / "mol.out").write_text("mine")
    dlg.table.selectRow(1)
    dlg.download_selected(confirm=lambda names: False)
    assert dlg._task is None and (local / "mol.out").read_text() == "mine"
    dlg.go_up()
    qtbot.waitUntil(lambda: dlg._task is None and dlg.where == str(jobs), timeout=20000)
    dlg.browse("~/nowhere")
    qtbot.waitUntil(lambda: dlg._task is None, timeout=20000)
    assert "nowhere" in dlg.lbl_status.text() and dlg.where == str(jobs)


def test_closing_main_window_while_browsing(qtbot, tmp_path):
    """REVIEW_FABLE_4 B5: closing the main window with the remote browser busy stops its thread."""
    from orcanvas.gui.main_window import MainWindow
    from orcanvas.runtime.settings import Settings

    stub = tmp_path / "slow_ssh"
    stub.write_text("#!/bin/bash\nsleep 20\n")
    stub.chmod(0o755)
    s = Settings()
    s.remote_profiles = [RemoteProfile(name="lab", host="h.example.org", orca_path="/opt/orca/orca",
                                       ssh_command=str(stub))]
    win = MainWindow(settings=s, settings_path=tmp_path / "s.json", restore_state=False)
    qtbot.addWidget(win)
    dlg = win.browse_remote()
    qtbot.waitUntil(lambda: dlg._task is not None and dlg._task.isRunning(), timeout=5000)
    task = dlg._task
    t0 = time.monotonic()
    win.close()
    assert not task.isRunning() and time.monotonic() - t0 < 10
    assert not dlg.isVisible()


def test_browser_asks_before_a_big_download(qtbot, tmp_path):
    """REVIEW_FABLE_4 S10: more than 500 MB at once is confirmed first."""
    from orcanvas.gui.dialogs.remote import RemoteBrowserDialog

    fake = FakeRemote(tmp_path)
    (fake.home / "orcanvas_jobs").mkdir(parents=True)
    (fake.home / "orcanvas_jobs" / "a.gbw").write_bytes(b"x" * 100)
    dlg = RemoteBrowserDialog([_prof(fake)], local_dir=tmp_path / "local", runner=fake)
    qtbot.addWidget(dlg)
    qtbot.waitUntil(lambda: dlg._task is None and bool(dlg.entries), timeout=20000)
    dlg.ASK_TOTAL_BYTES = 50
    asked = []
    dlg.table.selectAll()
    dlg.download_selected(confirm_big=lambda total: asked.append(total) or False)
    assert asked == [100] and dlg._task is None and not (tmp_path / "local" / "a.gbw").exists()
    dlg.download_selected(confirm_big=lambda total: True)
    qtbot.waitUntil(lambda: dlg._task is None and bool(dlg.downloaded), timeout=20000)
    assert (tmp_path / "local" / "a.gbw").is_file()
