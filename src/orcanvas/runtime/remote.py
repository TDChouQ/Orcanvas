"""Submit ORCA inputs to a remote machine or cluster over SSH (pure Python, no Qt).

Uses the system OpenSSH (``ssh`` and ``sftp``; built into Windows 10+, macOS and Linux) in
batch mode: logins must work without a password prompt (an SSH key, ssh-agent).  Host
keys are never accepted silently; an unknown host is reported so the user can connect
once from a terminal and check the fingerprint.

Every remote command is a bash script fed on standard input to ``bash -ls`` (a login
shell, whatever the user's own shell is), so ``module``, ``sbatch`` and the like are found
as in an interactive login, and nothing depends on quoting through the user's shell or on
the Windows command-line length limit.

Schedulers: Slurm (``sbatch``), Tianhe (Slurm with ``yh`` commands: ``yhbatch``, ``yhq``,
``yhacct``, ``yhcancel``), PBS Pro / OpenPBS (``qsub``, ``select=``), Torque (``qsub``,
``nodes=1:ppn=``), LSF (``bsub < job.sh``, ``bjobs``, ``bkill``) and ``direct`` (a
background process on a workstation).

Job state is decided from evidence only (see :func:`_apply_status`): the job script writes
``<stem>.orcanvas_exit`` (its exit code) as its very last step, the scheduler is asked for
the job's state (``sacct`` / ``qstat -x`` for finished jobs), and a job that is simply no
longer in the queue is only given up after three refreshes in a row.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, Mapping, Sequence

from orcanvas.io.textenc import encoding_of, read_text
from orcanvas.runtime.tools import _PROGRAM_VERSION

SCHEDULERS: tuple[str, ...] = ("slurm", "tianhe", "pbs", "torque", "lsf", "direct")
#: (submit, queue, accounting, cancel) commands of the Slurm-like schedulers
_SLURM_CMDS = {"slurm": ("sbatch", "squeue", "sacct", "scancel"), "tianhe": ("yhbatch", "yhq", "yhacct", "yhcancel")}
#: the command that shows a scheduler is installed (for "Test")
_SUBMIT_CMD = {"slurm": "sbatch", "tianhe": "yhbatch", "pbs": "qsub", "torque": "qsub", "lsf": "bsub",
               "direct": "nohup"}


def family(scheduler: str) -> str:
    """slurm (Slurm, Tianhe), pbs (PBS Pro, Torque), lsf or direct."""
    return {"tianhe": "slurm", "torque": "pbs"}.get(scheduler, scheduler)
#: job states shown to the user
STATES: tuple[str, ...] = ("submitted", "queued", "running", "finished", "failed", "cancelled", "unknown")
FINAL_STATES: frozenset[str] = frozenset({"finished", "failed", "cancelled"})
#: a job missing from the queue (and without the end marker) is given up after this many refreshes
GONE_LIMIT = 3
#: ORCA's default %maxcore (MB) when the input sets none (ORCA 6.1 manual)
ORCA_DEFAULT_MAXCORE = 4096
#: never fetched back: scratch and intermediate files ORCA cleans up or that are of no use
#: (.densities and .densitiesinfo are needed: orca_plot and orca_vpot read them for densities and the ESP)
_SKIP_FETCH = re.compile(r"\.(tmp(\.\d+)?|tmp\..*)$|^core(\.\d+)?$|\.orcanvas_exit$", re.I)
_SAFE_REMOTE = re.compile(r"^[A-Za-z0-9_./~+@%-]+$")
#: node scratch may name variables expanded on the node ($USER, ${SLURM_JOB_ID}, $TMPDIR)
_SAFE_SCRATCH = re.compile(r"^(~/|/|\$)[A-Za-z0-9_./+@%${}-]*$")
_SAFE_WORD = re.compile(r"^[A-Za-z0-9_.,@:+=-]*$")
_STEM_SAFE = re.compile(r"[^A-Za-z0-9_.+-]")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.+-][A-Za-z0-9_.+ -]*$")
#: what ORCA prints at the end of a run and of a converged / unconverged optimisation
TERMINATED = "ORCA TERMINATED NORMALLY"
OPT_CONVERGED = "THE OPTIMIZATION HAS CONVERGED"
OPT_NOT_CONVERGED = "The optimization did not converge"


class RemoteError(RuntimeError):
    """An SSH / scheduler step failed; ``code`` is a short machine-readable reason."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


@dataclass
class RemoteProfile:
    """One remote machine: how to log in, where to work and how to run ORCA there."""

    name: str = ""
    host: str = ""
    user: str = ""
    port: int = 22
    identity_file: str = ""
    #: parent directory for job folders on the remote side (``~/`` allowed)
    remote_dir: str = "~/orcanvas_jobs"
    scheduler: str = "slurm"
    #: absolute path of the ``orca`` binary on the remote side (parallel ORCA needs it)
    orca_path: str = ""
    #: shell lines run before ORCA, e.g. ``module load orca/6.1.1``
    env_setup: str = ""
    #: Slurm partition / PBS queue (empty: the scheduler's default)
    queue: str = ""
    account: str = ""
    walltime: str = "24:00:00"
    #: extra ``#SBATCH`` / ``#PBS`` lines, written verbatim
    extra_directives: str = ""
    #: node-local scratch directory to run in (empty: run in the job folder)
    scratch_dir: str = ""
    #: commands; overridable for unusual setups (and tests): ``ssh -F my_config`` …
    ssh_command: str = "ssh"
    sftp_command: str = "sftp"
    #: the user's own submission script that works on this cluster; when set, job scripts
    #: keep its directives and environment lines (see :mod:`orcanvas.runtime.jobscript`)
    job_template: str = ""
    #: detected ORCA version (e.g. "7.0.0") or manual major override ("6" / "7"); "" = unknown
    orca_version: str = ""
    #: stable identity: jobs keep finding their server after it is renamed
    id: str = field(default_factory=_new_id)

    def __post_init__(self) -> None:
        if self.scheduler not in SCHEDULERS:
            self.scheduler = "slurm"
        try:
            self.port = int(self.port)
        except (TypeError, ValueError):
            self.port = 22
        self.orca_version = self.orca_version.strip() if isinstance(self.orca_version, str) else ""
        if not self.id:
            self.id = _new_id()

    @property
    def target(self) -> str:
        return f"{self.user}@{self.host}" if self.user else self.host

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RemoteProfile:
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: data[k] for k in data if k in known})

    def problems(self) -> list[str]:
        """Keys of what is missing or unsafe (empty list: usable)."""
        out = []
        if not self.name.strip():
            out.append("no_name")
        if not self.host.strip() or any(c.isspace() for c in self.host) or self.host.startswith("-"):
            out.append("bad_host")
        if self.user and (any(c.isspace() for c in self.user) or self.user.startswith("-") or "@" in self.user):
            out.append("bad_user")
        orca = self.orca_path.strip() or template_orca_path(self.job_template)
        if not orca.startswith(("/", "$")) or any(c in orca for c in "\n\r"):
            out.append("orca_not_absolute")
        if not _SAFE_REMOTE.match(self.remote_dir.strip() or "-"):
            out.append("bad_remote_dir")
        if self.scratch_dir and not _SAFE_SCRATCH.match(self.scratch_dir.strip()):
            out.append("bad_scratch_dir")
        if self.scheduler != "direct" and not self.job_template.strip() \
                and not re.fullmatch(r"(\d+-)?\d{1,3}(:\d{2}){0,2}", self.walltime.strip()):
            out.append("bad_walltime")
        if not _SAFE_WORD.match(self.queue.strip()) or not _SAFE_WORD.match(self.account.strip()):
            out.append("bad_queue")
        return out


