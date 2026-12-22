"""Gaussian outputs and formatted checkpoint files.

The files read here are written by the tests themselves (layout as Gaussian prints it, invented
numbers); no output of the program is in the repository. With ``ORCANVAS_GAUSSIAN_SAMPLES`` set to a
folder of real ``.log`` / ``.fchk`` pairs, these are compared with each other as well.
"""

import os
from pathlib import Path

import numpy as np
import pytest

from orcanvas.core.units import BOHR_TO_ANGSTROM
from orcanvas.io.gaussian_log import is_gaussian_output, parse_gaussian_text
from orcanvas.io.outputs import parse_output
from orcanvas.io.registry import UnsupportedFileError, load_file

DATA = Path(__file__).parent / "data"
HEAD = """ Entering Gaussian System, Link 0=g16
 Entering Link 1 = l1.exe PID=      1.
 Gaussian 16:  ES64L-G16RevC.01  3-Jul-2019
 ----------------------------------------------------------------------
 {route}
 ----------------------------------------------------------------------
 Charge =  {q} Multiplicity = {m}
"""
END = " Normal termination of Gaussian 16 at Mon Jan  1 00:00:00 2024.\n"
NUMBERS = {"H": 1, "C": 6, "N": 7, "O": 8}


def head(route="#p hf/3-21g", q=0, m=1):
    return HEAD.format(route=route, q=q, m=m)


def orientation(symbols, xyz, title="Standard"):
    bar = " " + "-" * 69 + "\n"
    rows = "".join(f"{i + 1:7d}{NUMBERS[s]:11d}{0:12d}    {x:12.6f}{y:12.6f}{z:12.6f}\n"
                   for i, (s, (x, y, z)) in enumerate(zip(symbols, xyz)))
    return (f"{title + ' orientation:':>46}\n" + bar + " Center     Atomic      Atomic             Coordinates (Angstroms)\n"
            " Number     Number       Type             X           Y           Z\n" + bar + rows + bar)


def scf(e, name="RHF"):
    return f" SCF Done:  E({name}) = {e:15.10f}     A.U. after    8 cycles\n"


WATER = ["O", "H", "H"], np.array([[0.0, 0.0, 0.12], [0.0, 0.76, -0.47], [0.0, -0.76, -0.47]])


