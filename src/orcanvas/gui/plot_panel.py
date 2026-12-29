"""Base class for the pages with a Matplotlib plot.

Loading Matplotlib takes about half a second and drawing a plot up to one more. Neither may delay the start
of the program or the opening of a file, so the canvas is made, and the plot drawn, when the page is first
shown or when something asks for the figure.
"""

from __future__ import annotations

from PySide6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget


class PlotPanel(QWidget):
    """Subclasses call :meth:`_init_plot` once, :meth:`_replot` after every change, and implement :meth:`_draw`."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._canvas = None
        self._ax = None
        self._stale = False                  # the plot changed while the page was hidden
        self._plot_options: dict = {}
        self.plot_box: QWidget | None = None

    def _init_plot(self, layout, figsize: tuple[float, float], min_height: int = 0, *, pad: float = 1.1,
                   on_click=None, on_move=None) -> None:
        """Reserve the place of the plot in ``layout``."""
        self._plot_options = {"figsize": figsize, "pad": pad, "on_click": on_click, "on_move": on_move}
        self.plot_box = QWidget(self)
        self.plot_box.setMinimumHeight(min_height)
        self.plot_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        box = QVBoxLayout(self.plot_box)
        box.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.plot_box, 1)

    @property
    def canvas(self):
        if self._canvas is None:
            from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
            from matplotlib.figure import Figure

            from orcanvas.gui.mpl_config import configure_matplotlib, keep_layout

            configure_matplotlib()
            opt = self._plot_options
            canvas = FigureCanvasQTAgg(Figure(figsize=opt["figsize"], dpi=100))
            keep_layout(canvas, pad=opt["pad"])
            if opt["on_click"] is not None:
                canvas.mpl_connect("button_press_event", opt["on_click"])
            if opt["on_move"] is not None:
                canvas.mpl_connect("motion_notify_event", opt["on_move"])
            self._canvas = canvas
            self.plot_box.layout().addWidget(canvas)
        return self._canvas

    @property
    def figure(self):
        """The figure, up to date also on a hidden page."""
        self.ensure_drawn()
        return self.canvas.figure

    @property
    def ax(self):
        """The main axes of the plot (None before anything was drawn)."""
        self.ensure_drawn()
        return self._ax

    @ax.setter
    def ax(self, value) -> None:
        self._ax = value

    def _replot(self, *_args) -> None:
        """Draw now, or when the page is next shown."""
        if self.isVisible():
            self._draw_now()
        else:
            self._stale = True

    def ensure_drawn(self) -> None:
        """The figure and the data behind it are up to date after this, also on a hidden page."""
        if self._stale:
            self._draw_now()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.ensure_drawn()

    def _draw_now(self) -> None:
        self._stale = False
        self._draw()

    def _draw(self) -> None:
        raise NotImplementedError
