"""Remote submission through a real OpenSSH server on 127.0.0.1 (Linux, needs sshd).

The server gets its own host key, an authorised user key and a ForceCommand that points
HOME and PATH at a temporary folder with fake scheduler tools (see ``test_remote.FakeRemote``),
so the user's real home is never touched.  Everything else is the real thing: ssh in batch
mode, the login shell reading the script from standard input, sftp batches, host-key checks.
Skipped where sshd/ssh/sftp are missing (CI installs openssh-server).
"""

from __future__ import annotations

import getpass
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

import pytest

from test_remote import WATER, FakeRemote

from orcanvas.inputgen import JobSpec, auxiliary_files, build_input
from orcanvas.runtime.remote import RemoteError, RemoteProfile, RemoteSession, marker_name

SSHD = shutil.which("sshd") or ("/usr/sbin/sshd" if Path("/usr/sbin/sshd").exists() else None)
pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or not SSHD or not shutil.which("ssh") or not shutil.which("sftp")
    or not shutil.which("ssh-keygen"), reason="needs sshd, ssh, sftp and ssh-keygen")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _sftp_server() -> str:
    for p in ("/usr/lib/openssh/sftp-server", "/usr/libexec/openssh/sftp-server", "/usr/libexec/sftp-server",
              "/usr/lib/ssh/sftp-server"):
        if Path(p).exists():
            return p
    return "internal-sftp"


@pytest.fixture
def sshd(tmp_path):
    t = tmp_path / "sshd"
    t.mkdir()
    fake = FakeRemote(tmp_path)
    for name in ("host_key", "user_key", "other_key"):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(t / name)], check=True)
    (t / "authorized_keys").write_text((t / "user_key.pub").read_text())
    force = t / "force.sh"
    force.write_text("#!/bin/bash\n"
                     f"export HOME={fake.home}\n"
                     f"export PATH={fake.bin}:$PATH\n"
                     'if [ -z "$SSH_ORIGINAL_COMMAND" ]; then exec bash -l; fi\n'
                     'exec bash -c "$SSH_ORIGINAL_COMMAND"\n')
    force.chmod(0o755)
    (fake.home / ".bash_profile").write_text(f"export PATH={fake.bin}:$PATH\necho 'welcome to the fake cluster'\n")
    port = _free_port()
    cfg = t / "sshd_config"
    cfg.write_text("\n".join([
        f"Port {port}", "ListenAddress 127.0.0.1", f"HostKey {t / 'host_key'}", f"PidFile {t / 'sshd.pid'}",
        f"AuthorizedKeysFile {t / 'authorized_keys'}", "PasswordAuthentication no",
        "KbdInteractiveAuthentication no", "PubkeyAuthentication yes", "UsePAM no", "StrictModes no",
        "PermitRootLogin prohibit-password", f"Subsystem sftp {_sftp_server()}", f"ForceCommand {force}", ""]))
    if os.geteuid() == 0:
        Path("/run/sshd").mkdir(exist_ok=True)
    proc = subprocess.Popen([SSHD, "-D", "-e", "-f", str(cfg)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    for _ in range(100):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            if proc.poll() is not None:
                pytest.skip("sshd did not start: " + proc.stdout.read().decode(errors="replace")[-300:])
            time.sleep(0.05)
    host_pub = (t / "host_key.pub").read_text().split()
    (t / "known_hosts").write_text(f"[127.0.0.1]:{port} {host_pub[0]} {host_pub[1]}\n")
    opts = f"-F /dev/null -o UserKnownHostsFile={t / 'known_hosts'} -o IdentitiesOnly=yes"
    prof = RemoteProfile(name="local", host="127.0.0.1", user=getpass.getuser(), port=port,
                         identity_file=str(t / "user_key"), orca_path=str(fake.bin / "orca"),
                         remote_dir="~/jobs", ssh_command=f"ssh {opts}", sftp_command=f"sftp {opts}")
    yield prof, fake, t
    proc.terminate()
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        proc.kill()


def test_full_round_trip_with_followup(tmp_path, sshd):
    prof, fake, _ = sshd
    sess = RemoteSession(prof)
    assert sess.test() == {"login": "ok", "orca": "ok", "scheduler": "ok", "mpi": sess.test()["mpi"], "dir": "ok"}
    work = tmp_path / "work dir"                      # a space in the local path is fine
    work.mkdir()
    spec = JobSpec(task="opt", method="XTB", followup="HF-3c")
    (work / "h2o.inp").write_text(build_input(spec, WATER, stem="h2o"))
    for name, t in auxiliary_files(spec, "h2o").items():
        (work / name).write_text(t)
    job = sess.submit(work / "h2o.inp")
    assert job.remote_dir.startswith(str(fake.home / "jobs" / "h2o_"))
    assert (Path(job.remote_dir) / marker_name("h2o")).read_text().strip() == "0"
    sess.refresh([job])
    assert job.state == "finished"
    names = sorted(p.name for p in sess.fetch(job))
    assert {"h2o.out", "h2o_sp.out", "h2o.gbw", "h2o_sp.gbw"} <= set(names) and job.fetched
    assert "TERMINATED" in sess.output_tail(job)


def test_direct_mode_through_ssh(tmp_path, sshd):
    prof, fake, _ = sshd
    prof.scheduler = "direct"
    inp = tmp_path / "slow.inp"
    inp.write_text("! XTB SLEEP\n* xyz 0 1\nH 0 0 0\n*\n")
    sess = RemoteSession(prof)
    t0 = time.time()
    job = sess.submit(inp)
    assert time.time() - t0 < 15                     # ssh returns while the 30 s job runs
    sess.refresh([job])
    assert job.state == "running"
    sess.cancel(job)
    rd = Path(job.remote_dir)
    for _ in range(100):
        if (rd / marker_name("slow")).is_file():
            break
        time.sleep(0.1)
    sess.refresh([job])
    assert job.state == "cancelled"


def test_unknown_host_key_and_wrong_key_are_reported(tmp_path, sshd):
    prof, _, t = sshd
    unknown = RemoteProfile(**{**prof.to_dict(), "ssh_command": "ssh -F /dev/null -o UserKnownHostsFile=/dev/null "
                                                                "-o IdentitiesOnly=yes"})
    with pytest.raises(RemoteError) as e:
        RemoteSession(unknown).test()
    assert e.value.code == "host_key"
    wrong = RemoteProfile(**{**prof.to_dict(), "identity_file": str(t / "other_key")})
    with pytest.raises(RemoteError) as e:
        RemoteSession(wrong).test()
    assert e.value.code == "auth"
