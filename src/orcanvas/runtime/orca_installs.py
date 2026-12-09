"""Multiple ORCA installation entries for settings (pure Python, no Qt)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping
import uuid

from orcanvas import orca_versions
from orcanvas.runtime.tools import ToolConfig


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def major_of(version: str | None) -> int | None:
    """Major ORCA version number (e.g. ``7`` for ``"7.0.0"`` or ``"7"``), or None."""
    return orca_versions.major(version)


@dataclass
class OrcaInstall:
    """One configured local/WSL ORCA installation."""

    id: str = field(default_factory=_new_id)
    name: str = ""
    tool: ToolConfig = field(default_factory=ToolConfig)
    #: Last detected full version (e.g. ``"7.0.0"``); ``""`` means unknown.
    version: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            self.id = _new_id()
        else:
            self.id = self.id.strip()
        self.name = str(self.name) if isinstance(self.name, str) else ""
        if not isinstance(self.tool, ToolConfig):
            self.tool = ToolConfig()
        self.version = self.version.strip() if isinstance(self.version, str) else ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "id": self.id,
            "name": self.name,
            "tool": self.tool.to_dict(),
            "version": self.version,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> OrcaInstall:
        """Deserialize from a mapping, tolerating missing or unknown keys."""
        if not isinstance(data, Mapping):
            raise TypeError("OrcaInstall data must be a mapping")
        raw_tool = data.get("tool")
        if raw_tool is None:
            tool = ToolConfig()
        elif isinstance(raw_tool, Mapping):
            tool = ToolConfig.from_dict(raw_tool)
        else:
            raise TypeError("OrcaInstall.tool must be a mapping")
        raw_id = data.get("id")
        inst_id = raw_id.strip() if isinstance(raw_id, str) and raw_id.strip() else _new_id()
        raw_name = data.get("name", "")
        name = raw_name if isinstance(raw_name, str) else ""
        raw_ver = data.get("version", "")
        version = raw_ver.strip() if isinstance(raw_ver, str) else ""
        return cls(id=inst_id, name=name, tool=tool, version=version)
