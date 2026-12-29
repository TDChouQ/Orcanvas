"""Import PyVista without the rest of Matplotlib; import this before ``pyvista`` or ``pyvistaqt``.

PyVista imports ``pyplot`` and the Agg canvas for its own 2-D charts, which Orcanvas does not use. Together they
bring nearly all of Matplotlib, about 0.7 s of the start. Here both are replaced while PyVista is imported:

* ``matplotlib.pyplot`` becomes an empty module that loads itself when something is looked up in it. It stays in
  place, so a later ``import matplotlib.pyplot`` anywhere works as usual. (``importlib.util.LazyLoader`` does not
  help: in Python 3.11 a second ``import`` statement already counts as a use.)
* ``FigureCanvasAgg`` becomes a function that makes the real canvas. Only PyVista gets it.
"""

from __future__ import annotations

import importlib.util
import sys
from types import ModuleType

import matplotlib

PYPLOT = "matplotlib.pyplot"
AGG = "matplotlib.backends.backend_agg"


class _Deferred(ModuleType):
    """An empty module that fills itself when something is looked up in it."""

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        self.__class__ = ModuleType          # from here on an ordinary module, also while it loads
        try:
            self.__spec__.loader.exec_module(self)
        except BaseException:
            sys.modules.pop(self.__name__, None)
            raise
        return getattr(self, name)


def _defer_pyplot() -> None:
    spec = importlib.util.find_spec(PYPLOT)
    if spec is None or spec.loader is None:
        return
    module = _Deferred(PYPLOT)
    module.__spec__, module.__loader__ = spec, spec.loader
    module.__file__, module.__package__ = spec.origin, spec.parent
    sys.modules[PYPLOT] = module
    matplotlib.pyplot = module


def _canvas(*args, **kwargs):
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    return FigureCanvasAgg(*args, **kwargs)


def _import_pyvista() -> None:
    if PYPLOT not in sys.modules:
        _defer_pyplot()
    stand_in = None
    if AGG not in sys.modules:
        stand_in = ModuleType(AGG)
        stand_in.FigureCanvasAgg = _canvas
        sys.modules[AGG] = stand_in
    try:
        import pyvista.plotting.charts  # noqa: F401
    finally:
        if stand_in is not None and sys.modules.get(AGG) is stand_in:
            del sys.modules[AGG]


_import_pyvista()
