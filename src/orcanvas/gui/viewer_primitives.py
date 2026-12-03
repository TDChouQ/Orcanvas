"""Rendering primitives for the 3D viewer: picking maths, radii and batched VTK actors."""

from __future__ import annotations

from typing import Sequence

import numpy as np
from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray
from vtkmodules.vtkCommonCore import vtkPoints
from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData
from vtkmodules.vtkFiltersCore import vtkGlyph3D, vtkTubeFilter
from vtkmodules.vtkFiltersSources import vtkSphereSource
from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper

from orcanvas.core.elements import cpk_color, vdw_radius

DISPLAY_STYLES: tuple[str, ...] = ("ball_and_stick", "stick", "spacefill", "wireframe")
LABEL_MODES: tuple[str, ...] = ("off", "element_index", "index", "charge")

_BOND_RADIUS_BALL_STICK = 0.11
_BOND_RADIUS_STICK = 0.135
_WIREFRAME_LONE_ATOM_RADIUS = 0.09


def ray_sphere_pick(
    ray_origin: np.ndarray,
    ray_dir: np.ndarray,
    centers: np.ndarray,
    radii: np.ndarray,
) -> int | None:
    """Return index of closest sphere intersected by ray ``origin + t * dir``, or None."""
    if centers.size == 0:
        return None
    d = np.asarray(ray_dir, dtype=np.float64)
    norm = float(np.linalg.norm(d))
    if norm <= 0.0:
        return None
    d = d / norm

    oc = centers - np.asarray(ray_origin, dtype=np.float64)[None, :]
    b = oc @ d  # projection along ray
    c = np.einsum("ij,ij->i", oc, oc) - radii * radii
    disc = b * b - c
    hit_mask = (disc >= 0.0) & (b > 0.0)
    if not np.any(hit_mask):
        return None

    hit_indices = np.nonzero(hit_mask)[0]
    t_vals = b[hit_mask] - np.sqrt(disc[hit_mask])
    # Allow rays starting inside a sphere to pick the nearest positive exit
    t_vals = np.where(t_vals > 0.0, t_vals, b[hit_mask] + np.sqrt(disc[hit_mask]))
    best = int(np.argmin(t_vals))
    return int(hit_indices[best])


def _atom_visual_radius(symbol: str, style: str) -> float:
    if style == "spacefill":
        return max(0.35, vdw_radius(symbol))
    if style == "stick":
        return _BOND_RADIUS_STICK
    if style == "wireframe":
        return _WIREFRAME_LONE_ATOM_RADIUS
    # ball_and_stick: 0.2 * vdW (min 0.15 Å) so bonds stay visible (O–H 0.97 Å shows ~0.4 Å of bond)
    return max(0.15, 0.20 * vdw_radius(symbol))


def _make_vtk_points(arr: np.ndarray) -> vtkPoints:
    pts = vtkPoints()
    if arr.size > 0:
        vtk_arr = numpy_to_vtk(np.ascontiguousarray(arr, dtype=np.float64), deep=True)
        pts.SetData(vtk_arr)
    return pts


def _set_vtk_points_inplace(poly: vtkPolyData, arr: np.ndarray) -> None:
    vtk_arr = numpy_to_vtk(np.ascontiguousarray(arr, dtype=np.float64), deep=True)
    pts = poly.GetPoints()
    if pts is None:
        pts = vtkPoints()
        poly.SetPoints(pts)
    pts.SetData(vtk_arr)
    pts.Modified()
    poly.Modified()


def _build_dashed_segments(
    p0: np.ndarray,
    p1: np.ndarray,
    n_dashes: int = 10,
) -> list[tuple[np.ndarray, np.ndarray]]:
    """Generate explicit 3D dash segments between ``p0`` and ``p1``."""
    segs: list[tuple[np.ndarray, np.ndarray]] = []
    vec = p1 - p0
    length = float(np.linalg.norm(vec))
    if length < 1e-6:
        return segs
    step = 1.0 / (2 * n_dashes - 1)
    for k in range(n_dashes):
        t0 = (2 * k) * step
        t1 = min(1.0, (2 * k + 1) * step)
        segs.append((p0 + t0 * vec, p0 + t1 * vec))
    return segs


