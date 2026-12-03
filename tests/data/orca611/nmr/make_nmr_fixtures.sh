#!/bin/bash
# NMR test fixtures for Orcanvas: CH3F shieldings + spin-spin couplings, TMS as reference.
# B3LYP/def2-SVP, 2 cores, lowest priority. Run in a scratch folder; ORCA=/path/to/orca.
cd "$(dirname "$0")"
renice -n 19 -p $$ >/dev/null
ORCA=${ORCA:-$(command -v orca)}
CH3F='C   0.000000   0.000000   0.000000
F   0.000000   0.000000   1.383000
H   1.031000   0.000000  -0.363000
H  -0.515500   0.892873  -0.363000
H  -0.515500  -0.892873  -0.363000'
cat > ch3f_nmr.inp <<X
! B3LYP def2-SVP NMR
%pal nprocs 2 end
%maxcore 1000
* xyz 0 1
$CH3F
*
X
# %eprnmr with Nuclei must come AFTER the coordinates in ORCA 6.1
cat > ch3f_jcoup.inp <<X
! B3LYP def2-SVP
%pal nprocs 2 end
%maxcore 1000
* xyz 0 1
$CH3F
*
%eprnmr
  Nuclei = all C { ssall }
  Nuclei = all F { ssall }
  Nuclei = all H { ssall }
end
X
cat > tms_nmr.inp <<'X'
! B3LYP def2-SVP NMR Opt
%pal nprocs 2 end
%maxcore 1000
* xyz 0 1
Si  0.000000  0.000000  0.000000
C   1.083000  1.083000  1.083000
C  -1.083000 -1.083000  1.083000
C  -1.083000  1.083000 -1.083000
C   1.083000 -1.083000 -1.083000
H   1.730000  0.460000  1.730000
H   0.460000  1.730000  1.730000
H   1.730000  1.730000  0.460000
H  -1.730000 -0.460000  1.730000
H  -0.460000 -1.730000  1.730000
H  -1.730000 -1.730000  0.460000
H  -1.730000  0.460000 -1.730000
H  -0.460000  1.730000 -1.730000
H  -1.730000  1.730000 -0.460000
H   1.730000 -0.460000 -1.730000
H   0.460000 -1.730000 -1.730000
H   1.730000 -1.730000 -0.460000
*
X
for n in ${JOBS:-ch3f_nmr ch3f_jcoup tms_nmr}; do
  timeout 1800 $ORCA $n.inp > $n.out 2>&1
  echo "$n exit $? $(grep -c 'ORCA TERMINATED NORMALLY' $n.out)"
done
grep -A10 "CHEMICAL SHIELDING SUMMARY" ch3f_nmr.out | head -12
grep "J\[.*(Total)" ch3f_jcoup.out | head
grep -A22 "CHEMICAL SHIELDING SUMMARY" tms_nmr.out | tail -20 | head -8