@dataclass
class RemoteJob:
    """A job submitted to a :class:`RemoteProfile`; persisted in ``remote_jobs.json``."""

    profile: str
    local_input: str
    remote_dir: str
    job_id: str
    scheduler: str
    submitted: float = field(default_factory=time.time)
    state: str = "submitted"
    #: results were fetched after the job ended (a fetch while it runs does not count)
    fetched: bool = False
    #: last status text from the remote side (scheduler state, reason, error)
    detail: str = ""
    #: inputs run one after the other in the job (the first plus follow-ups such as _sp.inp)
    inputs: list[str] = field(default_factory=list)
    #: files uploaded with the input (never fetched back)
    uploads: list[str] = field(default_factory=list)
    #: :attr:`RemoteProfile.id` of the server ("" for jobs saved before ids existed)
    profile_id: str = ""
    #: refreshes in a row that found the job neither in the queue nor finished
    gone_count: int = 0
    #: the user asked to cancel it
    cancel_requested: bool = False
    #: large files left on the server by the last fetch
    skipped: list[str] = field(default_factory=list)

    @property
    def stem(self) -> str:
        return Path(self.local_input).stem

    @property
    def last_stem(self) -> str:
        return PurePosixPath(self.inputs[-1]).stem if self.inputs else self.stem

    @property
    def stems(self) -> list[str]:
        return [PurePosixPath(n).stem for n in self.inputs] or [self.stem]

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.profile_id or self.profile, self.job_id, self.remote_dir)

    @property
    def final(self) -> bool:
        return self.state in FINAL_STATES

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RemoteJob:
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: data[k] for k in data if k in known})


# ---------------------------------------------------------------------- input inspection
def strip_comments(text: str) -> str:
    """ORCA comments run from ``#`` to the next ``#`` or the end of the line."""
    return "\n".join("".join(line.split("#")[0::2]) for line in text.splitlines())


_PAL_BLOCK = re.compile(r"%pal\b.*?\bnprocs\s*=?\s*(\d+)", re.I | re.S)
_PAL_KEYWORD = re.compile(r"^\s*!.*?\bPAL(\d+)\b", re.I | re.M)
_MAXCORE = re.compile(r"^\s*%maxcore\s+(\d+)", re.I | re.M)
_METHOD_BLOCK = re.compile(r"(?:^|\s)%method\b((?:(?!(?:^|\n)\s*%\w).)*?)\bend\b", re.I | re.S)
#: ORCA 7.0.0 takes ``UseGPU 1`` as on, too (checked: "SETTING UP GPU DATA" in the output)
_USEGPU_VAL = re.compile(r"\busegpu\s*=?\s*(true|false|1|0)\b", re.I)
_XYZFILE = re.compile(r"^\s*\*\s*(?:xyzfile|gzmtfile|pdbfile|molfile|sdffile)\s+-?\d+\s+\d+\s+(\S+)", re.I | re.M)
_QUOTED = re.compile(r'"([^"\n]+)"')
_WRITES = re.compile(r"\b(dump|%base|base)\b", re.I)
_FILE_EXT = re.compile(r"\.(xyz|hess|gbw|uno|qro|nto|pdb|gzmt|mol|mol2|sdf|inp|bas|txt|cube|opt|allxyz)$", re.I)
#: note code reported when an input uses the GPU on a scheduler whose GPU directive syntax is unknown
GPU_SYNTAX_UNKNOWN_NOTE = "gpu_syntax_unknown"


def input_resources(text: str) -> tuple[int, int]:
    """``(nprocs, maxcore_mb)`` asked for by an ORCA input (ORCA's defaults: 1, 4096)."""
    clean = strip_comments(text)
    clean = clean.split("$new_job", 1)[0]
    n = 1
    m = _PAL_BLOCK.search(clean) or _PAL_KEYWORD.search(clean)
    if m:
        n = max(1, int(m.group(1)))
    mc = _MAXCORE.search(clean)
    return n, (int(mc.group(1)) if mc else ORCA_DEFAULT_MAXCORE)


def input_uses_gpu(text: str) -> bool:
    """True when an ORCA input's ``%method`` block sets ``UseGPU true`` (comments ignored)."""
    clean = strip_comments(text)
    for m in _METHOD_BLOCK.finditer(clean):
        val = False
        for um in _USEGPU_VAL.finditer(m.group(1)):
            val = um.group(1).lower() in ("true", "1")
        if val:
            return True
    return False


def gpu_directive_notes(profile: RemoteProfile, use_gpu: bool) -> list[str]:
    """Note codes about GPU directives for ``profile`` (empty when nothing needs attention)."""
    if use_gpu and profile.scheduler == "tianhe":
        return [GPU_SYNTAX_UNKNOWN_NOTE]
    return []


def file_references(inp: str | Path) -> tuple[list[Path], list[str]]:
    """Files the input reads: ``(found next to it, named but not found)``.

    Every quoted name in the input (``%moinp``, ``InHessName``, ``Hess_Filename``,
    ``NEB_End_XYZFile`` …) and the file of ``* xyzfile`` / ``* gzmtfile`` count, so new
    blocks need no new pattern.  Comments are ignored.  The second list holds names that
    look like files (``.xyz``, ``.hess``, ``.gbw`` …) but do not exist.
    """
    p = Path(inp)
    text = strip_comments(read_text(p))
    found: dict[str, Path] = {}
    missing: list[str] = []
    names = [m.group(1).strip() for m in _XYZFILE.finditer(text)]
    for line in text.splitlines():
        if _WRITES.search(line):          # a file ORCA writes (MD dumps, %base), not one it reads
            continue
        names += [m.group(1).strip() for m in _QUOTED.finditer(line)]
    for name in names:
        name = name.strip('"')
        if not name:
            continue
        cand = Path(name) if Path(name).is_absolute() else p.parent / name
        if cand.is_file():
            if cand.resolve() != p.resolve():
                found.setdefault(cand.name, cand)
        elif _FILE_EXT.search(name) and name not in missing:
            missing.append(name)
    return list(found.values()), missing


def referenced_files(inp: str | Path) -> list[Path]:
    """Existing files that the input reads (see :func:`file_references`)."""
    return file_references(inp)[0]


def safe_stem(stem: str) -> str:
    return _STEM_SAFE.sub("_", stem) or "job"


# ---------------------------------------------------------------------- job scripts
def _rpath(path: str) -> str:
    """Quote a remote path for bash, leaving a leading ``~/`` to expand."""
    path = path.strip()
    if path == "~":
        return "~"
    if path.startswith("~/"):
        return "~/" + shlex.quote(path[2:])
    return shlex.quote(path)


def _pbs_name(stem: str) -> str:
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", stem)
    if not name[:1].isalpha():
        name = "j" + name
    return name[:15]


