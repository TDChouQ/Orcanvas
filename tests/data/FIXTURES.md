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
| `formats/` | `.gjf`/`.com`, `.mol`/`.sdf` (V2000, V3000), `.mol2`, `.pdb` | other structure formats |
| `periodic/` | rutile CIF (symmetry), POSCAR, Gaussian `Tv` | periodic structures |
| `cp2k/` | CP2K MD output pieces | MD trajectories from CP2K |
