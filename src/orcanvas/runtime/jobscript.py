"""Recognise a user's own ORCA submission script and adapt it to an Orcanvas job.

The user keeps a script that works on their cluster (partition, account, ``module load``,
MPI settings …).  Orcanvas reads it and writes the job script from it, changing only what it
must: the job name, the core count (to match the input's ``%pal``) and the block that calls
ORCA, which becomes Orcanvas's own (end marker, scratch copy-back, follow-up input).  Every
other line stays as it is, inline comments included; lines it does not recognise are kept
and listed for the user to check.  After the approach of FlowGMX's ``jobscript.py``.

Pure Python, no Qt.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import difflib
import re
from typing import Sequence

#: directive prefix of each scheduler
_PREFIX = {"slurm": "#SBATCH", "tianhe": "#SBATCH", "pbs": "#PBS", "lsf": "#BSUB", "dsub": "#DSUB", "jsub": "#JSUB"}
_DIRECTIVE = re.compile(r"^\s*#(SBATCH|YH|PBS|BSUB|DSUB|JSUB)\b")
_INLINE_COMMENT = re.compile(r"(\s+#.*)$")
_ENV_START = re.compile(r"^\s*(export\b|module\b|source\b|\.\s|ulimit\b|conda\b|ml\b|set\b|unset\b)")
_PROGRAM = (
    re.compile(r"(^|[\s/\"'])orca(\"|')?(\s|$)"),
    re.compile(r"\b(gmx|gmx_mpi|gmx_d|gmx_mpi_d)\b.*\bmdrun\b"),
    re.compile(r"\bcp2k\.(psmp|ssmp|popt|sopt)\b"),
    re.compile(r"(^|\s)(mpirun(\.lsf)?|mpiexec(\.hydra|\.mpich)?|srun|yhrun|aprun)\b"),
)
_CD_SUBMIT = re.compile(r"^\s*cd\s+[\"']?\$\{?(PBS_O_WORKDIR|SLURM_SUBMIT_DIR|LS_SUBCWD|JSUB_WORKDIR)\}?[\"']?\s*$")
_INP_HELPER = re.compile(r"^\s*\w+=.*\.inp\b")
_ORCA_BIN = re.compile(r"""(?:^|[\s"'])((?:[^\s"';&|]*/)?orca)(?=["']?\s|["']?$)""")
_VERSION = re.compile(r"(?:ORCA_VERSION=|orca[/._-])(\d+\.\d+(?:\.\d+)?)", re.I)
_SCRATCH = re.compile(r"\$\{?(TMPDIR|SCRATCH|SLURM_TMPDIR|LOCAL_SCRATCH)\}?")
#: directive-body tokens that already request a GPU (Slurm, PBS Pro, Torque, LSF)
_GPU_DIRECTIVE = re.compile(
    r"(?:^|\s)--gres(?:=|\s+)gpu\b"
    r"|(?:^|\s)--gpus(?:[\s=-]|$)"
    r"|\bngpus="
    r"|:gpus="
    r"|(?:^|\s)-gpu(?=\s|$)",
    re.I,
)


def has_gpu_request(lines: Sequence[str]) -> bool:
    """True when any scheduler directive in ``lines`` already asks for a GPU (comments ignored)."""
    for ln in lines:
        m = _DIRECTIVE.match(ln)
        if not m:
            continue
        body, _ = _split_comment(ln[m.end():])
        if _GPU_DIRECTIVE.search(body):
            return True
    return False


@dataclass
class ParsedJobScript:
    text: str
    had_crlf: bool
    scheduler: str                    # slurm | tianhe | pbs | lsf | dsub | jsub | generic
    shebang: str
    header_lines: list[str]
    fields: dict
    env_lines: list[str]
    compute_lines: list[str]
    trailing_lines: list[str]
    orca_binary: str = ""
    version_hint: str | None = None
    omp_threads: int | None = None
    warnings: list[str] = field(default_factory=list)
    please_check: list[str] = field(default_factory=list)

    @property
    def total_cpus(self) -> int | None:
        f = self.fields
        cpt = f.get("cpus_per_task", 1)
        if "ntasks" in f:
            return f["ntasks"] * cpt
        if "ntasks_per_node" in f:
            return f.get("nodes", 1) * f["ntasks_per_node"] * cpt
        if "ppn" in f:
            return f.get("nodes", 1) * f["ppn"]
        if "ncpus" in f:
            return f.get("select", 1) * f["ncpus"]
        if "n" in f:
            return f["n"]
        return None

    @property
    def orcanvas_scheduler(self) -> str | None:
        """The matching :data:`orcanvas.runtime.remote.SCHEDULERS` entry, if Orcanvas can drive it."""
        if self.scheduler in ("slurm", "tianhe", "lsf"):
            return self.scheduler
        if self.scheduler == "pbs":
            return "torque" if "ppn" in self.fields else "pbs"
        return None

    def summary(self) -> str:
        parts = [self.scheduler]
        if self.orca_binary:
            parts.append(self.orca_binary)
        if self.version_hint:
            parts.append(f"ORCA {self.version_hint}")
        if self.total_cpus:
            parts.append(f"{self.total_cpus} cores")
        parts.append(f"{sum(1 for ln in self.env_lines if ln.strip() and not ln.lstrip().startswith('#'))} env")
        return ", ".join(parts)


@dataclass
class AdaptedJobScript:
    text: str
    diff: str
    notes: list[str]
    warnings: list[str]
    please_check: list[str]


def _split_comment(body: str) -> tuple[str, str]:
    m = _INLINE_COMMENT.search(body)
    return (body[:m.start()], m.group(1)) if m else (body, "")


def _detect_scheduler(lines: list[str], text: str) -> str:
    has = {k: any(re.match(rf"^\s*#{k}\b", ln) for ln in lines) for k in ("SBATCH", "YH", "PBS", "BSUB", "DSUB", "JSUB")}
    yh = has["YH"] or re.search(r"\byh(run|batch)\b", text) is not None
    if has["SBATCH"]:
        return "tianhe" if yh else "slurm"
    if yh:
        return "tianhe"
    for key, name in (("PBS", "pbs"), ("BSUB", "lsf"), ("DSUB", "dsub"), ("JSUB", "jsub")):
        if has[key]:
            return name
    return "generic"


def _parse_fields(header: list[str], sched: str) -> dict:
    f: dict = {}
    pats = {
        "job_name": r"^(?:-J|--job-name)(?:=|\s+)(\S+)", "partition": r"^(?:-p|--partition)(?:=|\s+)(\S+)",
        "nodes": r"^(?:-N|--nodes)(?:=|\s+)(\d+)", "ntasks": r"^(?:-n|--ntasks)(?:=|\s+)(\d+)",
        "ntasks_per_node": r"^--ntasks-per-node(?:=|\s+)(\d+)", "cpus_per_task": r"^(?:-c|--cpus-per-task)(?:=|\s+)(\d+)",
        "walltime": r"^(?:-t|--time)(?:=|\s+)(\S+)", "mem": r"^--mem(?:=|\s+)(\S+)",
        "mem_per_cpu": r"^--mem-per-cpu(?:=|\s+)(\S+)", "account": r"^(?:-A|--account)(?:=|\s+)(\S+)",
        "qos": r"^--qos(?:=|\s+)(\S+)",
    }
    for ln in header:
        m = _DIRECTIVE.match(ln)
        if not m:
            continue
        body, _ = _split_comment(ln[m.end():].strip())
        body = body.strip()
        if sched in ("slurm", "tianhe"):
            for key, rx in pats.items():
                mm = re.match(rx, body)
                if mm:
                    v = mm.group(1)
                    f[key] = int(v) if v.isdigit() and key in ("nodes", "ntasks", "ntasks_per_node", "cpus_per_task") else v
        elif sched == "pbs":
            for key, rx in (("job_name", r"-N\s+(\S+)"), ("queue", r"-q\s+(\S+)"), ("walltime", r"walltime=([\d:]+)"),
                            ("nodes", r"nodes=(\d+)"), ("ppn", r"ppn=(\d+)"), ("select", r"select=(\d+)"),
                            ("ncpus", r"ncpus=(\d+)"), ("mpiprocs", r"mpiprocs=(\d+)"), ("mem", r"\bmem=(\w+)")):
                mm = re.search(rx, body)
                if mm:
                    v = mm.group(1)
                    f[key] = int(v) if v.isdigit() and key in ("nodes", "ppn", "select", "ncpus", "mpiprocs") else v
        elif sched == "lsf":
            for key, rx in (("job_name", r"-J\s+(\S+)"), ("queue", r"-q\s+(\S+)"), ("n", r"-n\s+(\d+)"),
                            ("walltime", r"-W\s+(\S+)")):
                mm = re.search(rx, body)
                if mm:
                    f[key] = int(mm.group(1)) if key == "n" else mm.group(1)
    return f


def _is_program_call(line: str) -> bool:
    s = line.strip()
    if not s or s.startswith("#") or _ENV_START.match(s):
        return False
    return any(rx.search(s) for rx in _PROGRAM)


def parse_job_script(text: str) -> ParsedJobScript:
    """Read a submission script: scheduler, directives, environment lines, the ORCA call."""
    had_crlf = "\r\n" in text or "\r" in text
    text = text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    lines = text.split("\n")
    shebang = lines[0] if lines and lines[0].startswith("#!") else "#!/bin/bash"
    rest = lines[1:] if lines and lines[0].startswith("#!") else lines
    sched = _detect_scheduler(rest, text)
    last_dir = max((i for i, ln in enumerate(rest) if _DIRECTIVE.match(ln)), default=-1)
    header, body = rest[:last_dir + 1], rest[last_dir + 1:]
    fields = _parse_fields(header, sched)
    calls = [i for i, ln in enumerate(body) if _is_program_call(ln)]
    last = calls[-1] if calls else len(body)
    env, compute, trailing = [], [], body[last + 1:] if calls else []
    for i, ln in enumerate(body[:last + 1] if calls else body):
        if i in calls or _CD_SUBMIT.match(ln) or (calls and _INP_HELPER.match(ln) and not _ENV_START.match(ln)):
            compute.append(ln)
        else:
            env.append(ln)
    p = ParsedJobScript(text=text, had_crlf=had_crlf, scheduler=sched, shebang=shebang, header_lines=header,
                        fields=fields, env_lines=env, compute_lines=compute, trailing_lines=trailing)
    comp = "\n".join(compute)
    m = None
    for ln in compute:
        if re.search(r"(^|[\s/\"'])orca[\"']?(\s|$)", ln):
            m = _ORCA_BIN.search(ln)
            if m:
                break
    if m:
        p.orca_binary = m.group(1)
    elif re.search(r"ORCA_VERSION|\borca\b", text):
        p.orca_binary = "$ORCA_DIR/orca"
        p.please_check.append("orca_guessed")
    vm = _VERSION.search(text)
    p.version_hint = vm.group(1) if vm else None
    om = re.search(r"^\s*(?:export\s+)?OMP_NUM_THREADS=(\d+)", "\n".join(env), re.M)
    p.omp_threads = int(om.group(1)) if om else None
    if had_crlf:
        p.warnings.append("crlf")
    if sched == "generic":
        p.please_check.append("generic")
    if sched in ("dsub", "jsub"):
        p.please_check.append(f"unsupported:{sched}")
    if any(_SCRATCH.search(ln) for ln in env) and any(re.search(r"\b(cp|rsync|mv)\b", ln) for ln in env + compute):
        p.warnings.append("own_scratch")
        p.please_check.append("own_scratch")
    for ln in env:
        s = ln.strip()
        if s and not s.startswith("#") and not _ENV_START.match(s) and not re.match(r"^\w+=", s) \
                and not s.startswith(("cd ", "echo ", "date", "hostname", "mkdir ", "umask ", "if ", "fi", "then",
                                      "else", "for ", "done", "do")):
            p.please_check.append(f"env_line:{s[:80]}")
    for ln in trailing:
        if ln.strip() and not ln.lstrip().startswith("#"):
            p.please_check.append(f"trailing:{ln.strip()[:80]}")
    if sched in ("slurm", "tianhe", "pbs", "lsf") and "walltime" not in fields:
        p.please_check.append("no_walltime")
    if comp and not p.orca_binary:
        p.please_check.append("no_orca_call")
    return p


def adapt_header(p: ParsedJobScript, *, job_name: str, nprocs: int, mem_mb: int,
                 use_gpu: bool = False, scheduler: str | None = None) -> tuple[list[str], list[str], list[str]]:
    """The template's directive lines with the job name, core count and optional GPU set; ``(lines, notes, check)``."""
    out, notes, check = [], [], []
    sched = p.scheduler
    named = cores = False
    for ln in p.header_lines:
        m = _DIRECTIVE.match(ln)
        if not m:
            out.append(ln)
            continue
        body, comment = _split_comment(ln[m.end():])
        b = body.strip()
        if sched in ("slurm", "tianhe"):
            if re.match(r"^(-J|--job-name)(=|\s+)\S+", b):
                ln = ln[:m.end()] + re.sub(r"(-J|--job-name)(=|\s+)\S+", lambda mm: f"{mm.group(1)}{mm.group(2)}{job_name}",
                                           body, count=1) + comment
                named = True
            elif re.match(r"^(-n|--ntasks)(=|\s+)\d+", b):
                ln = ln[:m.end()] + re.sub(r"(-n|--ntasks)(=|\s+)\d+", lambda mm: f"{mm.group(1)}{mm.group(2)}{nprocs}",
                                           body, count=1) + comment
                cores = True
            elif re.match(r"^--ntasks-per-node(=|\s+)\d+", b):
                if p.fields.get("nodes", 1) == 1:
                    ln = ln[:m.end()] + re.sub(r"(--ntasks-per-node)(=|\s+)\d+",
                                               lambda mm: f"{mm.group(1)}{mm.group(2)}{nprocs}", body, count=1) + comment
                    cores = True
                else:
                    check.append("multi_node")
            elif re.match(r"^(-c|--cpus-per-task)(=|\s+)\d+", b) and p.fields.get("cpus_per_task", 1) != 1:
                ln = ln[:m.end()] + re.sub(r"(-c|--cpus-per-task)(=|\s+)\d+", lambda mm: f"{mm.group(1)}{mm.group(2)}1",
                                           body, count=1) + comment
                notes.append("cpus_per_task_1")
        elif sched == "pbs":
            if re.match(r"^-N\s+\S+", b):
                from orcanvas.runtime.remote import _pbs_name

                ln = ln[:m.end()] + re.sub(r"(-N\s+)\S+", lambda mm: mm.group(1) + _pbs_name(job_name), body,
                                           count=1) + comment
                named = True
            if re.search(r"ppn=\d+|ncpus=\d+", b):
                new = re.sub(r"(ppn=)\d+", lambda mm: f"{mm.group(1)}{nprocs}", body)
                new = re.sub(r"(ncpus=)\d+", lambda mm: f"{mm.group(1)}{nprocs}", new)
                new = re.sub(r"(mpiprocs=)\d+", lambda mm: f"{mm.group(1)}{nprocs}", new)
                ln = ln[:m.end()] + new + comment
                cores = True
        elif sched == "lsf":
            if re.match(r"^-J\s+\S+", b):
                ln = ln[:m.end()] + re.sub(r"(-J\s+)\S+", lambda mm: mm.group(1) + job_name, body, count=1) + comment
                named = True
            elif re.match(r"^-n\s+\d+", b):
                ln = ln[:m.end()] + re.sub(r"(-n\s+)\d+", lambda mm: f"{mm.group(1)}{nprocs}", body, count=1) + comment
                cores = True
        out.append(ln)
    prefix = _PREFIX.get(sched)
    if prefix and not named:
        if sched == "pbs":
            from orcanvas.runtime.remote import _pbs_name

            out.insert(0, f"{prefix} -N {_pbs_name(job_name)}")
        else:
            out.insert(0, f"{prefix} -J {job_name}")
    if prefix and not cores and sched in ("slurm", "tianhe", "pbs", "lsf"):
        last = max((i for i, ln in enumerate(out) if _DIRECTIVE.match(ln)), default=len(out) - 1)
        add = {"pbs": f"{prefix} -l nodes=1:ppn={nprocs}", "lsf": f"{prefix} -n {nprocs}"}.get(
            sched, f"{prefix} --ntasks={nprocs}")
        out.insert(last + 1, add)
        notes.append("cores_added")
    if use_gpu and not has_gpu_request(out):
        gpu_sched = scheduler or sched
        if gpu_sched == "slurm":
            last = max((i for i, ln in enumerate(out) if _DIRECTIVE.match(ln)), default=len(out) - 1)
            out.insert(last + 1, f"{prefix or '#SBATCH'} --gres=gpu:1")
            notes.append("gpu_added")
        elif gpu_sched == "lsf":
            last = max((i for i, ln in enumerate(out) if _DIRECTIVE.match(ln)), default=len(out) - 1)
            out.insert(last + 1, f'{prefix or "#BSUB"} -gpu "num=1"')
            notes.append("gpu_added")
        elif gpu_sched == "pbs":
            added = False
            for i, ln in enumerate(out):
                m = _DIRECTIVE.match(ln)
                if not m:
                    continue
                body, comment = _split_comment(ln[m.end():])
                if re.search(r"\bselect=[^\s,]+", body):
                    new_body = re.sub(r"(\bselect=[^\s,]+)", r"\1:ngpus=1", body, count=1)
                    out[i] = ln[:m.end()] + new_body + comment
                    added = True
                    break
                if re.search(r"\bnodes=[^\s,]+", body):
                    new_body = re.sub(r"(\bnodes=[^\s,]+)", r"\1:gpus=1", body, count=1)
                    out[i] = ln[:m.end()] + new_body + comment
                    added = True
                    break
            if added:
                notes.append("gpu_added")
            else:
                # no select=/nodes= chunk to extend: a stand-alone GPU line is not a verified PBS syntax,
                # so leave it to the user instead of guessing
                check.append("gpu_syntax_unknown")
        elif gpu_sched in ("tianhe", "dsub", "jsub"):
            check.append("gpu_syntax_unknown")
    # memory: never changed, but compared with what ORCA will use
    f = p.fields
    if sched in ("slurm", "tianhe"):
        need_per = mem_mb / max(1, nprocs)
        if "mem_per_cpu" in f:
            if _mb(f["mem_per_cpu"]) is not None and _mb(f["mem_per_cpu"]) < need_per:
                check.append(f"mem_low:{f['mem_per_cpu']}/{int(need_per)}M")
        elif "mem" in f:
            if _mb(f["mem"]) is not None and _mb(f["mem"]) < mem_mb:
                check.append(f"mem_low:{f['mem']}/{mem_mb}M")
        else:
            check.append(f"mem_none:{mem_mb}M")
    if f.get("nodes", 1) > 1:
        check.append("multi_node")
    return out, notes, check


def _mb(value: str) -> float | None:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([KMGT]?)B?", str(value).strip(), re.I)
    if not m:
        return None
    n, unit = float(m.group(1)), (m.group(2) or "M").upper()
    return n * {"K": 1 / 1024, "M": 1, "G": 1024, "T": 1024 * 1024}[unit]


def set_omp_one(env: list[str]) -> list[str]:
    out, found = [], False
    for ln in env:
        if re.match(r"^\s*(export\s+)?OMP_NUM_THREADS=\d+", ln):
            ln = re.sub(r"(OMP_NUM_THREADS=)\d+", r"\g<1>1", ln)
            found = True
        out.append(ln)
    if not found:
        out.append("export OMP_NUM_THREADS=1")
    return out


def adapt_job_script(p: ParsedJobScript, *, job_name: str, nprocs: int, mem_mb: int,
                     pre_lines: list[str], post_lines: list[str],
                     use_gpu: bool = False, scheduler: str | None = None) -> AdaptedJobScript:
    """Template header and environment around Orcanvas's run block.

    ``pre_lines`` (change to the submit folder, end marker, traps) come before the template's
    environment lines, ``post_lines`` (ORCA path, scratch, the runs, ``exit``) after them; the
    template's lines after its last program call go just before the final ``exit``.
    """
    header, notes, check = adapt_header(p, job_name=job_name, nprocs=nprocs, mem_mb=mem_mb,
                                        use_gpu=use_gpu, scheduler=scheduler)
    env = set_omp_one(p.env_lines)
    post = list(post_lines)
    tail = [ln for ln in p.trailing_lines]
    if tail:
        k = max((i for i, ln in enumerate(post) if ln.startswith("exit ")), default=len(post))
        post[k:k] = tail
    lines = [p.shebang, *header, "", "# written by Orcanvas from your job script template", *pre_lines, *env,
             *post]
    text = "\n".join(lines).rstrip("\n") + "\n"
    diff = "".join(difflib.unified_diff((p.text + "\n").splitlines(True), text.splitlines(True),
                                        "template", "job.sh", n=2))
    return AdaptedJobScript(text=text, diff=diff, notes=notes, warnings=list(p.warnings),
                            please_check=list(dict.fromkeys([*p.please_check, *check])))
