"""Remote submission over SSH: job scripts, status decisions and full round trips.

The round trips swap ssh/sftp for :class:`FakeRemote`, which runs the scripts with the
local bash inside a temporary home folder, with fake ``sbatch``/``squeue``/``sacct``/
``qsub``/``qstat``/``orca``.  ``tests/test_remote_sshd.py`` runs the same steps through a
real sshd.
"""

from __future__ import annotations

from dataclasses import replace
import importlib.util
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import time

import numpy as np
import pytest

from orcanvas.core.molecule import Molecule
from orcanvas.inputgen import JobSpec, auxiliary_files, build_input
from orcanvas.runtime.orca_plot import densities_available
from orcanvas.runtime.remote import (
    ORCA_DEFAULT_MAXCORE, RemoteError, RemoteJob, RemoteProfile, RemoteSession, _apply_status, _classify,
    _pbs_name, file_references, input_resources, job_script, load_jobs, marker_name, merge_jobs, referenced_files,
    save_jobs, sftp_argv, ssh_argv, strip_comments,
)

HAVE_BASH = shutil.which("bash") is not None and sys.platform != "win32"
needs_bash = pytest.mark.skipif(not HAVE_BASH, reason="needs bash")
WATER = Molecule(["O", "H", "H"], np.array([[0, 0, 0.1173], [0, 0.7572, -0.4692], [0, -0.7572, -0.4692]]))


def _profile(**kw) -> RemoteProfile:
    base = dict(name="hpc", host="login.example.org", user="me", orca_path="/opt/orca/orca",
                env_setup="module load orca/6.1.1", queue="normal", walltime="12:00:00")
    base.update(kw)
    return RemoteProfile(**base)


# ---------------------------------------------------------------------- profiles, arguments
def test_profile_checks_and_round_trip():
    p = _profile()
    assert p.problems() == [] and p.target == "me@login.example.org" and len(p.id) == 12
    assert RemoteProfile.from_dict(p.to_dict() | {"junk": 1, "scp_command": "scp"}) == p
    bad = RemoteProfile(name="", host="-oProxyCommand=x", orca_path="orca", remote_dir="~/a b", walltime="soon",
                        queue="q;rm")
    assert set(bad.problems()) == {"no_name", "bad_host", "orca_not_absolute", "bad_remote_dir", "bad_walltime",
                                   "bad_queue"}
    assert RemoteProfile(scheduler="sge").scheduler == "slurm"
    assert RemoteProfile(scheduler="lsf").scheduler == "lsf"
    assert RemoteProfile(name="a").id != RemoteProfile(name="a").id


def test_ssh_and_sftp_arguments():
    p = _profile(port=2222, identity_file="C:/keys/id_ed25519")
    a = ssh_argv(p)
    assert a[0] == "ssh" and "BatchMode=yes" in a and a[a.index("-p") + 1] == "2222"
    assert a[a.index("-i") + 1] == "C:/keys/id_ed25519"
    assert a[-3:] == ["--", "me@login.example.org", "bash -ls"]          # the script goes on stdin
    s = sftp_argv(p)
    assert s[0] == "sftp" and s[s.index("-P") + 1] == "2222" and s[-2:] == ["--", "me@login.example.org"]
    assert s[s.index("-b") + 1] == "-"
    assert "StrictHostKeyChecking=no" not in " ".join(a + s)   # host keys are never accepted silently


def test_windows_command_lines_keep_backslashes_and_drop_quotes():
    from orcanvas.runtime.remote import _split

    assert _split('"C:\\Program Files\\OpenSSH\\ssh.exe" -F "D:\\my cfg"', windows=True) == [
        "C:\\Program Files\\OpenSSH\\ssh.exe", "-F", "D:\\my cfg"]
    assert _split("ssh -F ~/cfg", windows=False) == ["ssh", "-F", "~/cfg"]


def test_input_resources_ignore_comments_and_use_orca_default():
    assert input_resources("! B3LYP PAL8\n%maxcore 3000\n") == (8, 3000)
    assert input_resources("%pal\n  nprocs 4\nend\n* xyz 0 1\n") == (4, ORCA_DEFAULT_MAXCORE) == (4, 4096)
    assert input_resources("# %pal nprocs 64 end\n! HF PAL4\n") == (4, 4096)
    assert input_resources("! HF   # %maxcore 9000 # \n%pal nprocs=6 end\n") == (6, 4096)
    assert input_resources("! HF\n%pal nprocs 2 end\n$new_job\n%pal nprocs 32 end\n") == (2, 4096)
    assert strip_comments("a # b # c # d") == "a  c "


