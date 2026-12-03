#!/bin/bash
# GOAT test fixture (ORCA 6.1.1 + xtb): conformers of ethylene glycol. Two cores, lowest priority.
cd "$(dirname "$0")"
renice -n 19 -p $$ >/dev/null
ORCA=${ORCA:-$(command -v orca)}
cat > glycol_goat.inp <<'INP'
# ethylene glycol: GOAT conformer search with GFN2-xTB
! GOAT XTB
%pal nprocs 2 end
%maxcore 1000
* xyz 0 1
O  -1.4150  -0.3940   0.2330
C  -0.6890   0.7720  -0.1310
C   0.6890   0.7720   0.1310
O   1.4150  -0.3940  -0.2330
H  -2.3150  -0.2050  -0.0520
H  -1.1490   1.6400   0.3570
H  -0.6380   0.8980  -1.2190
H   1.1490   1.6400  -0.3570
H   0.6380   0.8980   1.2190
H   2.3150  -0.2050   0.0520
*
INP
timeout 3600 $ORCA glycol_goat.inp > glycol_goat.out 2>&1
echo "glycol_goat exit $? $(grep -c 'ORCA TERMINATED NORMALLY' glycol_goat.out)"
grep -A8 "Final ensemble info" glycol_goat.out
ls -la
