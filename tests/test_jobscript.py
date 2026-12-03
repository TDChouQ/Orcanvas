"""Job script templates: recognise the user's own submission script and adapt it.

Basic coverage only (the cases of the FlowGMX notes); real clusters will tell the rest.
"""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from orcanvas.runtime.jobscript import parse_job_script
from orcanvas.runtime.remote import RemoteProfile, RemoteSession, job_script, template_job_script

HAVE_BASH = shutil.which("bash") is not None and sys.platform != "win32"

SLURM = """#!/bin/sh
#SBATCH -J Orca

#SBATCH -p cpu    \t## C分区正式队列
#SBATCH -N 1               ##指定节点数
#SBATCH -n 64          ##指定核心数
#SBATCH -e error_%j.log
#SBATCH --no-requeue

# ORCA 6.1.1 环境变量
export OMPI_MCA_btl_openib_allow_ib=true
module use /opt/software/modulefiles
module load openmpi/4.1.8
export LD_LIBRARY_PATH=/opt/software/orca/6.1.1/lib:$LD_LIBRARY_PATH
export ORCA_VERSION=6.1.1
export OMP_NUM_THREADS=1
ulimit -l unlimited

inp=$(echo *.inp)
/opt/software/orca/6.1.1/orca "$inp" > "${inp%.inp}.out"
"""


def test_parse_the_slurm_example():
    p = parse_job_script(SLURM)
    assert p.scheduler == "slurm" and p.orcanvas_scheduler == "slurm"
    assert p.orca_binary == "/opt/software/orca/6.1.1/orca" and p.version_hint == "6.1.1"
    assert p.total_cpus == 64 and p.fields["partition"] == "cpu" and p.omp_threads == 1
    assert len([ln for ln in p.env_lines if ln.strip() and not ln.startswith("#")]) == 7
    assert len(p.compute_lines) == 2 and p.trailing_lines == []
    assert "no_walltime" in p.please_check


def _profile(template: str, **kw) -> RemoteProfile:
    kw.setdefault("orca_path", "")
    return RemoteProfile(name="c", host="h", job_template=template, **kw)


def test_adapt_changes_only_name_cores_and_the_orca_block():
    res = template_job_script(_profile(SLURM), "water_opt.inp", 2, 1000, (), ["water_opt_sp.inp"])
    text = res.text
    assert text.startswith("#!/bin/sh\n#SBATCH -J water_opt\n")
    assert "#SBATCH -n 2          ##指定核心数" in text                      # inline comment kept
    for kept in ("#SBATCH -p cpu    \t## C分区正式队列", "#SBATCH -e error_%j.log", "#SBATCH --no-requeue",
                 "module load openmpi/4.1.8", "export OMPI_MCA_btl_openib_allow_ib=true", "ulimit -l unlimited"):
        assert kept in text, kept
    assert 'inp=$(echo *.inp)' not in text and "ORCA=/opt/software/orca/6.1.1/orca" in text
    assert "run_orca water_opt.inp" in text and "run_orca water_opt_sp.inp" in text
    assert text.index("module load openmpi") < text.index("ORCA=/opt/")              # environment first
    assert "-#SBATCH -n 64" in res.diff and "+#SBATCH -n 2" in res.diff
    assert any(n.startswith("orca_from_template") for n in res.notes)
    assert any(c.startswith("mem_none") for c in res.please_check)
    if HAVE_BASH:
        assert subprocess.run(["bash", "-n"], input=text, text=True).returncode == 0
    # job_script() uses the template when there is one
    assert job_script(_profile(SLURM), "water_opt.inp", 2, 1000) == \
        template_job_script(_profile(SLURM), "water_opt.inp", 2, 1000).text
    assert _profile(SLURM).problems() == []                       # ORCA path and wall time come from the template


def test_crlf_pbs_and_order_of_environment_lines():
    pbs = ("#!/bin/bash\r\n#PBS -N orca\r\n#PBS -l nodes=1:ppn=32\r\n#PBS -q batch\r\ncd $PBS_O_WORKDIR\r\n"
           "module load orca\r\nexport RSH_COMMAND=ssh\r\norca x.inp > x.out\r\ncp *.out /backup/\r\n")
    p = parse_job_script(pbs)
    assert p.scheduler == "pbs" and p.orcanvas_scheduler == "torque" and "crlf" in p.warnings
    assert p.env_lines == ["module load orca", "export RSH_COMMAND=ssh"]       # cd before module: env kept
    assert p.trailing_lines == ["cp *.out /backup/"] and any(c.startswith("trailing:") for c in p.please_check)
    res = template_job_script(_profile(pbs, orca_path="/opt/orca/orca", scheduler="torque"), "m.inp", 8, 2000)
    assert "\r" not in res.text and "#PBS -l nodes=1:ppn=8" in res.text and "#PBS -N m" in res.text
    assert res.text.index("cp *.out /backup/") < res.text.index("exit $rc")    # tail runs before the end
    pro = parse_job_script("#!/bin/bash\n#PBS -l select=1:ncpus=48:mpiprocs=48:mem=100gb\n/opt/orca/orca a.inp\n")
    assert pro.orcanvas_scheduler == "pbs"
    res = template_job_script(_profile(pro.text, scheduler="pbs"), "a.inp", 4, 1000)
    assert "select=1:ncpus=4:mpiprocs=4:mem=100gb" in res.text


