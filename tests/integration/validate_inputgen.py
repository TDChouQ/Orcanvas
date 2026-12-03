"""Run every input the generator can make through a real ORCA 6.1 and report which ones fail.

Usage (Windows with ORCA in WSL):
    set ORCANVAS_WSL_ORCA=/home/<user>/orca_6_1_1/orca
    set ORCANVAS_WSL_ENV=source ~/env/orca.sh        (optional)
    .venv\\Scripts\\python.exe tests\\integration\\validate_inputgen.py WORKDIR [name_filter,...]

Native ORCA: set ORCANVAS_ORCA=C:\\path\\to\\orca.exe instead.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import numpy as np

from orcanvas.core.molecule import Molecule
from orcanvas.inputgen import Constraint, JobSpec, ScanCoordinate, auxiliary_files, build_input, validate
from orcanvas.inputgen.catalog import BASIS_SETS, METHODS
from orcanvas.inputgen.templates import BUILTIN_TEMPLATES, apply_template
from orcanvas.io.orca_out import parse_orca_output
from orcanvas.runtime.tools import ToolConfig, build_command

WATER = Molecule(["O", "H", "H"], np.array([[0, 0, 0.1173], [0, 0.7572, -0.4692], [0, -0.7572, -0.4692]]))
OH = Molecule(["O", "H"], np.array([[0, 0, 0], [0, 0, 0.97]]))


def tool() -> ToolConfig:
    if os.environ.get("ORCANVAS_ORCA"):
        return ToolConfig(mode="native", path=os.environ["ORCANVAS_ORCA"])
    return ToolConfig(mode="wsl", path=os.environ["ORCANVAS_WSL_ORCA"],
                      distro=os.environ.get("ORCANVAS_WSL_DISTRO", ""),
                      env_setup=os.environ.get("ORCANVAS_WSL_ENV", ""))


def cases():
    base = dict(nprocs=2, maxcore_mb=1000)
    for m in METHODS:
        if m.keyword == "XTB":
            continue  # tested below with the reaction-path and MD cases (needs xtb)
        basis = "def2-SVP" if m.family != "wavefunction" else "def2-TZVP"
        yield f"method_{m.keyword}", JobSpec(task="sp", method=m.keyword, basis=basis, **base), WATER
    for b in BASIS_SETS:
        yield f"basis_{b}", JobSpec(task="sp", method="B3LYP", basis=b, **base), WATER
    for t in ("opt", "opt_freq", "freq", "nmr"):
        yield f"task_{t}", JobSpec(task=t, method="B3LYP", basis="def2-SVP", **base), WATER
    yield "task_optts_freq", JobSpec(task="optts_freq", method="HF-3c", **base), Molecule(
        ["C", "N", "H"], np.array([[0, 0, 0], [0, 0, 1.18], [1.12, 0, 0.6]]))
    yield "task_scan", JobSpec(task="scan", method="HF-3c", scans=[ScanCoordinate((0, 1), 0.9, 1.1, 3)], **base), WATER
    yield "task_scan2d", JobSpec(task="scan", method="HF-3c", scans=[ScanCoordinate((0, 1), 0.9, 1.1, 2),
                                                                     ScanCoordinate((1, 0, 2), 100, 110, 2)], **base), WATER
    yield "task_constraint", JobSpec(task="opt", method="HF-3c", constraints=[Constraint((1, 0, 2))], **base), WATER
    yield "task_tddft", JobSpec(task="tddft", method="B3LYP", basis="def2-SVP", nroots=4, **base), WATER
    yield "task_tddft_triplets_full", JobSpec(task="tddft", method="CAM-B3LYP", basis="def2-SVP", nroots=3,
                                              triplets=True, tda=False, **base), WATER
    for model in ("CPCM", "SMD"):
        yield f"solv_{model}", JobSpec(task="opt", method="B3LYP", basis="def2-SVP", solvation=model,
                                       solvent="ethanol", **base), WATER
    yield "scf_tight_grid3", JobSpec(task="sp", method="PBE0", basis="def2-SVP", scf="VeryTightSCF",
                                     grid="DefGrid3", **base), WATER
    yield "radical_doublet", JobSpec(task="opt_freq", method="B3LYP", basis="def2-SVP", multiplicity=2, **base), OH
    yield "anion", JobSpec(task="sp", method="B3LYP", basis="ma-def2-SVP", charge=-1, **base), OH
    # reaction paths and MD (xtb keeps them fast; needs XTBEXE or otool_xtb, see the xtb cases)
    hcn_ts = Molecule(["C", "N", "H"], np.array([[0, 0, 0], [0, 0, 1.19], [1.13, 0, 0.62]]))
    hcn = Molecule(["C", "N", "H"], np.array([[0, 0, 0], [0, 0, 1.16], [0, 0, -1.07]]))
    hnc = Molecule(["C", "N", "H"], np.array([[0, 0, 0], [0, 0, 1.17], [0, 0, 2.17]]))
    one = dict(nprocs=1, maxcore_mb=1000)
    yield "xtb_irc", JobSpec(task="irc", method="XTB", irc_maxiter=40, **one), hcn_ts
    yield "xtb_irc_forward", JobSpec(task="irc", method="XTB", irc_direction="forward", irc_maxiter=30, **one), hcn_ts
    yield "r2scan3c_irc", JobSpec(task="irc", method="r2SCAN-3c", irc_maxiter=20, **base), hcn_ts
    yield "xtb_neb_ts", JobSpec(task="neb_ts", method="XTB", neb_product=hnc, neb_images=6, **one), hcn
    yield "xtb_neb_ci_tsguess", JobSpec(task="neb_ci", method="XTB", neb_product=hnc, neb_ts_guess=hcn_ts,
                                        neb_images=6, **one), hcn
    # optimisation convergence levels, free % blocks (merged with the form's), built-in templates
    yield "xtb_looseopt_freq", JobSpec(task="opt_freq", method="XTB", opt_convergence="LooseOpt", **one), WATER
    yield "xtb_verytightopt", JobSpec(task="opt", method="XTB", opt_convergence="VeryTightOpt", **one), WATER
    yield "hf3c_optts_merged_geom", JobSpec(task="optts_freq", method="HF-3c", extra_blocks=(
        "%geom\n  Recalc_Hess 2\n  MaxIter 50\nend\n%scf\n  MaxIter 200\nend"), **base), hcn_ts
    yield "pal_override_block", JobSpec(task="sp", method="HF-3c", extra_blocks="%pal nprocs 1 end", **base), WATER
    ch4 = Molecule(["C", "H", "H", "H", "H"], np.array([[0, 0, 0], [0.629, 0.629, 0.629], [-0.629, -0.629, 0.629],
                                                        [-0.629, 0.629, -0.629], [0.629, -0.629, -0.629]]))
    nmr_tpl = next(t for t in BUILTIN_TEMPLATES if t.name == "tpl.builtin.nmr_couplings")
    yield "nmr_couplings_template", replace(apply_template(JobSpec(**base), nmr_tpl), basis="def2-SVP"), ch4
    # thermochemistry conditions, follow-up single point ($new_job), OptTS from a Hessian file
    yield "xtb_freq_thermo", JobSpec(task="opt_freq", method="XTB", freq_temperature=350.0, freq_pressure=2.0,
                                     **one), WATER
    yield "xtb_opt_followup_hf3c", JobSpec(task="opt", method="XTB", followup="HF-3c", **one), WATER
    yield "xtb_ts_freq_for_hess", JobSpec(task="freq", method="XTB", **one), hcn_ts
    yield "xtb_optts_inhess", JobSpec(task="optts_freq", method="XTB", irc_hess_file="@xtb_ts_freq_for_hess/job.hess",
                                      **one), hcn_ts
    # multiscale: water dimer with the first water at the high level; H3O+ + water
    wd = Molecule(["O", "H", "H", "O", "H", "H"], np.array([
        [-1.551007, -0.114520, 0.0], [-1.934259, 0.762503, 0.0], [-0.599677, 0.040712, 0.0],
        [1.350625, 0.111469, 0.0], [1.680398, -0.373741, -0.758561], [1.680398, -0.373741, 0.758561]]))
    h3o_w = Molecule(["O", "H", "H", "H", "O", "H", "H"], np.array([
        [-1.40, 0, 0], [-1.75, 0.92, 0], [-1.75, -0.46, 0.80], [-0.40, 0, 0], [1.10, 0, 0],
        [1.45, 0.55, 0.75], [1.45, 0.55, -0.75]]))
    ms = dict(multiscale="qm2", qm_atoms=[0, 1, 2], **one)
    yield "ms_qm_xtb_sp", JobSpec(task="sp", method="B3LYP", basis="def2-SVP", **ms), wd
    yield "ms_qm_hf3c_opt_active", JobSpec(task="opt", method="B3LYP", basis="def2-SVP", qm2_method="HF-3C",
                                           active_atoms=[0, 1, 2, 3], **ms), wd
    yield "ms_qm_custom", JobSpec(task="sp", method="HF-3c", qm2_method="CUSTOM", qm2_custom_method="PBE",
                                  qm2_custom_basis="def2-SVP def2/J", **ms), wd
    yield "ms_qm_xtb_cation_total", JobSpec(task="sp", method="HF-3c", multiscale="qm2", qm_atoms=[0, 1, 2, 3],
                                            charge=1, charge_total=1, mult_total=1, **one), h3o_w
    yield "ms_qm_xtb_freq", JobSpec(task="opt_freq", method="HF-3c", **ms), wd
    ff = str(Path(__file__).resolve().parents[1] / "data" / "orca611" / "qmmm" / "wd.ORCAFF.prms")
    yield "ms_qmmm_sp", JobSpec(task="sp", method="HF-3c", multiscale="qmmm", qm_atoms=[0, 1, 2], ff_file=ff,
                                **one), wd
    yield "ms_qmmm_mechanical", JobSpec(task="sp", method="HF-3c", multiscale="qmmm", qm_atoms=[0, 1, 2],
                                        ff_file=ff, embedding="mechanical", **one), wd
    wt = Molecule([*wd.symbols, "O", "H", "H"], np.vstack([wd.coords, [[0, 2.9, 0], [0.76, 3.48, 0], [-0.76, 3.48, 0]]]))
    ff3 = str(Path(ff).with_name("wt.ORCAFF.prms"))
    yield "ms_qm_xtb_mm", JobSpec(task="sp", method="HF-3c", multiscale="qm2", qm_atoms=[0, 1, 2],
                                  qm2_atoms=[3, 4, 5], ff_file=ff3, **one), wt
    for thermo in ("CSVR", "Berendsen", "none"):
        yield f"xtb_md_{thermo}", JobSpec(task="md", method="XTB", md_steps=40, md_dump_stride=2,
                                          md_thermostat=thermo, **one), WATER


def main() -> int:
    work = Path(sys.argv[1]).resolve()        # wsl.exe --cd needs an absolute path
    work.mkdir(parents=True, exist_ok=True)
    cfg = tool()
    failures = 0
    only = sys.argv[2].split(",") if len(sys.argv) > 2 else None
    for name, spec, mol in cases():
        if only and not any(o in name for o in only):
            continue
        problems = [i for i in validate(spec, mol) if i.level == "error"]
        if problems:
            print(f"SKIP {name}: validator error {problems}")
            continue
        safe = name.replace("(", "").replace(")", "").replace(",", "").replace("+", "p")
        d = work / safe
        d.mkdir(exist_ok=True)
        if spec.irc_hess_file.startswith("@"):       # a Hessian made by an earlier case
            import shutil

            src = work / spec.irc_hess_file[1:]
            if not src.is_file():
                print(f"SKIP {name}: {src} missing")
                continue
            shutil.copyfile(src, d / "init.hess")
            spec = replace(spec, irc_hess_file="init.hess")
        if spec.ff_file:                              # ORCA reads the force field next to the input
            import shutil

            shutil.copyfile(spec.ff_file, d / Path(spec.ff_file).name)
        for fname, text in auxiliary_files(spec, "job").items():
            (d / fname).write_text(text, encoding="utf-8", newline="\n")
        (d / "job.inp").write_text(build_input(spec, mol, stem="job"), encoding="utf-8", newline="\n")
        t0 = time.time()
        with (d / "job.out").open("w", encoding="utf-8") as fh:
            subprocess.run(build_command(cfg, ["job.inp"], cwd=d, low_priority=True), cwd=d, stdout=fh, stderr=subprocess.STDOUT,
                           timeout=900, **({"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}))
        r = parse_orca_output(d / "job.out")
        ok = r.terminated_normally and not r.errors
        if ok and spec.followup:                       # then the separate follow-up input, as the queue does
            with (d / "job_sp.out").open("w", encoding="utf-8") as fh:
                subprocess.run(build_command(cfg, ["job_sp.inp"], cwd=d, low_priority=True), cwd=d, stdout=fh,
                               stderr=subprocess.STDOUT, timeout=900,
                               **({"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}))
            r2 = parse_orca_output(d / "job_sp.out")
            ok = r2.terminated_normally and not r2.errors and r2.final_energy is not None
            # the follow-up really used its own method: HF-3c water is near -75.5 Eh, GFN2-xTB -5.07
            if ok and spec.followup.startswith("HF-3c") and mol.symbols == ["O", "H", "H"]:
                ok = r2.final_energy < -70.0
            r = r2 if not ok else r
        if ok and spec.multiscale:                    # the whole system's energy was read
            ok = bool(r.multiscale) and r.final_energy is not None and r.geometries[-1].natoms == mol.natoms
        if ok and spec.task in ("freq", "opt_freq") and spec.freq_temperature != 298.15:
            ok = f"{spec.freq_temperature:.2f} K" in (d / "job.out").read_text(errors="replace")
        failures += 0 if ok else 1
        why = "" if ok else "; ".join(f"{e.code}:{e.detail[:80]}" for e in r.errors) or "not terminated"
        print(f"{'OK  ' if ok else 'FAIL'} {name:32s} {time.time() - t0:6.1f}s  {why}")
    print("FAILURES", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