def _directives(profile: RemoteProfile, stem: str, nprocs: int, mem_mb: int, use_gpu: bool = False) -> list[str]:
    s = profile.scheduler
    extra = [ln.rstrip() for ln in profile.extra_directives.splitlines() if ln.strip()]
    need_gpu = False
    if use_gpu:
        from orcanvas.runtime.jobscript import has_gpu_request

        need_gpu = not has_gpu_request(extra)
    lines: list[str] = []
    if family(s) == "slurm":
        lines += [f"#SBATCH --job-name={stem[:60]}", "#SBATCH --nodes=1", f"#SBATCH --ntasks={nprocs}",
                  "#SBATCH --cpus-per-task=1", f"#SBATCH --mem={mem_mb}M", f"#SBATCH --time={profile.walltime.strip()}",
                  f"#SBATCH --output={stem}.job.log",
                  # warn the script 2 min before the time limit, so it can stop ORCA and copy back
                  "#SBATCH --signal=B:TERM@120"]
        if need_gpu and s == "slurm":
            lines.append("#SBATCH --gres=gpu:1")
        if profile.queue.strip():
            lines.append(f"#SBATCH --partition={profile.queue.strip()}")
        if profile.account.strip():
            lines.append(f"#SBATCH --account={profile.account.strip()}")
    elif s in ("pbs", "torque"):
        lines.append(f"#PBS -N {_pbs_name(stem)}")
        if s == "pbs":
            gpu = ":ngpus=1" if need_gpu else ""
            lines.append(f"#PBS -l select=1:ncpus={nprocs}:mpiprocs={nprocs}:mem={mem_mb}mb{gpu}")
        else:
            gpu = ":gpus=1" if need_gpu else ""
            lines += [f"#PBS -l nodes=1:ppn={nprocs}{gpu}", f"#PBS -l mem={mem_mb}mb"]
        lines += [f"#PBS -l walltime={profile.walltime.strip()}", "#PBS -j oe", f"#PBS -o {stem}.job.log"]
        if profile.queue.strip():
            lines.append(f"#PBS -q {profile.queue.strip()}")
        if profile.account.strip():
            lines.append(f"#PBS -A {profile.account.strip()}")
    elif s == "lsf":
        lines += [f"#BSUB -J {stem[:60]}", f"#BSUB -n {nprocs}", '#BSUB -R "span[hosts=1]"',
                  f"#BSUB -W {_lsf_walltime(profile.walltime)}", f"#BSUB -o {stem}.job.log", f"#BSUB -e {stem}.job.log",
                  # TERM 2 min before the run limit, so the script can stop ORCA and copy back
                  "#BSUB -wa TERM", "#BSUB -wt 2"]
        if need_gpu:
            lines.append('#BSUB -gpu "num=1"')
        if profile.queue.strip():
            lines.append(f"#BSUB -q {profile.queue.strip()}")
        if profile.account.strip():
            lines.append(f"#BSUB -P {profile.account.strip()}")
    lines += extra
    return lines


def _lsf_walltime(walltime: str) -> str:
    """Slurm-style ``[D-]HH[:MM[:SS]]`` as LSF's ``hours:minutes`` (seconds rounded up)."""
    w = walltime.strip()
    days = 0
    if "-" in w:
        d, w = w.split("-", 1)
        days = int(d or 0)
    parts = [int(x or 0) for x in w.split(":")] if w else [0]
    while len(parts) < 3:
        parts.append(0)
    h, m, sec = parts[:3]
    total = days * 1440 + h * 60 + m + (1 if sec else 0)
    return f"{total // 60}:{total % 60:02d}"


def marker_name(stem: str) -> str:
    """The file the job script writes last: its exit code (all results are in place by then)."""
    return f"{stem}.orcanvas_exit"


def job_script(profile: RemoteProfile, inp_name: str, nprocs: int = 1, maxcore_mb: int = ORCA_DEFAULT_MAXCORE,
               uploads: Sequence[str] = (), chain: Sequence[str] = (), use_gpu: bool = False) -> str:
    """The bash script that runs ``inp_name`` (then each of ``chain``) on the remote side.

    * Memory asked of the scheduler is ``nprocs × maxcore × 1.25`` (ORCA's %maxcore is a
      per-process target it can exceed).
    * ORCA runs in the background and the script ``wait``\\ s for it, so a SIGTERM sent to the
      script only (``scancel --batch``, some PBS set-ups, Slurm's ``--signal`` warning) is
      handled at once: ORCA is stopped, results are copied back from the scratch folder, the
      end marker is written.  A SIGKILL cannot be handled: the scratch folder then stays on
      the node (its path is in ``<stem>.job.log``).
    * ``chain`` inputs (the follow-up single point ``<stem>_sp.inp``) run only if the input
      before ended normally *and* its optimisation converged: ORCA 6.1 prints TERMINATED
      NORMALLY also after an optimisation that ran out of cycles.
    * The marker ``<stem>.orcanvas_exit`` holds the exit code and is written last.
    * With a job script template (:attr:`RemoteProfile.job_template`) the template's directives
      and environment lines are used instead (see :func:`template_job_script`).
    """
    if profile.job_template.strip():
        return template_job_script(profile, inp_name, nprocs, maxcore_mb, uploads, chain, use_gpu=use_gpu).text
    stem = PurePosixPath(inp_name).stem
    mem_mb = int(max(1, nprocs) * max(1, maxcore_mb) * 1.25 + 0.5)
    pre, post = _run_block(profile, inp_name, chain, uploads, f"ORCA={shlex.quote(profile.orca_path.strip())}")
    env = [ln.rstrip() for ln in profile.env_setup.splitlines() if ln.strip()]
    out = ["#!/bin/bash -l", *_directives(profile, stem, nprocs, mem_mb, use_gpu=use_gpu), "", "# written by Orcanvas",
           *pre, *env, *post]
    return "\n".join(out) + "\n"


def template_job_script(profile: RemoteProfile, inp_name: str, nprocs: int = 1,
                        maxcore_mb: int = ORCA_DEFAULT_MAXCORE, uploads: Sequence[str] = (),
                        chain: Sequence[str] = (), use_gpu: bool = False):
    """The job script made from the user's own template: its directives (job name, core
    count and optional GPU set), its environment lines as written, Orcanvas's run block in place
    of its ORCA call.  Returns :class:`orcanvas.runtime.jobscript.AdaptedJobScript` (text, diff, notes)."""
    from orcanvas.runtime.jobscript import adapt_job_script, parse_job_script

    parsed = parse_job_script(profile.job_template)
    stem = PurePosixPath(inp_name).stem
    mem_mb = int(max(1, nprocs) * max(1, maxcore_mb) * 1.25 + 0.5)
    orca = parsed.orca_binary if parsed.orca_binary.startswith(("/", "$")) else profile.orca_path.strip()
    if any(c in orca for c in '"`\n;&|'):
        orca = profile.orca_path.strip()
    orca_line = f'ORCA="{orca}"' if "$" in orca else f"ORCA={shlex.quote(orca)}"
    pre, post = _run_block(profile, inp_name, chain, uploads, orca_line, scheduler=parsed.orcanvas_scheduler)
    gpu_sched = "tianhe" if (profile.scheduler == "tianhe" and parsed.scheduler == "slurm") else None
    res = adapt_job_script(parsed, job_name=stem[:60], nprocs=nprocs, mem_mb=mem_mb, pre_lines=pre, post_lines=post,
                           use_gpu=use_gpu, scheduler=gpu_sched)
    if orca != profile.orca_path.strip():
        res.notes.append(f"orca_from_template:{orca}")
    if parsed.orcanvas_scheduler and parsed.orcanvas_scheduler != profile.scheduler:
        res.please_check.append(f"scheduler_differs:{parsed.orcanvas_scheduler}/{profile.scheduler}")
    return res


