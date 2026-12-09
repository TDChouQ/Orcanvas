"""Run ORCA jobs in the background (Windows native, WSL, or Linux/macOS) and cancel them cleanly.

Pure Python (no Qt). The GUI polls :meth:`Job.poll` on a timer.

Cancellation matters because ORCA starts MPI and many helper programs:

* WSL: a small launcher script ``.<name>.orcanvas.sh`` is written next to the input and
  run as ``setsid -w bash -l <script>``; it records its own PID (= the new session id) in
  ``.<name>.orcanvas.pid`` and then ``exec``s ORCA. Cancelling signals the whole session
  (``pkill -s``), which includes mpirun and the MPI ranks even though those sit in their
  own process groups. Killing ``wsl.exe`` alone would leave ORCA running inside Linux.
  A script file is used instead of ``bash -c '...'`` because ``wsl.exe`` re-parses its
  arguments, so ``$$`` and quotes on the command line are not reliable.
* Windows native: ``taskkill /T /F`` on the process tree.
* Linux/macOS: the job is its own session; ``os.killpg``.
"""

from __future__ import annotations

import itertools
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePath

from orcanvas.io.textenc import encoding_of, read_text
from orcanvas.runtime.paths import win_to_wsl
from orcanvas.runtime.tools import (
    WSL_LOW_PRIORITY,
    ToolConfig,
    _win_subprocess_kwargs,
    native_command,
    validate_input_basename,
)

_ids = itertools.count(1)


