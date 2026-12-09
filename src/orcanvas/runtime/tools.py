"""External tool configuration, command construction, and WSL/native execution helpers."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Mapping, Sequence

from orcanvas.runtime.paths import win_to_wsl

ToolMode = Literal["native", "wsl"]

_H2_TEST_INPUT = """\
! HF STO-3G
* xyz 0 1
H   0.000000   0.000000   0.000000
H   0.000000   0.000000   0.740000
*
"""


@dataclass
class ToolConfig:
    """Configuration for a single external executable (ORCA, orca_plot, orca_2mkl, ...)."""

    mode: ToolMode = "native"
    path: str = ""
    distro: str = ""
    env_setup: str = ""
    extra_args: list[str] = field(default_factory=list)
    #: Where WSL mounts Windows drives (``/mnt`` unless ``/etc/wsl.conf`` changes it).
    mount_root: str = "/mnt"

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain JSON-compatible dict."""
        return {
            "mode": self.mode,
            "path": self.path,
            "distro": self.distro,
            "env_setup": self.env_setup,
            "extra_args": list(self.extra_args),
            "mount_root": self.mount_root,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ToolConfig:
        """Deserialize from a dict, tolerating missing or unknown keys."""
        raw_mode = str(data.get("mode", "native")).strip().lower()
        mode: ToolMode = "wsl" if raw_mode == "wsl" else "native"
        raw_extra = data.get("extra_args", [])
        extra_args = [str(x) for x in raw_extra] if isinstance(raw_extra, list) else []
        return cls(
            mode=mode,
            path=str(data.get("path", "") or ""),
            distro=str(data.get("distro", "") or ""),
            env_setup=str(data.get("env_setup", "") or ""),
            extra_args=extra_args,
            mount_root=str(data.get("mount_root", "/mnt") or "/mnt"),
        )


#: lowers the niceness of the WSL shell before ``exec``; children inherit it
WSL_LOW_PRIORITY = "renice -n 19 -p $$ >/dev/null 2>&1 || true"


def _win_subprocess_kwargs(low_priority: bool = False) -> dict[str, Any]:
    """Windows subprocess flags: no console window; optionally below-normal priority."""
    if sys.platform == "win32":
        flags = subprocess.CREATE_NO_WINDOW
        if low_priority:
            flags |= subprocess.BELOW_NORMAL_PRIORITY_CLASS
        return {"creationflags": flags}
    return {}


def build_command(
    cfg: ToolConfig,
    args: Sequence[str],
    cwd: str | Path,
    *,
    low_priority: bool = False,
) -> list[str]:
    """Construct an argv list to invoke an external tool in native or WSL mode.

    ``low_priority`` runs the tool at niceness 19 (WSL; on POSIX via ``nice``). For a
    native Windows tool pass ``_win_subprocess_kwargs(low_priority=True)`` to Popen.

    Notes
    -----
    - In ``"wsl"`` mode, ``cwd`` is automatically converted via :func:`win_to_wsl`.
      Any elements inside ``args`` that are Windows paths must be converted with
      :func:`win_to_wsl` by the caller before calling :func:`build_command`.
    - Stdout redirection is never embedded in the command; callers should
      capture stdout directly (e.g. to a ``.out`` file).
    """
    all_args = [*cfg.extra_args, *(str(a) for a in args)]

    if cfg.mode == "native":
        return native_command(cfg, [cfg.path, *all_args], low_priority)

    if cfg.mode == "wsl":
        wsl_cwd = win_to_wsl(cwd, mount_root=cfg.mount_root)
        quoted_parts = [shlex.quote(cfg.path), *(shlex.quote(a) for a in all_args)]
        exec_part = "exec " + " ".join(quoted_parts)
        parts = [p for p in (cfg.env_setup.strip(), WSL_LOW_PRIORITY if low_priority else "") if p]
        script = "\n".join([*parts, exec_part])

        cmd: list[str] = ["wsl.exe"]
        if cfg.distro.strip():
            cmd.extend(["-d", cfg.distro.strip()])
        cmd.extend(["--cd", wsl_cwd, "--exec", "bash", "-lc", script])
        return cmd

    raise ValueError(f"Unsupported tool mode: {cfg.mode!r}")


def native_command(cfg: ToolConfig, argv: Sequence[str], low_priority: bool = False) -> list[str]:
    """Command for a tool run directly on this machine.

    On Linux/macOS the environment line (e.g. ``source ~/env/orca.sh`` setting PATH and
    LD_LIBRARY_PATH for Open MPI) runs first in a login bash, which then ``exec``s the tool,
    so cancelling the process group still reaches ORCA and its MPI ranks. Low priority is
    ``nice -n 19``. On Windows the environment line does not apply.
    """
    argv = [str(a) for a in argv]
    if sys.platform == "win32":
        return argv
    nice = ["nice", "-n", "19"] if low_priority and shutil.which("nice") else []
    env = cfg.env_setup.strip()
    if not env:
        return [*nice, *argv]
    return ["bash", "-lc", env + "\nexec " + " ".join(shlex.quote(a) for a in [*nice, *argv])]


class ToolCancelled(RuntimeError):
    """The user cancelled a running external tool."""


class ToolOutputLimitExceeded(RuntimeError):
    """The external tool wrote more stdout/stderr than allowed (likely a runaway loop)."""

    def __init__(self, limit: int, stdout: str = "", stderr: str = "") -> None:
        super().__init__(f"tool output exceeded {limit} bytes")
        self.limit = limit
        self.stdout = stdout
        self.stderr = stderr


def _kill_tree(proc: subprocess.Popen, cfg: ToolConfig, sid_file: Path | None) -> None:
    """Stop ``proc`` and everything it started (WSL: the whole Linux session)."""
    if cfg.mode == "wsl" and sid_file is not None:
        try:
            sid = int(sid_file.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            sid = 0
        if sid > 1:
            base = ["wsl.exe", *(["-d", cfg.distro.strip()] if cfg.distro.strip() else []), "--exec"]
            for sig in ("-TERM", "-KILL"):
                try:
                    subprocess.run([*base, "pkill", sig, "-s", str(sid)], capture_output=True, timeout=15,
                                   **_win_subprocess_kwargs())
                except (OSError, subprocess.TimeoutExpired):
                    pass
                time.sleep(0.3)
    elif sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                       **_win_subprocess_kwargs())
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    try:
        proc.kill()
    except OSError:
        pass


def _run_tool_bounded(
    proc: subprocess.Popen,
    cmd: list[str],
    cfg: ToolConfig,
    sid_file: Path | None,
    input_text: str | None,
    timeout: float,
    cancel,
    max_output_bytes: int,
) -> subprocess.CompletedProcess:
    """Drive ``proc`` while capping total captured stdout+stderr bytes."""
    lock = threading.Lock()
    out_chunks: list[bytes] = []
    err_chunks: list[bytes] = []
    total = 0
    overflow = threading.Event()

    def _writer() -> None:
        if proc.stdin is None:
            return
        try:
            if input_text:
                proc.stdin.write(input_text.encode("utf-8"))
        except OSError:
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass

    def _reader(stream, sink: list[bytes]) -> None:
        nonlocal total
        if stream is None:
            return
        chunk_size = min(4096, max(1, max_output_bytes))
        try:
            while True:
                data = stream.read(chunk_size)
                if not data:
                    break
                with lock:
                    if total >= max_output_bytes:
                        overflow.set()
                        break
                    remaining = max_output_bytes - total
                    if len(data) > remaining:
                        sink.append(data[:remaining])
                        total = max_output_bytes
                        overflow.set()
                        break
                    sink.append(data)
                    total += len(data)
        except (OSError, ValueError):
            pass

    t_in = threading.Thread(target=_writer, daemon=True) if input_text is not None else None
    t_out = threading.Thread(target=_reader, args=(proc.stdout, out_chunks), daemon=True)
    t_err = threading.Thread(target=_reader, args=(proc.stderr, err_chunks), daemon=True)
    t_out.start()
    t_err.start()
    if t_in is not None:
        t_in.start()

    def _decode() -> tuple[str, str]:
        with lock:
            o = b"".join(out_chunks)
            e = b"".join(err_chunks)
        return (
            o.decode("utf-8", errors="replace").replace("\r\n", "\n"),
            e.decode("utf-8", errors="replace").replace("\r\n", "\n"),
        )

    def _cleanup_killed() -> None:
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            pass
        for s in (proc.stdout, proc.stderr):
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass
        t_out.join(timeout=1.0)
        t_err.join(timeout=1.0)
        if t_in is not None:
            t_in.join(timeout=1.0)

    deadline = time.monotonic() + timeout
    while True:
        if overflow.is_set():
            _kill_tree(proc, cfg, sid_file)
            _cleanup_killed()
            out_s, err_s = _decode()
            raise ToolOutputLimitExceeded(max_output_bytes, out_s, err_s)
        if cancel is not None and cancel():
            _kill_tree(proc, cfg, sid_file)
            _cleanup_killed()
            raise ToolCancelled(cfg.path)
        if time.monotonic() > deadline:
            _kill_tree(proc, cfg, sid_file)
            _cleanup_killed()
            raise subprocess.TimeoutExpired(cmd, timeout)
        if proc.poll() is not None and not t_out.is_alive() and not t_err.is_alive():
            break
        time.sleep(0.05)

    if t_in is not None:
        t_in.join(timeout=1.0)
    out_s, err_s = _decode()
    if overflow.is_set():
        raise ToolOutputLimitExceeded(max_output_bytes, out_s, err_s)
    return subprocess.CompletedProcess(cmd, proc.returncode, out_s, err_s)


def run_tool(cfg: ToolConfig, args: Sequence[str], cwd: str | Path, *, input_text: str | None = None,
             timeout: float = 600.0, cancel=None, low_priority: bool = True,
             max_output_bytes: int | None = None) -> subprocess.CompletedProcess:
    """Run an external tool (native or WSL) and return its output, like ``subprocess.run``.

    Unlike ``subprocess.run`` it can be stopped: ``cancel()`` is polled about five times a second
    and, when it returns True, the tool and every process it started are killed (in WSL the
    whole Linux session, so no ``orca_plot`` is left running) and :class:`ToolCancelled` is
    raised. ``subprocess.TimeoutExpired`` is raised after ``timeout`` seconds, also after
    killing the tool. When ``max_output_bytes`` is set, the tool is killed and
    :class:`ToolOutputLimitExceeded` is raised if combined stdout+stderr exceeds that limit.
    """
    cwd = Path(cwd)
    sid_file: Path | None = None
    cmd = build_command(cfg, args, cwd=cwd, low_priority=low_priority)
    if cfg.mode == "wsl":
        # own session + its id in a file, so cancel can reach the Linux processes
        sid_file = cwd / f".orcanvas_tool_{uuid.uuid4().hex[:8]}.sid"
        script = cmd[-1]
        cmd = [*cmd[:-4], "--exec", "setsid", "-w", "bash", "-lc",
               f"echo $$ > {shlex.quote(sid_file.name)}\n{script}"]
    kwargs: dict[str, Any] = dict(_win_subprocess_kwargs(low_priority=low_priority))
    if sys.platform != "win32":
        kwargs["start_new_session"] = True
    if max_output_bytes is not None:
        proc = subprocess.Popen(cmd, cwd=str(cwd) if cfg.mode == "native" else None,
                                stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0, **kwargs)
        try:
            return _run_tool_bounded(proc, cmd, cfg, sid_file, input_text, timeout, cancel, max_output_bytes)
        finally:
            if sid_file is not None:
                try:
                    sid_file.unlink(missing_ok=True)
                except OSError:
                    pass
    proc = subprocess.Popen(cmd, cwd=str(cwd) if cfg.mode == "native" else None,
                            stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", **kwargs)
    deadline = time.monotonic() + timeout
    pending_input = input_text
    try:
        while True:
            try:
                out, err = proc.communicate(pending_input, timeout=0.2)
                return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
            except subprocess.TimeoutExpired:
                pending_input = None
            if cancel is not None and cancel():
                _kill_tree(proc, cfg, sid_file)
                proc.communicate()
                raise ToolCancelled(cfg.path)
            if time.monotonic() > deadline:
                _kill_tree(proc, cfg, sid_file)
                proc.communicate()
                raise subprocess.TimeoutExpired(cmd, timeout)
    finally:
        if sid_file is not None:
            try:
                sid_file.unlink(missing_ok=True)
            except OSError:
                pass


def list_wsl_distros() -> list[str]:
    """List installed WSL distributions via ``wsl.exe -l -q``.

    Returns an empty list on non-Windows platforms or if WSL is unavailable.
    """
    if sys.platform != "win32":
        return []
    try:
        proc = subprocess.run(
            ["wsl.exe", "-l", "-q"],
            capture_output=True,
            timeout=10.0,
            **_win_subprocess_kwargs(),
        )
    except (FileNotFoundError, OSError, subprocess.SubprocessError):
        return []

    if proc.returncode != 0:
        return []

    raw = proc.stdout
    if b"\x00" in raw:
        text = raw.decode("utf-16-le", errors="replace")
    else:
        text = raw.decode("utf-8", errors="replace")

    distros: list[str] = []
    for line in text.splitlines():
        cleaned = line.replace("\x00", "").lstrip("\ufeff").strip()
        if cleaned:
            distros.append(cleaned)
    return distros


#: Characters ORCA 6.1 cannot cope with in an input file name: it calls its sub-programs
#: without quoting (e.g. ``orca_startup h2 test.int.tmp``), so a space splits the name.
_UNSAFE_NAME_CHARS = set(" \t'\"`$&;|<>()*?!#~\\")


def validate_input_basename(name: str) -> list[str]:
    """Return problem codes for an ORCA input *file name* (empty list = fine).

    Codes: ``empty``, ``unsafe_chars`` (spaces, quotes or shell characters, which ORCA 6.1
    cannot run), ``no_inp_suffix``. Directories with spaces or Chinese characters, and
    Chinese file names, are fine and are not reported.
    """
    problems: list[str] = []
    base = Path(name).name
    if not base:
        return ["empty"]
    if any(ch in _UNSAFE_NAME_CHARS for ch in base):
        problems.append("unsafe_chars")
    if not base.lower().endswith(".inp"):
        problems.append("no_inp_suffix")
    return problems


def suggest_safe_basename(name: str) -> str:
    """Replace characters ORCA cannot handle in a file name with ``_``."""
    base = Path(name).name
    safe = "".join("_" if ch in _UNSAFE_NAME_CHARS else ch for ch in base)
    return safe or "job.inp"


_CHECK_TEXT_EN = {
    "ok_native": "Found executable: {path}",
    "ok_wsl": "Executable verified in WSL ({distro}): {path}",
    "empty_path": "Tool path is empty.",
    "not_found": "File does not exist: {path}",
    "not_file": "Path is not a file: {path}",
    "not_executable": "File is not executable: {path}",
    "wsl_missing": "wsl.exe was not found on this system.",
    "timeout": "Timed out after {seconds} s.",
    "launch_failed": "Failed to run: {error}",
    "wsl_not_executable": "Tool not executable in WSL: {path} {detail}",
    "bad_mode": "Unsupported tool mode: {mode}",
}


def check_tool_status(cfg: ToolConfig, timeout: float = 20.0) -> tuple[bool, str, dict[str, Any]]:
    """Like :func:`check_tool` but returns ``(ok, code, params)`` for translation by the GUI."""
    tool_path = cfg.path.strip()
    if not tool_path:
        return False, "empty_path", {}
    if cfg.mode == "native":
        p = Path(tool_path)
        if not p.exists():
            return False, "not_found", {"path": str(p)}
        if not p.is_file():
            return False, "not_file", {"path": str(p)}
        if sys.platform != "win32" and not os.access(p, os.X_OK):
            return False, "not_executable", {"path": str(p)}
        return True, "ok_native", {"path": str(p)}
    if cfg.mode == "wsl":
        test_expr = f"test -x {shlex.quote(tool_path)} && echo OK"
        env_cmd = cfg.env_setup.strip()
        script = f"{env_cmd}; {test_expr}" if env_cmd else test_expr
        cmd: list[str] = ["wsl.exe"]
        if cfg.distro.strip():
            cmd.extend(["-d", cfg.distro.strip()])
        cmd.extend(["--exec", "bash", "-lc", script])
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, **_win_subprocess_kwargs(),
            )
        except FileNotFoundError:
            return False, "wsl_missing", {}
        except subprocess.TimeoutExpired:
            return False, "timeout", {"seconds": int(timeout)}
        except OSError as exc:
            return False, "launch_failed", {"error": str(exc)}
        if proc.returncode == 0 and "OK" in proc.stdout.splitlines():
            return True, "ok_wsl", {"distro": cfg.distro or "default", "path": tool_path}
        detail = (proc.stderr or proc.stdout).strip()
        return False, "wsl_not_executable", {"path": tool_path, "detail": detail}
    return False, "bad_mode", {"mode": cfg.mode}


_PROGRAM_VERSION = re.compile(r"Program Version\s+(\d+\.\d+(?:\.\d+)?)")


def orca_version(cfg: ToolConfig, timeout: float = 30.0) -> str | None:
    """The version of the configured ORCA (``orca --version`` prints the banner), or None.

    Runs in a temporary folder, at once (no calculation); None when it cannot be run or the
    banner has no "Program Version" line.
    """
    tool_path = cfg.path.strip()
    if not tool_path:
        return None
    with tempfile.TemporaryDirectory(prefix="orcanvas_ver_") as td:
        if cfg.mode == "native":
            cmd = [tool_path, "--version"]
            cwd: str | None = td
        elif cfg.mode == "wsl":
            env_cmd = cfg.env_setup.strip()
            run = f"cd /tmp && {shlex.quote(tool_path)} --version"
            cmd = ["wsl.exe"]
            if cfg.distro.strip():
                cmd.extend(["-d", cfg.distro.strip()])
            cmd.extend(["--exec", "bash", "-lc", f"{env_cmd}; {run}" if env_cmd else run])
            cwd = None
        else:
            return None
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=timeout, cwd=cwd, stdin=subprocess.DEVNULL, **_win_subprocess_kwargs())
        except (OSError, subprocess.SubprocessError):
            return None
    m = _PROGRAM_VERSION.search(proc.stdout + "\n" + proc.stderr)
    return m.group(1) if m else None