class _ElementGlyphBatch:
    """One batched VTK glyph actor for all visible atoms of a single element."""

    def __init__(
        self,
        element_symbol: str,
        atom_indices: np.ndarray,
        coords: np.ndarray,
        radius: float,
        resolution: int = 24,
        colors: np.ndarray | None = None,
    ) -> None:
        """``colors`` (one RGB row in 0–1 per atom) override the element colour."""
        self.symbol = element_symbol
        self.atom_indices = atom_indices
        self.radius = radius

        self.poly = vtkPolyData()
        self.poly.SetPoints(_make_vtk_points(coords))
        if colors is not None:
            rgb = np.clip(np.round(np.asarray(colors, dtype=np.float64) * 255), 0, 255).astype(np.uint8)
            arr = numpy_to_vtk(np.ascontiguousarray(rgb), deep=True)
            arr.SetName("RGB")
            self.poly.GetPointData().SetScalars(arr)

        sphere = vtkSphereSource()
        sphere.SetRadius(radius)
        sphere.SetThetaResolution(resolution)
        sphere.SetPhiResolution(resolution)

        glyph = vtkGlyph3D()
        glyph.SetSourceConnection(sphere.GetOutputPort())
        glyph.SetInputData(self.poly)
        glyph.ScalingOff()
        glyph.OrientOff()
        if colors is not None:
            glyph.SetColorModeToColorByScalar()

        mapper = vtkPolyDataMapper()
        mapper.SetInputConnection(glyph.GetOutputPort())
        if colors is not None:
            mapper.ScalarVisibilityOn()
            mapper.SetColorModeToDirectScalars()
        else:
            mapper.ScalarVisibilityOff()

        actor = vtkActor()
        actor.SetMapper(mapper)
        r, g, b = cpk_color(element_symbol)
        prop = actor.GetProperty()
        prop.SetColor(r, g, b)
        prop.SetInterpolationToPhong()
        prop.SetAmbient(0.22)
        prop.SetDiffuse(0.76)
        prop.SetSpecular(0.32)
        prop.SetSpecularPower(28.0)

        self.sphere = sphere
        self.glyph = glyph
        self.mapper = mapper
        self.actor = actor

    def update(self, full_coords: np.ndarray) -> None:
        _set_vtk_points_inplace(self.poly, full_coords[self.atom_indices])


def side_directions(coords: np.ndarray, pairs: np.ndarray, refs: np.ndarray) -> np.ndarray:
    """Unit vectors perpendicular to each bond, in the plane of the bond and its reference atom
    (pointing towards it); an arbitrary perpendicular when there is no usable reference."""
    pi = coords[pairs[:, 0]]
    v = coords[pairs[:, 1]] - pi
    v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
    has = refs >= 0
    w = np.where(has[:, None], coords[np.where(has, refs, 0)] - pi, 0.0)
    w = w - np.sum(w * v, axis=1, keepdims=True) * v
    norm = np.linalg.norm(w, axis=1)
    bad = norm < 1e-3
    if np.any(bad):
        trial = np.where(np.abs(v[bad, 2:3]) < 0.9, [[0.0, 0.0, 1.0]], [[1.0, 0.0, 0.0]])
        wb = trial - np.sum(trial * v[bad], axis=1, keepdims=True) * v[bad]
        w[bad] = wb
        norm[bad] = np.linalg.norm(wb, axis=1)
    return w / np.maximum(norm, 1e-9)[:, None]


