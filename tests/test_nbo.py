"""NBO results: the layouts of NBO 3.1 (Gaussian) and NBO 6 / 7 (ORCA), and the NBO window.
The tables are written for these tests; the numbers are invented."""

import numpy as np

from orcanvas.io.nbo import parse_nbo

NBO7 = """
                N A T U R A L    A T O M I C   O R B I T A L   A N D
             N A T U R A L    B O N D   O R B I T A L   A N A L Y S I S
 Summary of Natural Population Analysis:

                                     Natural Population
             Natural    ---------------------------------------------
  Atom No    Charge        Core      Valence    Rydberg      Total
 --------------------------------------------------------------------
    O  1   -0.95000      1.99998     6.93000    0.02002     8.95000
    H  2    0.47500      0.00000     0.52000    0.00500     0.52500
    H  3    0.47500      0.00000     0.52000    0.00500     0.52500
 ====================================================================
  * Total *  0.00000      1.99998     7.97000    0.03002    10.00000

 SECOND ORDER PERTURBATION THEORY ANALYSIS OF FOCK MATRIX IN NBO BASIS

     Threshold for printing:   0.50 kcal/mol
                                                          E(2) E(NL)-E(L) F(L,NL)
      Donor (L) NBO              Acceptor (NL) NBO      kcal/mol   a.u.    a.u.
 ===============================================================================

 within unit  1
    4. LP ( 2) O  1            13. RY ( 1) H  2              1.25    2.10    0.046
    2. BD ( 1) O  1- H  2     121. RY (11) H  3             12.50    1.90    0.140

 NATURAL BOND ORBITALS (Summary):

                                                     Principal Delocalizations
           NBO                 Occupancy    Energy   (geminal,vicinal,remote)
 ===============================================================================
 Molecular unit  1  (H2O)
 ------ Lewis --------------------------------------
    1. CR ( 1) O  1             1.99998   -18.90000
    2. BD ( 1) O  1- H  2       1.99900    -0.70000  121(v)
 ------ non-Lewis ----------------------------------
   12. BD*( 1) O  1- H  2       0.00010     0.40000
          -------------------------------
                 Total Lewis    9.99000  ( 99.9000%)

 $CHOOSE
"""
NBO3 = """
             N A T U R A L   A T O M I C   O R B I T A L   A N D
 Summary of Natural Population Analysis:
    Atom  No    Charge         Core      Valence    Rydberg      Total
 -----------------------------------------------------------------------
      O    1   -0.30000      1.99990     6.29010    0.01000     8.30000
      H    2    0.30000      0.00000     0.69000    0.01000     0.70000
 =======================================================================
   * Total *    0.00000      1.99990     6.98010    0.02000     9.00000
 *******         Alpha spin orbitals         *******
 Summary of Natural Population Analysis:
      O    1   -0.65000      0.99995     3.64505    0.00500     4.65000
      H    2    0.15000      0.00000     0.34500    0.00500     0.35000
   * Total *   -0.50000      0.99995     3.99005    0.01000     5.00000
 Second Order Perturbation Theory Analysis of Fock Matrix in NBO Basis
 from unit  1 to unit  2
   3. LP (   1) O   1                /121. BD*(   1) O   1 - H   2            7.25    1.10    0.080
   4. 3C (   1) B   1 - B   2 - H   3/ 30. RY*(   1) H   3                    0.51    1.61    0.027
 *******         Beta  spin orbitals         *******
 Summary of Natural Population Analysis:
      O    1    0.35000      0.99995     2.64505    0.00500     3.65000
      H    2    0.15000      0.00000     0.34500    0.00500     0.35000
   * Total *    0.50000      0.99995     2.99005    0.01000     4.00000
 Natural Bond Orbitals (Summary):
     1. LP (   1) O   1                  0.99990    -0.50000   7(v)
 Deletion of NBOs:
     1. LP (   1) O   1                  0.90000    -0.40000
"""


def test_nbo7():
    r = parse_nbo(NBO7.splitlines())
    assert r.charges.tolist() == [-0.95, 0.475, 0.475] and r.spins is None
    a, b = r.interactions
    assert a.donor.label() == "LP(2) O1" and a.acceptor.label(0) == "RY(1) H1" and a.e2 == 1.25 and not a.between_units
    assert b.donor.atoms == (0, 1) and b.acceptor.number == 121 and b.e2 == 12.5 and b.fock == 0.14
    assert [(o.kind, o.occupancy) for o in r.orbitals] == [("CR", 1.99998), ("BD", 1.999), ("BD*", 0.0001)]


def test_nbo3_open_shell():
    r = parse_nbo(NBO3.splitlines())
    assert np.allclose(r.charges, [-0.3, 0.3]) and np.allclose(r.spins, [1.0, 0.0])
    a, b = r.interactions
    assert a.between_units and a.units == (1, 2) and a.spin == "alpha" and a.acceptor.number == 121
    assert b.donor.kind == "3C" and b.donor.atoms == (0, 1, 2)
    assert len(r.orbitals) == 1 and r.orbitals[0].spin == "beta" and r.orbitals[0].occupancy == 0.9999


def test_no_nbo():
    assert parse_nbo(["nothing here"]) is None


def test_in_an_orca_output(tmp_path):
    from pathlib import Path

    from orcanvas.io.orca_out import parse_orca_output

    src = (Path(__file__).parent / "data" / "orca611" / "h2o_optfreq.out").read_text()
    f = tmp_path / "h2o.out"
    mark = "ORCA TERMINATED NORMALLY"
    f.write_text(src.replace(mark, NBO7 + mark))
    r = parse_orca_output(f)
    assert r.terminated_normally and r.natural_charges.tolist() == [-0.95, 0.475, 0.475] and len(r.nbo.interactions) == 2


def test_window(qtbot, tmp_path):
    from orcanvas.gui.dialogs.nbo import NboDialog

    dlg = NboDialog()
    qtbot.addWidget(dlg)
    dlg.set_analysis(parse_nbo(NBO7.splitlines()), 1)
    assert dlg.pairs.rowCount() == 2 and dlg.pairs.item(0, 2).text() == "12.50"      # strongest first
    dlg.spin_min.setValue(5)
    assert dlg.pairs.rowCount() == 1
    seen = []
    dlg.atoms_selected.connect(seen.append)
    dlg.pairs.selectRow(0)
    assert seen[-1] == [0, 1, 2] and not dlg.chk_between.isEnabled()
    dlg.write_csv(tmp_path / "a.csv")
    assert "BD(1) O1–H2" in (tmp_path / "a.csv").read_text(encoding="utf-8-sig")
    dlg.set_analysis(parse_nbo(NBO3.splitlines()), 0)
    dlg.spin_min.setValue(0)
    dlg.chk_between.setChecked(True)
    assert dlg.pairs.rowCount() == 2 and not dlg.pairs.isColumnHidden(5)
    dlg.set_analysis(None)
    assert dlg.pairs.rowCount() == 0
