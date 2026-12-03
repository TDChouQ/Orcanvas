#!/bin/bash
# Test fixtures for Raman (PBE0), VCD and ECD (B3LYP), def2-SVP, ORCA 6.1.1. Two cores, lowest priority,
# one job at a time. ORCA must be given with its full path (parallel runs).
cd "$(dirname "$0")"
renice -n 19 -p $$ >/dev/null
ORCA=${ORCA:-$(command -v orca)}
JOBS=${JOBS:-"ch2o_raman methyloxirane_vcd methyloxirane_ecd"}

cat > ch2o_raman.inp <<'INP'
# formaldehyde: IR + Raman (polarisability derivatives). Not B3LYP: analytic Raman needs the third
# functional derivative, which ORCA 6.1 has natively only for functionals without B88 exchange
! PBE0 def2-SVP Opt Freq
%pal nprocs 2 end
%maxcore 1000
%elprop Polar 1 end
* xyz 0 1
C   0.000000   0.000000  -0.528000
O   0.000000   0.000000   0.678000
H   0.000000   0.937000  -1.115000
H   0.000000  -0.937000  -1.115000
*
INP

cat > methyloxirane_vcd.inp <<'INP'
# (S)-methyloxirane: IR + VCD (analytic frequencies)
! B3LYP def2-SVP Opt Freq
%pal nprocs 2 end
%maxcore 1000
%freq DoVCD true end
* xyz 0 1
C  -1.2210 -0.1911  0.0970
C   0.0768  0.5339  0.1053
C   1.3766 -0.1867 -0.1294
O   0.7390  0.5803 -1.1630
H  -1.4715 -0.5241  1.1088
H  -1.1971 -1.0705 -0.5550
H  -2.0200  0.4700 -0.2523
H   0.0693  1.4300  0.7103
H   2.2779  0.2226  0.3092
H   1.3701 -1.2645 -0.2308
*
INP

cat > methyloxirane_ecd.inp <<'INP'
# (S)-methyloxirane: ECD (TD-DFT rotatory strengths) at the optimised structure
! B3LYP def2-SVP
%pal nprocs 2 end
%maxcore 1000
%tddft
  nroots 10
end
* xyzfile 0 1 methyloxirane_vcd.xyz
INP

for n in $JOBS; do
  timeout 1800 $ORCA $n.inp > $n.out 2>&1
  echo "$n exit $? $(grep -c 'ORCA TERMINATED NORMALLY' $n.out)"
done
grep -h -A12 "RAMAN SPECTRUM" ch2o_raman.out | head -16
grep -h -A16 "VCD SPECTRUM" methyloxirane_vcd.out | tail -18
grep -h -A14 "CD SPECTRUM" methyloxirane_ecd.out | head -32
