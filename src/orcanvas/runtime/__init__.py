"""External tool runtime, Windows/WSL path helpers, and JSON settings."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from orcanvas.runtime.paths import win_to_wsl, wsl_to_win, wslpath_via_wsl
    from orcanvas.runtime.settings import DEFAULT_TOOL_KEYS, MAX_RECENT_FILES, Settings
    from orcanvas.runtime.tools import (
        ToolConfig,
        build_command,
        check_tool,
        list_wsl_distros,
        run_test_job,
    )

__all__ = [
    "DEFAULT_TOOL_KEYS",
    "MAX_RECENT_FILES",
    "Settings",
    "ToolConfig",
    "build_command",
    "check_tool",
    "list_wsl_distros",
    "run_test_job",
    "win_to_wsl",
    "wsl_to_win",
    "wslpath_via_wsl",
]


def __getattr__(name: str):
    """The names above are looked up at their first use: the start of the program needs only ``software_gl``,
    and importing the rest here (it brings NumPy) would hold up the splash screen."""
    if name in ("win_to_wsl", "wsl_to_win", "wslpath_via_wsl"):
        from orcanvas.runtime import paths as mod
    elif name in ("DEFAULT_TOOL_KEYS", "MAX_RECENT_FILES", "Settings"):
        from orcanvas.runtime import settings as mod
    elif name in __all__:
        from orcanvas.runtime import tools as mod
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(mod, name)