def template_orca_path(template: str) -> str:
    """The ORCA program a job script template calls ('' if none)."""
    from orcanvas.runtime.jobscript import parse_job_script

    return parse_job_script(template).orca_binary if template.strip() else ""


def _run_block(profile: RemoteProfile, inp_name: str, chain: Sequence[str], uploads: Sequence[str],
               orca_line: str, scheduler: str | None = None) -> tuple[list[str], list[str]]:
    """Orcanvas's part of a job script: ``pre`` (submit folder, end marker, traps) goes before
    the environment lines, ``post`` (ORCA, scratch, the runs, exit) after them."""
    stem = PurePosixPath(inp_name).stem
    sched = scheduler or profile.scheduler
    pre: list[str] = []
    if family(sched) == "slurm":
        pre.append('cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")}" || exit 1')
    elif family(sched) == "pbs":
        pre.append('cd "${PBS_O_WORKDIR:-$(dirname "$0")}" || exit 1')
    elif sched == "lsf":
        # bsub reads the script from standard input: $0 is LSF's spooled copy
        pre.append('cd "${LS_SUBCWD:-$(dirname "$0")}" || exit 1')
    else:
        pre.append('cd "$(dirname "$0")" || exit 1')
    mark = shlex.quote(marker_name(stem))
    pre += ['JOBDIR="$(pwd)"', f'MARK="$JOBDIR"/{mark}', 'rm -f "$MARK"']
    if profile.scheduler == "direct":
        pre.append('echo $$ > "$JOBDIR"/.orcanvas.pid')
    pre += ["rc=1", "opid=", "WORK="]
    scratch = profile.scratch_dir.strip()
    copy_back: list[str] = []
    if scratch:
        skip = "|".join(["*.tmp", "*.tmp.*", *(shlex.quote(n) for n in [inp_name, *chain])])
        copy_back = ['  if [ -n "$WORK" ] && [ -d "$WORK" ]; then',
                     '    for f in "$WORK"/*; do',
                     '      [ -f "$f" ] || continue',
                     f'      case "$(basename "$f")" in {skip}) ;; *) cp -f "$f" "$JOBDIR"/ ;; esac',
                     "    done",
                     '    cd "$JOBDIR" && rm -rf "$WORK"',
                     "  fi"]
    pre += ["finish() {",
            '  if [ -n "$opid" ]; then kill -TERM "$opid" 2>/dev/null; wait "$opid" 2>/dev/null; fi',
            *copy_back,
            '  echo "$rc" > "$MARK"',
            "}",
            "trap finish EXIT",
            "trap 'rc=143; exit 143' TERM INT HUP"]
    post = [orca_line,
            'export PATH="$(dirname "$ORCA"):$PATH"',
            'export LD_LIBRARY_PATH="$(dirname "$ORCA")${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"']
    if scratch:
        if scratch.startswith("~/"):
            scratch = "$HOME/" + scratch[2:]
        base = scratch.rstrip("/") or "/"
        files = " ".join(shlex.quote(f) for f in dict.fromkeys([inp_name, *chain, *uploads]))
        post += [f'if mkdir -p "{base}" 2>/dev/null; then WORK="$(mktemp -d "{base}/orcanvas.XXXXXX" 2>/dev/null)"; fi',
                 f'if [ -n "$WORK" ] && cp {files} "$WORK"/; then',
                 '  cd "$WORK" && echo "orcanvas: running in $WORK on $(hostname)"',
                 "else",
                 f'  echo "orcanvas: scratch folder {base} not usable, running in $JOBDIR"',
                 '  [ -n "$WORK" ] && rm -rf "$WORK"; WORK=',
                 "fi"]
    nice = "nice -n 10 " if profile.scheduler == "direct" else ""
    post += ["run_orca() {",
             '  st="${1%.inp}"',
             f'  {nice}"$ORCA" "$1" > "$JOBDIR/$st.out" 2> "$JOBDIR/$st.err" &',
             '  opid=$!; wait "$opid"; rc=$?; opid=',
             "}",
             "converged() {",
             f'  grep -q "{TERMINATED}" "$1" && grep -q "{OPT_CONVERGED}" "$1" && ! grep -q "{OPT_NOT_CONVERGED}" "$1"',
             "}",
             f"run_orca {shlex.quote(inp_name)}"]
    prev = stem
    for nxt in chain:
        prev_out = shlex.quote(f"{prev}.out")
        post += [f'if [ $rc -eq 0 ] && converged "$JOBDIR"/{prev_out}; then',
                 f"  run_orca {shlex.quote(nxt)}",
                 "fi"]
        prev = PurePosixPath(nxt).stem
    post.append("exit $rc")
    return pre, post


# ---------------------------------------------------------------------- ssh plumbing
Runner = Callable[..., "subprocess.CompletedProcess[str]"]


def _split(cmd: str, windows: bool | None = None) -> list[str]:
    """Split a command line the user typed.  On Windows backslashes stay as they are and
    quotes around a part ("C:\\Program Files\\…\\ssh.exe") are removed."""
    if not cmd.strip():
        return []
    if windows if windows is not None else os.name == "nt":
        return [t[1:-1] if len(t) >= 2 and t[0] == t[-1] == '"' else t for t in shlex.split(cmd, posix=False)]
    return shlex.split(cmd)


def _common_opts(profile: RemoteProfile) -> list[str]:
    opts = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=30"]
    if profile.identity_file.strip():
        opts += ["-i", profile.identity_file.strip()]
    return opts


def ssh_argv(profile: RemoteProfile, remote_command: str = "bash -ls") -> list[str]:
    argv = _split(profile.ssh_command) or ["ssh"]
    argv += _common_opts(profile)
    if profile.port != 22:
        argv += ["-p", str(profile.port)]
    return argv + ["--", profile.target, remote_command]


def sftp_argv(profile: RemoteProfile) -> list[str]:
    argv = _split(profile.sftp_command) or ["sftp"]
    argv += _common_opts(profile) + ["-b", "-"]
    if profile.port != 22:
        argv += ["-P", str(profile.port)]
    return argv + ["--", profile.target]


def _kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=30)
        else:
            os.killpg(proc.pid, signal.SIGTERM)
    except (OSError, subprocess.SubprocessError):
        try:
            proc.kill()
        except OSError:
            pass


def _classify(stderr: str) -> str:
    s = stderr.lower()
    if "host key verification failed" in s or "no matching host key" in s or "host key for" in s:
        return "host_key"
    if "permission denied" in s:
        return "auth"
    if "could not resolve hostname" in s or "name or service not known" in s:
        return "resolve"
    if "connection timed out" in s or "connection refused" in s or "no route to host" in s:
        return "connect"
    return "command"


_SLURM_QUEUED = {"PENDING", "CONFIGURING", "REQUEUED", "REQUEUE_HOLD", "REQUEUE_FED", "SUSPENDED", "RESV_DEL_HOLD",
                 "RESIZING", "STAGE_OUT", "SIGNALING", "SPECIAL_EXIT"}
