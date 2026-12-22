"""Persistent JSON application settings (pure Python, no Qt dependency)."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import shutil
from typing import Any, Mapping

from orcanvas.runtime.orca_installs import OrcaInstall, major_of
from orcanvas.runtime.remote import RemoteProfile
from orcanvas.runtime.tools import ToolConfig

DEFAULT_TOOL_KEYS: tuple[str, ...] = ("orca", "orca_plot", "orca_vpot", "orca_2mkl")
MAX_RECENT_FILES: int = 15
_VALID_LANGUAGES: frozenset[str] = frozenset({"auto", "zh_CN", "en"})
VALID_DISPLAY_STYLES: tuple[str, ...] = ("ball_and_stick", "stick", "spacefill", "wireframe")
DEFAULT_BACKGROUND_COLOR: str = "#e9eef5"
VALID_ENERGY_UNITS: tuple[str, ...] = ("Eh", "kcal/mol", "kJ/mol", "eV")
#: Version of the settings file layout; bump when keys change meaning.
SETTINGS_VERSION: int = 2


def _is_valid_hex_color(value: str) -> bool:
    if not isinstance(value, str) or len(value) != 7 or not value.startswith("#"):
        return False
    return all(ch in "0123456789abcdefABCDEF" for ch in value[1:])


def _default_tools() -> dict[str, ToolConfig]:
    return {name: ToolConfig() for name in DEFAULT_TOOL_KEYS}


def _float_dict(raw) -> dict[str, float]:
    out: dict[str, float] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            try:
                out[str(k)] = float(v)
            except (TypeError, ValueError):
                continue
    return out


def _profiles(raw) -> list[RemoteProfile]:
    out: list[RemoteProfile] = []
    if isinstance(raw, list):
        for d in raw:
            if isinstance(d, dict):
                try:
                    out.append(RemoteProfile.from_dict(d))
                except TypeError:
                    continue
    return out


def _orca_installs(raw: Any) -> list[OrcaInstall]:
    out: list[OrcaInstall] = []
    if isinstance(raw, list):
        seen_ids: set[str] = set()
        for item in raw:
            if not isinstance(item, Mapping) or not isinstance(item.get("tool"), Mapping):
                continue
            try:
                inst = OrcaInstall.from_dict(item)
            except (TypeError, ValueError):
                continue
            if inst.id in seen_ids:
                inst = OrcaInstall(name=inst.name, tool=inst.tool, version=inst.version)
            seen_ids.add(inst.id)
            out.append(inst)
    return out


@dataclass
class Settings:
    """User preferences and external-tool configurations."""

    language: str = "auto"
    atom_index_base: int = 0
    energy_unit: str = "Eh"
    display_style: str = "ball_and_stick"
    background_color: str = DEFAULT_BACKGROUND_COLOR
    tools: dict[str, ToolConfig] = field(default_factory=_default_tools)
    recent_files: list[str] = field(default_factory=list)
    #: run ORCA / orca_plot / orca_vpot at low CPU priority so the computer stays usable
    low_priority_jobs: bool = True
    #: draw double / triple / aromatic bonds as such (off: every bond one stick)
    show_bond_orders: bool = True
    #: dashed lines for hydrogen bonds / contacts below the van der Waals distance, with distances
    show_hbonds: bool = False
    show_contacts: bool = False
    show_contact_distances: bool = False
    #: NMR reference shieldings σ_ref (ppm) per element, e.g. TMS at the same level for H and C
    nmr_references: dict[str, float] = field(default_factory=dict)
    #: files opened while a document is shown go into a new tab (off: replace the current one)
    open_in_new_tab: bool = True
    #: draw the 3-D view on the CPU (runtime/software_gl.py); takes effect at the next start
    software_rendering: bool = False
    #: ask GitHub once a day at start whether there is a newer release (runtime/updates.py)
    check_updates: bool = True
    last_update_check: str = ""
    skipped_version: str = ""
    #: machines / clusters reached over SSH (Calculate > Remote Servers)
    remote_profiles: list[RemoteProfile] = field(default_factory=list)
    #: configured local / WSL ORCA installations (tools["orca"] mirrors the default)
    orca_installs: list[OrcaInstall] = field(default_factory=list)
    #: id of the default ORCA installation
    default_orca: str = ""
    #: id of the ORCA installation last chosen in the calculation dialog / runner
    last_orca: str = ""

    def __post_init__(self) -> None:
        if self.language not in _VALID_LANGUAGES:
            self.language = "auto"
        if self.atom_index_base not in (0, 1):
            self.atom_index_base = 0
        if self.energy_unit not in VALID_ENERGY_UNITS:
            self.energy_unit = "Eh"
        if self.display_style not in VALID_DISPLAY_STYLES:
            self.display_style = "ball_and_stick"
        if not _is_valid_hex_color(self.background_color):
            self.background_color = DEFAULT_BACKGROUND_COLOR
        for key in DEFAULT_TOOL_KEYS:
            self.tools.setdefault(key, ToolConfig())
        self.recent_files = list(self.recent_files)[:MAX_RECENT_FILES]
        self._sync_orca_state()

    def _sync_orca_state(self) -> None:
        """Keep ``default_orca``, ``last_orca`` and the ``tools['orca']`` mirror consistent."""
        ids = [inst.id for inst in self.orca_installs]
        if ids:
            if self.default_orca not in ids:
                self.default_orca = ids[0]
            if self.last_orca and self.last_orca not in ids:
                self.last_orca = ""
            default = self.default_orca_install()
            if default is not None:
                self.tools["orca"] = ToolConfig.from_dict(default.tool.to_dict())
        else:
            self.default_orca = ""
            self.last_orca = ""

    def orca_install(self, install_id: str | None) -> OrcaInstall | None:
        """Return the configured ORCA installation with ``install_id``, or None."""
        if not install_id:
            return None
        for inst in self.orca_installs:
            if inst.id == install_id:
                return inst
        return None

    def default_orca_install(self) -> OrcaInstall | None:
        """Return the default ORCA installation (first remaining if default_orca is missing)."""
        if not self.orca_installs:
            return None
        return self.orca_install(self.default_orca) or self.orca_installs[0]

    def remove_orca_install(self, install_id: str) -> bool:
        """Remove an ORCA installation by id; promotes the first remaining to default."""
        before = len(self.orca_installs)
        self.orca_installs = [i for i in self.orca_installs if i.id != install_id]
        if len(self.orca_installs) == before:
            return False
        if not self.orca_installs:
            self.tools["orca"] = ToolConfig()
        self._sync_orca_state()
        return True

    def set_default_orca(self, install_id: str) -> bool:
        """Set the default ORCA installation by id and update ``tools['orca']``."""
        if self.orca_install(install_id) is None:
            return False
        self.default_orca = install_id
        self._sync_orca_state()
        return True

    def add_recent_file(self, path: str | Path) -> None:
        """Insert a path at the top of ``recent_files``, deduplicated and capped at 15."""
        item = str(path)
        self.recent_files = [p for p in self.recent_files if p != item]
        self.recent_files.insert(0, item)
        self.recent_files = self.recent_files[:MAX_RECENT_FILES]

    def to_dict(self) -> dict[str, Any]:
        """Serialize settings to a JSON-compatible dictionary."""
        self._sync_orca_state()
        tools_dict = {k: v.to_dict() for k, v in self.tools.items()}
        default = self.default_orca_install()
        if default is not None:
            tools_dict["orca"] = default.tool.to_dict()
        return {
            "version": SETTINGS_VERSION,
            "language": self.language,
            "atom_index_base": self.atom_index_base,
            "energy_unit": self.energy_unit,
            "display_style": self.display_style,
            "background_color": self.background_color,
            "tools": tools_dict,
            "recent_files": list(self.recent_files)[:MAX_RECENT_FILES],
            "low_priority_jobs": bool(self.low_priority_jobs),
            "show_bond_orders": bool(self.show_bond_orders),
            "show_hbonds": bool(self.show_hbonds),
            "show_contacts": bool(self.show_contacts),
            "show_contact_distances": bool(self.show_contact_distances),
            "nmr_references": {str(k): float(v) for k, v in self.nmr_references.items()},
            "open_in_new_tab": bool(self.open_in_new_tab),
            "software_rendering": bool(self.software_rendering),
            "check_updates": bool(self.check_updates),
            "last_update_check": str(self.last_update_check),
            "skipped_version": str(self.skipped_version),
            "remote_profiles": [p.to_dict() for p in self.remote_profiles],
            "orca_installs": [i.to_dict() for i in self.orca_installs],
            "default_orca": self.default_orca,
            "last_orca": self.last_orca,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Settings:
        """Deserialize from a dict, tolerating missing or unknown keys."""
        raw_lang = str(data.get("language", "auto"))
        language = raw_lang if raw_lang in _VALID_LANGUAGES else "auto"

        raw_base = data.get("atom_index_base", 0)
        try:
            base_int = int(raw_base)
        except (TypeError, ValueError):
            base_int = 0
        atom_index_base = base_int if base_int in (0, 1) else 0

        energy_unit = str(data.get("energy_unit", "Eh") or "Eh")

        raw_style = str(data.get("display_style", "ball_and_stick"))
        display_style = raw_style if raw_style in VALID_DISPLAY_STYLES else "ball_and_stick"

        raw_bg = str(data.get("background_color", DEFAULT_BACKGROUND_COLOR))
        background_color = raw_bg if _is_valid_hex_color(raw_bg) else DEFAULT_BACKGROUND_COLOR

        tools = _default_tools()
        raw_tools = data.get("tools")
        if isinstance(raw_tools, Mapping):
            for name, cfg_data in raw_tools.items():
                if isinstance(cfg_data, Mapping):
                    tools[str(name)] = ToolConfig.from_dict(cfg_data)

        raw_recent = data.get("recent_files", [])
        if isinstance(raw_recent, list):
            recent_files = [str(p) for p in raw_recent if isinstance(p, (str, Path))][:MAX_RECENT_FILES]
        else:
            recent_files = []

        if "orca_installs" not in data:
            # Migrate version-1 settings: lift a configured tools["orca"] into one install
            orca_tool = tools.get("orca", ToolConfig())
            if orca_tool.path.strip():
                migrated = OrcaInstall(
                    name="ORCA",
                    tool=ToolConfig.from_dict(orca_tool.to_dict()),
                    version="",
                )
                orca_installs = [migrated]
                default_orca = migrated.id
                last_orca = migrated.id
            else:
                orca_installs = []
                default_orca = ""
                last_orca = ""
        else:
            orca_installs = _orca_installs(data.get("orca_installs"))
            raw_default = data.get("default_orca", "")
            default_orca = raw_default if isinstance(raw_default, str) else ""
            raw_last = data.get("last_orca", "")
            last_orca = raw_last if isinstance(raw_last, str) else ""

        settings = cls(
            language=language,
            atom_index_base=atom_index_base,
            energy_unit=energy_unit,
            display_style=display_style,
            background_color=background_color,
            tools=tools,
            recent_files=recent_files,
            low_priority_jobs=bool(data.get("low_priority_jobs", True)),
            show_bond_orders=bool(data.get("show_bond_orders", True)),
            show_hbonds=bool(data.get("show_hbonds", False)),
            show_contacts=bool(data.get("show_contacts", False)),
            show_contact_distances=bool(data.get("show_contact_distances", False)),
            nmr_references=_float_dict(data.get("nmr_references", {})),
            open_in_new_tab=bool(data.get("open_in_new_tab", True)),
            software_rendering=data.get("software_rendering") is True,
            check_updates=data.get("check_updates") is not False,
            last_update_check=str(data.get("last_update_check") or ""),
            skipped_version=str(data.get("skipped_version") or ""),
            remote_profiles=_profiles(data.get("remote_profiles", [])),
            orca_installs=orca_installs,
            default_orca=default_orca,
            last_orca=last_orca,
        )
        # orca_plot / orca_vpot / orca_2mkl next to a configured ORCA: automatic (empty), see runtime/companion.py
        from orcanvas.runtime.companion import clear_automatic_paths

        clear_automatic_paths(settings)
        return settings

    @classmethod
    def load(cls, path: str | Path) -> Settings:
        """Load settings from JSON.

        - If ``path`` does not exist, returns default :class:`Settings`.
        - If the file is corrupt or not a JSON object, copies it to
          ``<path>.bak`` and falls back to default :class:`Settings`.
        """
        p = Path(path)
        if not p.exists():
            return cls()

        try:
            text = p.read_text(encoding="utf-8")
            parsed = json.loads(text)
            if not isinstance(parsed, dict):
                raise ValueError("Top-level JSON value must be an object.")
        except Exception:
            bak = p.with_name(p.name + ".bak")
            try:
                shutil.copy2(p, bak)
            except OSError:
                pass
            return cls()

        return cls.from_dict(parsed)

    def save(self, path: str | Path) -> None:
        """Persist settings atomically as UTF-8 JSON."""
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        payload = json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n"
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, p)