def test_optimisation_and_frequencies():
    sym, xyz = WATER
    conv = """         Item               Value     Threshold  Converged?
 Maximum Force            0.000012     0.000450     YES
 RMS     Force            0.000008     0.000300     YES
 Maximum Displacement     0.002100     0.001800     NO 
 RMS     Displacement     0.000500     0.001200     YES
"""
    freq = """                      1                      2                      3
                     A1                     A1                     B2
 Frequencies --   -150.2500              3800.1000              3900.2000
 Red. masses --      1.0800                 1.0400                 1.0800
 Frc consts  --      1.7000                 8.9000                 9.7000
 IR Inten    --     70.0000                 1.5000                20.2500
  Atom  AN      X      Y      Z        X      Y      Z        X      Y      Z
     1   8     0.00   0.00   0.07     0.00   0.00   0.05     0.00   0.07   0.00
     2   1     0.00  -0.43  -0.56     0.00   0.61  -0.36     0.00  -0.56   0.43
     3   1     0.00   0.43  -0.56     0.00  -0.61  -0.36     0.00  -0.56  -0.43

 -------------------
 Temperature   298.150 Kelvin.  Pressure   1.00000 Atm.
 Atom     1 has atomic number  8 and mass  15.99491
 Atom     2 has atomic number  1 and mass   1.00783
 Atom     3 has atomic number  1 and mass   1.00783
 Rotational symmetry number  2.
 Zero-point correction=                           0.021000 (Hartree/Particle)
 Thermal correction to Gibbs Free Energy=         0.003000
 Sum of electronic and thermal Enthalpies=            -75.560000
 Sum of electronic and thermal Free Energies=         -75.582000
"""
    text = (head("#p hf/3-21g opt freq") + orientation(sym, xyz) + scf(-75.58) + conv
            + orientation(sym, xyz * 1.01) + scf(-75.585) + conv + " Optimization completed.\n"
            + orientation(sym, xyz * 1.01) + scf(-75.585)
            + " Alpha  occ. eigenvalues --  -20.43000-101.30000  -0.67000\n Alpha virt. eigenvalues --    0.26000   0.36000\n"
            + freq + END)
    r = parse_gaussian_text(text)
    assert r.program == "Gaussian" and r.version == "16 Rev. C.01" and r.terminated_normally
    assert len(r.geometries) == 2 and r.energies == [-75.58, -75.585] and r.final_energy == -75.585
    assert r.opt_status == "converged" and len(r.opt_cycles) == 2
    assert r.opt_cycles[0].criteria["max_step"] == (0.0018, False)
    # columns that ran together are taken apart
    assert np.allclose(r.orbitals.energy_alpha, [-20.43, -101.3, -0.67, 0.26, 0.36])
    assert r.orbitals.first_number == 1 and r.orbitals.occ_alpha.tolist() == [2, 2, 2, 0, 0]
    v = r.vibrations
    assert v.frequencies.shape == (9,) and np.allclose(v.frequencies[-3:], [-150.25, 3800.1, 3900.2])
    assert np.allclose(v.ir_intensity[-3:], [70, 1.5, 20.25]) and v.modes[-1, 1, 1] < 0
    assert r.symmetry_number == 2 and r.zpe == 0.021 and np.allclose(v.masses, [15.99491, 1.00783, 1.00783])
    assert r.enthalpy == -75.56 and r.gibbs_energy == -75.582


def _peroxide(angle):
    a = np.radians(angle)
    return ["O", "O", "H", "H"], np.array([[0, 0.7, 0], [0, -0.7, 0], [0.9, 0.9, 0],
                                           [0.9 * np.cos(a), -0.9, 0.9 * np.sin(a)]])


def test_relaxed_scan_reads_the_optimised_points_only():
    text = head("#p hf/3-21g opt=modredundant nosymm freq") + """ The following ModRedundant input section has been read:
 D       3       1       2       4 S   3 20.0000

"""
    k = 0
    for point, angle in enumerate((100, 120, 140, 160), 1):
        for shift in (0.0, 0.5):                       # two optimisation steps per point
            sym, xyz = _peroxide(angle + shift * (point != 1))
            xyz[2, 0] += 0.001 * k
            k += 1
            text += orientation(sym, xyz, "Input") + scf(-150.0 - 0.001 * point - shift * 1e-4)
            text += f" Step number   {k}   out of a maximum of   20 on scan point     {point} out of     4\n"
        text += " Optimization completed.\n"
    # the check of the stationary point after the frequencies says "completed" once more
    text += " Step number   1   out of a maximum of    2 on scan point     1 out of     4\n Optimization completed.\n" + END
    r = parse_gaussian_text(text)
    (p,) = r.scan_parameters
    assert p.kind == "dihedral" and p.atoms == (2, 0, 1, 3) and p.steps == 4 and len(p.values) == 4
    assert np.allclose(np.abs(np.diff(p.values)), 20, atol=0.6)
    assert np.allclose(p.energies, [-150.00105, -150.00205, -150.00305, -150.00405])
    assert r.scan_steps == [1, 3, 5, 7]


