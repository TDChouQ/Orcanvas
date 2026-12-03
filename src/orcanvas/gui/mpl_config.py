"""Shared Matplotlib styling and CJK-capable sans-serif font configuration."""

from __future__ import annotations

import matplotlib

matplotlib.use("QtAgg", force=False)
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.axes import Axes  # noqa: E402

_CONFIGURED = False


def configure_matplotlib() -> None:
    """Configure clean sans-serif fonts with full CJK and math-symbol support."""
    global _CONFIGURED
    if _CONFIGURED:
        return
    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.sans-serif"] = [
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
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.facecolor"] = "#ffffff"
    plt.rcParams["axes.facecolor"] = "#ffffff"
    plt.rcParams["savefig.dpi"] = 300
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
