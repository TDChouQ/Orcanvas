"""Generate src/orcanvas/builder/fragments.json: substituent templates from SMILES.

Run once offline (needs RDKit): ``python tools/make_fragments.py``. Each SMILES marks the
bond to the parent with ``[H:1]``; the structure is embedded (ETKDGv3, fixed seed) and
optimised with MMFF94, then placed like the hand-made templates in groups.py: the attaching
atom at the origin and the marked H (the parent's side) along −z, the H removed.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from rdkit import Chem
from rdkit.Chem import AllChem

# (name, category, SMILES with [H:1] on the attaching atom)
FRAGMENTS = [
    # alkyl
    ("nPr", "alkyl", "[H:1]CCC"), ("nBu", "alkyl", "[H:1]CCCC"), ("iBu", "alkyl", "[H:1]CC(C)C"),
    ("sBu", "alkyl", "[H:1]C(C)CC"), ("neopentyl", "alkyl", "[H:1]CC(C)(C)C"), ("nHex", "alkyl", "[H:1]CCCCCC"),
    ("allyl", "alkyl", "[H:1]CC=C"), ("propargyl", "alkyl", "[H:1]CC#C"), ("CH2F", "alkyl", "[H:1]CF"),
    ("CHF2", "alkyl", "[H:1]C(F)F"), ("CH2Cl", "alkyl", "[H:1]CCl"), ("CH2Br", "alkyl", "[H:1]CBr"),
    ("CCl3", "alkyl", "[H:1]C(Cl)(Cl)Cl"), ("CH2CF3", "alkyl", "[H:1]CC(F)(F)F"), ("C2F5", "alkyl", "[H:1]C(F)(F)C(F)(F)F"),
    ("CH2CN", "alkyl", "[H:1]CC#N"), ("CH2CH2OH", "alkyl", "[H:1]CCO"),
    # rings (saturated)
    ("cyclobutyl", "ring", "[H:1]C1CCC1"), ("cycloheptyl", "ring", "[H:1]C1CCCCCC1"),
    ("1-adamantyl", "ring", "[H:1]C12CC3CC(CC(C3)C1)C2"), ("2-tetrahydrofuranyl", "ring", "[H:1]C1CCCO1"),
    ("4-tetrahydropyranyl", "ring", "[H:1]C1CCOCC1"), ("oxiranyl", "ring", "[H:1]C1CO1"),
    # aryl
    ("2-naphthyl", "aryl", "[H:1]c1ccc2ccccc2c1"), ("9-anthryl", "aryl", "[H:1]c1c2ccccc2cc2ccccc12"),
    ("4-biphenylyl", "aryl", "[H:1]c1ccc(-c2ccccc2)cc1"), ("mesityl", "aryl", "[H:1]c1c(C)cc(C)cc1C"),
    ("2,6-diisopropylphenyl", "aryl", "[H:1]c1c(C(C)C)cccc1C(C)C"), ("3,5-(CF3)2C6H3", "aryl", "[H:1]c1cc(C(F)(F)F)cc(C(F)(F)F)c1"),
    ("4-fluorophenyl", "aryl", "[H:1]c1ccc(F)cc1"), ("4-chlorophenyl", "aryl", "[H:1]c1ccc(Cl)cc1"),
    ("4-bromophenyl", "aryl", "[H:1]c1ccc(Br)cc1"), ("4-nitrophenyl", "aryl", "[H:1]c1ccc([N+](=O)[O-])cc1"),
    ("4-cyanophenyl", "aryl", "[H:1]c1ccc(C#N)cc1"), ("4-(CF3)phenyl", "aryl", "[H:1]c1ccc(C(F)(F)F)cc1"),
    ("4-aminophenyl", "aryl", "[H:1]c1ccc(N)cc1"), ("4-(NMe2)phenyl", "aryl", "[H:1]c1ccc(N(C)C)cc1"),
    ("2-tolyl", "aryl", "[H:1]c1ccccc1C"), ("3-tolyl", "aryl", "[H:1]c1cccc(C)c1"),
    # heteroaryl
    ("3-thienyl", "heteroaryl", "[H:1]c1ccsc1"), ("3-furyl", "heteroaryl", "[H:1]c1ccoc1"),
    ("2-pyrrolyl", "heteroaryl", "[H:1]c1ccc[nH]1"), ("1-pyrrolyl", "heteroaryl", "[H:1]n1cccc1"),
    ("1-imidazolyl", "heteroaryl", "[H:1]n1ccnc1"), ("2-imidazolyl", "heteroaryl", "[H:1]c1ncc[nH]1"),
    ("1-pyrazolyl", "heteroaryl", "[H:1]n1cccn1"), ("1,2,3-triazol-1-yl", "heteroaryl", "[H:1]n1ccnn1"),
    ("2-pyrimidinyl", "heteroaryl", "[H:1]c1ncccn1"), ("2-pyrazinyl", "heteroaryl", "[H:1]c1cnccn1"),
    ("2-quinolyl", "heteroaryl", "[H:1]c1ccc2ccccc2n1"), ("1-indolyl", "heteroaryl", "[H:1]n1ccc2ccccc21"),
    ("3-indolyl", "heteroaryl", "[H:1]c1c[nH]c2ccccc12"), ("2-benzothiazolyl", "heteroaryl", "[H:1]c1nc2ccccc2s1"),
    ("2-benzoxazolyl", "heteroaryl", "[H:1]c1nc2ccccc2o1"), ("2-benzimidazolyl", "heteroaryl", "[H:1]c1nc2ccccc2[nH]1"),
    ("9-carbazolyl", "heteroaryl", "[H:1]n1c2ccccc2c2ccccc21"),
    # oxygen
    ("OEt", "oxygen", "[H:1]OCC"), ("OiPr", "oxygen", "[H:1]OC(C)C"), ("OtBu", "oxygen", "[H:1]OC(C)(C)C"),
    ("OPh", "oxygen", "[H:1]Oc1ccccc1"), ("OBn", "oxygen", "[H:1]OCc1ccccc1"), ("OCH2CF3", "oxygen", "[H:1]OCC(F)(F)F"),
    ("OCOOCH3", "oxygen", "[H:1]OC(=O)OC"), ("OCOCF3", "oxygen", "[H:1]OC(=O)C(F)(F)F"), ("OCHO", "oxygen", "[H:1]OC=O"),
    ("OMs", "oxygen", "[H:1]OS(C)(=O)=O"), ("OTs", "oxygen", "[H:1]OS(=O)(=O)c1ccc(C)cc1"),
    ("OTf", "oxygen", "[H:1]OS(=O)(=O)C(F)(F)F"), ("OTMS", "oxygen", "[H:1]O[Si](C)(C)C"),
    ("OTBS", "oxygen", "[H:1]O[Si](C)(C)C(C)(C)C"), ("OPOF2", "oxygen", "[H:1]OP(=O)(F)F"),
    ("OCH2CH2OCH3", "oxygen", "[H:1]OCCOC"),
    # nitrogen
    ("NEt2", "nitrogen", "[H:1]N(CC)CC"), ("NHPh", "nitrogen", "[H:1]Nc1ccccc1"), ("NPh2", "nitrogen", "[H:1]N(c1ccccc1)c1ccccc1"),
    ("pyrrolidino", "nitrogen", "[H:1]N1CCCC1"), ("piperazino", "nitrogen", "[H:1]N1CCNCC1"),
    ("NHBoc", "nitrogen", "[H:1]NC(=O)OC(C)(C)C"), ("NHNH2", "nitrogen", "[H:1]NN"), ("NCO", "nitrogen", "[H:1]N=C=O"),
    ("NCS", "nitrogen", "[H:1]N=C=S"), ("NC (isocyano)", "nitrogen", "[H:1][N+]#[C-]"), ("phthalimido", "nitrogen", "[H:1]N1C(=O)c2ccccc2C1=O"),
    ("NHSO2CH3", "nitrogen", "[H:1]NS(C)(=O)=O"), ("N=CH2", "nitrogen", "[H:1]N=C"),
    # carbonyl
    ("COCl", "carbonyl", "[H:1]C(Cl)=O"), ("COF", "carbonyl", "[H:1]C(F)=O"), ("CONMe2", "carbonyl", "[H:1]C(=O)N(C)C"),
    ("COOEt", "carbonyl", "[H:1]C(=O)OCC"), ("COOtBu", "carbonyl", "[H:1]C(=O)OC(C)(C)C"), ("COPh", "carbonyl", "[H:1]C(=O)c1ccccc1"),
    ("COCF3", "carbonyl", "[H:1]C(=O)C(F)(F)F"), ("CH2COOH", "carbonyl", "[H:1]CC(=O)O"), ("CONHPh", "carbonyl", "[H:1]C(=O)Nc1ccccc1"),
    ("C(=NH)NH2", "carbonyl", "[H:1]C(=N)N"),
    # sulfur
    ("SPh", "sulfur", "[H:1]Sc1ccccc1"), ("SO2CH3", "sulfur", "[H:1]S(C)(=O)=O"), ("SO2Ph", "sulfur", "[H:1]S(=O)(=O)c1ccccc1"),
    ("SO2NH2", "sulfur", "[H:1]S(N)(=O)=O"), ("SO2Cl", "sulfur", "[H:1]S(Cl)(=O)=O"), ("SO2F", "sulfur", "[H:1]S(F)(=O)=O"),
    ("SO2CF3", "sulfur", "[H:1]S(=O)(=O)C(F)(F)F"), ("S(O)CH3", "sulfur", "[H:1][S](C)=O"), ("SCN", "sulfur", "[H:1]SC#N"),
    # phosphorus, silicon, boron
    ("PMe2", "p_si_b", "[H:1]P(C)C"), ("P(O)(OEt)2", "p_si_b", "[H:1]P(=O)(OCC)OCC"), ("P(O)Ph2", "p_si_b", "[H:1]P(=O)(c1ccccc1)c1ccccc1"),
    ("PO3H2", "p_si_b", "[H:1]P(=O)(O)O"), ("POF2", "p_si_b", "[H:1]P(=O)(F)F"), ("PF2", "p_si_b", "[H:1]P(F)F"),
    ("SiEt3", "p_si_b", "[H:1][Si](CC)(CC)CC"), ("TIPS", "p_si_b", "[H:1][Si](C(C)C)(C(C)C)C(C)C"),
    ("TBS", "p_si_b", "[H:1][Si](C)(C)C(C)(C)C"), ("Si(OMe)3", "p_si_b", "[H:1][Si](OC)(OC)OC"), ("SiF3", "p_si_b", "[H:1][Si](F)(F)F"),
    ("B(OH)2", "p_si_b", "[H:1]B(O)O"), ("Bpin", "p_si_b", "[H:1]B1OC(C)(C)C(C)(C)O1"), ("B(OMe)2", "p_si_b", "[H:1]B(OC)OC"),
    ("BF2", "p_si_b", "[H:1]B(F)F"),
    # electrolyte-type rings (carbonates, sulfones, lactones) as substituents
    ("EC-4-yl", "ring", "[H:1]C1COC(=O)O1"), ("2-oxo-1,3-dioxol-4-yl (VC)", "ring", "[H:1]C1=COC(=O)O1"),
    ("sulfolan-3-yl", "ring", "[H:1]C1CCS(=O)(=O)C1"), ("γ-butyrolacton-4-yl", "ring", "[H:1]C1CCC(=O)O1"),
]


def make(smiles: str) -> list[tuple[str, float, float, float]]:
    base = Chem.MolFromSmiles(smiles.replace("[H:1]", "[*:1]"))
    if base is None:
        raise RuntimeError(f"bad SMILES: {smiles}")
    for a in base.GetAtoms():
        if a.GetAtomMapNum() == 1:
            a.SetAtomicNum(1)                  # the marked bond becomes an H while embedding
            a.SetNoImplicit(True)
    Chem.SanitizeMol(base)
    mol = Chem.AddHs(base)
    params = AllChem.ETKDGv3()
    params.randomSeed = 7
    if AllChem.EmbedMolecule(mol, params) != 0:
        raise RuntimeError(f"embedding failed: {smiles}")
    if AllChem.MMFFHasAllMoleculeParams(mol):
        AllChem.MMFFOptimizeMolecule(mol, maxIters=2000)
    else:
        AllChem.UFFOptimizeMolecule(mol, maxIters=2000)
    xyz = mol.GetConformer().GetPositions()
    mark = next(a.GetIdx() for a in mol.GetAtoms() if a.GetAtomMapNum() == 1)
    attach = mol.GetAtomWithIdx(mark).GetNeighbors()[0].GetIdx()
    x = xyz - xyz[attach]
    d = x[mark] / np.linalg.norm(x[mark])
    target = np.array([0.0, 0.0, -1.0])
    v = np.cross(d, target)
    s, c = float(np.linalg.norm(v)), float(d @ target)
    if s < 1e-9:
        rot = np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
    else:
        vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
        rot = np.eye(3) + vx + vx @ vx * ((1 - c) / s ** 2)
    x = x @ rot.T
    order = [attach] + [a.GetIdx() for a in mol.GetAtoms() if a.GetIdx() not in (attach, mark)]
    return [(mol.GetAtomWithIdx(i).GetSymbol(), *[round(float(v), 4) for v in x[i]]) for i in order]


def main() -> None:
    out = []
    for name, cat, smi in FRAGMENTS:
        atoms = make(smi)
        parent = np.array([0.0, 0.0, -1.5])            # where a parent atom will sit
        close = min(np.linalg.norm(np.array(a[1:]) - parent) for a in atoms[1:]) if len(atoms) > 1 else 9.0
        assert close > 1.6, (name, close)             # nothing of the group sits on the parent
        out.append({"name": name, "category": cat, "smiles": smi.replace("[H:1]", "*"), "atoms": atoms})
    path = Path(__file__).resolve().parents[1] / "src" / "orcanvas" / "builder" / "fragments.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")
    print(len(out), "fragments ->", path)


if __name__ == "__main__":
    main()
