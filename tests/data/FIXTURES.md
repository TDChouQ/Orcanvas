# Test fixtures

Every output here is a real ORCA 6.1.1 run (Linux build, in WSL) made for these tests; host names,
user names and folders were replaced (`orcanvas-host`, `/home/user/…`, `/tmp/orcanvas_…`). The newer sets
carry the script that made them (`make_*.sh`, reading `ORCA` and `XTBEXE` from the environment). `examples/` is a copy of a subset (`tools/make_examples.py`).

| Folder / files | What it is | Used for |
|---|---|---|
| `orca611/h2o_optfreq.*` | H₂O B3LYP/def2-SVP Opt + Freq, with `.gbw`, `.hess`, `_trj.xyz` | reference values, siblings, vibrations, thermochemistry, orbitals in WSL |
| `orca611/benzene_optfreq.*` | C₆H₆ HF-3c Opt + Freq (D6h) | symmetry number, IR, thermochemistry, UTF-16 reading |
| `orca611/co2_optfreq.*`, `hcn_optfreq.*`, `hnc_optfreq.*` | linear molecules, an isomer pair | linear rotors, energy table |
| `orca611/hcn_optts_freq.*` | HCN ⇌ HNC transition state, one imaginary mode | TS detection, IRC Hessian |
| `orca611/nh3_planar_freq.*` | planar NH₃, one imaginary mode | imaginary modes |
| `orca611/ch2o_tddft*.*` | CH₂O TD-DFT singlets and triplets, `.cis`, `.gbw` | UV-Vis, difference and transition densities |
| `orca611/ch3_uks*.*` | CH₃ radical, UKS | open-shell orbitals, spin density, cubes |
| `orca611/h2o2_scan.*`, `h2o_scan2d.*` | 1-D and 2-D relaxed scans | scan curves, `.allxyz`, `.relaxscan*.dat` |
| `orca611/c20h42_opt.*` | a longer optimisation | trajectory, convergence plot |
| `orca611/h2o_cpcm_hirsh.*` | CPCM water, Hirshfeld charges | solvation energy, charges |
| `orca611/chiral_*.inp/.out` | inputs in `* int` / `* gzmt` | internal coordinates |
| `orca611/bad_keyword.*`, `h2o_scf_fail.*`, `intcheck_error.*`, `xtb_missing.*` | failed runs | failure reasons |
| `orca611/paths/` | IRC (both ways and forward only), NEB, NEB-CI, NEB-TS of HCN → HNC | reaction paths |
| `orca611/nmr/` | CH₃F shieldings and J couplings, TMS reference | NMR |
| `orca611/chiro/` | methyloxirane ECD and VCD, CH₂O Raman | chiroptical and Raman spectra |
| `orca611/nto/` | CH₂O NTOs, CH₃ UNO / QRO | natural transition and natural orbitals |
| `orca611/goat/` | ethylene glycol GOAT | conformer ensembles |
| `orca611/md/` | Zundel cation MD | MD trajectories and energies |
| `orca611/qmmm/` | water dimer and H₃O⁺·H₂O with QM/XTB, QM/XTB/MM, QM/MM, active atoms, and QM/HF-3C where ORCA prints only the QM part | multiscale outputs |
| `orca611/thermo/` | propyl radical, water dimer, D₂O (isotope masses), H₂O at three temperatures | thermochemistry recalculation |
| `orca611/methods/` | H₂O with CPCM and SMD, r2SCAN-3c, ωB97X-D4 TDA, DLPNO-CCSD(T), M06-2X/ma-def2-SVP, PBE frequencies | methods-section generator |
| `orca611/ext/` | `ExtOpt` with a stand-in program | energies from an external program |
| `orca611/steps/` | water with several calculations in one output: `newjob` (HF Opt Freq, then the cation with B3LYP), `compound` (`%compound`: HF Opt, then B3LYP), `optfreq_sp` (HF Opt Freq, then B3LYP on that structure, with `.hess` and `_trj.xyz`) | results kept apart by calculation, thermal correction of another calculation |
| `orca611/states/` | CH₂O: `casscf` (state-averaged CASSCF(6,5) + NEVPT2), `soc` (ωB97X-D4 TDDFT with `DoSOC`) | fractional occupations, spectra with and without spin–orbit coupling |
| `orca611/unread/` | `chelpg` (CHELPG and MBIS charges), `epr3` (g and A of CH₃), `o2zfs` (zero-field splitting of O₂), `led` (DLPNO local energy decomposition) | results named but not shown yet |
| `orca611/failures/` | wrong inputs: keyword, basis set, block, option, missing `end`, `%eprnmr` before the coordinates, multiplicity, missing `.xyz` and `.gbw`, two atoms at one place, basis without Au, no `/C` basis, too little memory, SCF cycles | failure reasons and what to do |
| `formats/` | `.gjf`/`.com`, `.mol`/`.sdf` (V2000, V3000), `.mol2`, `.pdb` | other structure formats |
| `periodic/` | rutile CIF (symmetry), POSCAR, Gaussian `Tv` | periodic structures |
| `cp2k/` | CP2K MD output pieces | MD trajectories from CP2K |

