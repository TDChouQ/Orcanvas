"""Pick ``orca_plot`` / ``orca_vpot`` / ``orca_2mkl`` for an output file (pure Python, no Qt).

ORCA 6.1.1's ``orca_plot`` and ``orca_vpot`` cannot read an ORCA 7.0.0 ``.gbw`` (they print "Your
GBWFile is either corrupt or from a different ORCA version!" and stop with "OUT OF MEMORY ERROR").
ORCA 7.0.0's ``orca_plot`` prints the same warning for a 6.1.1 ``.gbw`` but plots it correctly, while
7.0.0's ``orca_vpot`` fails on it ("Error (SharkBasis): The shell pair pointer ... is zero")
(Orcanvas_review, 2026-12-10). So by default the tools are taken from the folder of the configured
ORCA installation that matches the output's ``Program Version``.

A path in the settings counts as a manual choice only when it is not the companion path of a
configured installation (paths filled in automatically by the settings dialog stay automatic).
"""

from __future__ import annotations

from dataclasses import dataclass
import ntpath
import posixpath
import re
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Iterable

from orcanvas import orca_versions
from orcanvas.runtime.orca_installs import OrcaInstall
from orcanvas.runtime.tools import ToolConfig

COMPANION_TOOLS: tuple[str, ...] = ("orca_plot", "orca_vpot", "orca_2mkl")

#: what ORCA's tools print when the ``.gbw`` was written by another ORCA version
GBW_VERSION_MARKERS: tuple[str, ...] = ("from a different ORCA version", "sizeof( TOrcaInfo )")


def gbw_version_mismatch(text: str) -> bool:
    """True when a tool's output says the ``.gbw`` comes from another ORCA version."""
    return any(m in (text or "") for m in GBW_VERSION_MARKERS)


def derive_companion_tool_path(orca_path: str, tool_name: str, mode: str) -> str:
    """Derive ``orca_plot`` / ``orca_vpot`` / ``orca_2mkl`` path in the same folder as ``orca_path``."""
    raw = orca_path.strip()
    if not raw:
        return ""
    if mode == "wsl":
        parent = str(PurePosixPath(raw).parent)
        if parent == ".":                 # a bare command ("orca" on the PATH): the tool is on the PATH too
            return tool_name
        return f"{parent.rstrip('/')}/{tool_name}"
    # a Windows path is read as one wherever Orcanvas runs (tests, settings copied between machines)
    p = PureWindowsPath(raw) if ("\\" in raw or re.match(r"^[A-Za-z]:", raw)) else Path(raw)
    suffix = p.suffix if p.suffix.lower() == ".exe" else ""
    if str(p.parent) == ".":
        return f"{tool_name}{suffix}"
    return str(p.parent / f"{tool_name}{suffix}")


def companion_config(orca_cfg: ToolConfig, tool_name: str) -> ToolConfig:
    """``tool_name`` next to ``orca_cfg``'s ORCA, run the same way (mode, distro, environment)."""
    return ToolConfig(mode=orca_cfg.mode, path=derive_companion_tool_path(orca_cfg.path, tool_name, orca_cfg.mode),
                      distro=orca_cfg.distro, env_setup=orca_cfg.env_setup, mount_root=orca_cfg.mount_root)


def _norm(path: str, mode: str) -> str:
    """A path in a form two spellings of the same program share (review G): no quotes, ``..`` and
    doubled separators resolved; a Windows path also case-insensitive and with ``.exe``. A path on Linux
    or in WSL keeps its case (two names differing in case are two programs there)."""
    p = path.strip().strip('"').strip("'").strip()
    if not p:
        return ""
    if mode == "wsl" or not ("\\" in p or re.match(r"^[A-Za-z]:", p) or sys.platform == "win32"):
        return posixpath.normpath(p)
    p = ntpath.normpath(p.replace("/", "\\")).lower()
    if not ntpath.splitext(p)[1]:
        p += ".exe"
    return p


def _same_distro(a: ToolConfig, b: ToolConfig) -> bool:
    """Two WSL distributions differ only when both are named (empty means the default one, which
    settings of older versions left empty for the tools)."""
    da, db = a.distro.strip().lower(), b.distro.strip().lower()
    return a.mode != "wsl" or not da or not db or da == db