class _HalfBondBatch:
    """Single batched VTK actor for split-color half-bond cylinders or wireframe lines."""

    def __init__(
        self,
        bond_pairs: np.ndarray,  # (M, 2) int
        symbols: Sequence[str],
        full_coords: np.ndarray,
        style: str,
        dashes: int = 0,
        offsets: np.ndarray | None = None,
        refs: np.ndarray | None = None,
        thin: bool = False,
        atom_colors: np.ndarray | None = None,
    ) -> None:
        """``dashes > 0`` draws each bond as that many thinner dashes (partial bonds).

        ``offsets`` (Å, one per bond) shift a bond sideways, for the strands of double and
        triple bonds and the inner line of aromatic rings. The side is the plane of the bond
        and ``refs`` (a third atom bonded to one end, or -1): a positive offset moves towards
        that atom, so an aromatic inner line lands inside its ring. ``thin`` narrows the tubes.
        """
        self.bond_pairs = bond_pairs
        self.style = style
        self.dashes = int(dashes)
        m0 = len(bond_pairs)
        self.offsets = np.zeros(m0) if offsets is None else np.asarray(offsets, dtype=np.float64)
        self.refs = np.full(m0, -1, dtype=np.int64) if refs is None else np.asarray(refs, dtype=np.int64)
        self.thin = bool(thin)
        if self.dashes > 0:
            n = 2 * self.dashes - 1
            self._t = np.array([[2 * k / n, (2 * k + 1) / n] for k in range(self.dashes)])
        else:
            self._t = np.array([[0.0, 0.5], [0.5, 1.0]])
        nseg_per = len(self._t)
        m = len(bond_pairs)

        self.poly = vtkPolyData()
        if m > 0:
            pts_arr = self._compute_points(full_coords)
            self.poly.SetPoints(_make_vtk_points(pts_arr))

            # independent 2-point line segments: 2 per bond (halves) or one per dash
            # Connectivity array: [2, 0, 1, 2, 2, 3, ...]
            n_segs = nseg_per * m
            conn = np.empty((n_segs, 3), dtype=np.int64)
            base = np.arange(n_segs, dtype=np.int64) * 2
            conn[:, 0] = 2
            conn[:, 1] = base
            conn[:, 2] = base + 1
            cells = vtkCellArray()
            cells.ImportLegacyFormat(numpy_to_vtkIdTypeArray(np.ascontiguousarray(conn.ravel(), dtype=np.int64), deep=True))
            self.poly.SetLines(cells)

            # RGB color per point (uint8) so midpoint never blends colors
            colors = np.empty((2 * nseg_per * m, 3), dtype=np.uint8)
            first_half = self._t.mean(axis=1) < 0.5
            for k, (i, j) in enumerate(bond_pairs):
                col_i = atom_colors[int(i)] if atom_colors is not None else cpk_color(symbols[int(i)])
                col_j = atom_colors[int(j)] if atom_colors is not None else cpk_color(symbols[int(j)])
                ci = tuple(int(round(c * 255)) for c in col_i)
                cj = tuple(int(round(c * 255)) for c in col_j)
                for q in range(nseg_per):
                    col = ci if first_half[q] else cj
                    colors[2 * (k * nseg_per + q)] = col
                    colors[2 * (k * nseg_per + q) + 1] = col
            vtk_colors = numpy_to_vtk(np.ascontiguousarray(colors), deep=True)
            vtk_colors.SetName("RGB")
            self.poly.GetPointData().SetScalars(vtk_colors)

        mapper = vtkPolyDataMapper()
        if style == "wireframe":
            mapper.SetInputData(self.poly)
            self.tube: vtkTubeFilter | None = None
        else:
            tube = vtkTubeFilter()
            tube.SetInputData(self.poly)
            radius = _BOND_RADIUS_STICK if style == "stick" else _BOND_RADIUS_BALL_STICK
            tube.SetRadius(radius * (0.55 if self.dashes else 0.6 if self.thin else 1.0))
            tube.SetNumberOfSides(16)
            tube.SetCapping(True)
            tube.SetVaryRadiusToVaryRadiusOff()
            mapper.SetInputConnection(tube.GetOutputPort())
            self.tube = tube

        mapper.ScalarVisibilityOn()
        mapper.SetScalarModeToUsePointData()
        mapper.SetColorModeToDirectScalars()

        actor = vtkActor()
        actor.SetMapper(mapper)
        prop = actor.GetProperty()
        if style == "wireframe":
            prop.SetLineWidth(1.6 if self.dashes or self.thin else 2.6)
            prop.LightingOff()
        else:
            prop.SetInterpolationToPhong()
            prop.SetAmbient(0.22)
            prop.SetDiffuse(0.76)
            prop.SetSpecular(0.28)
            prop.SetSpecularPower(24.0)

        self.mapper = mapper
        self.actor = actor

    def _compute_points(self, full_coords: np.ndarray) -> np.ndarray:
        i_idx = self.bond_pairs[:, 0]
        j_idx = self.bond_pairs[:, 1]
        pi = full_coords[i_idx]
        pj = full_coords[j_idx]
        if np.any(self.offsets != 0.0):
            shift = self.offsets[:, None] * side_directions(full_coords, self.bond_pairs, self.refs)
            pi = pi + shift
            pj = pj + shift
        vec = pj - pi
        t = self._t.ravel()  # (2 * nseg,)
        pts = pi[:, None, :] + t[None, :, None] * vec[:, None, :]
        return np.ascontiguousarray(pts.reshape(-1, 3), dtype=np.float64)

    def update(self, full_coords: np.ndarray) -> None:
        if len(self.bond_pairs) == 0:
            return
        _set_vtk_points_inplace(self.poly, self._compute_points(full_coords))