## ORCA 7.0.0 (`orca700/`)

Real ORCA 7.0.0 runs (Linux CPU build `avx2` and GPU build `cuda12`, in WSL) of the same inputs as the 6.1.1
fixtures where one exists, with the same replacements (`orcanvas-host`, `/home/user/…`, `/tmp/orcanvas_orca7`).
Where the 6.1.1 input asked for 4 cores it was run with `%pal nprocs 2`, and inputs without `%maxcore` got
`%maxcore 2000`; nothing else was changed. Only the files the tests use are kept.

| Folder / files | What it is | Used for |
|---|---|---|
| `orca700/h2o_optfreq.*` | the H₂O Opt + Freq of `orca611/h2o_optfreq` | version detection, reading ORCA 7 outputs |
| `orca700/paths/` | HCN → HNC IRC both ways (with `_IRC_Full_trj.xyz`) and forward only (GFN2-xTB) | the 7.0 `IRC PATH SUMMARY` with its cumulative-displacement column |
| `orca700/failures/` | `bad_keyword`, `h2o_scf_fail`, `intcheck_error`, `xtb_missing` (XTBEXE pointing nowhere: ORCA 7 ships `otool_xtb`), `killed_opt` (C₂₀H₄₂ HF-3c optimisation killed with SIGKILL after 12 s) | failure reasons |
| `orca700/methods/m1_cpcm_optfreq.*` | the methods fixture m1 run with 7.0.0 | methods section: ORCA citations |
| `orca700/methods/water_smartscf.out` | H₂O B3LYP/def2-SVP single point with `SmartSCF` | SmartSCF output reading (`SMARTSCF CONVERGED AFTER n MACROITERATIONS`) |
| `orca700/methods/water_gsolv.out` | H₂O B3LYP/def2-SVP `CPCM(water) GSOLV` | GSOLV solvation free energy block (`E(gas)`, `E(solution)`, `dGsolv`) and Info panel display |
| `orca700/surff/surff_mol.*` | caffeine `SURFF L-Opt` with `* MolFile`, plus `.xyz` and `_trj.xyz` | SURFF force field, coordinate fallback from sibling `.xyz` / `_trj.xyz` when the `.out` has no coordinate block |
| `orca700/steps/`, `states/`, `unread/`, `failures/bad*` … | the inputs of `orca611/steps`, `states`, `unread` and `failures` (`optfreq_sp` written with `%compound` here) | the same tests |
| `orca700/gpu/` | caffeine PBE0/def2-SVP single points: RIJCOSX (`caf_rijcosx`), RI-JK on the CPU (`caf_rijk_cpu`), RI-JK with `UseGPU true` (`caf_rijk_gpu`), and RI-JK + EnGrad on the GPU (`caf_engrad_gpu`); `caffeine.xyz` is their structure | RI-JK, GPU and EnGrad recognition |