def test_generic_and_unsupported_templates_are_flagged():
    g = parse_job_script("#!/bin/bash\nsource ~/orca.sh\n$HOME/orca/orca job.inp > job.out\n")
    assert g.scheduler == "generic" and "generic" in g.please_check and g.orca_binary == "$HOME/orca/orca"
    lsf = parse_job_script("#BSUB -n 40\n#BSUB -q normal\norca a.inp\n")
    assert lsf.scheduler == "lsf" and lsf.total_cpus == 40 and lsf.orcanvas_scheduler == "lsf"
    assert not any(c.startswith("unsupported") for c in lsf.please_check)
    th = parse_job_script("#!/bin/bash\n#SBATCH -p th\nyhrun -n 64 /opt/orca/orca a.inp\n")
    assert th.scheduler == "tianhe" and th.orcanvas_scheduler == "tianhe"
    ds = parse_job_script("#DSUB -n 4\norca a.inp\n")
    assert "unsupported:dsub" in ds.please_check


def test_lsf_template_is_adapted():
    tpl = ("#!/bin/bash\n#BSUB -J myjob\n#BSUB -n 40\n#BSUB -q normal  # the default queue\n#BSUB -W 48:00\n"
           "module load orca/6.1.1\n/opt/orca/orca $1.inp > $1.out\n")
    res = template_job_script(_profile(tpl, scheduler="lsf"), "mol.inp", 8, 1000)
    assert "#BSUB -J mol\n" in res.text and "#BSUB -n 8\n" in res.text and "# the default queue" in res.text
    assert 'cd "${LS_SUBCWD' in res.text and "module load orca/6.1.1" in res.text
    assert not any(c.startswith("scheduler_differs") for c in res.please_check)
    bare = template_job_script(_profile("#BSUB -q x\n/opt/orca/orca a.inp\n", scheduler="lsf"), "m.inp", 2, 500)
    assert "#BSUB -J m" in bare.text and "#BSUB -n 2" in bare.text and "cores_added" in bare.notes


@pytest.mark.skipif(not HAVE_BASH, reason="needs bash")
def test_submission_with_a_template_on_the_fake_cluster(tmp_path):
    from test_remote import FakeRemote

    fake = FakeRemote(tmp_path)
    template = ("#!/bin/bash\n#SBATCH -J x\n#SBATCH -n 64\n#SBATCH -p cpu\nexport MY_SITE=1\n"
                f"{fake.bin / 'orca'} \"$inp\" > out\n")
    prof = _profile(template)
    inp = tmp_path / "w.inp"
    inp.write_text("! XTB\n%pal nprocs 2 end\n* xyz 0 1\nH 0 0 0\n*\n")
    sess = RemoteSession(prof, runner=fake)
    job = sess.submit(inp)
    script = (Path(job.remote_dir) / "job.sh").read_text()
    assert "#SBATCH -n 2" in script and "export MY_SITE=1" in script
    sess.refresh([job])
    assert job.state == "finished"


def test_dialogs_use_the_template(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from orcanvas.gui.dialogs.remote import RemoteProfilesDialog, RemoteSubmitDialog

    tpl = tmp_path / "orca.pbs"
    tpl.write_text("#!/bin/bash\r\n#PBS -l select=1:ncpus=48\r\nmodule load orca\r\n/opt/orca611/orca a.inp > a.out\r\n")
    dlg = RemoteProfilesDialog([])
    qtbot.addWidget(dlg)
    dlg.btn_new.click()
    dlg.ed_name.setText("pbs")
    dlg.ed_host.setText("h")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(tpl), ""))
    dlg.btn_tpl.click()
    assert dlg.cb_sched.currentData() == "pbs" and dlg.ed_orca.text() == "/opt/orca611/orca"
    assert not dlg.ed_env.isEnabled() and not dlg.ed_wall.isEnabled() and "pbs" in dlg.lbl_tpl.text()
    dlg._accept()
    prof = dlg.profiles[0]
    assert dlg.result() == 1 and "module load orca" in prof.job_template and "\r" not in prof.job_template
    inp = tmp_path / "w.inp"
    inp.write_text("! XTB\n%pal nprocs 4 end\n* xyz 0 1\nH 0 0 0\n*\n")
    sub = RemoteSubmitDialog(inp, [prof])
    qtbot.addWidget(sub)
    assert "ncpus=4" in sub.script.toPlainText() and not sub.btn_diff.isHidden()
    assert "-#PBS -l select=1:ncpus=48" in sub._diff
