#!/bin/bash
# Test fixtures for Orcanvas reaction paths: HCN -> HNC with GFN2-xTB (NEB-TS, then IRC).
# One core, lowest priority. Run in a scratch folder.
cd "$(dirname "$0")"
# xtb from conda; ORCA looks for it through XTBEXE (or otool_xtb next to the ORCA binaries)
export XTBEXE=${XTBEXE:-$(command -v xtb)}
export OMP_NUM_THREADS=1
renice -n 19 -p $$ >/dev/null
ORCA=${ORCA:-$(command -v orca)}  # full path: ORCA needs it for parallel runs
cat > hnc.xyz <<'X'
3
HNC
C 0.000 0.000 0.000
N 0.000 0.000 1.170
H 0.000 0.000 2.170
X
cat > hcn_nebts.inp <<'INP'
! XTB2 NEB-TS
%pal nprocs 1 end
%neb
  NEB_End_XYZFile "hnc.xyz"
  NImages 8
  PreOpt_Ends true
end
* xyz 0 1
C 0.000 0.000 0.000
N 0.000 0.000 1.160
H 0.000 0.000 -1.070
*
INP
timeout 600 $ORCA hcn_nebts.inp > hcn_nebts.out 2>&1
echo "neb exit $?"; grep -E "PATH SUMMARY|<= CI|<= TS" hcn_nebts.out | tail -4
cat > hcn_irc.inp <<'INP'
! XTB2 IRC
%pal nprocs 1 end
%irc
  MaxIter 60
  InitHess calc_numfreq
end
* xyzfile 0 1 hcn_nebts_NEB-TS_converged.xyz
INP
timeout 600 $ORCA hcn_irc.inp > hcn_irc.out 2>&1
echo "irc exit $?"; grep -E "IRC PATH SUMMARY|<= TS" hcn_irc.out | tail -3
ls -la hcn_*
# forward-only IRC from a TS guess (ORCA then writes only _IRC_F_trj.xyz, no _IRC_Full_trj.xyz)
cat > hcn_irc_fwd.inp <<'INP'
! XTB2 IRC
%pal nprocs 1 end
%irc
  MaxIter 30
  Direction forward
  InitHess calc_numfreq
end
* xyz 0 1
C 0.000000 0.000000 0.000000
N 0.000000 0.000000 1.190000
H 1.130000 0.000000 0.620000
*
INP
timeout 600 $ORCA hcn_irc_fwd.inp > hcn_irc_fwd.out 2>&1

# plain NEB and NEB-CI (no TS search): their PATH SUMMARY tables differ from NEB-TS
for kind in NEB NEB-CI; do
  stem=hcn_$(echo $kind | tr 'A-Z-' 'a-z_')
  cat > $stem.inp <<INP
! XTB2 $kind
%pal nprocs 1 end
%neb
  NEB_End_XYZFile "hnc.xyz"
  NImages 8
  PreOpt_Ends true
end
* xyz 0 1
C 0.000 0.000 0.000
N 0.000 0.000 1.160
H 0.000 0.000 -1.070
*
INP
  timeout 600 $ORCA $stem.inp > $stem.out 2>&1
  echo "$kind exit $?"; grep -E "PATH SUMMARY|<= CI" $stem.out | tail -3
done