def test_rigid_scan_with_two_variables(tmp_path):
    sym, xyz = WATER
    text, rows = head("#p hf/3-21g scan"), ""
    for k, (d, a) in enumerate([(d, a) for a in (100.0, 105.0) for d in (0.9, 1.0, 1.1)]):
        text += orientation(sym, xyz * d + a * 1e-4) + scf(-75.0 - 0.01 * k)
        rows += f"{k + 1:5d}{d:11.4f}{a:11.4f}{-75.0 - 0.01 * k:13.5f}\n"
    text += (" Summary of the potential surface scan:\n   N       r          a          SCF    \n"
             " ----  ---------  ---------  -----------\n" + rows + " ----  ---------  ---------  -----------\n" + END)
    f = tmp_path / "scan.log"
    f.write_text(text)
    doc = load_file(f)
    assert doc.kind == "gaussian_log" and doc.scan2d is not None and len(doc.frames) == 6
    assert [p.kind for p in doc.scan_parameters] == ["r", "a"] and [p.steps for p in doc.scan_parameters] == [3, 2]
    assert np.allclose(doc.scan2d[1], [-75, -75.01, -75.02, -75.03, -75.04, -75.05])


def test_irc_runs_from_reverse_to_forward(tmp_path):
    sym, xyz = WATER
    e = {0: -75.0, 1: -75.01, 2: -75.03, -1: -75.02, -2: -75.05}

    def structure(k):
        return orientation(sym, xyz * (1 + 0.01 * k), "Input") + scf(e[k])

    def point(n, path, x):
        s = f" Point Number:   {n}          Path Number:   {path}\n"
        return s + (f"   NET REACTION COORDINATE UP TO THIS POINT = {x:10.5f}\n" if n else "")

    text = head("#p hf/3-21g irc=calcfc") + structure(0) + point(0, 1, 0)
    for k in (1, 2):
        text += f" Point Number  {k} in FORWARD path direction.\n" + structure(k) + point(k, 1, 0.1 * k)
    text += " Beginning calculation of the REVERSE path.\n"
    for k in (1, 2):
        text += f" Point Number  {k} in REVERSE path direction.\n" + structure(-k) + point(k, 2, 0.1 * k)
    f = tmp_path / "irc.log"
    f.write_text(text + END)
    doc = load_file(f)
    rp = doc.reaction_path
    assert rp.kind == "irc" and rp.x_unit == "bohr_mw" and rp.ts_point == 2
    assert np.allclose(rp.x, [-0.2, -0.1, 0, 0.1, 0.2]) and np.allclose(rp.energies, [-75.05, -75.02, -75.0, -75.01, -75.03])
    assert np.allclose(doc.frames[0].molecule.coords, xyz * 0.98)


def test_charges_states_nmr_and_failure():
    sym, xyz = WATER
    text = (head("#p ub3lyp/6-31g(d) td nmr", m=2) + orientation(sym, xyz) + scf(-76.0, "UB3LYP")
            + " S**2 before annihilation     0.7540,   after     0.7500\n"
            + """ Excited State   1:  2.010-A"     4.1000 eV  302.40 nm  f=0.0123  <S**2>=0.760
      5 ->  6         0.70000
 Mulliken charges and spin densities:
               1          2
     1  O   -0.700000   1.050000
     2  H    0.350000  -0.025000
     3  H    0.350000  -0.025000
 Sum of Mulliken charges =   0.00000   1.00000
 SCF GIAO Magnetic shielding tensor (ppm):
      1  O    Isotropic =   320.5000   Anisotropy =    40.1000
   XX=   300.0000   YX=     0.0000   ZX=     0.0000
      2  H    Isotropic =    31.2000   Anisotropy =    19.0000
      3  H    Isotropic =    31.2000   Anisotropy =    19.0000
 ESP charges:
               1
     1  O   -0.800000
     2  H    0.400000
     3  H    0.400000
 Convergence failure -- run terminated.
 Error termination via Lnk1e in l502.exe at Mon Jan  1 00:00:00 2024.
""")
    r = parse_gaussian_text(text)
    assert not r.terminated_normally and r.errors[0].code == "scf_not_converged"
    assert r.excited_states[0].energy_ev == 4.1 and r.excited_states[0].fosc == 0.0123
    assert r.mulliken_spins[0] == 1.05 and r.esp_charges.tolist() == [-0.8, 0.4, 0.4] and r.s2 == 0.754
    assert [s.isotropic for s in r.nmr_shieldings] == [320.5, 31.2, 31.2]


