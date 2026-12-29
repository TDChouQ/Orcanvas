"""Copy the public example set (examples/) from the test fixtures (tests/data).

The examples are ORCA 6.1.1 runs made for Orcanvas's tests; they are copied, not re-run, so
the numbers in examples/README.md and in the tests stay the same. Run from the repository
root:  python tools/make_examples.py   (it replaces examples/<NN_name>/ and writes CHECKSUMS.txt)
"""

from __future__ import annotations

import hashlib
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "tests" / "data"
DST = ROOT / "examples"

#: folder -> glob patterns under tests/data (shell scripts and stray .gbw files are left out)
SETS: dict[str, list[str]] = {
    "01_water_optfreq": ["orca611/h2o_optfreq.inp", "orca611/h2o_optfreq.out", "orca611/h2o_optfreq.hess",
                         "orca611/h2o_optfreq.xyz", "orca611/h2o_optfreq_trj.xyz"],
    "02_benzene_optfreq": ["orca611/benzene_optfreq.inp", "orca611/benzene_optfreq.out",
                           "orca611/benzene_optfreq.hess", "orca611/benzene_optfreq.xyz",
                           "orca611/benzene_optfreq_trj.xyz", "orca611/benzene_optfreq.gbw"],
    "03_formaldehyde_tddft": ["orca611/ch2o_tddft.inp", "orca611/ch2o_tddft.out", "orca611/ch2o_tddft.gbw",
                              "orca611/ch2o_tddft.cis", "orca611/nto/ch2o_nto.inp", "orca611/nto/ch2o_nto.out"],
    "04_h2o2_scan": ["orca611/h2o2_scan.inp", "orca611/h2o2_scan.out", "orca611/h2o2_scan.allxyz",
                     "orca611/h2o2_scan.relaxscanact.dat", "orca611/h2o2_scan.relaxscanscf.dat",
                     "orca611/h2o2_scan.xyz", "orca611/h2o2_scan_trj.xyz"],
    "05_water_scan2d": ["orca611/h2o_scan2d.*"],
    "06_hcn_isomerisation": ["orca611/hcn_optfreq.*", "orca611/hcn_optts_freq.*", "orca611/hnc_optfreq.*",
                             "orca611/paths/hcn_irc.*", "orca611/paths/hcn_irc_*", "orca611/paths/hcn_nebts*"],
    "07_nmr": ["orca611/nmr/*.inp", "orca611/nmr/*.out"],
    "08_chiroptical": ["orca611/chiro/*.inp", "orca611/chiro/*.out", "orca611/chiro/*.xyz"],
    "09_goat_conformers": ["orca611/goat/glycol_goat.*"],
    "10_md": ["orca611/md/zundel_md*"],
    "11_multiscale": ["orca611/qmmm/a_qmxtb.*", "orca611/qmmm/h_hf3c_active*", "orca611/qmmm/f_qmmm.*",
                      "orca611/qmmm/wd.ORCAFF.prms"],
    "12_periodic": ["periodic/*"],
    "13_failures": ["orca611/h2o_scf_fail.inp", "orca611/h2o_scf_fail.out", "orca611/bad_keyword.inp",
                    "orca611/bad_keyword.out", "orca611/xtb_missing.inp", "orca611/xtb_missing.out"],
    "14_tutorial_vinyl_alcohol": ["orca611/tutorial/*"],
    "15_tutorial_reaction": ["orca611/tutorial2/*", *(f"orca611/tutorial/{n}{s}" for n in (
        "acetaldehyde", "vinyl_alcohol_syn") for s in (".inp", ".out", ".xyz", "_sp.inp", "_sp.out"))],
}
SKIP_SUFFIXES = (".sh",)


def main() -> int:
    lines = []
    for folder, patterns in SETS.items():
        out = DST / folder
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True)
        files = sorted({f for pat in patterns for f in SRC.glob(pat) if f.is_file()})
        files = [f for f in files if f.suffix not in SKIP_SUFFIXES]
        if not files:
            print(f"nothing for {folder}", file=sys.stderr)
            return 1
        for f in files:
            shutil.copy2(f, out / f.name)
            h = hashlib.sha256(f.read_bytes()).hexdigest()
            lines.append(f"{h}  {folder}/{f.name}")
    (DST / "CHECKSUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    size = sum(p.stat().st_size for p in DST.rglob("*") if p.is_file())
    print(f"{len(lines)} files, {size / 1e6:.1f} MB in {DST}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
