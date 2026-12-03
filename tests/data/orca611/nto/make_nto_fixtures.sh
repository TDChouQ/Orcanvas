#!/bin/bash
# Test fixtures for natural transition orbitals, TD-DFT densities and UHF natural orbitals
# (ORCA 6.1.1). Two cores, lowest priority, one job at a time.
cd "$(dirname "$0")"
renice -n 19 -p $$ >/dev/null
ORCA=${ORCA:-$(command -v orca)}
JOBS=${JOBS:-"ch2o_nto ch3_uno"}

cat > ch2o_nto.inp <<'INP'
# formaldehyde: TD-DFT with natural transition orbitals for the first three states
! B3LYP def2-SVP TightSCF KeepDens
%pal nprocs 2 end
%maxcore 1000
%tddft
  nroots 4
  DoNTO true
  NTOStates 1,2,3
end
* xyz 0 1
C   0.000000   0.000000  -0.528000
O   0.000000   0.000000   0.677000
H   0.000000   0.937000  -1.110000
H   0.000000  -0.937000  -1.110000
*
INP

cat > ch3_uno.inp <<'INP'
# methyl radical: UKS with UHF natural orbitals (written to ch3_uno.uno)
! UKS B3LYP def2-SVP TightSCF UNO
%pal nprocs 2 end
%maxcore 1000
* xyz 0 2
C   0.000000   0.000000   0.000000
H   0.000000   1.079000   0.000000
H   0.934000  -0.539500   0.000000
H  -0.934000  -0.539500   0.000000
*
INP

for n in $JOBS; do
  timeout 1800 $ORCA $n.inp > $n.out 2>&1
  echo "$n exit $? $(grep -c 'ORCA TERMINATED NORMALLY' $n.out)"
done
ls -la