def test_correlated_energy_and_archive():
    sym, xyz = WATER
    text = (head("#p ccsd(t)/6-31g(d)") + orientation(sym, xyz) + scf(-76.0)
            + " E2 =    -0.1500000000D+00 EUMP2 =    -0.76150000000000D+02\n CCSD(T)= -0.76180000000D+02\n"
            + " 1\\1\\GINC-X\\SP\\RCCSD(T)-FC\\6-31G(d)\\H2O1\\X\\01-Jan-2024\\0\\\\#p\\\\t\\\\0,1\\O\\\\HF=-76.0\\M\n"
            + " P2=-76.15\\CCSD(T)=-76.18\\@\n" + END)
    assert parse_gaussian_text(text).final_energy == pytest.approx(-76.18)


def test_which_program(tmp_path):
    assert is_gaussian_output(head()) and not is_gaussian_output("* O   R   C   A *")
    f = tmp_path / "x.log"
    f.write_text("just a log\n")
    with pytest.raises(UnsupportedFileError):
        load_file(f)
    assert parse_output(DATA / "orca611" / "h2o_optfreq.out").program == "ORCA"


# ---------------------------------------------------------------------------------- .fchk
def _record(name, a, kind="R"):
    a = np.asarray(a).ravel()
    per, fmt = (5, "{:16.8E}") if kind == "R" else (6, "{:12d}")
    rows = "".join("".join(fmt.format(x) for x in a[k:k + per]) + "\n" for k in range(0, len(a), per))
    return f"{name:<40}   {kind}   N={len(a):12d}\n{rows}"


def _write_fchk(path, doc):
    """A formatted checkpoint file with the wave function of ``doc`` (shells s, p, d ... pure)."""
    wf, mol = doc.wavefunction, doc.molecule
    types, nprim, atoms, exps, coefs = [], [], [], [], []
    for s in wf.shells:
        types.append(-s.l if s.l > 1 else s.l)
        nprim.append(len(s.exponents))
        atoms.append(s.atom + 1)
        exps += list(s.exponents)
        coefs += list(s.coefs)
    text = "test\nSP        RHF                           test\n"
    text += f"{'Charge':<40}   I     {mol.charge:12d}\n{'Multiplicity':<40}   I     {mol.multiplicity:12d}\n"
    na, nb = (int(round(x.sum())) for x in ((wf.occ_alpha > 0), (wf.occ_beta if wf.occ_beta is not None else wf.occ_alpha > 0)))
    text += f"{'Number of alpha electrons':<40}   I     {na:12d}\n{'Number of beta electrons':<40}   I     {nb:12d}\n"
    text += _record("Atomic numbers", [NUMBERS[s] for s in mol.symbols], "I")
    text += _record("Current cartesian coordinates", mol.coords / BOHR_TO_ANGSTROM)
    text += _record("Shell types", types, "I") + _record("Number of primitives per shell", nprim, "I")
    text += _record("Shell to atom map", atoms, "I") + _record("Primitive exponents", exps)
    text += _record("Contraction coefficients", coefs)
    text += f"{'Total Energy':<40}   R     {-1.25:22.15E}\n"
    orb = doc.result.orbitals
    text += _record("Alpha Orbital Energies", orb.energy_alpha)
    text += _record("Alpha MO coefficients", wf.coefficients("alpha"))
    path.write_text(text)


