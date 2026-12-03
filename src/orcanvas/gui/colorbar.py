"""Colour-bar settings and Matplotlib rendering (for exports and stand-alone colour bars)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

#: (key, Matplotlib colormap); "low → high"
COLORMAPS: tuple[tuple[str, str], ...] = (
    ("rdbu", "RdBu"),          # red negative, white, blue positive (default)
    ("rainbow", "jet_r"),      # red → yellow → green → blue (GaussView-like)
    ("bwr", "bwr_r"),          # red → white → blue, saturated
    ("coolwarm", "coolwarm_r"),
    ("spectral", "Spectral"),
    ("viridis", "viridis"),
)

#: unit key → (label, factor from kcal/mol)
UNITS: dict[str, tuple[str, float]] = {
    "kcal": ("kcal/mol", 1.0),
    "kj": ("kJ/mol", 4.184),
    "ev": ("eV", 1.0 / 23.060548),
    "au": ("a.u.", 1.0 / 627.5095),
}


@dataclass
class ColorbarSpec:
    cmap_key: str = "rdbu"
    vmin: float = -30.0          # in the chosen unit
    vmax: float = 30.0
    unit: str = "kcal"
    title: str = "ESP"
    n_ticks: int = 5
    decimals: int = 0
    orientation: str = "vertical"   # for exports: "vertical" (right) / "horizontal" (below)
    show: bool = True
    font_pt: float = 0.0             # 0 = automatic from the image size
    extra: dict = field(default_factory=dict)

    @property
    def cmap(self) -> str:
        return dict(COLORMAPS).get(self.cmap_key, "RdBu")

    @property
    def unit_label(self) -> str:
        return UNITS.get(self.unit, UNITS["kcal"])[0]

    @property
    def factor(self) -> float:
        """Multiply values in kcal/mol by this to get the chosen unit."""
        return UNITS.get(self.unit, UNITS["kcal"])[1]

    @property
    def full_title(self) -> str:
        t = self.title.strip()
        if self.extra.get("raw_title"):
            return t
        return f"{t} ({self.unit_label})" if t else self.unit_label

    def copy(self, **kw) -> "ColorbarSpec":
        return replace(self, **kw)


def _figure_for(spec: ColorbarSpec, length_in: float, dpi: int, transparent: bool, font_pt: float):
    from matplotlib import colormaps
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.colorbar import ColorbarBase
    from matplotlib.colors import Normalize
    from matplotlib.figure import Figure
    from matplotlib.ticker import FormatStrFormatter

    vertical = spec.orientation != "horizontal"
    thick_in = max(0.9, 0.25 * length_in + 0.6) if vertical else max(0.75, 0.16 * length_in + 0.45)
    size = (thick_in, length_in) if vertical else (length_in, thick_in)
    fig = Figure(figsize=size, dpi=dpi)
    FigureCanvasAgg(fig)
    fig.patch.set_facecolor("white")
    fig.patch.set_alpha(0.0 if transparent else 1.0)
    rect = (0.10, 0.12, 0.16, 0.68) if vertical else (0.08, 0.50, 0.84, 0.16)
    ax = fig.add_axes(rect)
    lo, hi = sorted((float(spec.vmin), float(spec.vmax)))
    if hi - lo < 1e-12:
        hi = lo + 1.0
    cb = ColorbarBase(ax, cmap=colormaps[spec.cmap], norm=Normalize(lo, hi),
                      orientation="vertical" if vertical else "horizontal")
    cb.set_ticks(list(np.linspace(lo, hi, max(2, int(spec.n_ticks)))))
    fmt = FormatStrFormatter(f"%.{max(0, int(spec.decimals))}f")
    (cb.ax.yaxis if vertical else cb.ax.xaxis).set_major_formatter(fmt)
    cb.ax.tick_params(labelsize=font_pt, color="#334155", labelcolor="#334155")
    cb.outline.set_edgecolor("#334155")
    title = spec.full_title
    if vertical:
        ax.set_title(title, fontsize=font_pt, color="#334155", pad=font_pt * 0.9, loc="left")
    else:
        ax.set_title(title, fontsize=font_pt, color="#334155", pad=font_pt * 0.6)
    fig.canvas.draw()
    return fig


def render_colorbar(spec: ColorbarSpec, length_px: int, dpi: int, transparent: bool = False) -> np.ndarray:
    """RGBA array of the colour bar whose long side is ``length_px`` pixels."""
    length_in = length_px / dpi
    font = spec.font_pt or max(6.0, min(11.0, 4.0 * length_in))
    fig = _figure_for(spec, length_in, dpi, transparent, font)
    return np.asarray(fig.canvas.buffer_rgba()).copy()


def save_colorbar(path: str | Path, spec: ColorbarSpec, *, length_cm: float = 6.0, dpi: int = 600,
                  transparent: bool = False) -> Path:
    """Stand-alone colour bar (PNG, TIFF or SVG by extension), ``length_cm`` long."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext not in (".png", ".tif", ".tiff", ".svg"):
        p = p.with_suffix(".png")
        ext = ".png"
    length_in = length_cm / 2.54
    font = spec.font_pt or 9.0
    fig = _figure_for(spec, length_in, dpi, transparent, font)
    kwargs: dict = {"dpi": dpi, "transparent": transparent, "bbox_inches": "tight", "pad_inches": 0.04}
    if not transparent:
        kwargs["facecolor"] = "white"
    if ext in (".tif", ".tiff"):
        kwargs["pil_kwargs"] = {"compression": "tiff_lzw"}
    fig.savefig(str(p), **kwargs)
    return p


def attach_colorbar(img: np.ndarray, spec: ColorbarSpec, dpi: int, transparent: bool) -> np.ndarray:
    """Put the colour bar right of (vertical) or below (horizontal) an RGB/RGBA image."""
    vertical = spec.orientation != "horizontal"
    h, w = img.shape[:2]
    bar = render_colorbar(spec, h if vertical else w, dpi, transparent)
    if img.shape[2] == 3:
        bar = bar[..., :3]
    bar = bar.astype(img.dtype)
    fill = 0 if transparent else 255
    if vertical:
        if bar.shape[0] != h:
            bar = bar[:h] if bar.shape[0] > h else np.pad(bar, ((0, h - bar.shape[0]), (0, 0), (0, 0)),
                                                          constant_values=fill)
        return np.ascontiguousarray(np.hstack([img, bar]))
    if bar.shape[1] != w:
        bar = bar[:, :w] if bar.shape[1] > w else np.pad(bar, ((0, 0), (0, w - bar.shape[1]), (0, 0)),
                                                         constant_values=fill)
    return np.ascontiguousarray(np.vstack([img, bar]))
