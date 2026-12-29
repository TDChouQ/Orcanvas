"""Interactive 3D molecular viewer built on PyVista / pyvistaqt and VTK."""

from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path
import sys
from typing import Sequence

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPoint, Qt, Signal
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QVBoxLayout, QWidget

from orcanvas.gui import pyvista_import  # noqa: F401 - before pyvista
from pyvistaqt import QtInteractor
from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray
from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData
from vtkmodules.vtkFiltersCore import vtkGlyph3D
from vtkmodules.vtkFiltersSources import vtkArrowSource, vtkSphereSource
from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper

from orcanvas.core.elements import get_element
from orcanvas.core.molecule import Molecule
from orcanvas.gui.colorbar import COLORMAPS, ColorbarSpec, attach_colorbar
from orcanvas.gui.i18n import tr
from orcanvas.runtime.settings import DEFAULT_BACKGROUND_COLOR

from orcanvas.gui.viewer_primitives import (  # noqa: F401 - re-exported
    DISPLAY_STYLES,
    LABEL_MODES,
    _BOND_RADIUS_BALL_STICK,
    _BOND_RADIUS_STICK,
    _WIREFRAME_LONE_ATOM_RADIUS,
    ray_sphere_pick,
    _atom_visual_radius,
    _make_vtk_points,
    _set_vtk_points_inplace,
    _build_dashed_segments,
    _ElementGlyphBatch,
    _HalfBondBatch,
)


def _crop_to_content(arr: np.ndarray, transparent: bool, margin_frac: float = 0.04) -> np.ndarray:
    """Trim rows/columns that are pure background (alpha 0, or the corner colour)."""
    if transparent and arr.shape[2] == 4:
        mask = arr[..., 3] > 0
    else:
        bg = arr[0, 0, :3].astype(int)
        mask = np.abs(arr[..., :3].astype(int) - bg).max(axis=-1) > 6
    if not mask.any():
        return arr
    rows, cols = np.where(mask.any(axis=1))[0], np.where(mask.any(axis=0))[0]
    m = int(margin_frac * max(arr.shape[0], arr.shape[1]))
    r0, r1 = max(0, rows[0] - m), min(arr.shape[0], rows[-1] + 1 + m)
    c0, c1 = max(0, cols[0] - m), min(arr.shape[1], cols[-1] + 1 + m)
    return np.ascontiguousarray(arr[r0:r1, c0:c1])


#: bonds are re-perceived per trajectory frame only up to this size (keeps playback smooth)
REBOND_MAX_ATOMS = 3000


#: half distance between the strands of a double bond (Å), per display style
_BOND_SPACING = {"ball_and_stick": 0.085, "stick": 0.105, "wireframe": 0.07}


HBOND_COLOR = "#0891b2"
CONTACT_COLOR = "#b45309"


def _dashed_tubes(start: np.ndarray, end: np.ndarray, dash: float = 0.13, gap: float = 0.11, radius: float = 0.035):
    """Dashed lines from ``start`` to ``end`` ((n, 3) each) as one mesh of short tubes (VTK's OpenGL 3
    renderer has no line stipple); each line begins and ends with a full dash."""
    import pyvista as pv

    pts = []
    for a, b in zip(start, end):
        length = float(np.linalg.norm(b - a))
        if length < 1e-6:
            continue
        n = max(2, int(round((length + gap) / (dash + gap))))
        period = (length + gap) / n
        t = np.arange(n) * period / length
        w = (period - gap) / length
        pts.append(np.stack([a + t[:, None] * (b - a), a + (t + w)[:, None] * (b - a)], axis=1).reshape(-1, 3))
    points = np.concatenate(pts)
    m = len(points) // 2
    lines = np.column_stack([np.full(m, 2), np.arange(m) * 2, np.arange(m) * 2 + 1]).ravel()
    return pv.PolyData(points, lines=lines).tube(radius=radius, n_sides=8, capping=True)


