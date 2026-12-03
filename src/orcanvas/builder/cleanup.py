"""Force-field clean-up of a structure with RDKit (optional dependency)."""

from __future__ import annotations

import numpy as np

from orcanvas.builder.edit import EditError
from orcanvas.core.molecule import Molecule
from orcanvas.core.smiles import smiles_available


def cleanup_available() -> bool:
    return smiles_available()


def mmff_cleanup(mol: Molecule, *, max_iters: int = 2000) -> Molecule:
    """Bond orders from the geometry (RDKit DetermineBonds), then MMFF94 (or UFF) minimisation.

    Atom order is kept. Raises :class:`EditError` (``cleanup_failed``) when RDKit cannot
    assign bonds or has no force-field parameters.
    """
    from rdkit import Chem, RDLogger
    from rdkit.Chem import AllChem, rdDetermineBonds

    RDLogger.DisableLog("rdApp.*")
    rm = Chem.MolFromXYZBlock(mol.to_xyz_string())
    if rm is None:
        raise EditError("cleanup_failed", detail="unreadable structure")
    try:
        rdDetermineBonds.DetermineBonds(rm, charge=int(mol.charge))
    except Exception as exc:  # RDKit raises plain ValueError/RuntimeError here
        raise EditError("cleanup_failed", detail=str(exc)) from exc
    try:
        if AllChem.MMFFHasAllMoleculeParams(rm):
            AllChem.MMFFOptimizeMolecule(rm, maxIters=max_iters)
        elif AllChem.UFFHasAllMoleculeParams(rm):
            AllChem.UFFOptimizeMolecule(rm, maxIters=max_iters)
        else:
            raise EditError("cleanup_failed", detail="no force-field parameters")
    except EditError:
        raise
    except Exception as exc:
        raise EditError("cleanup_failed", detail=str(exc)) from exc
    coords = np.array(rm.GetConformer().GetPositions(), dtype=np.float64)
    return Molecule(list(mol.symbols), coords, charge=mol.charge, multiplicity=mol.multiplicity,
                    bond_overrides=dict(mol.bond_overrides),
                    cell=None if mol.cell is None else mol.cell.copy())
