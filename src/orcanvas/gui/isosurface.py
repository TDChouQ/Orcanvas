"""Isosurfaces of cube data (VTK flying edges), placed with the cube's own axes.

The contour is computed in grid-index space and then mapped with the affine transform
``origin + i·a + j·b + k·c``, so skewed grids are handled the same as orthogonal ones.
No Qt here, so it can be tested without a window.
"""

from __future__ import annotations

import numpy as np

from orcanvas.gui import pyvista_import  # noqa: F401 - before pyvista
import pyvista as pv

from orcanvas.io.cube import CubeData


def _index_to_world(cube: CubeData) -> np.ndarray:
    m = np.eye(4)
    m[:3, 0] = cube.axes[0]
    m[:3, 1] = cube.axes[1]
    m[:3, 2] = cube.axes[2]
    m[:3, 3] = cube.origin
    return m


def isosurface(cube: CubeData, value: float, index: int = 0, *, smooth: bool = True) -> pv.PolyData:
    """Surface where the data set ``index`` equals ``value`` (empty PolyData if none).

    ``smooth`` applies a Taubin (windowed-sinc) filter that removes the faceting from the
    grid without shrinking the surface; vertices move by a small fraction of a grid step.
    """
    vol = cube.volumes[index]
    grid = pv.ImageData(dimensions=vol.shape)
    grid.point_data["v"] = np.asarray(vol, dtype=np.float32).ravel(order="F")
    surf = grid.contour([float(value)], scalars="v", method="flying_edges", compute_normals=False)
    if surf.n_points == 0:
        return pv.PolyData()
    if smooth and surf.n_points > 20:
        # in index space, so the filter strength is relative to the grid spacing
        surf = surf.smooth_taubin(n_iter=30, pass_band=0.08, boundary_smoothing=False)
    surf = surf.transform(_index_to_world(cube), inplace=False)
    # normals after the transform, oriented consistently, for smooth shading
    surf = surf.compute_normals(consistent_normals=True, auto_orient_normals=False, split_vertices=False)
    return surf


def orbital_surfaces(cube: CubeData, value: float, index: int = 0, *,
                     negative: bool = True) -> list[tuple[str, pv.PolyData]]:
    """``[("pos", surf), ("neg", surf)]`` for ±value (only "pos" when ``negative`` is False)."""
    out = [("pos", isosurface(cube, abs(value), index))]
    if negative:
        out.append(("neg", isosurface(cube, -abs(value), index)))
    return [(k, s) for k, s in out if s.n_points > 0]


def enclosed_fraction(cube: CubeData, value: float, index: int = 0, power: int = 2) -> float:
    """Share of ∑|v|^power on grid points with |v| ≥ value (≈ how much of the orbital the surface holds)."""
    v = np.abs(cube.volumes[index])
    w = v ** power
    tot = float(w.sum())
    return float(w[v >= abs(value)].sum() / tot) if tot > 0 else 0.0
