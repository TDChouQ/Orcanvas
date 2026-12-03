"""Fast distance-based covalent bond perception using a 3D spatial cell list."""

from __future__ import annotations

from collections import defaultdict
from typing import Sequence

import numpy as np

from orcanvas.core.elements import get_element

# 13 forward half-neighborhood offsets so each unordered pair of distinct cells
# is visited exactly once.
_FORWARD_OFFSETS: tuple[tuple[int, int, int], ...] = (
    (0, 0, 1),
    (0, 1, -1),
    (0, 1, 0),
    (0, 1, 1),
    (1, -1, -1),
    (1, -1, 0),
    (1, -1, 1),
    (1, 0, -1),
    (1, 0, 0),
    (1, 0, 1),
    (1, 1, -1),
    (1, 1, 0),
    (1, 1, 1),
)

_MIN_BOND_DIST: float = 0.4
_MAX_HH_DIST: float = 0.85

#: d / (r_cov(i) + r_cov(j)) up to which a bond is drawn as a normal (full) bond
FULL_RATIO: float = 1.15
#: ... and up to which it is a partial bond (forming/breaking in a TS, shared proton)
PARTIAL_RATIO: float = 1.30
PARTIAL_RATIO_H: float = 1.50
#: order value used for partial bonds
PARTIAL_ORDER: float = 0.5

#: s-block metals: only bonded to these partners (ionic contacts to P, B, Si … are not drawn).
#: H is a partner for hydrides (LiH 1.60 Å, BeH2, MgH2); a Li+···H–C contact (≈2.5 Å) stays far
#: outside the full-bond range.
_S_BLOCK = {3, 4, 11, 12, 19, 20, 37, 38, 55, 56}
_S_BLOCK_PARTNERS = {1, 6, 7, 8, 9, 16, 17, 35, 53}


def perceive_bonds(
    symbols: Sequence[str],
    coords: np.ndarray,
    tolerance: float = 0.45,
    *,
    partial: bool = True,
) -> list[tuple[int, int, float]]:
    """Perceive bonds from atomic symbols and Cartesian coordinates (Å).

    With ``ratio = d(i, j) / (r_cov(i) + r_cov(j))``:

    - ``ratio ≤ 1.15`` → bond (order 1.0);
    - ``1.15 < ratio ≤ 1.30`` (1.50 when H is involved) → partial bond (order 0.5), e.g. a
      forming/breaking bond in a transition state or a proton shared by two atoms;
      left out when ``partial`` is False;
    - hydrogen keeps at most one full bond (the shortest); others become partial;
    - H–H only below 0.85 Å; s-block metals (Li, Na, Mg, …) only to H, C, N, O, F, S, Cl, Br, I
      and only as full bonds; dummy atoms never.

    ``tolerance`` is kept for API compatibility and no longer used. Uses a 3D cell list,
    so large systems (5000+ atoms) run in well under 1 s. Returns sorted ``(i, j, order)``.
    """
    n = len(symbols)
    if n < 2:
        return []

    xyz = np.asarray(coords, dtype=np.float64)
    if xyz.shape != (n, 3):
        raise ValueError(f"Expected coords shape ({n}, 3), got {xyz.shape}")

    elements = [get_element(s) for s in symbols]
    radii = np.array([el.covalent_radius for el in elements], dtype=np.float64)
    is_h = np.array([el.number == 1 for el in elements], dtype=bool)
    valid = radii > 0.0
    if int(np.count_nonzero(valid)) < 2:
        return []

    max_r = float(np.max(radii))
    cell_size = max(2.0 * max_r * PARTIAL_RATIO_H, _MIN_BOND_DIST + 0.1)

    origin = np.min(xyz, axis=0)
    cell_indices = np.floor((xyz - origin) / cell_size).astype(np.int64)

    cells: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    for idx in range(n):
        if valid[idx]:
            key = (int(cell_indices[idx, 0]), int(cell_indices[idx, 1]), int(cell_indices[idx, 2]))
            cells[key].append(idx)

    cell_arrays: dict[tuple[int, int, int], np.ndarray] = {
        k: np.asarray(v, dtype=np.int64) for k, v in cells.items()
    }

    min_d2 = _MIN_BOND_DIST * _MIN_BOND_DIST
    max_hh_d2 = _MAX_HH_DIST * _MAX_HH_DIST
    bonds: list[tuple[int, int, float]] = []

    for cell_key, idx_a in cell_arrays.items():
        # Pairs within the same cell
        m = len(idx_a)
        if m >= 2:
            ca = xyz[idx_a]
            diff = ca[:, None, :] - ca[None, :, :]
            d2 = np.einsum("ijk,ijk->ij", diff, diff)
            ra = radii[idx_a]
            cutoff = (ra[:, None] + ra[None, :]) * PARTIAL_RATIO_H
            mask = (d2 > min_d2) & (d2 < cutoff * cutoff)
            # Keep upper triangle only
            mask = np.triu(mask, k=1)
            ha = is_h[idx_a]
            if np.any(ha):
                hh_mask = ha[:, None] & ha[None, :]
                mask &= ~(hh_mask & (d2 > max_hh_d2))
            ii, jj = np.nonzero(mask)
            for a_pos, b_pos in zip(ii.tolist(), jj.tolist()):
                i_atom = int(idx_a[a_pos])
                j_atom = int(idx_a[b_pos])
                if i_atom < j_atom:
                    bonds.append((i_atom, j_atom, 1.0))
                else:
                    bonds.append((j_atom, i_atom, 1.0))

        # Pairs with 13 forward neighbor cells
        cx, cy, cz = cell_key
        ca = xyz[idx_a]
        ra = radii[idx_a]
        ha = is_h[idx_a]
        for dx, dy, dz in _FORWARD_OFFSETS:
            nb_key = (cx + dx, cy + dy, cz + dz)
            idx_b = cell_arrays.get(nb_key)
            if idx_b is None:
                continue
            cb = xyz[idx_b]
            diff = ca[:, None, :] - cb[None, :, :]
            d2 = np.einsum("ijk,ijk->ij", diff, diff)
            rb = radii[idx_b]
            cutoff = (ra[:, None] + rb[None, :]) * PARTIAL_RATIO_H
            mask = (d2 > min_d2) & (d2 < cutoff * cutoff)
            hb = is_h[idx_b]
            if np.any(ha) and np.any(hb):
                hh_mask = ha[:, None] & hb[None, :]
                mask &= ~(hh_mask & (d2 > max_hh_d2))
            ii, jj = np.nonzero(mask)
            for a_pos, b_pos in zip(ii.tolist(), jj.tolist()):
                i_atom = int(idx_a[a_pos])
                j_atom = int(idx_b[b_pos])
                if i_atom < j_atom:
                    bonds.append((i_atom, j_atom, 1.0))
                else:
                    bonds.append((j_atom, i_atom, 1.0))

    numbers = [el.number for el in elements]
    return _classify(sorted(bonds), xyz, radii, numbers, partial)