_SLURM_RUNNING = {"RUNNING", "COMPLETING"}
_SLURM_DONE = {"COMPLETED", "FAILED", "CANCELLED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "PREEMPTED",
               "BOOT_FAIL", "DEADLINE", "REVOKED"}
_PBS_QUEUED = {"Q", "H", "W", "T", "S", "U", "M"}
_PBS_RUNNING = {"R", "E", "B", "X"}
_PBS_DONE = {"F", "C"}
_LSF_QUEUED = {"PEND", "PSUSP", "WAIT"}
_LSF_RUNNING = {"RUN", "USUSP", "SSUSP", "PROV"}
_LSF_DONE = {"DONE", "EXIT"}


class RemoteSession:
    """Runs the SSH / sftp steps for one profile; ``runner`` is swappable for tests.

    A runner is called as ``runner(argv, timeout, cwd, input_bytes)`` and returns a
    :class:`subprocess.CompletedProcess` with ``str`` stdout/stderr.  :meth:`abort` stops
    the running step (default runner only).
    """

    def __init__(self, profile: RemoteProfile, runner: Runner | None = None, timeout: float = 120.0) -> None:
        self.profile = profile
        self.runner = runner or self._popen_runner
        self.timeout = timeout
        self._proc: subprocess.Popen | None = None
        self._aborted = False

    # ------------------------------------------------------------------ process handling
    def _popen_runner(self, argv: list[str], timeout: float | None, cwd: str | None = None,
                      input_bytes: bytes | None = None) -> subprocess.CompletedProcess[str]:
        kw: dict[str, Any] = {}
        if sys.platform == "win32":
            kw["creationflags"] = subprocess.CREATE_NO_WINDOW
        else:
            kw["start_new_session"] = True
        if self._aborted:
            raise RemoteError("aborted")
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE if input_bytes is not None else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd, **kw)
        self._proc = proc
        if self._aborted:                   # abort() came between the check above and Popen
            _kill_tree(proc)
        try:
            out, err = proc.communicate(input_bytes, timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            try:
                proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                pass
            raise
        finally:
            self._proc = None
        if self._aborted:
            raise RemoteError("aborted")
        dec = lambda b: (b or b"").decode("utf-8", errors="replace")  # noqa: E731
        return subprocess.CompletedProcess(argv, proc.returncode, dec(out), dec(err))

    def abort(self) -> None:
        """Stop the step that is running (called from another thread)."""
        self._aborted = True
        proc = self._proc
        if proc is not None:
            _kill_tree(proc)

    def _run(self, argv: list[str], timeout: float | None = None, cwd: str | Path | None = None,
             input_text: str | None = None) -> str:
        data = None if input_text is None else input_text.replace("\r\n", "\n").encode("utf-8")
        try:
            cp = self.runner(argv, timeout if timeout is not None else self.timeout,
                             None if cwd is None else str(cwd), data)
        except FileNotFoundError as exc:
            raise RemoteError("no_ssh", str(exc)) from exc
        except subprocess.TimeoutExpired as exc:
            raise RemoteError("timeout", " ".join(argv[:1])) from exc
        if cp.returncode != 0:
            err = (cp.stderr or "").strip() or (cp.stdout or "").strip()
            code = _classify(err) if cp.returncode == 255 else "command"
            raise RemoteError(code, err[-800:])
        return cp.stdout or ""

    def run(self, script: str, timeout: float | None = None) -> str:
        """Run a bash script on the server in a login shell; returns its standard output."""
        return self._run(ssh_argv(self.profile), timeout, input_text=script)

    def _sftp(self, commands: Sequence[str], cwd: str | Path, timeout: float | None) -> None:
        self._run(sftp_argv(self.profile), timeout, cwd=cwd, input_text="\n".join(commands) + "\n")

    def upload(self, local_dir: str | Path, names: Sequence[str], remote_dir: str) -> None:
        """Copy ``names`` (plain file names inside ``local_dir``) into ``remote_dir``, one connection.

        sftp runs inside ``local_dir`` with bare names, so Windows paths never reach it.
        """
        if names:
            for n in names:
                if not _SAFE_NAME.match(n):
                    raise RemoteError("bad_name", n)
            self._sftp([f'put "{n}" "{remote_dir}/{n}"' for n in names], local_dir, None)

    def download(self, remote_files: Sequence[str], local_dir: str | Path) -> None:
        """Copy remote files (absolute paths) into ``local_dir`` with one connection."""
        if remote_files:
            cmds = []
            for f in remote_files:
                name = PurePosixPath(f).name
                if not _SAFE_NAME.match(name) or '"' in f:
                    raise RemoteError("bad_name", name)
                cmds.append(f'get "{f}" "{name}"')
            self._sftp(cmds, local_dir, None)

    # ------------------------------------------------------------------ high-level steps
    def test(self) -> dict[str, str]:
        """Log in and report what is there: login, orca, scheduler, mpi, dir (ok/missing),
        plus ``orca_version`` when ``<orca_path> --version`` prints a Program Version banner."""
        p = self.profile
        sched = _SUBMIT_CMD[p.scheduler]
        orca_q = shlex.quote(p.orca_path.strip() or "/nonexistent")
        lines = ['echo "@@login=ok"']
        lines += [ln.rstrip() for ln in p.env_setup.splitlines() if ln.strip()]
        lines += [
            f'if test -x {orca_q}; then '
            'echo "@@orca=ok"; '
            '_td=$(mktemp -d 2>/dev/null); '
            'echo "@@orca_ver_begin"; '
            f'(cd "${{_td:-/tmp}}" && '
            f'if command -v timeout >/dev/null 2>&1; then timeout 15 {orca_q} --version </dev/null 2>&1; '
            f'else {orca_q} --version </dev/null 2>&1; fi) || true; '
            'echo "@@orca_ver_end"; '
            '[ -n "$_td" ] && rm -rf "$_td"; '
            'else echo "@@orca=missing"; fi',
            f'command -v {sched} >/dev/null 2>&1 && echo "@@scheduler=ok" || echo "@@scheduler=missing"',
            'command -v mpirun >/dev/null 2>&1 && echo "@@mpi=ok" || echo "@@mpi=missing"',
            f'mkdir -p {_rpath(p.remote_dir)} 2>/dev/null && test -w {_rpath(p.remote_dir)} '
            '&& echo "@@dir=ok" || echo "@@dir=missing"',
        ]
        out = self.run("\n".join(lines) + "\n", 60)
        res = {"login": "missing", "orca": "missing", "scheduler": "missing", "mpi": "missing", "dir": "missing"}
        in_ver = False
        ver_lines: list[str] = []
        for line in out.splitlines():
            stripped = line.strip()
            if stripped == "@@orca_ver_begin":
                in_ver = True
                continue
            if stripped == "@@orca_ver_end":
                in_ver = False
                continue
            if in_ver:
                ver_lines.append(line)
                continue
            m = re.match(r"^@@(\w+)=(\w+)\s*$", stripped)
            if m and m.group(1) in res:
                res[m.group(1)] = m.group(2)
        ver_text = "\n".join(ver_lines) if ver_lines else (out if res["orca"] == "ok" else "")
        vm = _PROGRAM_VERSION.search(ver_text)
        if vm:
            res["orca_version"] = vm.group(1)
        return res

    def plan(self, inp: str | Path) -> tuple[list[Path], list[Path], list[str]]:
        """``(follow-up inputs, files to upload, referenced files not found)`` for ``inp``."""
        from orcanvas.runtime.jobs import followup_of

        inp = Path(inp)
        fu = followup_of(inp)
        chain = [fu] if fu is not None else []
        found, missing = file_references(inp)
        uploads = [u for u in found if u not in chain]
        return chain, uploads, missing

    def submit(self, inp: str | Path, script_text: str | None = None, *,
               extra_files: Sequence[str | Path] = ()) -> RemoteJob:
        """Make a job folder, upload the input and the files it reads, and submit it."""
        p = self.profile
        bad = p.problems()
        if bad:
            raise RemoteError("profile", ",".join(bad))
        inp = Path(inp)
        if not inp.parent.is_dir() or not inp.is_file():
            raise RemoteError("no_local", str(inp))
        if encoding_of(inp) != "utf-8":
            raise RemoteError("input_encoding", inp.name)
        text = read_text(inp)
        stem = inp.stem
        if _STEM_SAFE.search(stem) or stem.startswith("-"):
            raise RemoteError("bad_name", inp.name)
        chain, uploads, _missing = self.plan(inp)
        uploads = list(dict.fromkeys([*uploads, *map(Path, extra_files)]))
        for f in uploads:
            if not _SAFE_NAME.match(f.name):
                raise RemoteError("bad_name", f.name)
        folder = f"{stem}_{time.strftime('%Y%m%d-%H%M%S')}"
        out = self.run("\n".join([
            f"mkdir -p {_rpath(p.remote_dir)} && cd {_rpath(p.remote_dir)} || exit 3",
            f"d={shlex.quote(folder)}; i=1",
            'while ! mkdir "$d" 2>/dev/null; do i=$((i+1)); d=' + shlex.quote(folder) + '"-$i"; '
            '[ $i -gt 50 ] && exit 4; done',
            'cd "$d" && echo "@@DIR=$(pwd)"']) + "\n")
        m = re.search(r"^@@DIR=(.+)$", out, re.M)
        remote = m.group(1).strip() if m else ""
        if not remote.startswith("/") or not _SAFE_REMOTE.match(remote):
            raise RemoteError("bad_remote_dir", remote or out.strip()[-200:])
        nprocs, maxcore = input_resources(text)
        use_gpu = input_uses_gpu(text)
        script = script_text if script_text is not None else job_script(
            p, f"{stem}.inp", nprocs, maxcore, [u.name for u in uploads], [c.name for c in chain], use_gpu=use_gpu)
        with tempfile.TemporaryDirectory(prefix="orcanvas_ssh_") as tmp:
            (Path(tmp) / "job.sh").write_bytes(script.replace("\r\n", "\n").encode("utf-8"))
            self.upload(tmp, ["job.sh"], remote)
        groups: dict[Path, list[str]] = {}
        for f in [inp, *chain, *uploads]:
            names = groups.setdefault(f.parent, [])
            if f.name not in names and f.name != "job.sh":
                names.append(f.name)
        for folder_path, names in groups.items():
            self.upload(folder_path, names, remote)
        rq = shlex.quote(remote)
        if family(p.scheduler) == "slurm":
            out = self.run(f"cd {rq} && {_SLURM_CMDS[p.scheduler][0]} job.sh\n")
            m = re.search(r"Submitted batch job (\d+)", out)
        elif p.scheduler == "lsf":
            out = self.run(f"cd {rq} && bsub < job.sh\n")
            m = re.search(r"Job <(\d+)> is submitted", out)
        elif p.scheduler in ("pbs", "torque"):
            out = self.run(f'cd {rq} && echo "@@ID=$(qsub job.sh)"\n')
            m = re.search(r"^@@ID=\s*(\d+(?:\.[\w.-]+)?)\s*$", out, re.M)
        else:
            log = shlex.quote(f"{stem}.job.log")
            out = self.run(f"(cd {rq} && exec env ORCANVAS_JOBDIR={rq} setsid nohup bash job.sh > {log} 2>&1 "
                           "< /dev/null) > /dev/null 2>&1 < /dev/null &\n"
                           'echo "@@PID=$!"\n')
            m = re.search(r"^@@PID=(\d+)\s*$", out, re.M)
        if not m:
            raise RemoteError("no_job_id", out.strip()[-400:])
        return RemoteJob(profile=p.name, profile_id=p.id, local_input=str(inp), remote_dir=remote,
                         job_id=m.group(1), scheduler=p.scheduler, inputs=[inp.name, *(c.name for c in chain)],
                         uploads=[u.name for u in uploads])

    # ------------------------------------------------------------------ state
    @staticmethod
    def _direct_pid_script(rq: str) -> str:
        """Shell lines that set ``p`` to the job script's PID if it is still that job."""
        return (f'p=$(cat {rq}/.orcanvas.pid 2>/dev/null); alive=0; '
                'if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then '
                f'if [ -r /proc/$p/environ ]; then tr "\\0" "\\n" < /proc/$p/environ | grep -qxF "ORCANVAS_JOBDIR="{rq} '
                '&& alive=1; else alive=1; fi; fi')

    def _status_script(self, i: int, j: RemoteJob) -> str:
        rq, jid = shlex.quote(j.remote_dir), shlex.quote(j.job_id)
        lines = [f"echo '@@{i}'"]
        if family(j.scheduler) == "slurm":
            _sub, sq, sa, _c = _SLURM_CMDS.get(j.scheduler, _SLURM_CMDS["slurm"])
            lines += [f"s=$({sq} -h -j {jid} -o %T 2>&1); echo \"QRC=$?\"; echo \"Q=$(echo \"$s\" | head -n 1)\"",
                      'case "$s" in *"Invalid job id"*) echo "GONE=1";; esac',
                      f'command -v {sa} >/dev/null 2>&1 && echo "A=$({sa} -n -X -P -j {jid} -o State 2>/dev/null '
                      '| head -n 1)"']
        elif j.scheduler == "lsf":
            # -a: finished jobs too (kept for CLEAN_PERIOD, an hour by default)
            lines += [f's=$(bjobs -noheader -a -o "stat exit_code" {jid} 2>&1); echo "QRC=$?"',
                      'set -- $(echo "$s" | head -n 1); echo "Q=$1"; echo "X=$2"',
                      'case "$s" in *"is not found"*) echo "GONE=1";; esac']
        elif j.scheduler in ("pbs", "torque"):
            # PBS Pro / OpenPBS keep finished jobs for "qstat -x"; on Torque -x means XML output
            qcmd = f"qstat -x -f {jid}" if j.scheduler == "pbs" else f"qstat -f {jid}"
            lines += [f"s=$({qcmd} 2>&1); echo \"QRC=$?\"",
                      'echo "Q=$(echo "$s" | sed -n "s/^ *job_state = //p" | head -n 1)"',
                      'echo "X=$(echo "$s" | sed -n "s/^ *[Ee]xit_status = //p" | head -n 1)"',
                      'case "$s" in *"Unknown Job"*|*"has finished"*|*"not found"*) echo "GONE=1";; esac']
        else:
            lines += [self._direct_pid_script(rq),
                      'echo "QRC=0"; if [ "$alive" = 1 ]; then echo "Q=RUNNING"; else echo "Q="; echo "GONE=1"; fi']
        lines.append(f'[ -f {rq}/{shlex.quote(marker_name(j.stem))} ] && echo "M=$(head -c 20 '
                     f'{rq}/{shlex.quote(marker_name(j.stem))})"')
        for k, st in enumerate(j.stems):
            o = f"{rq}/{shlex.quote(st + '.out')}"
            lines.append(f'if grep -q "{TERMINATED}" {o} 2>/dev/null; then echo "O{k}=2"; '
                         f'elif [ -f {o} ]; then echo "O{k}=1"; else echo "O{k}=0"; fi')
            if k == 0 and len(j.stems) > 1:
                lines.append(f'grep -q "{OPT_NOT_CONVERGED}" {o} 2>/dev/null && echo "NC=1"')
        return "\n".join(lines)

    def refresh(self, jobs: Sequence[RemoteJob]) -> None:
        """Update unfinished jobs from one SSH call; jobs keep their state if the query fails."""
        todo = [j for j in jobs if not j.final]
        if not todo:
            return
        out = self.run("\n".join(self._status_script(i, j) for i, j in enumerate(todo)) + "\n", 90)
        for i, block in _blocks(out).items():
            if i < len(todo):
                _apply_status(todo[i], block)

    def list_dir(self, path: str = "") -> tuple[str, list[tuple[str, bool, int, float]]]:
        """A remote folder for browsing: ``(absolute path, [(name, is_dir, bytes, mtime)])``.

        ``path`` empty means the server's job folder; ``~`` and ``~/...`` are the home folder.
        Folders first, then files, each sorted by name; hidden entries are left out.
        """
        path = path.strip() or self.profile.remote_dir.strip() or "~"
        if "\n" in path or "\0" in path:
            raise RemoteError("bad_remote_dir", path)
        if path == "~" or path.startswith("~/"):
            target = '"$HOME"' + (shlex.quote(path[1:]) if len(path) > 1 else "")
        else:
            target = shlex.quote(path)
        out = self.run(f"cd {target} 2>/dev/null || {{ echo '@@NODIR'; exit 0; }}\n"
                       'echo "@@PWD=$(pwd)"\n'
                       "for f in * ; do [ -e \"$f\" ] || continue; "
                       'if [ -d "$f" ]; then t=d; s=0; else t=f; s=$(wc -c < "$f" 2>/dev/null | tr -d " "); fi; '
                       'm=$(stat -c %Y "$f" 2>/dev/null || echo 0); '
                       'printf "@@E\t%s\t%s\t%s\t%s\n" "$t" "${s:-0}" "$m" "$f"; done\n', 60)
        if "@@NODIR" in out:
            raise RemoteError("no_remote_dir", path)
        m = re.search(r"^@@PWD=(.+)$", out, re.M)
        where = m.group(1).strip() if m else path
        dirs, files = [], []
        for line in out.splitlines():
            if not line.startswith("@@E\t"):
                continue
            parts = line.split("\t", 4)
            if len(parts) != 5:
                continue
            _, kind, size, mtime, name = parts
            try:
                entry = (name, kind == "d", int(size or 0), float(mtime or 0))
            except ValueError:
                continue
            (dirs if kind == "d" else files).append(entry)
        return where, sorted(dirs) + sorted(files)

    def fetch_files(self, remote_dir: str, names: Sequence[str], local_dir: str | Path) -> list[Path]:
        """Download ``names`` from ``remote_dir`` into ``local_dir``: into a temporary folder first,
        then moved in, so a broken transfer leaves no half files behind.  Returns the new paths."""
        local_dir = Path(local_dir)
        local_dir.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=".orcanvas_get_", dir=local_dir))
        try:
            self.download([f"{remote_dir.rstrip('/')}/{n}" for n in names], tmp)
            out = []
            for n in names:
                src = tmp / n
                if src.is_file():
                    dst = local_dir / n
                    os.replace(src, dst)
                    out.append(dst)
            return out
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def listing(self, job: RemoteJob) -> list[tuple[str, int]]:
        """``(name, bytes)`` of the plain files in the job folder."""
        out = self.run(f"cd {shlex.quote(job.remote_dir)} || exit 2\n"
                       'for f in *; do [ -f "$f" ] && printf "@@%s\\t%s\\n" "$(wc -c < "$f" | tr -d " ")" "$f"; '
                       "done\n", 60)
        res = []
        for line in out.splitlines():
            if line.startswith("@@") and "\t" in line:
                size, _, name = line[2:].partition("\t")
                try:
                    res.append((name, int(size)))
                except ValueError:
                    continue
        return res

    def fetch_plan(self, job: RemoteJob, dest: str | Path | None = None) -> list[tuple[str, int]]:
        """The files :meth:`fetch` would copy, with their sizes."""
        dest = Path(dest) if dest is not None else Path(job.local_input).parent
        keep = {Path(job.local_input).name, "job.sh", *job.inputs, *job.uploads}
        res = []
        for name, size in self.listing(job):
            if name in keep or name.startswith(".") or _SKIP_FETCH.search(name) or not _SAFE_NAME.match(name):
                continue
            if (dest / name).exists() and not any(name.startswith(st) for st in job.stems):
                continue                    # never overwrite a local file that is not this job's output
            res.append((name, size))
        return res

    def fetch(self, job: RemoteJob, local_dir: str | Path | None = None,
              backup: Callable[[Path], None] | None = None, *, max_file_bytes: int | None = None,
              names: Sequence[str] | None = None) -> list[Path]:
        """Copy the job's results next to the local input; returns the local paths written.

        Files go into a temporary folder first and are moved into place only when all of
        them arrived, so a failed transfer leaves the local files as they were.  ``backup``
        is called with each local ``.out`` just before it is replaced.  Files above
        ``max_file_bytes`` stay on the server (listed in :attr:`RemoteJob.skipped`).  Only a
        fetch after the job ended sets :attr:`RemoteJob.fetched`.
        """
        dest = Path(local_dir) if local_dir is not None else Path(job.local_input).parent
        if not dest.is_dir():
            raise RemoteError("no_local", str(dest))
        plan = self.fetch_plan(job, dest)
        if names is not None:
            plan = [(n, s) for n, s in plan if n in set(names)]
        take = [n for n, s in plan if max_file_bytes is None or s <= max_file_bytes]
        skipped = [n for n, s in plan if n not in take]
        lock = dest / f".{job.stem}.orcanvas_fetch.lock"
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
        except FileExistsError:
            if time.time() - lock.stat().st_mtime < 3 * 3600:
                raise RemoteError("fetch_busy", lock.name) from None
            lock.touch()
        tmp = Path(tempfile.mkdtemp(prefix=f".{job.stem}.fetch_", dir=dest))
        try:
            self.download([f"{job.remote_dir}/{n}" for n in take], tmp)
            written = []
            for n in take:
                target = dest / n
                if backup is not None and n.endswith(".out") and target.exists():
                    backup(target)
                os.replace(tmp / n, target)
                written.append(target)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            lock.unlink(missing_ok=True)
        if job.final:
            job.fetched = True
            job.skipped = skipped
        return written

    def cancel(self, job: RemoteJob) -> None:
        """Ask the scheduler to stop the job; the next refresh records the outcome."""
        jid = shlex.quote(job.job_id)
        if family(job.scheduler) == "slurm":
            self.run(f"{_SLURM_CMDS.get(job.scheduler, _SLURM_CMDS['slurm'])[3]} {jid}\n")
        elif job.scheduler == "lsf":
            self.run(f"bkill {jid}\n")
        elif job.scheduler in ("pbs", "torque"):
            self.run(f"qdel {jid}\n")
        else:
            rq = shlex.quote(job.remote_dir)
            self.run(self._direct_pid_script(rq) + '\nif [ "$alive" = 1 ]; then kill -TERM -- "-$p" 2>/dev/null '
                     '|| kill -TERM "$p"; fi\n')
        job.cancel_requested = True

    def output_tail(self, job: RemoteJob, lines: int = 60) -> str:
        """The last lines of the newest output of the job (the follow-up's once it started)."""
        rq = shlex.quote(job.remote_dir)
        names = " ".join(shlex.quote(st + ".out") for st in reversed(job.stems))
        out = self.run(f"cd {rq} || exit 2\nfor f in {names}; do if [ -f \"$f\" ]; then echo \"@@FILE=$f\"; "
                       f"tail -n {int(lines)} \"$f\"; break; fi; done\n", 60)
        m = re.search(r"^@@FILE=.*$", out, re.M)
        return out[m.end() + 1:] if m else ""