def test_referenced_files(tmp_path):
    (tmp_path / "start.xyz").write_text("1\n\nH 0 0 0\n")
    (tmp_path / "guess.gbw").write_bytes(b"x")
    inp = tmp_path / "job.inp"
    inp.write_text('! B3LYP MORead\n%moinp "guess.gbw"\n%geom InHessName "missing.hess" end\n'
                   '# %moinp "commented.gbw"\n* xyzfile 0 1 start.xyz\n')
    found, missing = file_references(inp)
    assert sorted(p.name for p in found) == ["guess.gbw", "start.xyz"] and missing == ["missing.hess"]


def _validate_cases():
    path = Path(__file__).parent / "integration" / "validate_inputgen.py"
    spec = importlib.util.spec_from_file_location("validate_inputgen_cases", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = list(mod.cases())
    hcn_ts = next(m for n, s, m in out if n == "xtb_irc")
    out.append(("xtb_irc_from_hessian", JobSpec(task="irc", method="XTB", irc_hess_file="@hess"), hcn_ts))
    return out


@pytest.mark.parametrize("name, spec, mol", _validate_cases(), ids=lambda v: v if isinstance(v, str) else "")
def test_every_file_the_form_writes_is_uploaded(tmp_path, name, spec, mol):
    """The files written next to an input (NEB end points, Hessians …) must be found by the
    upload logic; the follow-up input is sent separately as part of the chain."""
    if spec.irc_hess_file:
        (tmp_path / "init.hess").write_text("$orca_hessian_file\n")
        spec = replace(spec, irc_hess_file="init.hess")
    aux = auxiliary_files(spec, "job")
    for fname, text in aux.items():
        (tmp_path / fname).write_text(text)
    (tmp_path / "job.inp").write_text(build_input(spec, mol, stem="job"))
    found, missing = file_references(tmp_path / "job.inp")
    expected = {n for n in aux if not n.endswith("_sp.inp")} | ({"init.hess"} if spec.irc_hess_file else set())
    assert expected <= {p.name for p in found}, (name, [p.name for p in found])
    assert missing == []


def test_pbs_job_names():
    assert _pbs_name("2-butanol_opt") == "j2-butanol_opt" and _pbs_name("water_opt_freq_long") == "water_opt_freq_"


# ---------------------------------------------------------------------- job scripts
@pytest.mark.parametrize("sched, must", [
    ("slurm", ["#SBATCH --ntasks=4", "#SBATCH --mem=15000M", "#SBATCH --partition=normal", "#SBATCH --time=12:00:00",
               "#SBATCH --signal=B:TERM@120", 'cd "${SLURM_SUBMIT_DIR']),
    ("pbs", ["#PBS -l select=1:ncpus=4:mpiprocs=4:mem=15000mb", "#PBS -q normal", 'cd "${PBS_O_WORKDIR']),
    ("torque", ["#PBS -l nodes=1:ppn=4", "#PBS -l mem=15000mb"]),
    ("tianhe", ["#SBATCH --ntasks=4", "#SBATCH --partition=normal", 'cd "${SLURM_SUBMIT_DIR']),
    ("lsf", ["#BSUB -n 4", '#BSUB -R "span[hosts=1]"', "#BSUB -W 12:00", "#BSUB -q normal", "#BSUB -wa TERM",
             "#BSUB -wt 2", "#BSUB -o mol.job.log", 'cd "${LS_SUBCWD']),
    ("direct", ['nice -n 10 "$ORCA"', 'echo $$ > "$JOBDIR"/.orcanvas.pid']),
])
def test_job_scripts(sched, must):
    text = job_script(_profile(scheduler=sched), "mol.inp", 4, 3000)
    for m in must:
        assert m in text, m
    assert text.startswith("#!/bin/bash -l\n")
    assert "module load orca/6.1.1" in text and "ORCA=/opt/orca/orca" in text
    assert "run_orca mol.inp" in text and 'echo "$rc" > "$MARK"' in text and "trap finish EXIT" in text
    if HAVE_BASH:
        assert subprocess.run(["bash", "-n"], input=text, text=True).returncode == 0


def test_scratch_script():
    text = job_script(_profile(scratch_dir="/scratch/$USER"), "mol.inp", 2, 1000, ["start.xyz"], ["mol_sp.inp"])
    assert 'mktemp -d "/scratch/$USER/orcanvas.XXXXXX"' in text           # expanded on the node
    assert "cp mol.inp mol_sp.inp start.xyz" in text and "not usable, running in $JOBDIR" in text
    assert _profile(scratch_dir="/scratch/$USER").problems() == []
    assert _profile(scratch_dir="$TMPDIR").problems() == []
    assert _profile(scratch_dir="/tmp; rm -rf ~").problems() == ["bad_scratch_dir"]
    assert 'mktemp -d "$HOME/scr/orcanvas' in job_script(_profile(scratch_dir="~/scr/"), "m.inp")
    if HAVE_BASH:
        assert subprocess.run(["bash", "-n"], input=text, text=True).returncode == 0


def test_chain_runs_only_after_a_converged_optimisation():
    text = job_script(_profile(), "a.inp", 1, 1000, (), ["a_sp.inp"])
    assert 'if [ $rc -eq 0 ] && converged "$JOBDIR"/a.out; then' in text and "run_orca a_sp.inp" in text
    assert "THE OPTIMIZATION HAS CONVERGED" in text and "The optimization did not converge" in text


# ---------------------------------------------------------------------- state decisions
def _job(sched="slurm", **kw):
    base = dict(profile="hpc", local_input="/w/a.inp", remote_dir="/r/a_1", job_id="11", scheduler=sched,
                inputs=["a.inp"])
    base.update(kw)
    return RemoteJob(**base)


def test_slurm_states():
    j = _job()
    _apply_status(j, {"Q": "PENDING", "QRC": "0"})
    assert j.state == "queued"
    _apply_status(j, {"Q": "RUNNING", "QRC": "0", "O0": "1"})
    assert j.state == "running"
    # squeue failed (busy controller): the job keeps its state
    _apply_status(j, {"Q": "slurm_load_jobs error: Socket timed out", "QRC": "1", "O0": "1"})
    assert j.state == "running" and j.detail.startswith("query_failed") and j.gone_count == 0
    # no longer in the queue, no marker, no accounting: given up only after three refreshes
    for k in (1, 2):
        _apply_status(j, {"Q": "slurm_load_jobs error: Invalid job id specified", "QRC": "1", "GONE": "1", "O0": "1"})
        assert j.state == "running" and j.gone_count == k
    _apply_status(j, {"Q": "", "QRC": "0", "O0": "1"})
    assert j.state == "failed" and j.detail == "gone"
    # accounting knows the end
    j = _job()
    _apply_status(j, {"Q": "", "QRC": "1", "GONE": "1", "A": "TIMEOUT", "O0": "1"})
    assert (j.state, j.detail) == ("failed", "TIMEOUT")
    j = _job()
    _apply_status(j, {"Q": "", "QRC": "1", "GONE": "1", "A": "CANCELLED by 1000", "O0": "0"})
    assert j.state == "cancelled"
    # the end marker decides at once
    j = _job()
    _apply_status(j, {"Q": "COMPLETING", "M": "0", "O0": "2"})
    assert j.state == "finished"


def test_followup_and_cancel_states():
    j = _job(inputs=["a.inp", "a_sp.inp"])
    _apply_status(j, {"Q": "", "GONE": "1", "M": "0", "O0": "2", "O1": "0", "NC": "1"})
    assert (j.state, j.detail) == ("failed", "not_converged")
    j = _job(inputs=["a.inp", "a_sp.inp"])
    _apply_status(j, {"M": "0", "O0": "2", "O1": "2"})
    assert j.state == "finished"
    j = _job(cancel_requested=True)
    _apply_status(j, {"Q": "", "QRC": "1", "GONE": "1", "O0": "1"})
    assert j.state == "cancelled"                   # no need to wait three refreshes
    j = _job(cancel_requested=True)
    _apply_status(j, {"M": "0", "O0": "2"})
    assert j.state == "finished"                    # it had ended before the cancel arrived


def test_pbs_and_direct_states():
    j = _job("pbs")
    _apply_status(j, {"Q": "Q"})
    assert j.state == "queued"
    _apply_status(j, {"Q": "R"})
    assert j.state == "running"
    _apply_status(j, {"Q": "F", "X": "271", "O0": "1"})
    assert (j.state, j.detail) == ("failed", "exit 271")
    j = _job("torque")
    _apply_status(j, {"Q": "C", "X": "0", "O0": "2"})
    assert j.state == "finished"
    j = _job("direct")
    _apply_status(j, {"Q": "RUNNING"})
    assert j.state == "running"
    _apply_status(j, {"Q": "", "GONE": "1", "O0": "1"})
    assert j.state == "running" and j.gone_count == 1


def test_lsf_walltime_and_states():
    from orcanvas.runtime.remote import _lsf_walltime, family

    assert [_lsf_walltime(w) for w in ("12:00:00", "1-00:00:00", "0:30:01", "45", "2-6")] == \
        ["12:00", "24:00", "0:31", "45:00", "54:00"]
    assert [family(x) for x in ("tianhe", "torque", "lsf", "slurm")] == ["slurm", "pbs", "lsf", "slurm"]
    j = _job("lsf")
    _apply_status(j, {"Q": "PEND", "X": "-"})
    assert j.state == "queued"
    _apply_status(j, {"Q": "RUN", "X": "-"})
    assert j.state == "running"
    _apply_status(j, {"Q": "EXIT", "X": "1", "O0": "1"})
    assert (j.state, j.detail) == ("failed", "exit 1")
    j = _job("lsf")
    _apply_status(j, {"Q": "DONE", "X": "-", "O0": "2"})
    assert j.state == "finished"
    j = _job("lsf", cancel_requested=True)
    _apply_status(j, {"Q": "EXIT", "X": "130", "O0": "1"})
    assert j.state == "cancelled"
    j = _job("lsf")
    for k in (1, 2, 3):
        _apply_status(j, {"Q": "Job", "X": "<11>", "GONE": "1", "O0": "1"})
    assert (j.state, j.detail) == ("failed", "gone")
    j = _job("tianhe")
    _apply_status(j, {"Q": "", "QRC": "1", "GONE": "1", "A": "TIMEOUT", "O0": "1"})
    assert (j.state, j.detail) == ("failed", "TIMEOUT")


def test_errors_are_classified():
    assert _classify("Host key verification failed.") == "host_key"
    assert _classify("me@x: Permission denied (publickey).") == "auth"
    assert _classify("ssh: Could not resolve hostname x") == "resolve"


# ---------------------------------------------------------------------- persistence
def test_job_store_tolerates_bad_entries_and_merges(tmp_path):
    jobs = [_job(job_id="77", state="running", submitted=2.0)]
    save_jobs(tmp_path / "remote_jobs.json", jobs)
    assert load_jobs(tmp_path / "remote_jobs.json") == jobs
    (tmp_path / "bad.json").write_text("{")
    assert load_jobs(tmp_path / "bad.json") == [] and (tmp_path / "bad.json.bak").read_text() == "{"
    (tmp_path / "mixed.json").write_text('{"jobs": [{"profile": "x"}, "junk", ' +
                                         __import__("json").dumps(jobs[0].to_dict()) + "]}")
    assert load_jobs(tmp_path / "mixed.json") == jobs
    # another window added a job and fetched one: both survive this window's save
    other_new = _job(job_id="78", submitted=3.0)
    other_done = replace(jobs[0], state="finished", fetched=True)
    save_jobs(tmp_path / "remote_jobs.json", [other_new, other_done])
    mine = [replace(jobs[0])]
    written = save_jobs(tmp_path / "remote_jobs.json", mine, merge=True)
    assert [j.job_id for j in written] == ["78", "77"] and written[1].fetched
    # a job removed here is not brought back by the merge
    written = save_jobs(tmp_path / "remote_jobs.json", [written[1]], merge=True, removed=[other_new.key])
    assert [j.job_id for j in written] == ["77"]
    assert merge_jobs([], [], []) == []


# ---------------------------------------------------------------------- fake cluster
class FakeRemote:
    """ssh runs the script with bash in ``home``; sftp batches copy between folders.

    The scheduler tools read control files in ``home``: ``squeue.out`` / ``squeue.rc``,
    ``sacct.out``, ``qstat.out``, ``hold`` (submitted jobs do not run).
    """

    def __init__(self, root: Path) -> None:
        self.home = root / "home"
        self.bin = root / "bin"
        self.home.mkdir()
        self.bin.mkdir()
        self.calls: list[list[str]] = []
        self.fail_get_after: int | None = None
        run_job = ('[ -f "$HOME/hold" ] || bash job.sh > "$HOME/last_job.log" 2>&1\n')
        self._tool("sbatch", 'export SLURM_SUBMIT_DIR="$PWD"\n' + run_job + 'echo "Submitted batch job 4242"\n')
        self._tool("squeue", '[ -f "$HOME/squeue.out" ] || { echo "slurm_load_jobs error: Invalid job id specified" >&2; '
                   'exit 1; }\ncat "$HOME/squeue.out"\nexit $(cat "$HOME/squeue.rc" 2>/dev/null || echo 0)\n')
        self._tool("sacct", '[ -f "$HOME/sacct.out" ] && cat "$HOME/sacct.out"\nexit 0\n')
        self._tool("scancel", 'echo "$1" > "$HOME/cancelled"\n')
        self._tool("qsub", 'export PBS_O_WORKDIR="$PWD"\n' + run_job + 'echo "4243.fakepbs"\n')
        self._tool("qstat", '[ -f "$HOME/qstat.out" ] || { echo "qstat: Unknown Job Id $*" >&2; exit 153; }\n'
                   'echo "$*" > "$HOME/qstat.args"\ncat "$HOME/qstat.out"\n')
        self._tool("qdel", 'echo "$1" > "$HOME/cancelled"\n')
        # Tianhe: the Slurm tools under yh names
        for a, b in (("yhbatch", "sbatch"), ("yhq", "squeue"), ("yhacct", "sacct"), ("yhcancel", "scancel")):
            self._tool(a, f'echo {a} >> "$HOME/yh.calls"\nexec {b} "$@"\n')
        # LSF: the script comes on standard input
        self._tool("bsub", 'cat > job.lsf\nexport LS_SUBCWD="$PWD"\n'
                   '[ -f "$HOME/hold" ] || bash job.lsf > "$HOME/last_job.log" 2>&1\n'
                   'echo "Job <4244> is submitted to default queue <normal>."\n')
        self._tool("bjobs", '[ -f "$HOME/bjobs.out" ] || { echo "Job <${@: -1}> is not found"; exit 255; }\n'
                   'echo "$*" > "$HOME/bjobs.args"\ncat "$HOME/bjobs.out"\n')
        self._tool("bkill", 'echo "$1" > "$HOME/cancelled"\n')
        self._tool("orca", '\n'.join([
            'stem="${1%.inp}"',
            'f=$(sed -n "s/^ *\\* *xyzfile *-*[0-9]* *[0-9]* *\\([^ ]*\\).*/\\1/p" "$1" | head -n 1)',
            '[ -n "$f" ] && [ ! -f "$f" ] && { echo "cannot read $f"; exit 3; }',
            'grep -q BAD "$1" && { echo "INPUT ERROR"; exit 2; }',
            'echo "nprocs $(grep -c nprocs "$1")"',
            'echo gbw > "$stem.gbw"; echo xyz > "$stem.xyz"; echo t > "$stem.tmp"',
            'echo d > "$stem.densities"; echo i > "$stem.densitiesinfo"',
            'if grep -q SLEEP "$1"; then sleep 30; fi',
            'if grep -qi " Opt" "$1"; then',
            '  if grep -q NOCONV "$1"; then echo "The optimization did not converge but reached the maximum number of"',
            '  else echo "***        THE OPTIMIZATION HAS CONVERGED     ***"; fi',
            'fi',
            'echo "****ORCA TERMINATED NORMALLY****"', ""]))

    def _tool(self, name: str, body: str) -> None:
        p = self.bin / name
        p.write_text("#!/bin/bash\n" + body)
        p.chmod(0o755)

    def env(self) -> dict:
        return dict(os.environ, HOME=str(self.home), PATH=f"{self.bin}:{os.environ['PATH']}")

    def _remote(self, path: str) -> Path:
        return self.home / path[2:] if path.startswith("~/") else Path(path)

    def __call__(self, argv, timeout, cwd=None, input_bytes=None):
        self.calls.append(list(argv))
        if Path(argv[0]).name.startswith("ssh"):
            cp = subprocess.run(["bash", "-c", argv[-1]], input=input_bytes, capture_output=True, env=self.env(),
                                cwd=str(self.home), timeout=timeout)
            return subprocess.CompletedProcess(argv, *self._decode(cp))
        base = Path(cwd) if cwd else Path.cwd()
        n_get = 0
        for line in (input_bytes or b"").decode().splitlines():
            if not line.strip():
                continue
            cmd, a, b = shlex.split(line)
            if cmd == "put":
                shutil.copy2(base / a, self._remote(b))
            elif cmd == "get":
                if self.fail_get_after is not None and n_get >= self.fail_get_after:
                    return subprocess.CompletedProcess(argv, 1, "", "Connection closed")
                shutil.copy2(self._remote(a), base / b)
                n_get += 1
        return subprocess.CompletedProcess(argv, 0, "", "")

    @staticmethod
    def _decode(cp):
        return cp.returncode, cp.stdout.decode(errors="replace"), cp.stderr.decode(errors="replace")


@pytest.fixture
def fake(tmp_path):
    return FakeRemote(tmp_path)


def _fake_profile(fake: FakeRemote, **kw) -> RemoteProfile:
    kw.setdefault("env_setup", "true")
    return _profile(orca_path=str(fake.bin / "orca"), **kw)


@needs_bash
def test_round_trip_with_fake_slurm(tmp_path, fake):
    work = tmp_path / "local"
    work.mkdir()
    (work / "start.xyz").write_text("1\n\nH 0 0 0\n")
    inp = work / "mol.inp"
    inp.write_text("! XTB\n%pal nprocs 2 end\n* xyzfile 0 1 start.xyz\n")
    sess = RemoteSession(_fake_profile(fake), runner=fake)
    assert sess.test() == {"login": "ok", "orca": "ok", "scheduler": "ok", "mpi": sess.test()["mpi"], "dir": "ok"}
    job = sess.submit(inp)
    assert job.job_id == "4242" and job.remote_dir.startswith(str(fake.home / "orcanvas_jobs" / "mol_"))
    assert job.uploads == ["start.xyz"] and job.profile_id == sess.profile.id
    rd = Path(job.remote_dir)
    assert (rd / "start.xyz").is_file() and (rd / marker_name("mol")).read_text().strip() == "0"
    sess.refresh([job])
    assert job.state == "finished"
    (work / "mol.out").write_text("old run\n")
    backed = []
    got = sess.fetch(job, backup=lambda p: backed.append(p.read_text()))
    names = sorted(p.name for p in got)
    # no .tmp, input, marker, uploads; the density files come along (orca_plot and orca_vpot need both)
    assert names == ["mol.densities", "mol.densitiesinfo", "mol.err", "mol.gbw", "mol.out", "mol.xyz"]
    assert densities_available(work / "mol.gbw")
    assert "TERMINATED NORMALLY" in (work / "mol.out").read_text() and backed == ["old run\n"]
    assert job.fetched and not list(work.glob(".mol.fetch_*")) and not list(work.glob(".*.lock"))
    assert "TERMINATED" in sess.output_tail(job)


@needs_bash
def test_two_submissions_in_the_same_second_get_their_own_folders(tmp_path, fake):
    (fake.home / "hold").touch()
    inp = tmp_path / "w.inp"
    inp.write_text("! XTB\n* xyz 0 1\nH 0 0 0\n*\n")
    sess = RemoteSession(_fake_profile(fake), runner=fake)
    a, b = sess.submit(inp), sess.submit(inp)
    assert a.remote_dir != b.remote_dir


@needs_bash
def test_queue_states_through_the_fake_tools(tmp_path, fake):
    (fake.home / "hold").touch()
    inp = tmp_path / "w.inp"
    inp.write_text("! XTB\n* xyz 0 1\nH 0 0 0\n*\n")
    sess = RemoteSession(_fake_profile(fake), runner=fake)
    job = sess.submit(inp)
    (fake.home / "squeue.out").write_text("PENDING\n")
    sess.refresh([job])
    assert job.state == "queued"
    (fake.home / "squeue.out").write_text("slurm_load_jobs error: Socket timed out on send/recv operation\n")
    (fake.home / "squeue.rc").write_text("1")
    sess.refresh([job])
    assert job.state == "queued" and "query_failed" in job.detail
    (fake.home / "squeue.out").unlink()
    (fake.home / "sacct.out").write_text("CANCELLED by 1000\n")
    sess.refresh([job])
    assert job.state == "cancelled"


@needs_bash
def test_followup_chain_and_unconverged_optimisation(tmp_path, fake):
    sess = RemoteSession(_fake_profile(fake), runner=fake)
    for tag, expect in (("", ("finished", "")), ("NOCONV", ("failed", "not_converged"))):
        work = tmp_path / f"w{tag}"
        work.mkdir()
        spec = JobSpec(task="opt", method="XTB", followup="HF-3c", extra_keywords=tag)
        (work / "h2o.inp").write_text(build_input(spec, WATER, stem="h2o"))
        for name, t in auxiliary_files(spec, "h2o").items():
            (work / name).write_text(t)
        job = sess.submit(work / "h2o.inp")
        assert job.inputs == ["h2o.inp", "h2o_sp.inp"] and job.last_stem == "h2o_sp"
        sess.refresh([job])
        assert (job.state, job.detail) == expect
        names = sorted(p.name for p in sess.fetch(job))
        assert "h2o.out" in names and "h2o_sp.inp" not in names
        assert ("h2o_sp.out" in names) == (tag == "")


@needs_bash
@pytest.mark.parametrize("sched", ["pbs", "torque"])
def test_round_trip_with_fake_pbs(tmp_path, fake, sched):
    inp = tmp_path / "w.inp"
    inp.write_text("! XTB\n* xyz 0 1\nH 0 0 0\n*\n")
    (fake.home / "hold").touch()
    sess = RemoteSession(_fake_profile(fake, scheduler=sched), runner=fake)
    assert sess.test()["scheduler"] == "ok"
    job = sess.submit(inp)
    assert job.job_id == "4243.fakepbs"
    (fake.home / "qstat.out").write_text("Job Id: 4243.fakepbs\n    job_state = R\n")
    sess.refresh([job])
    assert job.state == "running"
    assert (fake.home / "qstat.args").read_text().split()[:2] == (["-x", "-f"] if sched == "pbs" else ["-f", "4243.fakepbs"])
    (fake.home / "qstat.out").write_text("Job Id: 4243.fakepbs\n    job_state = F\n    Exit_status = 0\n")
    sess.refresh([job])
    assert (job.state, job.detail) == ("failed", "no_output")        # the scheduler says done, no output
    job2 = sess.submit(inp)
    (Path(job2.remote_dir) / "w.out").write_text("****ORCA TERMINATED NORMALLY****\n")
    sess.refresh([job2])
    assert job2.state == "finished"
    job3 = sess.submit(inp)
    sess.cancel(job3)
    assert (fake.home / "cancelled").read_text().strip() == job3.job_id and job3.cancel_requested


@needs_bash
def test_round_trip_with_fake_lsf(tmp_path, fake):
    inp = tmp_path / "w.inp"
    inp.write_text("! XTB\n%pal nprocs 2 end\n* xyz 0 1\nH 0 0 0\n*\n")
    sess = RemoteSession(_fake_profile(fake, scheduler="lsf"), runner=fake)
    assert sess.test()["scheduler"] == "ok"
    job = sess.submit(inp)                               # runs at once: bsub reads the script on stdin
    assert job.job_id == "4244" and job.scheduler == "lsf"
    rd = Path(job.remote_dir)
    assert "#BSUB -n 2" in (rd / "job.lsf").read_text() and (rd / marker_name("w")).read_text().strip() == "0"
    (fake.home / "bjobs.out").write_text("DONE -\n")
    sess.refresh([job])
    assert job.state == "finished"
    assert (fake.home / "bjobs.args").read_text().split()[:4] == ["-noheader", "-a", "-o", "stat"]
    (fake.home / "hold").touch()
    job2 = sess.submit(inp)
    (fake.home / "bjobs.out").write_text("PEND -\n")
    sess.refresh([job2])
    assert job2.state == "queued"
    (fake.home / "bjobs.out").unlink()                   # forgotten by LSF, no output: given up after three
    for _ in range(3):
        sess.refresh([job2])
    assert (job2.state, job2.detail) == ("failed", "gone")
    job3 = sess.submit(inp)
    sess.cancel(job3)
    assert (fake.home / "cancelled").read_text().strip() == "4244" and job3.cancel_requested


@needs_bash
def test_round_trip_with_fake_tianhe(tmp_path, fake):
    inp = tmp_path / "w.inp"
    inp.write_text("! XTB\n* xyz 0 1\nH 0 0 0\n*\n")
    sess = RemoteSession(_fake_profile(fake, scheduler="tianhe"), runner=fake)
    assert sess.test()["scheduler"] == "ok"
    job = sess.submit(inp)
    assert job.job_id == "4242"
    sess.refresh([job])
    assert job.state == "finished"
    sess.cancel(job)
    calls = (fake.home / "yh.calls").read_text().split()
    assert calls[0] == "yhbatch" and "yhq" in calls and "yhcancel" in calls


@needs_bash
def test_direct_mode_returns_at_once_and_cancel_kills_the_group(tmp_path, fake):
    inp = tmp_path / "slow.inp"
    inp.write_text("! XTB SLEEP\n* xyz 0 1\nH 0 0 0\n*\n")
    sess = RemoteSession(_fake_profile(fake, scheduler="direct"), runner=fake)
    t0 = time.time()
    job = sess.submit(inp)
    assert time.time() - t0 < 10                     # the 30 s job does not hold the ssh call
    rd = Path(job.remote_dir)
    for _ in range(50):
        if (rd / ".orcanvas.pid").is_file():
            break
        time.sleep(0.1)
    pid = int((rd / ".orcanvas.pid").read_text())
    assert pid == int(job.job_id) == os.getsid(pid)   # the job script leads its own session
    sess.refresh([job])
    assert job.state == "running"
    sess.cancel(job)
    for _ in range(100):
        if (rd / marker_name("slow")).is_file():
            break
        time.sleep(0.1)
    assert (rd / marker_name("slow")).read_text().strip() == "143"
    for _ in range(50):                               # nothing of the job is left (zombies aside)
        live = [ln for ln in subprocess.run(["ps", "-eo", "pgid=,stat="], capture_output=True,
                                            text=True).stdout.splitlines()
                if ln.split()[0] == str(pid) and not ln.split()[1].startswith("Z")]
        if not live:
            break
        time.sleep(0.1)
    assert live == []
    sess.refresh([job])
    assert job.state == "cancelled"


@needs_bash
def test_scratch_copy_back_when_only_the_script_is_signalled(tmp_path, fake):
    scratch = tmp_path / "scratch"
    inp = tmp_path / "w.inp"
    inp.write_text("! XTB SLEEP\n* xyz 0 1\nH 0 0 0\n*\n")
    prof = _fake_profile(fake, scheduler="direct", scratch_dir=str(scratch))
    sess = RemoteSession(prof, runner=fake)
    job = sess.submit(inp)
    rd = Path(job.remote_dir)
    for _ in range(50):
        if (rd / ".orcanvas.pid").is_file() and list(scratch.glob("orcanvas.*/w.gbw")):
            break
        time.sleep(0.1)
    t0 = time.time()
    os.kill(int((rd / ".orcanvas.pid").read_text()), signal.SIGTERM)     # the script only, as scancel --batch
    for _ in range(100):
        if (rd / marker_name("w")).is_file():
            break
        time.sleep(0.1)
    assert time.time() - t0 < 8                       # handled at once, not after ORCA's 30 s
    assert (rd / "w.gbw").is_file() and not (rd / "w.tmp").exists() and list(scratch.iterdir()) == []
    assert densities_available(rd / "w.gbw")          # both density files are copied back from the scratch folder
    assert "running in" in (rd / "w.job.log").read_text()


@needs_bash
def test_unusable_scratch_falls_back_to_the_job_folder(tmp_path, fake):
    blocker = tmp_path / "file_not_dir"
    blocker.write_text("x")
    inp = tmp_path / "w.inp"
    inp.write_text("! XTB\n* xyz 0 1\nH 0 0 0\n*\n")
    sess = RemoteSession(_fake_profile(fake, scratch_dir=str(blocker / "sub")), runner=fake)
    job = sess.submit(inp)
    sess.refresh([job])
    assert job.state == "finished"
    assert "not usable" in (fake.home / "last_job.log").read_text()


@needs_bash
def test_failed_download_leaves_local_files_alone(tmp_path, fake):
    work = tmp_path / "w"
    work.mkdir()
    inp = work / "m.inp"
    inp.write_text("! XTB\n* xyz 0 1\nH 0 0 0\n*\n")
    (work / "m.out").write_text("previous\n")
    sess = RemoteSession(_fake_profile(fake), runner=fake)
    job = sess.submit(inp)
    sess.refresh([job])
    fake.fail_get_after = 1
    backed = []
    with pytest.raises(RemoteError):
        sess.fetch(job, backup=lambda p: backed.append(p))
    assert (work / "m.out").read_text() == "previous\n" and backed == [] and not job.fetched
    assert sorted(p.name for p in work.iterdir()) == ["m.inp", "m.out"]      # no temp folder, no lock
    fake.fail_get_after = None
    sess.fetch(job, max_file_bytes=5)                 # only files of at most 5 bytes
    assert job.fetched and "m.out" in job.skipped and (work / "m.gbw").is_file()


@needs_bash
def test_fetch_while_running_does_not_count_as_fetched(tmp_path, fake):
    (fake.home / "hold").touch()
    inp = tmp_path / "w.inp"
    inp.write_text("! XTB\n* xyz 0 1\nH 0 0 0\n*\n")
    sess = RemoteSession(_fake_profile(fake), runner=fake)
    job = sess.submit(inp)
    (Path(job.remote_dir) / "w.out").write_text("partial\n")
    (fake.home / "squeue.out").write_text("RUNNING\n")
    sess.refresh([job])
    assert [p.name for p in sess.fetch(job)] == ["w.out"] and not job.fetched


@needs_bash
def test_submit_errors(tmp_path, fake):
    def refuse(argv, timeout, cwd=None, input_bytes=None):
        return subprocess.CompletedProcess(argv, 255, "", "me@h: Permission denied (publickey).")

    inp = tmp_path / "a.inp"
    inp.write_text("! XTB\n")
    with pytest.raises(RemoteError) as e:
        RemoteSession(_profile(), runner=refuse).submit(inp)
    assert e.value.code == "auth"
    with pytest.raises(RemoteError) as e:
        RemoteSession(_profile(orca_path="orca"), runner=refuse).submit(inp)
    assert e.value.code == "profile"
    odd = tmp_path / "a b.inp"
    odd.write_text("! XTB\n")
    with pytest.raises(RemoteError) as e:
        RemoteSession(_profile(), runner=refuse).submit(odd)
    assert e.value.code == "bad_name"
    with pytest.raises(RemoteError) as e:
        RemoteSession(_profile(), runner=refuse).submit(tmp_path / "gone" / "x.inp")
    assert e.value.code == "no_local"


@needs_bash
def test_env_lines_with_comments_and_blocks_run_as_written(tmp_path, fake):
    prof = _fake_profile(fake, env_setup="export A=1  # a comment\nif [ -n \"$A\" ]; then\n  export B=2\nfi")
    res = RemoteSession(prof, runner=fake).test()
    assert res["orca"] == res["scheduler"] == res["dir"] == "ok"


def test_abort_stops_a_running_step(tmp_path):
    if not HAVE_BASH:
        pytest.skip("needs bash")
    stub = tmp_path / "ssh"
    stub.write_text("#!/bin/bash\nsleep 30\n")
    stub.chmod(0o755)
    sess = RemoteSession(_profile(ssh_command=str(stub)))
    import threading

    threading.Timer(0.5, sess.abort).start()
    t0 = time.time()
    with pytest.raises(RemoteError) as e:
        sess.run("echo hi\n", timeout=60)
    assert e.value.code == "aborted" and time.time() - t0 < 10