class JobError(RuntimeError):
    """Raised when a job cannot be started; ``code`` is a stable identifier for the GUI."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass
class Job:
    """One ORCA run. Create with :func:`start_job`."""

    inp_path: Path
    cfg: ToolConfig
    id: int = field(default_factory=lambda: next(_ids))
    state: str = "running"  # running | finished | failed | cancelled
    returncode: int | None = None
    started_at: float = field(default_factory=time.time)
    ended_at: float | None = None
    #: Detected version of the ORCA install this job was started with ("" = unknown).
    expected_version: str = ""
    #: Display name of the ORCA install this job was started with ("" = unnamed/legacy).
    install_name: str = ""
    #: Program Version parsed from ``out_path`` once the job ends (None = unread/unknown).
    output_version: str | None = None
    #: Guard so a version-mismatch notice is shown at most once per job.
    version_mismatch_notified: bool = False
    _proc: subprocess.Popen | None = field(default=None, repr=False)
    _out_fh: object | None = field(default=None, repr=False)

    @property
    def out_path(self) -> Path:
        return self.inp_path.with_suffix(".out")

    @property
    def workdir(self) -> Path:
        return self.inp_path.parent

    @property
    def pid_file(self) -> Path:
        return self.workdir / f".{self.inp_path.stem}.orcanvas.pid"

    @property
    def launcher_file(self) -> Path:
        return self.workdir / f".{self.inp_path.stem}.orcanvas.sh"

    @property
    def elapsed_s(self) -> float:
        return (self.ended_at or time.time()) - self.started_at

    def poll(self) -> str:
        """Update and return :attr:`state`."""
        if self.state != "running" or self._proc is None:
            return self.state
        rc = self._proc.poll()
        if rc is None:
            return self.state
        self._finish(rc)
        return self.state

    def _finish(self, rc: int) -> None:
        self.returncode = rc
        self.ended_at = time.time()
        if self._out_fh is not None:
            try:
                self._out_fh.close()
            except OSError:
                pass
        if self.state == "running":
            self.state = "finished" if _terminated_normally(self.out_path) else "failed"
        for f in (self.pid_file, self.launcher_file):
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass

    def wait(self, timeout: float | None = None) -> str:
        """Block until the job ends (for scripts and tests)."""
        if self._proc is not None and self.state == "running":
            try:
                self._proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                return self.state
        return self.poll()

    def cancel(self, grace_s: float = 5.0) -> None:
        """Stop the job and everything it started."""
        if self.state != "running" or self._proc is None:
            return
        self.state = "cancelled"
        if self.cfg.mode == "wsl":
            _cancel_wsl(self, grace_s)
        elif sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self._proc.pid)],
                           capture_output=True, **_win_subprocess_kwargs())
        else:
            try:
                os.killpg(self._proc.pid, signal.SIGTERM)
                self._proc.wait(timeout=grace_s)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(self._proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        try:
            self._proc.wait(timeout=grace_s + 5)
        except subprocess.TimeoutExpired:
            self._proc.kill()
        self._finish(self._proc.returncode if self._proc.returncode is not None else -1)

    def tail(self, max_bytes: int = 20000) -> str:
        """Last part of the output file (for a live view)."""
        try:
            with self.out_path.open("rb") as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                fh.seek(max(0, size - max_bytes))
                return fh.read().decode("utf-8", errors="replace")
        except OSError:
            return ""


_OUTPUT_VERSION_RE = re.compile(r"Program Version\s+([0-9][^\s-]*)")


def output_program_version(out_path: str | Path, max_bytes: int = 65536) -> str | None:
    """Read the ORCA ``Program Version`` banner near the start of ``out_path``, or None."""
    try:
        with Path(out_path).open("rb") as fh:
            head = fh.read(max_bytes).decode("utf-8", errors="replace")
    except OSError:
        return None
    m = _OUTPUT_VERSION_RE.search(head)
    return m.group(1) if m else None


def _terminated_normally(out: Path) -> bool:
    try:
        with out.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 4000))
            return b"ORCA TERMINATED NORMALLY" in fh.read()
    except OSError:
        return False


def _wsl_prefix(cfg: ToolConfig) -> list[str]:
    cmd = ["wsl.exe"]
    if cfg.distro.strip():
        cmd.extend(["-d", cfg.distro.strip()])
    return cmd


def wsl_launcher_text(cfg: ToolConfig, inp: PurePath, low_priority: bool = False) -> str:
    """Contents of the WSL launcher script for ``inp`` (LF line endings)."""
    lines = ["#!/bin/bash"]
    if cfg.env_setup.strip():
        lines.append(cfg.env_setup.strip())
    if low_priority:
        lines.append(WSL_LOW_PRIORITY)  # ORCA, mpirun and every rank inherit niceness 19
    lines.append(f"echo $$ > {shlex.quote(f'.{inp.stem}.orcanvas.pid')}")
    lines.append("exec " + " ".join(shlex.quote(a) for a in [cfg.path, *cfg.extra_args, inp.name]))
    return "\n".join(lines) + "\n"


def build_job_command(cfg: ToolConfig, inp: PurePath, low_priority: bool = False) -> list[str]:
    """Command that runs ORCA on ``inp`` (absolute path), stdout going to the caller.

    In WSL mode the launcher script from :func:`wsl_launcher_text` must already exist
    next to the input (``start_job`` writes it).
    """
    if cfg.mode == "native":
        return native_command(cfg, [cfg.path, *cfg.extra_args, inp.name], low_priority)
    if cfg.mode == "wsl":
        wsl_dir = win_to_wsl(inp.parent, mount_root=cfg.mount_root)
        return [*_wsl_prefix(cfg), "--cd", wsl_dir, "--exec", "setsid", "-w", "bash", "-l",
                f".{inp.stem}.orcanvas.sh"]
    raise JobError("bad_mode", cfg.mode)


_COORD_LINE = re.compile(r"^\s*\*\s*(?:xyz|xyzfile|int|internal|gzmt|gzmtfile|pdbfile|molfile|sdffile)\b\s+(-?\d+)\s+(\d+)(?:\s+(\S+))?",
                         re.I | re.M)


def _charge_mult(text: str) -> tuple[tuple[int, int] | None, str | None]:
    """Charge and multiplicity of the first coordinate line, and the file it names (xyzfile)."""
    clean = "\n".join("".join(line.split("#")[0::2]) for line in text.splitlines())
    m = _COORD_LINE.search(clean)
    if not m:
        return None, None
    return (int(m.group(1)), int(m.group(2))), m.group(3)


def followup_of(inp_path: str | Path, problems: list[str] | None = None) -> Path | None:
    """The follow-up input the job form wrote for ``inp_path`` (``<stem>_sp.inp``), or None.

    Both files must carry the form's markers (a pointer line in the first input and a
    header in the second), so a stray ``_sp.inp`` of the user's own is never run by surprise.
    The follow-up must also read ``<stem>.xyz`` with the first input's charge and
    multiplicity: a first input edited afterwards (other charge) does not run a stale
    follow-up.  Reasons for refusing a marked follow-up are appended to ``problems``.
    """
    from orcanvas.inputgen.builder import FOLLOWUP_LINK, FOLLOWUP_MARK, followup_name

    p = Path(inp_path)
    fu = p.with_name(followup_name(p.stem))
    try:
        head = read_text(p)
        fu_text = read_text(fu) if fu.is_file() else ""
    except OSError:
        return None
    if not fu_text.startswith(f"{FOLLOWUP_MARK} {p.name}"):
        return None
    linked = False
    for line in head[:4000].splitlines():
        s = line.strip()
        if s.startswith(FOLLOWUP_LINK) and fu.name in s:
            linked = True
            break
        if s and not s.startswith("#"):
            break
    if not linked:
        return None
    cm_main, _ = _charge_mult(head)
    cm_fu, fu_file = _charge_mult(fu_text)
    if cm_main is None or cm_fu != cm_main or fu_file != f"{p.stem}.xyz":
        if problems is not None:
            problems.append("followup_mismatch")
        return None
    return fu


#: what ORCA prints after a converged / unconverged optimisation (ORCA 6.1.1: an optimisation
#: that runs out of cycles still ends with ORCA TERMINATED NORMALLY and exit code 0)
OPT_CONVERGED = "THE OPTIMIZATION HAS CONVERGED"
OPT_NOT_CONVERGED = "The optimization did not converge"


def optimization_converged(out_path: str | Path) -> bool:
    """True if the output reports a converged geometry optimisation (and no failed one)."""
    try:
        text = read_text(out_path)
    except OSError:
        return False
    return OPT_CONVERGED in text and OPT_NOT_CONVERGED not in text


def existing_output(inp_path: str | Path) -> Path | None:
    """The ``<name>.out`` a run of ``inp_path`` would overwrite, if it exists and is not empty."""
    out = Path(inp_path).with_suffix(".out")
    try:
        return out if out.is_file() and out.stat().st_size > 0 else None
    except OSError:
        return None


def backup_output(inp_path: str | Path) -> Path | None:
    """Rename an existing ``<name>.out`` to ``<name>.<YYYYmmdd-HHMMSS>.out`` (kept next to it,
    still openable). Returns the new path, or None when there was nothing to keep."""
    out = existing_output(inp_path)
    if out is None:
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(out.stat().st_mtime))
    dest = out.with_name(f"{out.stem}.{stamp}.out")
    n = 2
    while dest.exists():
        dest = out.with_name(f"{out.stem}.{stamp}-{n}.out")
        n += 1
    out.rename(dest)
    return dest


_DUMP_RE = re.compile(r'Dump\s+\w+.*?Filename\s+"([^"]+)"', re.IGNORECASE)


def md_dump_files(inp_path: str | Path) -> list[Path]:
    """Files an MD input dumps into (``%md … Dump … Filename "x"``). ORCA *appends* to them."""
    try:
        text = read_text(inp_path)
    except OSError:
        return []
    return [Path(inp_path).with_name(Path(m.group(1)).name) for m in _DUMP_RE.finditer(text)]


def retire_md_dumps(inp_path: str | Path) -> list[Path]:
    """Rename existing MD dump files (time-stamped, kept next to the input) so a new run does
    not append to an old trajectory. Returns the new names."""
    moved = []
    for f in md_dump_files(inp_path):
        if f.is_file():
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(f.stat().st_mtime))
            dest = f.with_name(f"{f.stem}.{stamp}{f.suffix}")
            n = 2
            while dest.exists():
                dest = f.with_name(f"{f.stem}.{stamp}-{n}{f.suffix}")
                n += 1
            f.rename(dest)
            moved.append(dest)
    return moved


def start_job(inp_path: str | Path, cfg: ToolConfig, *, low_priority: bool = True,
              overwrite: bool = False, expected_version: str = "",
              install_name: str = "") -> Job:
    """Start ORCA on an input file; stdout goes to ``<name>.out`` next to it.

    ``low_priority`` (default) runs ORCA at the lowest CPU priority (niceness 19 in WSL /
    POSIX, below-normal on Windows) so the rest of the computer stays responsive.

    An existing non-empty ``<name>.out`` is never overwritten silently: :class:`JobError`
    ``output_exists`` is raised unless ``overwrite`` is True (see :func:`backup_output`).
    """
    inp = Path(inp_path).resolve()
    if not inp.is_file():
        raise JobError("input_missing", str(inp))
    if not overwrite and existing_output(inp) is not None:
        raise JobError("output_exists", inp.with_suffix(".out").name)
    problems = validate_input_basename(inp.name)
    if "unsafe_chars" in problems:
        raise JobError("unsafe_name", inp.name)
    if encoding_of(inp) != "utf-8":
        # ORCA reads plain ASCII: a UTF-16 (PowerShell) or BOM-marked input stops at its first line
        raise JobError("input_encoding", inp.name)
    if not cfg.path.strip():
        raise JobError("orca_not_configured")
    if cfg.mode == "wsl":
        launcher = inp.parent / f".{inp.stem}.orcanvas.sh"
        launcher.write_text(wsl_launcher_text(cfg, inp, low_priority), encoding="utf-8", newline="\n")
    cmd = build_job_command(cfg, inp, low_priority)
    out_fh = inp.with_suffix(".out").open("w", encoding="utf-8", errors="replace")
    popen_kwargs: dict = {}
    if sys.platform == "win32":
        popen_kwargs.update(_win_subprocess_kwargs(low_priority and cfg.mode == "native"))
    else:
        popen_kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(cmd, cwd=str(inp.parent), stdout=out_fh, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, **popen_kwargs)
    except OSError as exc:
        out_fh.close()
        raise JobError("launch_failed", str(exc)) from exc
    return Job(
        inp_path=inp,
        cfg=cfg,
        expected_version=expected_version.strip(),
        install_name=install_name.strip(),
        _proc=proc,
        _out_fh=out_fh,
    )


def _cancel_wsl(job: Job, grace_s: float) -> None:
    """Signal every process in the job's WSL session (ORCA, mpirun, MPI ranks)."""
    for _ in range(20):  # the pid file appears a moment after start
        if job.pid_file.is_file():
            break
        time.sleep(0.1)
    try:
        sid = int(job.pid_file.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        sid = 0
    if sid > 1:
        # One plain command per wsl.exe call: wsl.exe re-parses its command line, so no
        # shell syntax (;, $(), quotes) is passed through it.
        def wsl(*args: str) -> int:
            try:
                return subprocess.run([*_wsl_prefix(job.cfg), "--exec", *args], capture_output=True,
                                      timeout=20, **_win_subprocess_kwargs()).returncode
            except (OSError, subprocess.TimeoutExpired):
                return -1

        wsl("pkill", "-TERM", "-s", str(sid))
        deadline = time.time() + grace_s
        while time.time() < deadline:
            if wsl("pgrep", "-s", str(sid)) == 1:  # 1 = no process left in the session
                break
            time.sleep(0.3)
        else:
            wsl("pkill", "-KILL", "-s", str(sid))
    if job._proc is not None and job._proc.poll() is None:
        job._proc.kill()