def _classify(candidates: list[tuple[int, int, float]], xyz: np.ndarray, radii: np.ndarray,
              numbers: Sequence[int], partial: bool) -> list[tuple[int, int, float]]:
    out: dict[tuple[int, int], float] = {}
    for i, j, _ in candidates:
        zi, zj = numbers[i], numbers[j]
        d = float(np.linalg.norm(xyz[i] - xyz[j]))
        ratio = d / (radii[i] + radii[j])
        if zi == 1 and zj == 1:
            if d < _MAX_HH_DIST:
                out[(i, j)] = 1.0
            continue
        s_block = (zi in _S_BLOCK, zj in _S_BLOCK)
        if any(s_block):
            other = zj if s_block[0] else zi
            if (other in _S_BLOCK_PARTNERS or other in _S_BLOCK) and ratio <= FULL_RATIO:
                out[(i, j)] = 1.0
            continue
        has_h = zi == 1 or zj == 1
        if ratio <= FULL_RATIO:
            out[(i, j)] = 1.0
        elif ratio <= (PARTIAL_RATIO_H if has_h else PARTIAL_RATIO):
            out[(i, j)] = PARTIAL_ORDER
    # hydrogen: at most one full bond, the shortest one
    full_h: dict[int, list[tuple[float, tuple[int, int]]]] = {}
    for (i, j), order in out.items():
        if order < 1.0:
            continue
        for h, other in ((i, j), (j, i)):
            if numbers[h] == 1 and numbers[other] != 1:
                full_h.setdefault(h, []).append((float(np.linalg.norm(xyz[h] - xyz[other])), (i, j)))
    for h, items in full_h.items():
        if len(items) > 1:
            items.sort()
            for _d, key in items[1:]:
                out[key] = PARTIAL_ORDER
    result = [(i, j, o) for (i, j), o in out.items() if partial or o >= 1.0]
    result.sort()
    return result