def _blocks(out: str) -> dict[int, dict[str, str]]:
    res: dict[int, dict[str, str]] = {}
    cur: dict[str, str] | None = None
    for line in out.splitlines():
        line = line.strip()
        m = re.fullmatch(r"@@(\d+)", line)
        if m:
            cur = res.setdefault(int(m.group(1)), {})
            continue
        if cur is not None and "=" in line:
            k, _, v = line.partition("=")
            if re.fullmatch(r"[A-Z]+\d*", k):
                cur[k] = v.strip()
    return res


def _final_state(job: RemoteJob, block: Mapping[str, str], sched: str) -> tuple[str, str]:
    outs = [int(block.get(f"O{k}", "0") or 0) for k in range(len(job.stems))]
    rc = block.get("M")
    if outs and all(o == 2 for o in outs):
        return "finished", ""
    if sched.startswith("CANCELLED") or (job.cancel_requested and (rc in (None, "", "130", "143") or sched)):
        return "cancelled", sched
    if len(outs) > 1 and outs[0] == 2 and outs[1] == 0:
        return "failed", "not_converged" if block.get("NC") == "1" else "followup_not_run"
    if sched:
        return "failed", sched
    if rc not in (None, "", "0"):
        return "failed", f"exit {rc}"
    return "failed", "no_output" if not any(outs) else ""


