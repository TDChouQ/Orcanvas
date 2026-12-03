%nprocshared=4
#p hf/sto-3g

ethane with atom labels, dummy atom and negative variable

0,1
C1
X2  C1  1.0
C3  C1  rcc  X2  90.0
H4  C1  rch  C3  ang  X2  0.0
H5  C1  rch  C3  ang  H4  120.0
H6  C1  rch  C3  ang  H4  -120.0
H7  C3  rch  C1  ang  H4  dih
H8  C3  rch  C1  ang  H4  -dih
H9  C3  rch  C1  ang  H4  180.0

rcc 1.54
rch 1.09
ang 110.0
dih 60.0

