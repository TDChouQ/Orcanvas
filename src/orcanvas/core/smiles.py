"""SMILES → 3-D structure with RDKit (optional dependency: ``pip install rdkit``).

The geometry is a force-field structure (ETKDG embedding, then MMFF94 or UFF). It is a
starting point for an ORCA optimisation, not a result.
"""

from __future__ import annotations

import numpy as np

from orcanvas.core.molecule import Molecule


def smiles_available() -> bool:
    try:
        import rdkit  # noqa: F401
    except ImportError:
        return False
    return True


def molecule_from_smiles(smiles: str, *, seed: int = 0xF00D, optimize: bool = True) -> Molecule:
    """Build a 3-D :class:`Molecule` with explicit hydrogens.

    Raises ``ImportError`` without RDKit and ``ValueError`` for an unreadable SMILES or a
    structure that cannot be embedded. Charge is the total formal charge; multiplicity is
    ``radical electrons + 1``.
    """
    from rdkit import Chem, RDLogger
    from rdkit.Chem import AllChem

    RDLogger.DisableLog("rdApp.*")
    text = smiles.strip()
    if not text:
        raise ValueError("empty SMILES")
    mol = Chem.MolFromSmiles(text)
    if mol is None:
        raise ValueError(f"RDKit cannot read the SMILES {text!r}")
    mol = Chem.AddHs(mol)
    params = AllChem.ETKDGv3()
    params.randomSeed = seed
    if AllChem.EmbedMolecule(mol, params) != 0:
        params.useRandomCoords = True
        if AllChem.EmbedMolecule(mol, params) != 0:
            raise ValueError("could not generate 3-D coordinates for this structure")
    if optimize:
        try:
            if AllChem.MMFFHasAllMoleculeParams(mol):
                AllChem.MMFFOptimizeMolecule(mol, maxIters=2000)
            elif AllChem.UFFHasAllMoleculeParams(mol):
                AllChem.UFFOptimizeMolecule(mol, maxIters=2000)
        except (RuntimeError, ValueError):
            pass  # keep the embedded geometry
    conf = mol.GetConformer()
    coords = np.array([list(conf.GetAtomPosition(i)) for i in range(mol.GetNumAtoms())], dtype=np.float64)
    symbols = [a.GetSymbol() for a in mol.GetAtoms()]
    bonds = []
    for b in mol.GetBonds():
        i, j = sorted((b.GetBeginAtomIdx(), b.GetEndAtomIdx()))
        order = 1.5 if b.GetIsAromatic() else float(b.GetBondTypeAsDouble())
        bonds.append((i, j, order))
    radicals = sum(a.GetNumRadicalElectrons() for a in mol.GetAtoms())
    return Molecule(symbols, coords, charge=Chem.GetFormalCharge(mol), multiplicity=radicals + 1,
                    bonds=sorted(bonds))
