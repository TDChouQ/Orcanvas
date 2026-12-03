"""Arithmetic on cube files and 2-D slices through them.

* :func:`combine` — linear combination Σ cₖ·Vₖ (e.g. a difference density ρ_A − ρ_B); data on
  another grid are interpolated (trilinear) onto the first cube's grid, zero outside.
* :func:`square` — V² (an orbital's density |ψ|²).
* :func:`integrate` — ∫V dτ (and the positive and negative parts separately, e.g. the charge
  moved in a difference density).
* :func:`slice_values` — values on a plane (for contour plots), with :func:`plane_from_atoms`,
  :func:`plane_best_fit` and :func:`plane_axis` to choose the plane.

Lengths are in Angstrom; volumes integrate in the cube's own units × Bohr³ (cube values are
per Bohr³ for densities written by ORCA, so ∫ρ dτ gives electrons).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np

from orcanvas.core.units import BOHR_TO_ANGSTROM
from orcanvas.io.cube import CubeData


class CubeOpError(ValueError):
    pass


def same_grid(a: CubeData, b: CubeData, tol: float = 1e-4) -> bool:
    return (a.shape == b.shape and np.allclose(a.origin, b.origin, atol=tol)
            and np.allclose(a.axes, b.axes, atol=tol))


def grid_points(cube: CubeData) -> np.ndarray:
    """Cartesian coordinates (Å) of every grid point, shape ``shape + (3,)``."""
    n1, n2, n3 = cube.shape
    i, j, k = np.meshgrid(np.arange(n1), np.arange(n2), np.arange(n3), indexing="ij")
    return (cube.origin + i[..., None] * cube.axes[0] + j[..., None] * cube.axes[1]
            + k[..., None] * cube.axes[2])


def sample(cube: CubeData, points: np.ndarray, index: int = 0, outside: float = 0.0) -> np.ndarray:
    """Trilinear interpolation of data set ``index`` at Cartesian ``points`` (Å, shape (..., 3))."""
    pts = np.asarray(points, dtype=np.float64)
    flat = pts.reshape(-1, 3)
    inv = np.linalg.inv(cube.axes.T)                 # Cartesian offset → fractional grid index
    f = (flat - cube.origin) @ inv.T
    v = cube.volumes[index]
    n = np.array(v.shape)
    i0 = np.floor(f).astype(int)
    t = f - i0
    out = np.full(len(flat), outside, dtype=np.float64)
    inside = np.all((f >= 0) & (f <= n - 1), axis=1)
    if np.any(inside):
        i0 = np.minimum(i0[inside], n - 2)
        t = f[inside] - i0
        acc = np.zeros(len(i0))
        for dx in (0, 1):
            wx = t[:, 0] if dx else 1.0 - t[:, 0]
            for dy in (0, 1):
                wy = t[:, 1] if dy else 1.0 - t[:, 1]
                for dz in (0, 1):
                    wz = t[:, 2] if dz else 1.0 - t[:, 2]
                    acc += wx * wy * wz * v[i0[:, 0] + dx, i0[:, 1] + dy, i0[:, 2] + dz]
        out[inside] = acc
    return out.reshape(pts.shape[:-1])


def _on_grid_of(ref: CubeData, cube: CubeData, index: int) -> np.ndarray:
    if same_grid(ref, cube):
        return cube.volumes[index]
    return sample(cube, grid_points(ref), index)


def combine(terms: Sequence[tuple[float, CubeData, int]], title: str = "") -> CubeData:
    """Σ coefficient·data for ``(coefficient, cube, data-set index)`` terms, on the grid of the
    first cube (others are interpolated onto it)."""
    if not terms:
        raise CubeOpError("no_terms")
    ref = terms[0][1]
    acc = np.zeros(ref.shape, dtype=np.float64)
    for c, cube, k in terms:
        acc += float(c) * _on_grid_of(ref, cube, k)
    return CubeData(origin=ref.origin.copy(), axes=ref.axes.copy(), volumes=[acc],
                    molecule=ref.molecule.copy(), title=title or "Orcanvas cube combination",
                    comment=_describe(terms))


def _describe(terms) -> str:
    parts = []
    for c, cube, k in terms:
        name = cube.title or "cube"
        parts.append(f"{c:+g}*[{name}{'' if len(cube.volumes) == 1 else f' #{k + 1}'}]")
    return " ".join(parts)[:200]


def square(cube: CubeData, index: int = 0) -> CubeData:
    v = cube.volumes[index]
    return CubeData(origin=cube.origin.copy(), axes=cube.axes.copy(), volumes=[v * v],
                    molecule=cube.molecule.copy(), title="Orcanvas density |psi|^2",
                    comment=f"square of {cube.title}"[:200])


def voxel_volume_bohr3(cube: CubeData) -> float:
    return abs(float(np.linalg.det(cube.axes))) / BOHR_TO_ANGSTROM ** 3


@dataclass
class Integral:
    total: float
    positive: float
    negative: float


def integrate(cube: CubeData, index: int = 0) -> Integral:
    """∫V dτ over the box (cube values taken per Bohr³), with the positive and negative parts."""
    v = cube.volumes[index]
    dv = voxel_volume_bohr3(cube)
    pos = float(v[v > 0].sum()) * dv
    neg = float(v[v < 0].sum()) * dv
    return Integral(pos + neg, pos, neg)


# ------------------------------------------------------------------------------------- planes
@dataclass
class Plane:
    """A plane through ``centre`` with orthonormal in-plane axes ``u`` and ``v`` (Å)."""

    centre: np.ndarray
    u: np.ndarray
    v: np.ndarray

    @property
    def normal(self) -> np.ndarray:
        return np.cross(self.u, self.v)


def _orthonormal_pair(normal: np.ndarray, hint: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    n = normal / np.linalg.norm(normal)
    for h in ([hint] if hint is not None else []) + [np.array([1.0, 0, 0]), np.array([0, 1.0, 0])]:
        u = h - (h @ n) * n
        if np.linalg.norm(u) > 1e-6:
            u = u / np.linalg.norm(u)
            return u, np.cross(n, u)
    raise CubeOpError("bad_plane")


def plane_from_atoms(coords: np.ndarray, i: int, j: int, k: int) -> Plane:
    """Plane through atoms i, j, k; centred on their centroid, u along i→j."""
    a, b, c = (np.asarray(coords[x], dtype=np.float64) for x in (i, j, k))
    n = np.cross(b - a, c - a)
    if np.linalg.norm(n) < 1e-6:
        raise CubeOpError("collinear")
    u, v = _orthonormal_pair(n, b - a)
    return Plane((a + b + c) / 3.0, u, v)


def plane_best_fit(coords: np.ndarray, atoms: Sequence[int] | None = None) -> Plane:
    """Least-squares plane through the atoms (all atoms by default)."""
    x = np.asarray(coords, dtype=np.float64)
    if atoms is not None and len(atoms) >= 3:
        x = x[list(atoms)]
    c = x.mean(axis=0)
    _, _, vt = np.linalg.svd(x - c)
    return Plane(c, vt[0], vt[1])


def plane_axis(cube: CubeData, axis: str, offset: float = 0.0) -> Plane:
    """Plane perpendicular to x, y or z through the box centre (plus ``offset`` Å along it)."""
    centre = cube.origin + 0.5 * ((np.array(cube.shape) - 1)[:, None] * cube.axes).sum(axis=0)
    e = {"x": 0, "y": 1, "z": 2}[axis]
    n = np.zeros(3)
    n[e] = 1.0
    hint = np.zeros(3)
    hint[(e + 1) % 3] = 1.0
    u, v = _orthonormal_pair(n, hint)
    return Plane(centre + offset * n, u, v)


def slice_values(cube: CubeData, plane: Plane, half_width: float, half_height: float | None = None,
                 n: int = 200, index: int = 0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Values on an ``n``×``n`` grid of the plane: returns (s, t, values) with s along u and t
    along v (Å, relative to the plane centre); points outside the box are NaN."""
    hh = half_width if half_height is None else half_height
    s = np.linspace(-half_width, half_width, n)
    t = np.linspace(-hh, hh, n)
    ss, tt = np.meshgrid(s, t)
    pts = plane.centre + ss[..., None] * plane.u + tt[..., None] * plane.v
    return s, t, sample(cube, pts, index, outside=np.nan)


def project_atoms(coords: np.ndarray, plane: Plane, within: float = 0.8) -> list[tuple[int, float, float, float]]:
    """Atoms within ``within`` Å of the plane: ``(index, s, t, distance)``."""
    out = []
    for i, x in enumerate(np.asarray(coords, dtype=np.float64)):
        d = x - plane.centre
        dist = float(d @ plane.normal)
        if abs(dist) <= within:
            out.append((i, float(d @ plane.u), float(d @ plane.v), dist))
    return out