def _apply_status(job: RemoteJob, block: Mapping[str, str]) -> None:
    """Decide a job's state from what the server reported (see the module docstring)."""
    q = block.get("Q", "").strip().upper()
    acct = block.get("A", "").strip().upper().split(" ")[0] if block.get("A") else ""
    qrc = block.get("QRC", "0").strip() or "0"
    if "M" in block:                                    # the script ran to its end
        sched = acct if acct in _SLURM_DONE else (q if q in _SLURM_DONE else "")
        job.state, job.detail = _final_state(job, block, sched)
        job.gone_count = 0
        return
    if family(job.scheduler) == "slurm":
        if q in _SLURM_QUEUED:
            job.state, job.detail, job.gone_count = "queued", q, 0
            return
        if q in _SLURM_RUNNING:
            job.state, job.detail, job.gone_count = "running", q, 0
            return
        done = acct if acct in _SLURM_DONE else (q if q in _SLURM_DONE else "")
        if done:
            job.state, job.detail = _final_state(job, block, done)
            return
        gone = block.get("GONE") == "1" or (qrc == "0" and not q)
    elif job.scheduler in ("pbs", "torque"):
        if q in _PBS_QUEUED:
            job.state, job.detail, job.gone_count = "queued", q, 0
            return
        if q in _PBS_RUNNING:
            job.state, job.detail, job.gone_count = "running", q, 0
            return
        if q in _PBS_DONE:
            x = block.get("X", "")
            job.state, job.detail = _final_state(job, block, f"exit {x}" if x not in ("", "0") else "")
            return
        gone = block.get("GONE") == "1"
    elif job.scheduler == "lsf":
        if q in _LSF_QUEUED:
            job.state, job.detail, job.gone_count = "queued", q, 0
            return
        if q in _LSF_RUNNING:
            job.state, job.detail, job.gone_count = "running", q, 0
            return
        if q in _LSF_DONE:
            x = block.get("X", "").strip()
            job.state, job.detail = _final_state(job, block, f"exit {x}" if q == "EXIT" and x not in ("", "-", "0")
                                                 else ("EXIT" if q == "EXIT" else ""))
            return
        gone = block.get("GONE") == "1"
    else:
        if q == "RUNNING":
            job.state, job.detail, job.gone_count = "running", "", 0
            return
        gone = block.get("GONE") == "1"
    if gone:
        job.gone_count += 1
        if job.cancel_requested or job.gone_count >= GONE_LIMIT:
            job.state, job.detail = _final_state(job, block, "")
            if job.detail in ("", "no_output") and not job.cancel_requested:
                job.detail = "gone"
        else:
            job.detail = f"not_in_queue {job.gone_count}/{GONE_LIMIT}"
        return
    # the query itself failed (scheduler busy, timeout): keep the state, say why
    job.detail = "query_failed " + q[:80] if q else "query_failed"


