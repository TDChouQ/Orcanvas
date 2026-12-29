"""Shared Matplotlib styling and CJK-capable sans-serif font configuration."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from matplotlib.axes import Axes

_CONFIGURED = False


def configure_matplotlib() -> None:
    """Configure clean sans-serif fonts with full CJK and math-symbol support."""
    global _CONFIGURED
    if _CONFIGURED:
        return
    from matplotlib import rcParams          # not pyplot: the canvases are made without it

    rcParams["backend"] = "QtAgg"
    rcParams["font.family"] = "sans-serif"
    rcParams["font.sans-serif"] = [
        "Microsoft YaHei",
        "PingFang SC",
        "Noto Sans SC",
        "Noto Sans CJK SC",          # what Ubuntu / Debian / Fedora install (fonts-noto-cjk)
        "Source Han Sans SC",
        "WenQuanYi Micro Hei",
        "SimHei",
        "Arial",
        "DejaVu Sans",
    ]
    rcParams["axes.unicode_minus"] = False
    rcParams["figure.facecolor"] = "#ffffff"
    rcParams["axes.facecolor"] = "#ffffff"
    rcParams["savefig.dpi"] = 300
    _CONFIGURED = True


def style_publication_axes(ax: Axes, *, keep_right_spine: bool = False) -> None:
    """Apply crisp, publication-friendly styling with minimal chart junk."""
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(keep_right_spine)
    for side in ("left", "bottom", "right"):
        if ax.spines[side].get_visible():
            ax.spines[side].set_linewidth(1.0)
            ax.spines[side].set_color("#334155")
    ax.tick_params(direction="out", labelsize=9, colors="#1e293b")
    ax.grid(True, linestyle="--", linewidth=0.5, alpha=0.35, color="#94a3b8")


def keep_layout(canvas, pad: float = 1.1) -> None:
    """Fit the margins again whenever ``canvas`` gets another size.

    A plot made while its page is hidden is laid out for the tiny size the canvas has then; without this it
    stays a narrow strip after the page is opened.
    """
    def fit(_event) -> None:
        if canvas.width() > 50 and canvas.height() > 50 and any(ax.axison for ax in canvas.figure.axes):
            try:
                canvas.figure.tight_layout(pad=pad)
            except (ValueError, RuntimeError):         # nothing drawn yet
                pass

    canvas.mpl_connect("resize_event", fit)