def describe_status(code: str, params: dict[str, Any]) -> str:
    """English text for a :func:`check_tool_status` code."""
    try:
        return _CHECK_TEXT_EN.get(code, code).format(**params).strip()
    except (KeyError, IndexError):
        return code


def check_tool(cfg: ToolConfig, timeout: float = 20.0) -> tuple[bool, str]:
    """Check whether the configured executable exists and is executable (English message)."""
    ok, code, params = check_tool_status(cfg, timeout=timeout)
    return ok, describe_status(code, params)


def run_test_job(
    cfg: ToolConfig,
    workdir: str | Path,
    timeout: float = 120.0,
) -> tuple[bool, str]:
    """Run a minimal H2 HF/STO-3G ORCA test job and check for normal termination.

    Writes ``h2_test.inp`` into ``workdir``, captures ORCA stdout into
    ``h2_test.out``, and returns ``(ok, log_text)`` where ``ok`` is ``True``
    iff ``ORCA TERMINATED NORMALLY`` appears in the output.
    """
    wd = Path(workdir)
    wd.mkdir(parents=True, exist_ok=True)
    inp_path = wd / "h2_test.inp"
    out_path = wd / "h2_test.out"

    # Use LF line endings so ORCA inside WSL/Linux parses cleanly
    with inp_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(_H2_TEST_INPUT)

    try:
        cmd = build_command(cfg, [inp_path.name], cwd=wd)
    except ValueError as exc:  # e.g. PathConversionError for a network folder
        return False, str(exc)

    try:
        with out_path.open("w", encoding="utf-8") as out_fh:
            proc = subprocess.run(
                cmd,
                cwd=str(wd),
                stdout=out_fh,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                **_win_subprocess_kwargs(),
            )
    except FileNotFoundError as exc:
        return False, f"Executable not found: {exc}"
    except subprocess.TimeoutExpired:
        partial = out_path.read_text(encoding="utf-8", errors="replace") if out_path.exists() else ""
        return False, f"ORCA test job timed out after {timeout:.0f} s.\n{partial}"
    except OSError as exc:
        return False, f"Failed to launch ORCA test job: {exc}"

    out_text = out_path.read_text(encoding="utf-8", errors="replace") if out_path.exists() else ""
    ok = "ORCA TERMINATED NORMALLY" in out_text
    if ok:
        return True, out_text

    stderr_text = (proc.stderr or "").strip()
    log = out_text
    if stderr_text:
        log = f"{out_text}\n[stderr]\n{stderr_text}".strip()
    if not log:
        log = f"Process exited with return code {proc.returncode} and produced no output."
    return False, log