# ---------------------------------------------------------------------- persistence
def load_jobs(path: str | Path) -> list[RemoteJob]:
    """Read the job list; bad entries are skipped, an unreadable file is kept as ``.bak``."""
    p = Path(path)
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        raw = data.get("jobs", []) if isinstance(data, dict) else []
    except ValueError:
        try:
            shutil.copy2(p, p.with_name(p.name + ".bak"))
        except OSError:
            pass
        return []
    except OSError:
        return []
    out = []
    for d in raw:
        if isinstance(d, dict):
            try:
                out.append(RemoteJob.from_dict(d))
            except TypeError:
                continue
    return out


def _rank(j: RemoteJob) -> int:
    return (2 if j.fetched else 0) + (1 if j.final else 0)


def merge_jobs(mine: Sequence[RemoteJob], theirs: Sequence[RemoteJob],
               removed: Iterable[tuple[str, str, str]] = ()) -> list[RemoteJob]:
    """Combine this window's list with what another Orcanvas saved meanwhile.

    Jobs only on disk are kept (unless removed here); for a job in both, the copy that got
    further (fetched > finished > other) wins, otherwise this window's.
    """
    gone = set(removed)
    by_key = {j.key: j for j in mine}
    res = list(mine)
    for t in theirs:
        k = t.key
        if k in gone:
            continue
        if k not in by_key:
            res.append(t)
        elif _rank(t) > _rank(by_key[k]):
            res[res.index(by_key[k])] = t
    res.sort(key=lambda j: -j.submitted)
    return res


def save_jobs(path: str | Path, jobs: Sequence[RemoteJob], *, merge: bool = False,
              removed: Iterable[tuple[str, str, str]] = ()) -> list[RemoteJob]:
    """Write the list atomically; with ``merge`` the file's current content is merged in
    first (see :func:`merge_jobs`).  Returns what was written."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    final = merge_jobs(jobs, load_jobs(p), removed) if merge else list(jobs)
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"version": 2, "jobs": [j.to_dict() for j in final]}, indent=2,
                              ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return final
