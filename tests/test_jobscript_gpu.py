"""GPU resource requests in cluster job scripts (generated headers, imported templates, submit dialog)."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess

import pytest

from orcanvas.gui.dialogs.remote import RemoteBatchSubmitDialog, RemoteSubmitDialog, template_messages
from orcanvas.gui.i18n import TRANSLATIONS, set_language, tr
from orcanvas.runtime.jobscript import adapt_header, has_gpu_request, parse_job_script
from orcanvas.runtime.remote import (
    GPU_SYNTAX_UNKNOWN_NOTE,
    SCHEDULERS,
    RemoteProfile,
    RemoteSession,
    _directives,
    gpu_directive_notes,
    input_resources,
    input_uses_gpu,
    job_script,
    template_job_script,
)

GPU_DATA = Path(__file__).parent / "data" / "orca700" / "gpu"


def _profile(scheduler: str = "slurm", **kw) -> RemoteProfile:
    base = dict(
        name="hpc",
        host="login.example.org",
        user="me",
        orca_path="/opt/orca/orca",
        env_setup="module load orca/7.0.0",
        queue="gpu",
        walltime="12:00:00",
        scheduler=scheduler,
    )
    base.update(kw)
    return RemoteProfile(**base)


def _strip_method_lines(text: str) -> str:
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().lower().startswith("%method")) + "\n"


def _script_for_input(profile: RemoteProfile, inp_text: str, inp_name: str = "caf.inp") -> str:
    nprocs, maxcore = input_resources(inp_text)
    return job_script(profile, inp_name, nprocs, maxcore, use_gpu=input_uses_gpu(inp_text))


def _header_for_input(profile: RemoteProfile, inp_text: str, stem: str = "caf") -> list[str]:
    nprocs, maxcore = input_resources(inp_text)
    mem_mb = int(max(1, nprocs) * max(1, maxcore) * 1.25 + 0.5)
    return _directives(profile, stem, nprocs, mem_mb, use_gpu=input_uses_gpu(inp_text))


# ----------------------------------------------------------------- input_uses_gpu
@pytest.mark.parametrize("text", [
    "! PBE0 def2-SVP RI-JK\n%method UseGPU true end\n",
    "! PBE0 def2-SVP RI-JK\n%method\n  UseGPU true\nend\n",
    "! PBE0 def2-SVP RI-JK\n%METHOD\n  usegpu TRUE\nEND\n",
    "! PBE0 def2-SVP RI-JK\n%Method useGPU=True end\n",
    "! PBE0 def2-SVP RI-JK\n%method # comment # UseGPU true end\n",
    "! PBE0 def2-SVP RI-JK\n%method\n  UseGPU false\n  UseGPU true\nend\n",
])
def test_input_uses_gpu_true(text: str):
    assert input_uses_gpu(text) is True


@pytest.mark.parametrize("text", [
    "! PBE0 def2-SVP RI-JK\n%method UseGPU false end\n",
    "! PBE0 def2-SVP RI-JK\n%method\n  UseGPU false\nend\n",
    "! PBE0 def2-SVP RI-JK\n%method\n  UseGPU true\n  UseGPU false\nend\n",
    "! PBE0 def2-SVP RI-JK\n# %method UseGPU true end\n",
    "! PBE0 def2-SVP RI-JK\n%method\n  # UseGPU true\nend\n",
    "! PBE0 def2-SVP RI-JK\n%method # UseGPU true # end\n",
    "! PBE0 def2-SVP RI-JK\n%pal nprocs 4 end\n%maxcore 2000\n",
    "! PBE0 def2-SVP RI-JK\n%scf UseGPU true end\n",
])
def test_input_uses_gpu_false(text: str):
    assert input_uses_gpu(text) is False


def test_input_uses_gpu_on_reference_files():
    gpu_text = (GPU_DATA / "caf_rijk_gpu.inp").read_text(encoding="utf-8")
    cpu_text = (GPU_DATA / "caf_rijk_cpu.inp").read_text(encoding="utf-8")
    assert input_uses_gpu(gpu_text) is True
    assert input_uses_gpu(cpu_text) is False


# ----------------------------------------------------------------- generated directives & scripts
@pytest.mark.parametrize("sched, expected", [
    ("slurm", "#SBATCH --gres=gpu:1"),
    ("pbs", "#PBS -l select=1:ncpus=2:mpiprocs=2:mem=5000mb:ngpus=1"),
    ("torque", "#PBS -l nodes=1:ppn=2:gpus=1"),
    ("lsf", '#BSUB -gpu "num=1"'),
])
def test_generated_header_requests_one_gpu_for_supported_schedulers(sched: str, expected: str):
    gpu_text = (GPU_DATA / "caf_rijk_gpu.inp").read_text(encoding="utf-8")
    cpu_text = (GPU_DATA / "caf_rijk_cpu.inp").read_text(encoding="utf-8")
    no_method_text = _strip_method_lines(cpu_text)
    prof = _profile(scheduler=sched)

    gpu_header = _header_for_input(prof, gpu_text)
    assert gpu_header.count(expected) == 1
    assert gpu_directive_notes(prof, True) == []

    # Full script also contains the GPU request exactly once
    gpu_script = _script_for_input(prof, gpu_text, "caf_rijk_gpu.inp")
    assert gpu_script.count(expected) == 1

    # CPU input is byte-identical to a copy without the %method line
    cpu_header = _header_for_input(prof, cpu_text)
    baseline_header = _header_for_input(prof, no_method_text)
    assert cpu_header == baseline_header
    assert expected not in cpu_header


@pytest.mark.parametrize("sched", SCHEDULERS)
def test_cpu_input_is_byte_identical_for_every_scheduler(sched: str):
    cpu_text = (GPU_DATA / "caf_rijk_cpu.inp").read_text(encoding="utf-8")
    no_method_text = _strip_method_lines(cpu_text)
    prof = _profile(scheduler=sched)

    s_cpu = _script_for_input(prof, cpu_text, "caf_rijk_cpu.inp")
    s_no_method = _script_for_input(prof, no_method_text, "caf_rijk_cpu.inp")
    n, mc = input_resources(cpu_text)
    s_default = job_script(prof, "caf_rijk_cpu.inp", n, mc)

    assert s_cpu == s_no_method == s_default
    assert gpu_directive_notes(prof, False) == []


def test_extra_directives_already_requesting_gpu_not_duplicated():
    gpu_text = (GPU_DATA / "caf_rijk_gpu.inp").read_text(encoding="utf-8")
    prof = _profile(scheduler="slurm", extra_directives="#SBATCH --gres=gpu:a100:1")
    header = _header_for_input(prof, gpu_text)
    assert header.count("#SBATCH --gres=gpu:a100:1") == 1
    assert "#SBATCH --gres=gpu:1" not in header


def test_tianhe_adds_no_gpu_line_and_reports_note_code():
    gpu_text = (GPU_DATA / "caf_rijk_gpu.inp").read_text(encoding="utf-8")
    cpu_text = (GPU_DATA / "caf_rijk_cpu.inp").read_text(encoding="utf-8")
    prof = _profile(scheduler="tianhe")

    gpu_header = _header_for_input(prof, gpu_text)
    cpu_header = _header_for_input(prof, cpu_text)
    assert gpu_header == cpu_header
    assert not has_gpu_request(gpu_header)
    assert gpu_directive_notes(prof, True) == [GPU_SYNTAX_UNKNOWN_NOTE]
    assert gpu_directive_notes(prof, False) == []


def test_direct_adds_no_gpu_line_and_no_note():
    gpu_text = (GPU_DATA / "caf_rijk_gpu.inp").read_text(encoding="utf-8")
    cpu_text = (GPU_DATA / "caf_rijk_cpu.inp").read_text(encoding="utf-8")
    prof = _profile(scheduler="direct")

    assert _script_for_input(prof, gpu_text) == _script_for_input(prof, cpu_text)
    assert gpu_directive_notes(prof, True) == []


# ----------------------------------------------------------------- imported job script templates
SLURM_TPL = """#!/bin/bash
#SBATCH -J myjob
#SBATCH -p v100-gpu
#SBATCH -N 1
#SBATCH -n 8
#SBATCH -t 12:00:00
module load orca/7.0.0
/opt/orca/orca a.inp > a.out
"""

SLURM_TPL_WITH_GPU = """#!/bin/bash
#SBATCH -J myjob
#SBATCH -p gpu
#SBATCH -N 1
#SBATCH -n 8
#SBATCH --gres=gpu:a100:1
#SBATCH -t 12:00:00
module load orca/7.0.0
/opt/orca/orca a.inp > a.out
"""

PBS_TPL = """#!/bin/bash
#PBS -N myjob
#PBS -l select=1:ncpus=16:mpiprocs=16:mem=32gb  # resources
#PBS -l walltime=12:00:00
/opt/orca/orca a.inp > a.out
"""

TORQUE_TPL = """#!/bin/bash
#PBS -N myjob
#PBS -l nodes=1:ppn=16  # nodes
#PBS -l walltime=12:00:00
/opt/orca/orca a.inp > a.out
"""

LSF_TPL = """#!/bin/bash
#BSUB -J myjob
#BSUB -n 16
#BSUB -q gpu
#BSUB -W 12:00
/opt/orca/orca a.inp > a.out
"""

TIANHE_TPL = """#!/bin/bash
#SBATCH -J myjob
#SBATCH -p th
#SBATCH -n 16
yhrun -n 16 /opt/orca/orca a.inp > a.out
"""


def test_imported_slurm_script_adds_gpu_and_ignores_partition_name_containing_hyphen_gpu():
    # Note: `-p v100-gpu` must NOT be mistaken for LSF `-gpu`
    res = template_job_script(_profile("slurm", job_template=SLURM_TPL), "caf.inp", 2, 2000, use_gpu=True)
    assert res.text.count("#SBATCH --gres=gpu:1") == 1
    assert "gpu_added" in res.notes
    assert GPU_SYNTAX_UNKNOWN_NOTE not in res.please_check

    # CPU input leaves template byte-identical to default
    res_cpu = template_job_script(_profile("slurm", job_template=SLURM_TPL), "caf.inp", 2, 2000, use_gpu=False)
    res_def = template_job_script(_profile("slurm", job_template=SLURM_TPL), "caf.inp", 2, 2000)
    assert res_cpu.text == res_def.text
    assert "--gres=gpu" not in res_cpu.text


def test_imported_slurm_script_with_existing_gpu_not_duplicated():
    res = template_job_script(_profile("slurm", job_template=SLURM_TPL_WITH_GPU), "caf.inp", 2, 2000, use_gpu=True)
    assert res.text.count("--gres=gpu") == 1
    assert "#SBATCH --gres=gpu:a100:1" in res.text
    assert "#SBATCH --gres=gpu:1" not in res.text
    assert "gpu_added" not in res.notes

    # Also test `--gpus=2`
    tpl_gpus = SLURM_TPL_WITH_GPU.replace("--gres=gpu:a100:1", "--gpus=2")
    res2 = template_job_script(_profile("slurm", job_template=tpl_gpus), "caf.inp", 2, 2000, use_gpu=True)
    assert "#SBATCH --gpus=2" in res2.text
    assert "--gres=gpu" not in res2.text


def test_imported_pbs_torque_lsf_templates_add_and_preserve_gpu():
    # PBS Pro
    res_pbs = template_job_script(_profile("pbs", job_template=PBS_TPL), "caf.inp", 2, 2000, use_gpu=True)
    assert "#PBS -l select=1:ncpus=2:mpiprocs=2:mem=32gb:ngpus=1  # resources" in res_pbs.text
    assert "gpu_added" in res_pbs.notes
    pbs_has = PBS_TPL.replace("mem=32gb", "mem=32gb:ngpus=2")
    res_pbs_has = template_job_script(_profile("pbs", job_template=pbs_has), "caf.inp", 2, 2000, use_gpu=True)
    assert res_pbs_has.text.count("ngpus=") == 1 and "ngpus=2" in res_pbs_has.text

    # Torque
    res_tq = template_job_script(_profile("torque", job_template=TORQUE_TPL), "caf.inp", 2, 2000, use_gpu=True)
    assert "#PBS -l nodes=1:ppn=2:gpus=1  # nodes" in res_tq.text
    assert "gpu_added" in res_tq.notes
    tq_has = TORQUE_TPL.replace("ppn=16", "ppn=16:gpus=2")
    res_tq_has = template_job_script(_profile("torque", job_template=tq_has), "caf.inp", 2, 2000, use_gpu=True)
    assert res_tq_has.text.count(":gpus=") == 1 and "ppn=2:gpus=2" in res_tq_has.text

    # LSF
    res_lsf = template_job_script(_profile("lsf", job_template=LSF_TPL), "caf.inp", 2, 2000, use_gpu=True)
    assert res_lsf.text.count('#BSUB -gpu "num=1"') == 1
    assert "gpu_added" in res_lsf.notes
    lsf_has = LSF_TPL.replace("#BSUB -q gpu\n", '#BSUB -q gpu\n#BSUB -gpu "num=2"\n')
    res_lsf_has = template_job_script(_profile("lsf", job_template=lsf_has), "caf.inp", 2, 2000, use_gpu=True)
    assert res_lsf_has.text.count("-gpu") == 1 and 'num=2' in res_lsf_has.text


def test_imported_tianhe_template_adds_no_gpu_and_reports_note():
    # Explicit yhrun template
    res = template_job_script(_profile("tianhe", job_template=TIANHE_TPL), "caf.inp", 2, 2000, use_gpu=True)
    assert "--gres=gpu" not in res.text
    assert GPU_SYNTAX_UNKNOWN_NOTE in res.please_check

    # Plain #SBATCH template assigned to a Tianhe server profile
    res2 = template_job_script(_profile("tianhe", job_template=SLURM_TPL), "caf.inp", 2, 2000, use_gpu=True)
    assert "--gres=gpu" not in res2.text
    assert GPU_SYNTAX_UNKNOWN_NOTE in res2.please_check

    # CPU input on Tianhe template reports no GPU note
    res_cpu = template_job_script(_profile("tianhe", job_template=TIANHE_TPL), "caf.inp", 2, 2000, use_gpu=False)
    assert GPU_SYNTAX_UNKNOWN_NOTE not in res_cpu.please_check


def test_has_gpu_request_ignores_comments():
    assert has_gpu_request(["# #SBATCH --gres=gpu:1"]) is False
    assert has_gpu_request(["#SBATCH -n 4  # --gres=gpu:1"]) is False
    assert has_gpu_request(["#SBATCH -p a100-gpu", "#SBATCH -J test-gpu"]) is False
    assert has_gpu_request(["#SBATCH --gres=gpu:a100:1"]) is True
    assert has_gpu_request(["#SBATCH --gpus-per-node=1"]) is True
    assert has_gpu_request(["#PBS -l select=1:ncpus=4:ngpus=1"]) is True
    assert has_gpu_request(["#PBS -l nodes=1:ppn=4:gpus=1"]) is True
    assert has_gpu_request(['#BSUB -gpu "num=1"']) is True


def test_adapt_header_cpu_byte_identical_across_templates():
    for tpl in (SLURM_TPL, PBS_TPL, TORQUE_TPL, LSF_TPL, TIANHE_TPL):
        parsed = parse_job_script(tpl)
        assert adapt_header(parsed, job_name="caf", nprocs=2, mem_mb=5000, use_gpu=False) == \
            adapt_header(parsed, job_name="caf", nprocs=2, mem_mb=5000)


# ----------------------------------------------------------------- RemoteSession.submit wiring
def test_remote_session_submit_generates_gpu_directive_for_gpu_input(tmp_path: Path):
    uploaded_scripts: dict[str, str] = {}

    def fake_runner(argv, timeout, cwd=None, input_bytes=None):
        exe = Path(argv[0]).name.lower()
        text = (input_bytes or b"").decode("utf-8", errors="replace")
        if exe.startswith("ssh"):
            if "@@DIR=" in text:
                return subprocess.CompletedProcess(argv, 0, "@@DIR=/remote/jobs/run1\n", "")
            if "sbatch" in text:
                return subprocess.CompletedProcess(argv, 0, "Submitted batch job 99\n", "")
            return subprocess.CompletedProcess(argv, 0, "", "")
        if exe.startswith("sftp") and cwd:
            for ln in text.splitlines():
                m = re.match(r'^put "([^"]+)"', ln)
                if m and m.group(1) == "job.sh":
                    uploaded_scripts[m.group(1)] = (Path(cwd) / "job.sh").read_text(encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0, "", "")

    sess = RemoteSession(_profile("slurm"), runner=fake_runner)
    sess.submit(GPU_DATA / "caf_rijk_gpu.inp")
    assert uploaded_scripts["job.sh"].count("#SBATCH --gres=gpu:1") == 1

    uploaded_scripts.clear()
    sess.submit(GPU_DATA / "caf_rijk_cpu.inp")
    assert "--gres=gpu" not in uploaded_scripts["job.sh"]


# ----------------------------------------------------------------- GUI dialog & i18n
def test_gpu_note_translations_en_and_zh():
    for key in ("rem.tpl.gpu_syntax_unknown", "rem.tpl.gpu_added"):
        for lang in ("en", "zh_CN"):
            assert key in TRANSLATIONS[lang] and TRANSLATIONS[lang][key].strip()

    set_language("en")
    assert template_messages([GPU_SYNTAX_UNKNOWN_NOTE]) == [
        "This scheduler's GPU request syntax is not known to Orcanvas; add it to the extra directives yourself."
    ]
    set_language("zh_CN")
    zh = template_messages([GPU_SYNTAX_UNKNOWN_NOTE])[0]
    assert "GPU" in zh and "附加指令" in zh


def test_remote_submit_dialog_gpu_script_and_tianhe_note(qtbot):
    profs = [
        _profile("slurm", name="slurm-hpc"),
        _profile("tianhe", name="tianhe-hpc"),
        _profile("direct", name="workstation"),
        _profile("tianhe", name="tianhe-tpl", job_template=TIANHE_TPL),
        _profile("slurm", name="slurm-tpl-gpu", job_template=SLURM_TPL_WITH_GPU),
    ]

    for lang in ("en", "zh_CN"):
        set_language(lang)
        note_text = tr("rem.tpl.gpu_syntax_unknown")

        dlg = RemoteSubmitDialog(GPU_DATA / "caf_rijk_gpu.inp", profs, last_profile="slurm-hpc")
        qtbot.addWidget(dlg)

        # Slurm: GPU directive shown, no unknown-scheduler note
        assert dlg.script.toPlainText().count("#SBATCH --gres=gpu:1") == 1
        assert note_text not in dlg.lbl_info.text()

        # Switch to Tianhe (no template): no GPU line, note displayed
        dlg.cb_server.setCurrentIndex(1)
        assert "--gres=gpu" not in dlg.script.toPlainText()
        assert note_text in dlg.lbl_info.text()

        # Switch to direct: no GPU line, no note
        dlg.cb_server.setCurrentIndex(2)
        assert "--gres=gpu" not in dlg.script.toPlainText()
        assert note_text not in dlg.lbl_info.text()

        # Switch to Tianhe with imported template: no GPU line, note displayed
        dlg.cb_server.setCurrentIndex(3)
        assert "--gres=gpu" not in dlg.script.toPlainText()
        assert note_text in dlg.lbl_info.text()

        # Switch to Slurm with template that already has --gres=gpu:a100:1: not duplicated
        dlg.cb_server.setCurrentIndex(4)
        assert dlg.script.toPlainText().count("--gres=gpu") == 1
        assert "#SBATCH --gres=gpu:a100:1" in dlg.script.toPlainText()
        assert note_text not in dlg.lbl_info.text()

    # CPU input on Tianhe: no unknown-scheduler note
    set_language("en")
    dlg_cpu = RemoteSubmitDialog(GPU_DATA / "caf_rijk_cpu.inp", profs, last_profile="tianhe-hpc")
    qtbot.addWidget(dlg_cpu)
    assert tr("rem.tpl.gpu_syntax_unknown") not in dlg_cpu.lbl_info.text()


def test_remote_batch_submit_dialog_shows_tianhe_note_for_gpu_input(qtbot):
    set_language("en")
    profs = [_profile("slurm", name="s"), _profile("tianhe", name="th"), _profile("direct", name="d")]
    dlg = RemoteBatchSubmitDialog(
        [GPU_DATA / "caf_rijk_cpu.inp", GPU_DATA / "caf_rijk_gpu.inp"],
        profs,
        last_profile="s",
    )
    qtbot.addWidget(dlg)
    note = tr("rem.tpl.gpu_syntax_unknown")
    assert note not in dlg.lbl_info.text()
    dlg.cb_server.setCurrentIndex(1)
    assert note in dlg.lbl_info.text()
    dlg.cb_server.setCurrentIndex(2)
    assert note not in dlg.lbl_info.text()


def test_pbs_template_without_chunk_gets_gpu_on_the_added_core_line():
    """A PBS template without a core request gets Orcanvas's nodes=1:ppn=N line (as before), and the GPU is
    asked for on that same line, once; no stand-alone GPU line is invented."""
    parsed = parse_job_script("#!/bin/bash\n#PBS -N job\n#PBS -l walltime=01:00:00\nmodule load orca\norca job.inp\n")
    lines, notes, check = adapt_header(parsed, job_name="caf", nprocs=2, mem_mb=5000, use_gpu=True)
    gpu_lines = [ln for ln in lines if "gpu" in ln.lower()]
    assert gpu_lines == ["#PBS -l nodes=1:ppn=2:gpus=1"]
    assert "gpu_added" in notes and "gpu_syntax_unknown" not in check
