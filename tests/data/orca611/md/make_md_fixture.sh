#!/bin/bash
# Test fixture for Orcanvas MD support: Zundel cation H5O2+, GFN2-xTB, 60 steps of 0.5 fs.
# One core, lowest priority. ORCA finds xtb through XTBEXE (or otool_xtb next to the ORCA binaries).
cd "$(dirname "$0")"
export XTBEXE=${XTBEXE:-$(command -v xtb)}
export OMP_NUM_THREADS=1
renice -n 19 -p $$ >/dev/null
ORCA=${ORCA:-$(command -v orca)}
cat > zundel_md.inp <<'INP'
! XTB2 MD
%pal nprocs 1 end
%md
  Initvel 350_K
  Timestep 0.5_fs
  Thermostat CSVR 350_K Timecon 20.0_fs
  Dump Position Stride 2 Filename "zundel_md_traj.xyz"
  Run 60
end
* xyz 1 1
O   -1.200   0.000   0.000
H    0.000   0.050   0.000
O    1.200   0.000   0.000
H   -1.750   0.780   0.000
H   -1.750  -0.780   0.000
H    1.750   0.000   0.780
H    1.750   0.000  -0.780
*
INP
$ORCA zundel_md.inp > zundel_md.out 2>&1
