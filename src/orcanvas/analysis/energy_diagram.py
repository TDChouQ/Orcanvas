"""Reaction energy diagrams (the "energy profile" figure of a mechanism paper).

A diagram is an ordered list of levels: each a label and an energy relative to a reference,
drawn as a short horizontal bar with dashed connectors between neighbours.  Levels can be split
into several pathways (series) that share positions, e.g. a catalysed and an uncatalysed route.
Drawing uses Matplotlib only (no Qt), so it can be tested and scripted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

#: a short palette that stays readable in print and for colour-blind readers (Okabe–Ito)
PALETTE = ("#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#000000")
#: labels, and levels that belong to several routes
NEUTRAL = "#1e293b"


@dataclass
class Level:
    label: str
    energy: float                      # relative energy in the diagram's unit
    position: int | None = None        # x slot (None: its index in the series)
    kind: str = ""                     # "ts" draws the value in the TS colour; free otherwise


@dataclass
class Series:
    name: str
    levels: list[Level]
    color: str = ""


@dataclass
class DiagramStyle:
    unit: str = "kcal/mol"
    decimals: int = 1
    quantity: str = "ΔG"
    bar_width: float = 0.55            # in x slots
    line_width: float = 2.2
    connector: str = "--"              # Matplotlib line style of the connectors
    show_values: bool = True
    show_labels: bool = True
    width_in: float = 6.5
    height_in: float = 3.8
    font_pt: float = 9.0
    ts_color: str = ""                 # empty: same colour as the series
    title: str = ""
    y_axis: bool = True                # False: no axis, values only (a common "clean" style)


def slots(series: Sequence[Series]) -> int:
    n = 0
    for s in series:
        for i, lv in enumerate(s.levels):
            n = max(n, (lv.position if lv.position is not None else i) + 1)
    return n


def draw(series: Sequence[Series], style: DiagramStyle | None = None, figure=None):
    """Draw the diagram into ``figure`` (a new Matplotlib Figure if None) and return it."""
    from matplotlib.figure import Figure

    st = style or DiagramStyle()
    fig = figure if figure is not None else Figure(figsize=(st.width_in, st.height_in))
    if figure is not None:
        fig.clear()
        fig.set_size_inches(st.width_in, st.height_in, forward=False)
    ax = fig.add_subplot(111)
    places = max(0, int(st.decimals))

    def number(value: float) -> str:
        return f"{round(value, places) + 0.0:.{places}f}".replace("-", "\u2212")       # a minus sign, and no "-0.0"

    all_e = [lv.energy for s in series for lv in s.levels]
    if not all_e:
        ax.set_axis_off()
        return fig
    lo, hi = min(all_e), max(all_e)
    span = max(hi - lo, 1e-6)
    pad = 0.06 * span
    half = st.bar_width / 2
    multi = len(series) > 1
    # one label per (position, text): a shared R or P is written once, each route's own TS at the
    # same position gets its label in the colour of its route (REVIEW_FABLE_4 S9)
    seen_labels: set[tuple[float, str]] = set()
    label_ys: dict[float, list[float]] = {}
    # a level several routes share (same place, name and energy) is drawn once, in no route's colour
    level_key = [[(lv.position if lv.position is not None else i, lv.label, round(lv.energy, 6))
                  for i, lv in enumerate(s.levels)] for s in series]
    shared_levels = {key for n, keys in enumerate(level_key) for key in keys
                     if any(key in other for m, other in enumerate(level_key) if m != n)}
    drawn: set[tuple] = set()
    for k, s in enumerate(series):
        color = s.color or PALETTE[k % len(PALETTE)]
        prev = None
        for i, lv in enumerate(s.levels):
            x = lv.position if lv.position is not None else i
            key = level_key[k][i]
            common, repeated = key in shared_levels, key in drawn
            drawn.add(key)
            if not repeated:
                ax.plot([x - half, x + half], [lv.energy, lv.energy], color=NEUTRAL if common else color,
                        lw=st.line_width, solid_capstyle="butt", zorder=3)
            if prev is not None:
                px, pe = prev
                ax.plot([px + half, x - half], [pe, lv.energy], color=color, lw=max(0.8, st.line_width * 0.45),
                        ls=st.connector, zorder=2)
            prev = (x, lv.energy)
            vcol = st.ts_color if (lv.kind == "ts" and st.ts_color) else NEUTRAL if common else color
            if st.show_values and not repeated:
                ax.text(x, lv.energy + pad * 0.5, number(lv.energy), ha="center", va="bottom",
                        fontsize=st.font_pt, color=vcol, zorder=4)
            if st.show_labels and lv.label and (x, lv.label) not in seen_labels:
                y = lv.energy - pad * 0.5
                taken = label_ys.setdefault(x, [])
                while any(abs(y - t) < 1.4 * pad for t in taken):
                    y -= 1.4 * pad
                ax.text(x, y, lv.label, ha="center", va="top", fontsize=st.font_pt,
                        color=color if (multi and not common) else NEUTRAL, zorder=4)
                seen_labels.add((x, lv.label))
                taken.append(y)
        if multi and s.name:
            ax.plot([], [], color=color, lw=st.line_width, label=s.name)
    n = slots(series)
    ax.set_xlim(-0.6, n - 0.4)
    ax.set_ylim(lo - 4 * pad, hi + 3 * pad)
    ax.set_xticks([])
    for side in ("top", "right", "bottom"):
        ax.spines[side].set_visible(False)
    if st.y_axis:
        ax.set_ylabel(f"{st.quantity} ({st.unit})", fontsize=st.font_pt + 1)
        ax.tick_params(axis="y", labelsize=st.font_pt, direction="out")
        ax.yaxis.set_major_formatter(lambda v, _i: f"{round(v, 6) + 0.0:g}".replace("-", "\u2212"))
        ax.spines["left"].set_color("#334155")
    else:
        ax.spines["left"].set_visible(False)
        ax.set_yticks([])
    ax.axhline(0.0, color="#94a3b8", lw=0.6, ls=":", zorder=1)
    if multi:
        ax.legend(frameon=False, fontsize=st.font_pt, loc="best")
    if st.title:
        ax.set_title(st.title, fontsize=st.font_pt + 2)
    fig.tight_layout()
    return fig


def levels_from_rows(rows, values: Sequence[float | None], labels: Sequence[str] | None = None) -> list[Level]:
    """Levels for the energy table's rows in the given order; rows without a value are left out.

    A row whose output has exactly one imaginary frequency is marked as a transition state.
    """
    out = []
    for i, (r, v) in enumerate(zip(rows, values)):
        if v is None:
            continue
        label = labels[i] if labels is not None else r.path.stem
        kind = "ts" if getattr(r, "n_imag", None) == 1 else ""
        out.append(Level(label=label, energy=float(v), kind=kind))
    return out