class Viewer3D(QWidget):
    """3D molecular viewer widget wrapping ``pyvistaqt.QtInteractor``."""

    selection_changed = Signal(list, str)  # (atom_indices, formatted_measurement_text)
    #: click-to-build: (atom index or None, world point in Angstrom)
    place_requested = Signal(object, object)
    #: drag mode: atoms moved with the mouse — (moved atom indices, coordinates before, after; (N, 3))
    drag_finished = Signal(list, object, object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._molecule: Molecule | None = None
        self._coords: np.ndarray = np.zeros((0, 3), dtype=np.float64)
        self._charges: np.ndarray | None = None
        #: per-atom values for "colour atoms by charge" (None: element colours) and its label
        self._color_values: np.ndarray | None = None
        self._color_label = ""
        self._color_range = 0.0
        self._dipole = None
        self._bonds: list[tuple[int, int, float]] = []

        self._style: str = "ball_and_stick"
        self._label_mode: str = "off"
        self._show_hydrogens: bool = True
        self._orthographic: bool = False
        self._background_color: str = DEFAULT_BACKGROUND_COLOR
        self._atom_index_base: int = 0

        self._selected_atoms: list[int] = []
        self._displacement_vectors: np.ndarray | None = None

        self._atom_batches: list[_ElementGlyphBatch] = []
        self._bond_batch: _HalfBondBatch | None = None
        self._partial_bond_batch: _HalfBondBatch | None = None
        self._multi_bond_batch: _HalfBondBatch | None = None
        #: draw double / triple / aromatic bonds (View menu); off = every bond a single stick
        self._show_bond_orders = True
        self._highlight_actor: vtkActor | None = None
        self._measure_line_actor: vtkActor | None = None
        self._arrow_actor: vtkActor | None = None
        self._press_pos: QPoint | None = None
        self._surface_names: list[str] = []
        self._place_mode = False
        self._drag_mode = False
        self._drag: dict | None = None
        #: dashed lines between atoms that are not bonded (View → Weak Interactions)
        self._show_hbonds = False
        self._show_contacts = False
        self._show_contact_distances = False
        self._contact_finder = None
        self._contact_bonds: list | None = None
        self._n_contacts = (0, 0)
        self._scalar_bar_titles: list[str] = []
        self._colorbar_spec: ColorbarSpec | None = None
        self._depth_peeling = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.plotter = QtInteractor(self)
        layout.addWidget(self.plotter.interactor)

        self._configure_renderer()
        self.plotter.interactor.installEventFilter(self)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _configure_renderer(self) -> None:
        self.plotter.set_background(self._background_color)
        try:
            if sys.platform == "win32":
                # what PyVista does for FXAA, without its EGL probe (it opens a throw-away render
                # window: about 0.2 s at every start); Windows VTK never uses EGL / OSMesa
                self.plotter.renderer.SetUseFXAA(True)
            else:
                self.plotter.enable_anti_aliasing("fxaa")
        except Exception:
            pass
        # Soft three-point light feel on top of default headlight
        try:
            self.plotter.enable_lightkit()
        except Exception:
            pass
        self.plotter.show_axes()

    # ------------------------------------------------------------------ properties / settings
    @property
    def molecule(self) -> Molecule | None:
        return self._molecule

    @property
    def current_coords(self) -> np.ndarray:
        return self._coords

    @property
    def background_color(self) -> str:
        return self._background_color

    @property
    def selected_atoms(self) -> list[int]:
        return list(self._selected_atoms)

    def set_atom_index_base(self, base: int) -> None:
        base = 1 if base == 1 else 0
        if base != self._atom_index_base:
            self._atom_index_base = base
            self._rebuild_atom_labels()
            self._rebuild_measurement_overlay()
            self._emit_selection()
            self.plotter.render()

    def set_display_style(self, style: str) -> None:
        if style not in DISPLAY_STYLES or style == self._style:
            return
        self._style = style
        self._rebuild_scene(keep_camera=True)

    def set_label_mode(self, mode: str) -> None:
        if mode not in LABEL_MODES or mode == self._label_mode:
            return
        self._label_mode = mode
        self._rebuild_atom_labels()
        self.plotter.render()

    def set_show_hydrogens(self, show: bool) -> None:
        show = bool(show)
        if show == self._show_hydrogens:
            return
        self._show_hydrogens = show
        # Drop hidden hydrogens from selection
        if not show and self._molecule is not None:
            self._selected_atoms = [
                i for i in self._selected_atoms if get_element(self._molecule.symbols[i]).number != 1
            ]
        self._rebuild_scene(keep_camera=True)
        self._emit_selection()

    def set_orthographic(self, ortho: bool) -> None:
        self._orthographic = bool(ortho)
        if self._orthographic:
            self.plotter.enable_parallel_projection()
        else:
            self.plotter.disable_parallel_projection()
        self.plotter.render()

    def set_background_color(self, color: str) -> None:
        self._background_color = color
        self.plotter.set_background(color)
        self._rebuild_atom_labels()
        self._rebuild_measurement_overlay()
        self.plotter.render()

    def reset_view(self, *, include_surfaces: bool = False) -> None:
        if self._molecule is None or self._molecule.natoms == 0:
            self.plotter.reset_camera()
            self.plotter.render()
            return
        center = np.mean(self._coords, axis=0)
        centered = self._coords - center
        span = float(np.max(np.linalg.norm(centered, axis=1))) if len(centered) > 0 else 1.0
        cell = getattr(self._molecule, "cell", None)
        if cell is not None and self.show_cell:      # the whole cell in view, centred on it
            a, b, c = (np.asarray(v, float) for v in cell)
            corners = np.array([i * a + j * b + k * c for i in (0, 1) for j in (0, 1) for k in (0, 1)])
            center = corners.mean(axis=0)
            centered = self._coords - center
            span = max(span, float(np.max(np.linalg.norm(corners - center, axis=1))) * 0.8)
        if include_surfaces and self._surface_names:
            for name in self._surface_names:
                actor = self.plotter.actors.get(name)
                bounds = actor.GetBounds() if actor is not None else None
                if bounds is None:                       # the title of a colour bar has no place in the scene
                    continue
                b = np.array(bounds).reshape(3, 2)
                corners = np.array([[b[0, i], b[1, j], b[2, k]] for i in (0, 1) for j in (0, 1) for k in (0, 1)])
                span = max(span, float(np.max(np.linalg.norm(corners - center, axis=1))) * 0.8)
        dist = max(6.2, span * 4.2 + 2.8)

        # Align camera using SVD principal axes so planar molecules face the viewer cleanly
        # with a gentle 3/4 tilt that reveals out-of-plane geometry and vibration arrows.
        if len(centered) >= 3:
            _, _, vh = np.linalg.svd(centered, full_matrices=False)
            right = vh[0]
            up = vh[1]
            normal = np.cross(right, up)
            n_norm = float(np.linalg.norm(normal))
            if n_norm < 1e-6:
                normal = np.array([0.0, 0.0, 1.0])
                up = np.array([0.0, 1.0, 0.0])
                right = np.array([1.0, 0.0, 0.0])
            else:
                normal /= n_norm
                up = up / max(1e-9, float(np.linalg.norm(up)))
                right = np.cross(up, normal)
            view_dir = 0.72 * normal + 0.48 * right + 0.50 * up
            view_dir /= float(np.linalg.norm(view_dir))
            cam_pos = center + view_dir * dist
            self.plotter.camera_position = [tuple(cam_pos), tuple(center), tuple(up)]
        else:
            cam_pos = center + np.array([0.35, -0.30, 0.88]) * dist
            self.plotter.camera_position = [tuple(cam_pos), tuple(center), (0.0, 1.0, 0.0)]

        self.plotter.reset_camera_clipping_range()
        self.plotter.render()

    # ------------------------------------------------------------------ public API for panels
    def camera_state(self) -> tuple | None:
        """Where the camera is (to come back to it after showing another document)."""
        try:
            cam = self.plotter.camera
            return (tuple(cam.position), tuple(cam.focal_point), tuple(cam.up), float(cam.parallel_scale),
                    float(cam.view_angle))
        except Exception:  # noqa: BLE001 - no render window (tests without OpenGL)
            return None

    def set_camera_state(self, state: tuple | None) -> None:
        if not state:
            return
        try:
            cam = self.plotter.camera
            cam.position, cam.focal_point, cam.up = state[0], state[1], state[2]
            cam.parallel_scale, cam.view_angle = state[3], state[4]
            self.plotter.renderer.ResetCameraClippingRange()
            self.plotter.render()
        except Exception:  # noqa: BLE001
            pass

    def set_molecule(
        self,
        mol: Molecule | None,
        keep_camera: bool = False,
        charges: np.ndarray | None = None,
    ) -> None:
        """Display ``mol`` in the 3D scene (rebuilding batched VTK actors)."""
        self._molecule = mol
        self._charges = charges
        self._displacement_vectors = None
        if mol is None or mol.natoms == 0:
            self._coords = np.zeros((0, 3), dtype=np.float64)
            self._bonds = []
            self._selected_atoms = []
            self._rebuild_scene(keep_camera=keep_camera)
            self._emit_selection()
            return

        self._coords = mol.coords.copy()
        self._bonds = list(mol.ensure_bonds())
        # Keep selection only if indices remain valid and keep_camera is True
        if keep_camera:
            self._selected_atoms = [i for i in self._selected_atoms if 0 <= i < mol.natoms]
        else:
            self._selected_atoms = []

        self._rebuild_scene(keep_camera=keep_camera)
        self._emit_selection()

    def update_coordinates(self, coords: np.ndarray, *, rebond: bool = False) -> None:
        """Fast in-place coordinate update for smooth trajectory / vibration playback.

        ``rebond`` re-perceives the bonds for the new geometry (reaction paths, scans, MD: bonds
        form and break); the bond actors are rebuilt only when the bond list actually changed.
        """
        if self._molecule is None:
            return
        arr = np.asarray(coords, dtype=np.float64)
        if arr.shape != (self._molecule.natoms, 3):
            return
        self._coords = arr.copy()
        if rebond and self._molecule.natoms <= REBOND_MAX_ATOMS:
            from orcanvas.core.bonds import perceive_bonds

            from orcanvas.core.bond_orders import assign_bond_orders

            bonds = assign_bond_orders(self._molecule.symbols, self._coords,
                                       perceive_bonds(self._molecule.symbols, self._coords))
            if bonds != self._bonds:
                self._bonds = bonds
                self._rebuild_bonds_only()

        for batch in self._atom_batches:
            batch.update(self._coords)
        if self._bond_batch is not None:
            self._bond_batch.update(self._coords)
        if self._partial_bond_batch is not None:
            self._partial_bond_batch.update(self._coords)
        if self._multi_bond_batch is not None:
            self._multi_bond_batch.update(self._coords)
        if self._show_hbonds or self._show_contacts:
            self._rebuild_contacts()

        if self._selected_atoms:
            self._rebuild_highlights()
            self._rebuild_measurement_overlay()
            self._emit_selection()
        if self._label_mode != "off":
            self._rebuild_atom_labels()
        if self._displacement_vectors is not None:
            self._rebuild_arrows()

        self.plotter.render()

    def set_displacement_arrows(self, vectors: np.ndarray | None) -> None:
        """Show or hide vibrational displacement vectors on the current molecule."""
        if vectors is None or self._molecule is None:
            self._displacement_vectors = None
        else:
            arr = np.asarray(vectors, dtype=np.float64)
            if arr.shape == (self._molecule.natoms, 3):
                self._displacement_vectors = arr.copy()
            else:
                self._displacement_vectors = None
        self._rebuild_arrows()
        self.plotter.render()

    # ------------------------------------------------------------------ charges and dipole
    _NEG_RGB = np.array([0.84, 0.19, 0.15])     # red: negative
    _MID_RGB = np.array([0.97, 0.97, 0.97])
    _POS_RGB = np.array([0.18, 0.40, 0.78])     # blue: positive

    def charge_rgb(self, values: np.ndarray, vmax: float) -> np.ndarray:
        """Red (negative) – white – blue (positive) colours for ``values`` in ±``vmax``."""
        t = np.clip(np.asarray(values, dtype=np.float64) / max(vmax, 1e-9), -1.0, 1.0)[:, None]
        return np.where(t < 0, self._MID_RGB + (-t) * (self._NEG_RGB - self._MID_RGB),
                        self._MID_RGB + t * (self._POS_RGB - self._MID_RGB))

    def _atom_colors(self) -> np.ndarray | None:
        v = self._color_values
        if v is None or self._molecule is None or len(v) != self._molecule.natoms:
            return None
        return self.charge_rgb(v, self._color_range)

    def set_color_by_values(self, values: np.ndarray | None, label: str = "", vmax: float | None = None) -> None:
        """Colour the atoms by per-atom values (e.g. charges): red negative, white zero, blue
        positive, symmetric range ±``vmax`` (default: the largest |value|); None restores the
        element colours."""
        if values is None or self._molecule is None or len(values) != self._molecule.natoms:
            self._color_values = None
            self._color_label = ""
        else:
            v = np.asarray(values, dtype=np.float64)
            self._color_values = v
            self._color_label = label
            top = float(np.max(np.abs(v))) if v.size else 0.0
            self._color_range = float(vmax) if vmax else max(top, 0.05)
        self._remove_named_actor("charge_legend")
        if self._color_values is not None:
            # VTK's own font covers Latin-1 only: keep this text ASCII
            self.plotter.add_text(f"{self._color_label}: -{self._color_range:.2f} (red) to +{self._color_range:.2f} (blue)",
                                  position="lower_left", font_size=9, color=self._contrast_text_color(),
                                  name="charge_legend")
        if self._molecule is not None:
            self._rebuild_scene(keep_camera=True)

    @property
    def color_values(self) -> np.ndarray | None:
        return self._color_values

    def set_dipole(self, vector_debye: np.ndarray | None, origin: np.ndarray | None = None) -> None:
        """Arrow for the dipole moment (physics convention: from − to +) starting at ``origin``
        (Å, e.g. the centre of mass); 1 D is drawn as 0.75 Å (between 1 and 6 Å)."""
        import pyvista as pv

        for name in ("dipole_arrow", "dipole_label"):
            self._remove_named_actor(name)
        self._dipole = None
        if vector_debye is None or origin is None:
            self.plotter.render()
            return
        v = np.asarray(vector_debye, dtype=np.float64)
        mu = float(np.linalg.norm(v))
        if mu < 1e-4:
            self.plotter.render()
            return
        length = min(max(0.75 * mu, 1.0), 6.0)
        u = v / mu
        start = np.asarray(origin, dtype=np.float64)
        arrow = pv.Arrow(start=start, direction=u, scale=length, tip_length=0.22, tip_radius=0.07, shaft_radius=0.025)
        self.plotter.add_mesh(arrow, color="#c026d3", name="dipole_arrow", pickable=False, reset_camera=False,
                              render=False, smooth_shading=True)
        self.plotter.add_point_labels(np.array([start + u * (length + 0.25)]), [f"\u00b5 = {mu:.2f} D"],
                                      name="dipole_label", font_size=12, text_color="#a21caf", shape=None,
                                      show_points=False, always_visible=True, render=False)
        self._dipole = (v, start)
        self.plotter.render()

    # ------------------------------------------------------------------ symmetry elements
    _SYM_COLOURS = {2: "#16a34a", 3: "#2563eb", 4: "#ea580c", 5: "#9333ea"}

    def set_symmetry_elements(self, elements, *, show_axes: bool = True, show_planes: bool = True) -> None:
        """Draw rotation axes (lines through the centre, coloured by order) and mirror planes
        (translucent squares) of a :class:`orcanvas.core.symmetry.SymmetryElements`; None
        removes them."""
        import pyvista as pv

        for name in getattr(self, "_sym_actor_names", []):
            self._remove_named_actor(name)
        self._sym_actor_names: list[str] = []
        if elements is None or self._molecule is None:
            self.plotter.render()
            return
        c = np.asarray(elements.centre, dtype=np.float64)
        r = float(np.max(np.linalg.norm(self._coords - c, axis=1))) if len(self._coords) else 1.0
        half = r + 1.2
        if show_axes and elements.axes:
            by_colour: dict[str, list] = {}
            for u, n in elements.axes:
                colour = "#dc2626" if n == 0 or n >= 6 else self._SYM_COLOURS.get(n, "#64748b")
                by_colour.setdefault(colour, []).append(pv.Line(c - half * u, c + half * u))
            for k, (colour, lines) in enumerate(by_colour.items()):
                mesh = lines[0].merge(lines[1:]) if len(lines) > 1 else lines[0]
                name = f"symmetry_axes_{k}"
                self.plotter.add_mesh(mesh, color=colour, line_width=4, render_lines_as_tubes=True,
                                      name=name, pickable=False, reset_camera=False, render=False)
                self._sym_actor_names.append(name)
        if show_planes and elements.planes:
            if not self._depth_peeling:
                try:
                    self.plotter.enable_depth_peeling(number_of_peels=4)
                except Exception:
                    pass
                self._depth_peeling = True
            planes = [pv.Disc(center=c, inner=0.0, outer=r + 0.6, normal=u, c_res=72)
                      for u in elements.planes]
            mesh = planes[0].merge(planes[1:]) if len(planes) > 1 else planes[0]
            self.plotter.add_mesh(mesh, color="#94a3b8", opacity=0.18, name="symmetry_planes",
                                  pickable=False, reset_camera=False, render=False)
            self._sym_actor_names.append("symmetry_planes")
        if elements.inversion and show_axes:
            self.plotter.add_mesh(pv.Sphere(radius=0.12, center=c), color="#0f172a", name="symmetry_centre",
                                  pickable=False, reset_camera=False, render=False)
            self._sym_actor_names.append("symmetry_centre")
        self.plotter.render()

    # ------------------------------------------------------------------ isosurfaces
    def set_surfaces(self, surfaces: Sequence[tuple[str, object, object, float]]) -> None:
        """Replace the isosurfaces: ``(name, pyvista.PolyData, colour, opacity)`` each.

        ``colour`` is a colour string, or a dict ``{"scalars": name, "clim": (lo, hi),
        "cmap": ..., "title": ...}`` to colour the surface by point data (e.g. ESP).
        """
        self.clear_surfaces(render=False)
        for name, mesh, color, opacity in surfaces:
            if opacity < 0.999 and not self._depth_peeling:
                try:
                    self.plotter.enable_depth_peeling(number_of_peels=4)
                except Exception:
                    pass
                self._depth_peeling = True
            actor_name = f"surface_{name}"
            if isinstance(color, dict):
                # The bar gets an invisible key title; the visible title is a separate text placed
                # well above the bar, so it never overlaps the top tick label (VTK puts both there).
                bar_key = f"{actor_name}_bar"
                spec = color.get("colorbar")
                show_bar = spec is None or spec.show
                n_labels = spec.n_ticks if spec is not None else 5
                fmt = f"%.{spec.decimals}f" if spec is not None else "%.0f"
                self.plotter.add_mesh(mesh, scalars=color["scalars"], clim=color.get("clim"),
                                      cmap=color.get("cmap", "RdBu"), opacity=float(opacity), smooth_shading=True,
                                      specular=0.2, name=actor_name, pickable=False, reset_camera=False,
                                      render=False, show_scalar_bar=show_bar,
                                      scalar_bar_args={"title": bar_key, "vertical": True, "n_labels": n_labels,
                                                       "fmt": fmt, "position_x": 0.88, "position_y": 0.22,
                                                       "height": 0.5, "width": 0.05, "color": "#334155",
                                                       "title_font_size": 1, "label_font_size": 14,
                                                       "unconstrained_font_size": True})
                try:
                    self.plotter.scalar_bars[bar_key].SetTitle("")
                except (KeyError, AttributeError):
                    pass
                title = str(color.get("title", ""))
                if title and show_bar:
                    text_name = f"{actor_name}_title"
                    txt = self.plotter.add_text(title, position=(0.975, 0.765), viewport=True, font_size=9,
                                                color="#334155", name=text_name)
                    try:  # right-aligned so a long title never runs off the window edge
                        txt.GetTextProperty().SetJustificationToRight()
                    except AttributeError:
                        pass
                    self._surface_names.append(text_name)
                self._surface_names.append(actor_name)
                if show_bar:
                    self._scalar_bar_titles.append(bar_key)
                if spec is None:
                    lo, hi = color.get("clim") or (0.0, 1.0)
                    spec = ColorbarSpec(vmin=lo, vmax=hi, title=title, extra={"raw_title": True},
                                        cmap_key=next((k for k, m in COLORMAPS if m == color.get("cmap")), "rdbu"))
                self._colorbar_spec = spec
                continue
            self.plotter.add_mesh(mesh, color=color, opacity=float(opacity), smooth_shading=True,
                                  specular=0.35, specular_power=20, name=actor_name, pickable=False,
                                  reset_camera=False, render=False)
            self._surface_names.append(actor_name)
        self.plotter.render()

    def clear_surfaces(self, render: bool = True) -> None:
        for name in self._surface_names:
            self._remove_named_actor(name)
        self._surface_names = []
        self._colorbar_spec = None
        for title in self._scalar_bar_titles:
            try:
                self.plotter.remove_scalar_bar(title, render=False)
            except (KeyError, ValueError, AttributeError):
                pass
        self._scalar_bar_titles = []
        if render:
            self.plotter.render()

    @property
    def has_surfaces(self) -> bool:
        return bool(self._surface_names)

    def set_selected_atoms(self, indices: Sequence[int]) -> None:
        """Programmatically set selected atom indices (e.g. from Info atom table)."""
        if self._molecule is None:
            return
        cleaned: list[int] = []
        for idx in indices:
            i = int(idx)
            if 0 <= i < self._molecule.natoms and i not in cleaned:
                if self._show_hydrogens or get_element(self._molecule.symbols[i]).number != 1:
                    cleaned.append(i)
        self._selected_atoms = cleaned[-4:]
        self._rebuild_highlights()
        self._rebuild_measurement_overlay()
        self._emit_selection()
        self.plotter.render()

    def clear_selection(self) -> None:
        if not self._selected_atoms:
            return
        self._selected_atoms = []
        self._rebuild_highlights()
        self._rebuild_measurement_overlay()
        self._emit_selection()
        self.plotter.render()

    def screenshot(
        self,
        path: str | Path,
        scale: int = 1,
        transparent: bool = False,
    ) -> None:
        """Export the 3D scene to a PNG image."""
        self.plotter.render()
        self.plotter.screenshot(
            filename=str(path),
            transparent_background=bool(transparent),
            scale=max(1, int(scale)),
        )

    def export_image(self, path: str | Path, *, scale: int = 2, background: str = "white", dpi: int = 300,
                     show_axes: bool = False, crop: bool = True) -> tuple[int, int]:
        """Publication image of the 3-D scene; returns ``(width, height)`` in pixels.

        ``background``: ``"white"``, ``"transparent"`` or ``"current"``. PNG or TIFF (LZW) by
        extension; the DPI value is written into the file. The axes indicator is left out
        unless ``show_axes``. ``crop`` trims the empty border (keeping a small margin).
        """
        from PIL import Image

        p = Path(path)
        ext = p.suffix.lower()
        if ext not in (".png", ".tif", ".tiff"):
            raise ValueError(f"unsupported image format {ext!r} (use .png or .tif)")
        transparent = background == "transparent"
        if background == "white":
            self.plotter.set_background("white")
        if not show_axes:
            self.plotter.hide_axes()
        # The colour bar is drawn afterwards with Matplotlib at the export DPI (VTK text sizes do
        # not follow the screenshot magnification consistently), so hide the on-screen one.
        hidden = []
        if self._colorbar_spec is not None:
            for name in self._surface_names:
                actor = self.plotter.actors.get(name)
                if name.endswith("_title") and actor is not None:
                    hidden.append(actor)
            hidden.extend(self.plotter.scalar_bars.values())
            for a in hidden:
                a.SetVisibility(False)
        try:
            want = int(self.plotter.window_size[0]) * max(1, int(scale))
            img = None
            for _ in range(3):  # the first magnified render after a resize can come out unscaled
                self.plotter.render()
                img = self.plotter.screenshot(return_img=True, transparent_background=transparent,
                                              scale=max(1, int(scale)))
                if img is not None and img.shape[1] >= 0.95 * want:
                    break
            else:
                got = "nothing" if img is None else f"{img.shape[1]} px"
                raise RuntimeError(f"the 3-D view rendered {got} instead of {want} px wide; "
                                   "try a smaller resolution factor")
        finally:
            for a in hidden:
                a.SetVisibility(True)
            self.plotter.set_background(self._background_color)
            if not show_axes:
                self.plotter.show_axes()
            self.plotter.render()
        arr = np.ascontiguousarray(img)
        if crop:
            arr = _crop_to_content(arr, transparent)
        if self._colorbar_spec is not None and self._colorbar_spec.show:
            arr = attach_colorbar(arr, self._colorbar_spec, int(dpi), transparent)
        pil = Image.fromarray(arr, "RGBA" if arr.shape[2] == 4 else "RGB")
        if not transparent and pil.mode == "RGBA":
            pil = pil.convert("RGB")
        kwargs = {"dpi": (int(dpi), int(dpi))}
        if ext in (".tif", ".tiff"):
            kwargs["compression"] = "tiff_lzw"
        pil.save(str(p), **kwargs)
        return pil.size

    @contextmanager
    def movie_session(self, *, background: str = "white", fit_points: np.ndarray | None = None):
        """Render settings for an animation: ``background`` ``"white"`` or ``"current"``; the axes
        indicator is hidden. ``fit_points`` (all atom positions of all frames) zooms out, keeping
        the viewing direction, until every frame fits. Everything is restored afterwards."""
        camera = self.plotter.camera_position
        if background == "white":
            self.plotter.set_background("white")
        self.movie_dark_background = background != "white" and self._contrast_text_color() == "#f8fafc"
        self.plotter.hide_axes()
        if fit_points is not None and len(fit_points):
            self.fit_camera_to(np.asarray(fit_points, float))
        try:
            yield self
        finally:
            self.plotter.camera_position = camera
            self.plotter.set_background(self._background_color)
            self.plotter.show_axes()
            self.plotter.render()

    def fit_camera_to(self, points: np.ndarray, pad: float = 1.0, margin: float = 1.06) -> bool:
        """Move the camera back along its viewing direction until every point (plus ``pad`` Å, an
        atom radius) is in view. Nothing changes when they already are; the camera never zooms
        in. Returns True when the camera moved."""
        cam = self.plotter.camera
        pos, foc = np.asarray(cam.position, float), np.asarray(cam.focal_point, float)
        dop = foc - pos
        dist_now = float(np.linalg.norm(dop))
        if dist_now <= 0:
            return False
        dop /= dist_now
        up = np.asarray(cam.up, float)
        up = up - dop * float(up @ dop)
        up /= np.linalg.norm(up) or 1.0
        right = np.cross(dop, up)
        w, h = (max(1, int(v)) for v in self.plotter.window_size)
        lo, hi = points.min(axis=0), points.max(axis=0)
        c = (lo + hi) / 2.0
        rel = points - c
        x, y = np.abs(rel @ right) + pad, np.abs(rel @ up) + pad
        z = -(rel @ dop)                       # towards the camera
        if cam.GetParallelProjection():
            need_scale = margin * max(float(y.max()), float(x.max()) * h / w)
            # in view already? (relative to the current focal point)
            rel0 = points - foc
            ok = (np.abs(rel0 @ up) + pad <= cam.GetParallelScale()).all() and \
                 (np.abs(rel0 @ right) + pad <= cam.GetParallelScale() * w / h).all()
            if ok:
                return False
            cam.SetFocalPoint(*c)
            cam.SetPosition(*(c - dop * dist_now))
            cam.SetParallelScale(max(need_scale, cam.GetParallelScale()))
        else:
            tan_v = np.tan(np.radians(cam.GetViewAngle()) / 2.0)
            tan_h = tan_v * w / h
            rel0 = points - pos                   # current view: depth and offsets from the eye
            depth = rel0 @ dop
            inside = (depth > pad) & (np.abs(rel0 @ right) + pad <= depth * tan_h) & \
                     (np.abs(rel0 @ up) + pad <= depth * tan_v)
            if inside.all():
                return False
            dist = margin * float(np.max(np.maximum(x / tan_h, y / tan_v) + z))
            cam.SetFocalPoint(*c)
            cam.SetPosition(*(c - dop * max(dist, 1e-3)))
        self.plotter.renderer.ResetCameraClippingRange()
        return True

    movie_dark_background = False

    def capture_frame(self, *, scale: int = 1) -> np.ndarray:
        """The scene as an RGB array (``scale`` × the window size)."""
        scale = max(1, int(scale))
        want = int(self.plotter.window_size[0]) * scale
        img = None
        for _ in range(3):  # the first magnified render after a change can come out unscaled
            self.plotter.render()
            img = self.plotter.screenshot(return_img=True, scale=scale)
            if img is not None and img.shape[1] >= 0.95 * want:
                break
        else:
            got = "nothing" if img is None else f"{img.shape[1]} px"
            raise RuntimeError(f"the 3-D view rendered {got} instead of {want} px wide; "
                               "try a smaller resolution factor")
        return np.ascontiguousarray(np.asarray(img)[..., :3])

    def grab_qimage(self) -> QImage:
        """Capture the current VTK framebuffer as a ``QImage`` for window compositing."""
        self.plotter.render()
        img = self.plotter.screenshot(return_img=True)
        if img is None:
            return QImage()
        arr = np.ascontiguousarray(img)
        h, w = arr.shape[:2]
        if arr.ndim == 3 and arr.shape[2] == 4:
            qimg = QImage(arr.data, w, h, 4 * w, QImage.Format.Format_RGBA8888)
        else:
            qimg = QImage(arr.data, w, h, 3 * w, QImage.Format.Format_RGB888)
        return qimg.copy()

    def close_plotter(self) -> None:
        """Cleanly release VTK/Qt resources on shutdown."""
        try:
            self.plotter.close()
        except Exception:
            pass

    # ------------------------------------------------------------------ scene construction
    def _visible_atom_mask(self) -> np.ndarray:
        if self._molecule is None:
            return np.zeros(0, dtype=bool)
        if self._show_hydrogens:
            return np.ones(self._molecule.natoms, dtype=bool)
        return np.array(
            [get_element(s).number != 1 for s in self._molecule.symbols],
            dtype=bool,
        )

    def _clear_scene_actors(self) -> None:
        ren = self.plotter.renderer
        for batch in self._atom_batches:
            ren.RemoveActor(batch.actor)
        self._atom_batches.clear()

        if self._bond_batch is not None:
            ren.RemoveActor(self._bond_batch.actor)
            self._bond_batch = None
        if self._partial_bond_batch is not None:
            ren.RemoveActor(self._partial_bond_batch.actor)
            self._partial_bond_batch = None
        if self._multi_bond_batch is not None:
            ren.RemoveActor(self._multi_bond_batch.actor)
            self._multi_bond_batch = None

        self._remove_actor_ref("_highlight_actor")
        self._remove_actor_ref("_measure_line_actor")
        self._remove_actor_ref("_arrow_actor")
        self._remove_named_actor("atom_labels")
        self._remove_named_actor("measure_labels")
        self._remove_contacts()

    def _remove_actor_ref(self, attr_name: str) -> None:
        actor = getattr(self, attr_name, None)
        if actor is not None:
            self.plotter.renderer.RemoveActor(actor)
            setattr(self, attr_name, None)

    def _remove_named_actor(self, name: str) -> None:
        try:
            self.plotter.remove_actor(name, render=False)
        except Exception:
            pass

    def _rebuild_bonds_only(self) -> None:
        """Replace the bond actors (atoms untouched) after the bond list changed."""
        ren = self.plotter.renderer
        for name in ("_bond_batch", "_partial_bond_batch", "_multi_bond_batch"):
            batch = getattr(self, name)
            if batch is not None:
                ren.RemoveActor(batch.actor)
                setattr(self, name, None)
        self._add_bond_batches()

    def set_show_bond_orders(self, show: bool) -> None:
        self._show_bond_orders = bool(show)
        if self._molecule is not None:
            self._rebuild_bonds_only()
            self.plotter.render()

    @property
    def show_bond_orders(self) -> bool:
        return self._show_bond_orders

    def _bond_geometry(self) -> dict[str, tuple[list, list, list]]:
        """Visible bonds split by how they are drawn: ``{"full"|"thin"|"dashed": (pairs, offsets, refs)}``."""
        vis = self._visible_atom_mask()
        nb: dict[int, list[tuple[int, float]]] = defaultdict(list)
        for i, j, o in self._bonds:
            if o >= 1.0:
                nb[i].append((j, o))
                nb[j].append((i, o))

        def ref_atom(i: int, j: int, prefer_aromatic: bool) -> int:
            for a, b in ((i, j), (j, i)):
                if prefer_aromatic:
                    arom = [k for k, o in nb[a] if k != b and abs(o - 1.5) < 0.01]
                    if arom:
                        return arom[0]
                cands = [k for k, _o in nb[a] if k != b and vis[k]]
                heavy = [k for k in cands if get_element(self._molecule.symbols[k]).number > 1]
                if heavy or cands:
                    return (heavy or cands)[0]
            return -1

        thick = _BOND_SPACING.get(self._style, 0.09)
        out: dict[str, tuple[list, list, list]] = {"full": ([], [], []), "thin": ([], [], []), "dashed": ([], [], [])}

        def put(kind: str, i: int, j: int, off: float = 0.0, ref: int = -1) -> None:
            out[kind][0].append((i, j))
            out[kind][1].append(off)
            out[kind][2].append(ref)

        for i, j, o in self._bonds:
            if not (vis[i] and vis[j]):
                continue
            if o < 1.0:
                put("dashed", i, j)
            elif not self._show_bond_orders or o < 1.25:
                put("full", i, j)
            elif abs(o - 1.5) < 0.01:          # aromatic: full bond + dashed line inside the ring
                put("full", i, j)
                put("dashed", i, j, 2.4 * thick, ref_atom(i, j, True))
            elif o < 2.5:                      # double: two thin parallel sticks
                r = ref_atom(i, j, False)
                put("thin", i, j, thick, r)
                put("thin", i, j, -thick, r)
            else:                              # triple: three thin sticks
                r = ref_atom(i, j, False)
                put("thin", i, j, 0.0, r)
                put("thin", i, j, 1.7 * thick, r)
                put("thin", i, j, -1.7 * thick, r)
        return out

    def _add_bond_batches(self) -> None:
        if self._molecule is None or self._style == "spacefill":
            return
        ren = self.plotter.renderer
        geo = self._bond_geometry()
        for kind, attr, extra in (("full", "_bond_batch", {}),
                                  ("thin", "_multi_bond_batch", {"thin": True}),
                                  ("dashed", "_partial_bond_batch", {"dashes": 6})):
            pairs, offs, refs = geo[kind]
            if not pairs:
                continue
            batch = _HalfBondBatch(bond_pairs=np.asarray(pairs, dtype=np.int64), symbols=self._molecule.symbols,
                                   full_coords=self._coords, style=self._style,
                                   offsets=np.asarray(offs, dtype=np.float64),
                                   refs=np.asarray(refs, dtype=np.int64), atom_colors=self._atom_colors(),
                                   **extra)
            setattr(self, attr, batch)
            ren.AddActor(batch.actor)

    def _rebuild_scene(self, keep_camera: bool = False) -> None:
        self._clear_scene_actors()
        if self._molecule is None or self._molecule.natoms == 0:
            self.plotter.render()
            return

        vis_mask = self._visible_atom_mask()
        vis_bonds = [
            (i, j) for i, j, o in self._bonds if vis_mask[i] and vis_mask[j] and o >= 1.0
        ]

        # Determine which atoms should have sphere glyphs
        bonded_set: set[int] = set()
        for i, j in vis_bonds:
            bonded_set.add(i)
            bonded_set.add(j)

        groups: dict[str, list[int]] = defaultdict(list)
        for idx, sym in enumerate(self._molecule.symbols):
            if not vis_mask[idx]:
                continue
            if self._style == "wireframe" and idx in bonded_set:
                continue
            canonical = get_element(sym).symbol
            groups[canonical].append(idx)

        # Adaptive sphere resolution so 1000+ atoms stay smooth
        natoms_vis = int(np.count_nonzero(vis_mask))
        sphere_res = 12 if natoms_vis > 400 else (18 if natoms_vis > 120 else 28)

        ren = self.plotter.renderer
        atom_colors = self._atom_colors()
        for sym, indices in groups.items():
            idx_arr = np.asarray(indices, dtype=np.int64)
            radius = _atom_visual_radius(sym, self._style)
            batch = _ElementGlyphBatch(
                element_symbol=sym,
                atom_indices=idx_arr,
                coords=self._coords[idx_arr],
                radius=radius,
                resolution=sphere_res,
                colors=atom_colors[idx_arr] if atom_colors is not None else None,
            )
            ren.AddActor(batch.actor)
            self._atom_batches.append(batch)

        # Batched half-bond cylinders / wireframe lines (multiple bonds as parallel strands)
        self._add_bond_batches()

        self._rebuild_highlights()
        self._rebuild_measurement_overlay()
        self._rebuild_atom_labels()
        self._rebuild_arrows()
        self._rebuild_cell()
        self._rebuild_contacts()

        # Only switch when the projection actually changes: pyvista's disable_parallel_projection()
        # re-derives the camera distance from parallel_scale, which pulls a perspective camera in
        # to ~4 Å on every keep_camera rebuild (edits, style changes) when called unconditionally.
        if bool(self.plotter.camera.GetParallelProjection()) != self._orthographic:
            if self._orthographic:
                self.plotter.enable_parallel_projection()
            else:
                self.plotter.disable_parallel_projection()

        if not keep_camera:
            self.reset_view()
        else:
            self.plotter.reset_camera_clipping_range()
            self.plotter.render()

    # ------------------------------------------------------------------ weak interactions
    #: more atoms than this: contacts are not searched (every pair is looked at)
    CONTACT_MAX_ATOMS = 6000

    def set_contacts(self, *, hbonds: bool | None = None, contacts: bool | None = None,
                     distances: bool | None = None) -> None:
        """Dashed lines for hydrogen bonds and for contacts below the van der Waals distance."""
        if hbonds is not None:
            self._show_hbonds = bool(hbonds)
        if contacts is not None:
            self._show_contacts = bool(contacts)
        if distances is not None:
            self._show_contact_distances = bool(distances)
        self._rebuild_contacts()
        self.plotter.render()

    @property
    def contact_counts(self) -> tuple[int, int]:
        """(hydrogen bonds, other contacts) drawn at the moment."""
        return self._n_contacts

    def _remove_contacts(self) -> None:
        for name in ("hbond_lines", "contact_lines", "contact_labels"):
            self._remove_named_actor(name)
        self._n_contacts = (0, 0)

    def _rebuild_contacts(self) -> None:
        self._remove_contacts()
        mol = self._molecule
        if mol is None or not (self._show_hbonds or self._show_contacts) or mol.natoms > self.CONTACT_MAX_ATOMS:
            return
        from orcanvas.core.contacts import ContactFinder

        if self._contact_finder is None or self._contact_bonds is not self._bonds or \
                self._contact_finder.symbols != mol.symbols:
            self._contact_finder = ContactFinder(mol.symbols, self._bonds)
            self._contact_bonds = self._bonds
        vis = self._visible_atom_mask()
        found = self._contact_finder.hydrogen_bonds(self._coords)
        hb = []
        for b in found if self._show_hbonds else ():
            if vis[b.hydrogen]:
                hb.append((b.hydrogen, b.acceptor, b.distance))
            else:                                       # hydrogens hidden: from the donor atom
                hb.append((b.donor, b.acceptor,
                           float(np.linalg.norm(self._coords[b.donor] - self._coords[b.acceptor]))))
        other = [c for c in self._contact_finder.close_contacts(self._coords, skip=found if self._show_hbonds else ())
                 if vis[c[0]] and vis[c[1]]] if self._show_contacts else []
        self._n_contacts = (len(hb), len(other))
        for name, pairs, color in (("hbond_lines", hb, HBOND_COLOR), ("contact_lines", other, CONTACT_COLOR)):
            if pairs:
                ij = np.array([p[:2] for p in pairs], dtype=np.int64)
                mesh = _dashed_tubes(self._coords[ij[:, 0]], self._coords[ij[:, 1]])
                self.plotter.add_mesh(mesh, color=color, name=name, pickable=False, reset_camera=False, render=False,
                                      smooth_shading=False, ambient=0.45, specular=0.0)
        if self._show_contact_distances and (hb or other):
            pairs = hb + other
            mid = np.array([(self._coords[i] + self._coords[j]) / 2 for i, j, _d in pairs])
            self.plotter.add_point_labels(mid, [f"{d:.2f}" for *_ij, d in pairs], name="contact_labels", font_size=12,
                                          text_color=self._contrast_text_color(), shape=None, show_points=False,
                                          always_visible=True, render=False)

    show_cell: bool = True

    def set_show_cell(self, on: bool) -> None:
        self.show_cell = bool(on)
        self._rebuild_cell()
        self.plotter.render()

    def _rebuild_cell(self) -> None:
        """The periodic cell as 12 thin edges with a, b, c labelled at the origin corner."""
        import pyvista as pv

        for name in ("unit_cell", "unit_cell_labels"):
            self._remove_named_actor(name)
        cell = getattr(self._molecule, "cell", None) if self._molecule is not None else None
        if cell is None or not self.show_cell:
            return
        a, b, c = (np.asarray(v, float) for v in cell)
        o = np.zeros(3)
        corners = [o, a, b, c, a + b, a + c, b + c, a + b + c]
        edges = [(0, 1), (0, 2), (0, 3), (1, 4), (1, 5), (2, 4), (2, 6), (3, 5), (3, 6), (4, 7), (5, 7), (6, 7)]
        lines = [pv.Line(corners[i], corners[j]) for i, j in edges]
        mesh = lines[0].merge(lines[1:])
        self.plotter.add_mesh(mesh, color="#64748b", line_width=2, name="unit_cell", pickable=False,
                              reset_camera=False, render=False)
        self.plotter.add_point_labels(np.array([a * 1.04, b * 1.04, c * 1.04]), ["a", "b", "c"],
                                      name="unit_cell_labels", font_size=12, text_color="#475569", shape=None,
                                      show_points=False, always_visible=True, render=False)

    def _contrast_text_color(self) -> str:
        c = QColor(self._background_color)
        luminance = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
        return "#111827" if luminance > 135 else "#f8fafc"

    def _rebuild_highlights(self) -> None:
        self._remove_actor_ref("_highlight_actor")
        if self._molecule is None or not self._selected_atoms:
            return

        pts = self._coords[self._selected_atoms]
        poly = vtkPolyData()
        poly.SetPoints(_make_vtk_points(pts))

        radii = np.array(
            [_atom_visual_radius(self._molecule.symbols[i], self._style) * 1.32 for i in self._selected_atoms],
            dtype=np.float64,
        )
        vtk_rad = numpy_to_vtk(radii, deep=True)
        vtk_rad.SetName("Radius")
        poly.GetPointData().SetScalars(vtk_rad)

        sphere = vtkSphereSource()
        sphere.SetRadius(1.0)
        sphere.SetThetaResolution(20)
        sphere.SetPhiResolution(20)

        glyph = vtkGlyph3D()
        glyph.SetSourceConnection(sphere.GetOutputPort())
        glyph.SetInputData(poly)
        glyph.SetScaleModeToScaleByScalar()
        glyph.SetScaleFactor(1.0)
        glyph.OrientOff()

        mapper = vtkPolyDataMapper()
        mapper.SetInputConnection(glyph.GetOutputPort())
        mapper.ScalarVisibilityOff()

        actor = vtkActor()
        actor.SetMapper(mapper)
        prop = actor.GetProperty()
        prop.SetColor(0.98, 0.72, 0.12)  # warm amber highlight halo
        prop.SetOpacity(0.45)
        prop.SetInterpolationToPhong()

        self.plotter.renderer.AddActor(actor)
        self._highlight_actor = actor

    def _rebuild_measurement_overlay(self) -> None:
        self._remove_actor_ref("_measure_line_actor")
        self._remove_named_actor("measure_labels")
        if self._molecule is None or len(self._selected_atoms) < 2:
            return

        sel = self._selected_atoms
        segments: list[tuple[np.ndarray, np.ndarray]] = []
        for a, b in zip(sel[:-1], sel[1:]):
            segments.extend(_build_dashed_segments(self._coords[a], self._coords[b], n_dashes=9))

        if segments:
            pts_arr = np.empty((2 * len(segments), 3), dtype=np.float64)
            conn = np.empty((len(segments), 3), dtype=np.int64)
            for k, (p0, p1) in enumerate(segments):
                pts_arr[2 * k] = p0
                pts_arr[2 * k + 1] = p1
                conn[k] = (2, 2 * k, 2 * k + 1)

            poly = vtkPolyData()
            poly.SetPoints(_make_vtk_points(pts_arr))
            cells = vtkCellArray()
            cells.ImportLegacyFormat(numpy_to_vtkIdTypeArray(np.ascontiguousarray(conn.ravel(), dtype=np.int64), deep=True))
            poly.SetLines(cells)

            mapper = vtkPolyDataMapper()
            mapper.SetInputData(poly)
            actor = vtkActor()
            actor.SetMapper(mapper)
            prop = actor.GetProperty()
            prop.SetColor(0.90, 0.36, 0.05)
            prop.SetLineWidth(2.6)
            prop.LightingOff()
            self.plotter.renderer.AddActor(actor)
            self._measure_line_actor = actor

        # 3D measurement label
        label_pos: np.ndarray | None = None
        label_text: str | None = None
        tmp_mol = Molecule(symbols=self._molecule.symbols, coords=self._coords)
        try:
            if len(sel) == 2:
                val = tmp_mol.distance(sel[0], sel[1])
                label_pos = 0.5 * (self._coords[sel[0]] + self._coords[sel[1]])
                label_text = f"{val:.4f} Å"
            elif len(sel) == 3:
                val = tmp_mol.angle(sel[0], sel[1], sel[2])
                label_pos = (
                    0.5 * self._coords[sel[1]]
                    + 0.25 * self._coords[sel[0]]
                    + 0.25 * self._coords[sel[2]]
                )
                label_text = f"{val:.2f}°"
            elif len(sel) == 4:
                val = tmp_mol.dihedral(sel[0], sel[1], sel[2], sel[3])
                label_pos = 0.5 * (self._coords[sel[1]] + self._coords[sel[2]])
                label_text = f"{val:.2f}°"
        except ValueError:
            label_text = None

        if label_pos is not None and label_text is not None:
            try:
                self.plotter.add_point_labels(
                    np.asarray([label_pos]),
                    [label_text],
                    name="measure_labels",
                    font_size=14,
                    bold=True,
                    text_color="#b45309",
                    shape_color="#fffbeb",
                    shape_opacity=0.88,
                    show_points=False,
                    always_visible=True,
                    render=False,
                )
            except Exception:
                pass

    def _rebuild_atom_labels(self) -> None:
        self._remove_named_actor("atom_labels")
        if self._molecule is None or self._label_mode == "off":
            return

        vis_mask = self._visible_atom_mask()
        vis_indices = np.nonzero(vis_mask)[0]
        if vis_indices.size == 0:
            return

        labels: list[str] = []
        pts: list[np.ndarray] = []
        for idx in vis_indices:
            i = int(idx)
            sym = self._molecule.symbols[i]
            disp_idx = i + self._atom_index_base
            if self._label_mode == "element_index":
                text = f"{sym}{disp_idx}"
            elif self._label_mode == "index":
                text = str(disp_idx)
            elif self._label_mode == "charge":
                # the charges the atoms are coloured by, if any, else the default (Mulliken)
                q = self._color_values if self._color_values is not None else self._charges
                if q is not None and i < len(q):
                    text = f"{q[i]:+.3f}"
                else:
                    text = f"{sym}{disp_idx}"
            else:
                continue
            labels.append(text)
            pts.append(self._coords[i])

        self.label_texts = list(labels)
        if not labels:
            return

        try:
            self.plotter.add_point_labels(
                np.asarray(pts, dtype=np.float64),
                labels,
                name="atom_labels",
                font_size=12,
                text_color=self._contrast_text_color(),
                shape=None,
                show_points=False,
                always_visible=True,
                render=False,
            )
        except Exception:
            pass

    def _rebuild_arrows(self) -> None:
        self._remove_actor_ref("_arrow_actor")
        if self._molecule is None or self._displacement_vectors is None:
            return

        vis_mask = self._visible_atom_mask()
        vecs = self._displacement_vectors
        norms = np.linalg.norm(vecs, axis=1)
        max_norm = float(np.max(norms[vis_mask])) if np.any(vis_mask) else 0.0
        if max_norm < 1e-6:
            return

        # Scale arrows so the largest displacement vector is ~1.35 Å long
        scale = 1.35 / max_norm
        active = vis_mask & (norms > 0.03 * max_norm)
        if not np.any(active):
            return

        origins = self._coords[active]
        scaled_vecs = vecs[active] * scale

        poly = vtkPolyData()
        poly.SetPoints(_make_vtk_points(origins))
        vtk_vecs = numpy_to_vtk(np.ascontiguousarray(scaled_vecs, dtype=np.float64), deep=True)
        vtk_vecs.SetName("Vectors")
        poly.GetPointData().SetVectors(vtk_vecs)

        arrow = vtkArrowSource()
        arrow.SetTipLength(0.28)
        arrow.SetTipRadius(0.095)
        arrow.SetShaftRadius(0.038)
        arrow.SetShaftResolution(16)
        arrow.SetTipResolution(16)

        glyph = vtkGlyph3D()
        glyph.SetSourceConnection(arrow.GetOutputPort())
        glyph.SetInputData(poly)
        glyph.SetVectorModeToUseVector()
        glyph.SetScaleModeToScaleByVector()
        glyph.SetScaleFactor(1.0)
        glyph.OrientOn()

        mapper = vtkPolyDataMapper()
        mapper.SetInputConnection(glyph.GetOutputPort())
        mapper.ScalarVisibilityOff()

        actor = vtkActor()
        actor.SetMapper(mapper)
        prop = actor.GetProperty()
        prop.SetColor(0.04, 0.56, 0.72)  # vivid teal-cyan arrows, clearly distinct from CPK atoms
        prop.SetInterpolationToPhong()
        prop.SetAmbient(0.25)
        prop.SetDiffuse(0.75)
        prop.SetSpecular(0.30)

        self.plotter.renderer.AddActor(actor)
        self._arrow_actor = actor

    # ------------------------------------------------------------------ picking & events
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.plotter.interactor:
            etype = event.type()
            if self._drag_mode:
                if etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                    if self.begin_drag(event.position().toPoint(), event.modifiers()):
                        return True            # the camera does not turn while atoms are dragged
                elif etype == QEvent.Type.MouseMove and self._drag is not None:
                    self.drag_to(event.position().toPoint())
                    return True
                elif etype == QEvent.Type.MouseButtonRelease and self._drag is not None:
                    self.end_drag()
                    return True
            if etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._press_pos = event.position().toPoint()
            elif etype == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                if self._press_pos is not None:
                    rel_pos = event.position().toPoint()
                    delta = rel_pos - self._press_pos
                    self._press_pos = None
                    if abs(delta.x()) <= 4 and abs(delta.y()) <= 4:
                        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                        self._handle_pick(rel_pos, ctrl=ctrl)
            elif etype == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                self.clear_selection()
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.clear_selection()
            event.accept()
            return
        super().keyPressEvent(event)

    def _display_to_ray(self, qt_pos: QPoint) -> tuple[np.ndarray, np.ndarray]:
        interactor = self.plotter.interactor
        dpr = float(interactor.devicePixelRatioF())
        vx = float(qt_pos.x()) * dpr
        vy = float(interactor.height() - qt_pos.y()) * dpr

        ren = self.plotter.renderer
        ren.SetDisplayPoint(vx, vy, 0.0)
        ren.DisplayToWorld()
        w0 = ren.GetWorldPoint()
        p0 = np.array(w0[:3], dtype=np.float64) / (w0[3] if w0[3] != 0.0 else 1.0)

        ren.SetDisplayPoint(vx, vy, 1.0)
        ren.DisplayToWorld()
        w1 = ren.GetWorldPoint()
        p1 = np.array(w1[:3], dtype=np.float64) / (w1[3] if w1[3] != 0.0 else 1.0)

        direction = p1 - p0
        norm = float(np.linalg.norm(direction))
        if norm > 0.0:
            direction /= norm
        return p0, direction

    def set_place_mode(self, on: bool) -> None:
        """In place mode a plain click asks to put a fragment there (see :attr:`place_requested`)."""
        self._place_mode = bool(on)
        if on:
            self._drag_mode = False
        self.plotter.interactor.setCursor(Qt.CursorShape.CrossCursor if on else Qt.CursorShape.ArrowCursor)

    # ------------------------------------------------------------------ dragging atoms
    def set_drag_mode(self, on: bool) -> None:
        """Drag mode: pressing on an atom and moving moves atoms instead of the camera.

        Plain drag: the atom, or the whole selection when the atom is selected; Shift: the
        bonded fragment; Ctrl: turn the moving part about its centre. Pressing on empty space
        still turns the view. The result is reported once, on release (:attr:`drag_finished`)."""
        self._drag_mode = bool(on)
        if on:
            self._place_mode = False
        self._drag = None
        self.plotter.interactor.setCursor(Qt.CursorShape.OpenHandCursor if on else Qt.CursorShape.ArrowCursor)

    @property
    def drag_mode(self) -> bool:
        return self._drag_mode

    def _camera_axes(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(view direction, screen up, screen right) as unit vectors."""
        cam = self.plotter.camera
        dop = np.asarray(cam.focal_point, float) - np.asarray(cam.position, float)
        dop /= np.linalg.norm(dop) or 1.0
        up = np.asarray(cam.up, float)
        up = up - dop * float(up @ dop)
        up /= np.linalg.norm(up) or 1.0
        return dop, up, np.cross(dop, up)

    def _fragment(self, atom: int) -> list[int]:
        nb: list[list[int]] = [[] for _ in range(self._molecule.natoms)]
        for i, j, order in self._bonds:
            if order >= 1.0:
                nb[i].append(j)
                nb[j].append(i)
        seen, stack = {atom}, [atom]
        while stack:
            for j in nb[stack.pop()]:
                if j not in seen:
                    seen.add(j)
                    stack.append(j)
        return sorted(seen)

    def begin_drag(self, pos: QPoint, modifiers=Qt.KeyboardModifier.NoModifier) -> bool:
        """Start dragging if ``pos`` is on an atom; returns False otherwise (the camera moves)."""
        if self._molecule is None:
            return False
        atom = self._pick_atom(pos)
        if atom is None:
            return False
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            idx = self._fragment(atom)
        elif atom in self._selected_atoms:
            idx = sorted(set(self._selected_atoms))
        else:
            idx = [atom]
        start = self._coords.copy()
        self._drag = {
            "idx": idx, "start": start, "anchor": start[atom].copy(), "press": QPoint(pos),
            "rotate": bool(modifiers & Qt.KeyboardModifier.ControlModifier),
            "center": start[idx].mean(axis=0), "moved": False,
        }
        self.plotter.interactor.setCursor(Qt.CursorShape.ClosedHandCursor)
        return True

    def drag_to(self, pos: QPoint) -> None:
        d = self._drag
        if d is None:
            return
        coords = d["start"].copy()
        idx = d["idx"]
        dop, up, right = self._camera_axes()
        if d["rotate"]:
            from orcanvas.builder.edit import rotation_matrix

            dx, dy = pos.x() - d["press"].x(), pos.y() - d["press"].y()
            rot = rotation_matrix(up, 0.5 * dx) @ rotation_matrix(right, 0.5 * dy)   # 0.5° per pixel
            c = d["center"]
            coords[idx] = (coords[idx] - c) @ rot.T + c
        else:
            # follow the mouse in the plane through the grabbed atom, facing the camera
            origin, ray = self._display_to_ray(pos)
            denom = float(ray @ dop)
            if abs(denom) < 1e-9:
                return
            t = float((d["anchor"] - origin) @ dop) / denom
            coords[idx] += origin + t * ray - d["anchor"]
        d["moved"] = bool(np.abs(coords - d["start"]).max() > 1e-6)
        self.update_coordinates(coords, rebond=False)

    def end_drag(self) -> None:
        d, self._drag = self._drag, None
        self.plotter.interactor.setCursor(Qt.CursorShape.OpenHandCursor if self._drag_mode
                                          else Qt.CursorShape.ArrowCursor)
        if d is not None and d["moved"]:
            self.drag_finished.emit(list(d["idx"]), d["start"].copy(), self._coords.copy())

    @property
    def place_mode(self) -> bool:
        return self._place_mode

    def _focal_plane_point(self, qt_pos: QPoint) -> np.ndarray:
        """Where the click ray meets the plane through the camera focal point."""
        origin, direction = self._display_to_ray(qt_pos)
        cam = self.plotter.camera
        focal = np.array(cam.focal_point, dtype=np.float64)
        normal = np.array(cam.direction, dtype=np.float64)
        denom = float(direction @ normal)
        if abs(denom) < 1e-9:
            return focal
        t = float((focal - origin) @ normal) / denom
        return origin + t * direction

    def _handle_pick(self, qt_pos: QPoint, *, ctrl: bool) -> None:
        if self._place_mode and not ctrl:
            hit = self._pick_atom(qt_pos)
            if hit is not None:
                self.place_requested.emit(hit, self._coords[hit].copy())
            else:
                empty = self._molecule is None or self._molecule.natoms == 0
                self.place_requested.emit(None, np.zeros(3) if empty else self._focal_plane_point(qt_pos))
            return
        if self._molecule is None or self._molecule.natoms == 0:
            return

        vis_mask = self._visible_atom_mask()
        vis_indices = np.nonzero(vis_mask)[0]
        if vis_indices.size == 0:
            return

        origin, direction = self._display_to_ray(qt_pos)
        centers = self._coords[vis_indices]
        radii = np.array(
            [max(0.24, _atom_visual_radius(self._molecule.symbols[int(i)], self._style)) for i in vis_indices],
            dtype=np.float64,
        )
        local_hit = ray_sphere_pick(origin, direction, centers, radii)

        if local_hit is None:
            if not ctrl:
                self.clear_selection()
            return

        atom_idx = int(vis_indices[local_hit])
        if ctrl:
            if atom_idx in self._selected_atoms:
                self._selected_atoms.remove(atom_idx)
            else:
                self._selected_atoms.append(atom_idx)
                if len(self._selected_atoms) > 4:
                    self._selected_atoms = self._selected_atoms[-4:]
        else:
            self._selected_atoms = [atom_idx]

        self._rebuild_highlights()
        self._rebuild_measurement_overlay()
        self._emit_selection()
        self.plotter.render()

    def _pick_atom(self, qt_pos: QPoint) -> int | None:
        if self._molecule is None or self._molecule.natoms == 0:
            return None
        vis_indices = np.nonzero(self._visible_atom_mask())[0]
        if vis_indices.size == 0:
            return None
        origin, direction = self._display_to_ray(qt_pos)
        radii = np.array([max(0.24, _atom_visual_radius(self._molecule.symbols[int(i)], self._style))
                          for i in vis_indices], dtype=np.float64)
        hit = ray_sphere_pick(origin, direction, self._coords[vis_indices], radii)
        return None if hit is None else int(vis_indices[hit])

    def _atom_label(self, idx: int) -> str:
        assert self._molecule is not None
        return f"{self._molecule.symbols[idx]}{idx + self._atom_index_base}"

    def format_measurement_text(self) -> str:
        """Format the current atom selection measurement string for the status bar."""
        if self._molecule is None or not self._selected_atoms:
            return ""
        sel = self._selected_atoms
        tmp_mol = Molecule(symbols=self._molecule.symbols, coords=self._coords)
        if len(sel) == 1:
            i = sel[0]
            x, y, z = self._coords[i]
            return tr("measure.atom", label=self._atom_label(i), x=x, y=y, z=z)
        if len(sel) == 2:
            val = tmp_mol.distance(sel[0], sel[1])
            return tr("measure.distance", a=self._atom_label(sel[0]), b=self._atom_label(sel[1]), val=val)
        if len(sel) == 3:
            try:
                val = tmp_mol.angle(sel[0], sel[1], sel[2])
            except ValueError:
                return ""
            return tr(
                "measure.angle",
                a=self._atom_label(sel[0]),
                b=self._atom_label(sel[1]),
                c=self._atom_label(sel[2]),
                val=val,
            )
        if len(sel) == 4:
            try:
                val = tmp_mol.dihedral(sel[0], sel[1], sel[2], sel[3])
            except ValueError:
                return ""
            return tr(
                "measure.dihedral",
                a=self._atom_label(sel[0]),
                b=self._atom_label(sel[1]),
                c=self._atom_label(sel[2]),
                d=self._atom_label(sel[3]),
                val=val,
            )
        return ""

    def _emit_selection(self) -> None:
        self.selection_changed.emit(list(self._selected_atoms), self.format_measurement_text())
