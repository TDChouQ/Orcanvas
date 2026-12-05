#!/bin/sh
# Inputs of the methods-section fixtures (ORCA 6.1.1). Needs ORCA (and XTBEXE for nothing here).
#   ORCA=/path/to/orca sh make_methods.sh
set -e
GEO='* xyz 0 1
O   0.000000   0.000000   0.117300
H   0.000000   0.757200  -0.469200
H   0.000000  -0.757200  -0.469200
*'
mk() { printf '%s\n%%pal nprocs 2 end\n%%maxcore 1000\n%s\n%s\n' "$2" "$3" "$GEO" > "$1.inp"; }
mk m1_cpcm_optfreq '! B3LYP D3BJ def2-SVP CPCM(water) Opt Freq TightSCF' ''
mk m2_smd_sp '! PBE0 D4 def2-TZVP SMD(water)' ''
mk m3_r2scan3c_optfreq '! r2SCAN-3c Opt Freq' ''
mk m4_wb97xd4_tda '! wB97X-D4 def2-TZVP' '%tddft nroots 5 tda true end'
mk m5_dlpno '! DLPNO-CCSD(T) def2-TZVP def2-TZVP/C TightPNO' ''
mk m6_m062x_opt '! M062X D3ZERO ma-def2-SVP Opt' ''
mk m7_pbe_freq '! PBE D3BJ def2-SVP Freq' ''
for f in m1_cpcm_optfreq m2_smd_sp m3_r2scan3c_optfreq m4_wb97xd4_tda m5_dlpno m6_m062x_opt m7_pbe_freq; do
    "$ORCA" "$f.inp" > "$f.out"
done