def test_fchk_round_trip(tmp_path):
    src = _molden_document()
    f = tmp_path / "w.fchk"
    _write_fchk(f, src)
    doc = load_file(f)
    assert doc.kind == "gaussian_fchk" and doc.result.final_energy == -1.25 and doc.wavefunction is not None
    assert np.allclose(doc.molecule.coords, src.molecule.coords, atol=1e-6)
    c, s = doc.wavefunction.coefficients("alpha"), doc.wavefunction.overlap_matrix()
    assert np.allclose(c @ s @ c.T, np.eye(len(c)), atol=1e-5)
    a = src.wavefunction.orbital_cube(4, "alpha", points=20).volumes[0]
    b = doc.wavefunction.orbital_cube(4, "alpha", points=20).volumes[0]
    assert np.allclose(np.abs(a), np.abs(b), atol=1e-4)


def test_fchk_truncated(tmp_path):
    f = tmp_path / "w.fchk"
    _write_fchk(f, _molden_document())
    f.write_text(f.read_text()[:2500])
    with pytest.raises(Exception, match="w.fchk"):
        load_file(f)


def _molden_document():
    """Water in a one-s-per-atom, one-p, one-d basis with orthonormal made-up orbitals."""
    from orcanvas.core.gto import Shell, Wavefunction, solid_harmonic
    from orcanvas.core.molecule import Molecule
    from orcanvas.io.orca_types import OrbitalSet, OrcaResult
    from orcanvas.io.registry import Document

    mol = Molecule(WATER[0], WATER[1])
    p = [solid_harmonic(1, 1), solid_harmonic(1, -1), solid_harmonic(1, 0)]
    d = [solid_harmonic(2, m) for m in (0, 1, -1, 2, -2)]
    f = [solid_harmonic(3, m) for m in (0, 1, -1, 2, -2, 3, -3)]
    shells = [Shell(0, 0, np.array([5.0, 1.0]), np.array([0.4, 0.7]), [solid_harmonic(0, 0)]),
              Shell(0, 1, np.array([1.1]), np.array([1.0]), p), Shell(0, 2, np.array([0.9]), np.array([1.0]), d),
              Shell(0, 3, np.array([1.2]), np.array([1.0]), f),
              Shell(1, 0, np.array([0.8]), np.array([1.0]), [solid_harmonic(0, 0)]),
              Shell(2, 0, np.array([0.8]), np.array([1.0]), [solid_harmonic(0, 0)])]
    n = sum(s.size for s in shells)
    s = Wavefunction(mol, shells, np.eye(n), np.ones(n)).overlap_matrix()
    w, u = np.linalg.eigh(s)
    q, _ = np.linalg.qr(np.random.default_rng(1).normal(size=(n, n)))
    c = q @ (u @ np.diag(w ** -0.5) @ u.T)
    occ = np.where(np.arange(n) < 5, 2.0, 0.0)
    energies = np.linspace(-20, 5, n)
    return Document(path=Path("w.molden"), kind="molden", molecule=mol,
                    result=OrcaResult(geometries=[mol], orbitals=OrbitalSet(occ, energies, first_number=1)),
                    wavefunction=Wavefunction(mol, shells, c, occ))


SAMPLES = os.environ.get("ORCANVAS_GAUSSIAN_SAMPLES", "")


@pytest.mark.skipif(not SAMPLES, reason="ORCANVAS_GAUSSIAN_SAMPLES not set")
def test_real_log_and_fchk_agree():
    n = 0
    for log in sorted(Path(SAMPLES).glob("*.log")):
        fchk = log.with_suffix(".fchk")
        if not fchk.exists() or fchk.stat().st_size < 1000:
            continue
        a, b = load_file(log), load_file(fchk)
        if a.reaction_path is not None:
            continue
        n += 1
        assert a.result.final_energy == pytest.approx(b.result.final_energy, abs=2e-7), log.name
        assert np.allclose(a.result.mulliken_charges, b.result.mulliken_charges, atol=2e-6), log.name
        assert b.wavefunction.norm_error() < 1e-6, log.name
        if b.vibrations is not None and a.vibrations is not None:
            assert np.allclose(a.vibrations.frequencies, b.vibrations.frequencies, atol=0.02), log.name
    assert n