def _version_key(version: str) -> tuple[int, ...]:
    parts: list[int] = []
    for tok in version.strip().split("."):
        digits = "".join(ch for ch in tok if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def pick_install(installs: Iterable[OrcaInstall], version: str | None, default_id: str = "") -> OrcaInstall | None:
    """The installation whose tools should read a ``.gbw`` written by ORCA ``version``.

    Same version first; then, of the same major version, the oldest one not older than the output
    (else the newest of that major); then the newest installation (its ``orca_plot`` reads older
    files, its ``orca_vpot`` does not); with no version known, the default installation.
    """
    pool = [i for i in installs if i.tool.path.strip()]
    if not pool:
        return None
    default = next((i for i in pool if i.id == default_id), pool[0])
    ver = (version or "").strip()
    if not ver:
        return default
    exact = [i for i in pool if i.version.strip() == ver]
    if exact:
        return exact[0]
    major = orca_versions.major(ver)
    known = [i for i in pool if i.version.strip()]
    same = [i for i in known if orca_versions.major(i.version) == major]
    if same:
        target = _version_key(ver)
        newer = [i for i in same if _version_key(i.version) >= target]
        if newer:
            return min(newer, key=lambda i: _version_key(i.version))
        return max(same, key=lambda i: _version_key(i.version))
    if known:
        return max(known, key=lambda i: _version_key(i.version))
    return default


def _orca_configs(settings) -> list[ToolConfig]:
    cfgs = [i.tool for i in getattr(settings, "orca_installs", [])]
    legacy = settings.tools.get("orca")
    if legacy is not None and legacy.path.strip():
        cfgs.append(legacy)
    return cfgs


def is_manual(settings, tool_name: str) -> bool:
    """True when the settings name a ``tool_name`` that is not next to any configured ORCA."""
    cfg = settings.tools.get(tool_name)
    if cfg is None or not cfg.path.strip():
        return False
    mine = _norm(cfg.path, cfg.mode)
    for orca in _orca_configs(settings):
        if (orca.mode == cfg.mode and _same_distro(orca, cfg)
                and _norm(derive_companion_tool_path(orca.path, tool_name, orca.mode), orca.mode) == mine):
            return False
    return True


def clear_automatic_paths(settings) -> list[str]:
    """Empty the companion-tool paths that are only the same-named program next to a configured ORCA
    (filled in by older settings dialogs): empty means "take it from the matching installation".
    Otherwise such a path pointed at the old folder once that installation was changed or removed, and
    then counted as set by hand (review E, should-fix 1). Returns the names cleared."""
    cleared = []
    for name in COMPANION_TOOLS:
        cfg = settings.tools.get(name)
        if cfg is not None and cfg.path.strip() and not is_manual(settings, name):
            settings.tools[name] = ToolConfig()
            cleared.append(name)
    return cleared


@dataclass
class ResolvedTool:
    """A companion tool chosen for one output file."""

    cfg: ToolConfig
    #: the installation it was taken from (None: a manual path, or no installation configured)
    install: OrcaInstall | None = None
    #: the user chose this program in the settings
    manual: bool = False

    @property
    def version(self) -> str:
        """ORCA version of the tool, when known."""
        return self.install.version.strip() if self.install is not None else ""


def resolve_tool(settings, tool_name: str, output_version: str | None) -> ResolvedTool:
    """``tool_name`` to use for an output written by ORCA ``output_version``."""
    if is_manual(settings, tool_name):
        return ResolvedTool(settings.tools[tool_name], None, True)
    inst = pick_install(getattr(settings, "orca_installs", []), output_version, getattr(settings, "default_orca", ""))
    if inst is not None:
        return ResolvedTool(companion_config(inst.tool, tool_name), inst, False)
    legacy = settings.tools.get("orca")
    if legacy is not None and legacy.path.strip():
        return ResolvedTool(companion_config(legacy, tool_name), None, False)
    return ResolvedTool(settings.tools.get(tool_name) or ToolConfig(), None, False)


def resolve_plot_tools(settings, output_version: str | None) -> tuple[ResolvedTool, ResolvedTool]:
    """``(orca_plot, orca_vpot)`` for an output written by ORCA ``output_version``.

    A manual ``orca_plot`` without a manual ``orca_vpot`` takes ``orca_vpot`` from the same folder.
    """
    plot = resolve_tool(settings, "orca_plot", output_version)
    if plot.manual and not is_manual(settings, "orca_vpot"):
        vpot = ResolvedTool(companion_config(plot.cfg, "orca_vpot"), None, True)
    else:
        vpot = resolve_tool(settings, "orca_vpot", output_version)
    return plot, vpot
