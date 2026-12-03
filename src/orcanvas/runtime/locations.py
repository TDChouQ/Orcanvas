"""Where the files that ship with Orcanvas are: the example outputs, the licence texts and the
user guide (next to Orcanvas.exe in the packages, at the top of the source tree otherwise)."""

from __future__ import annotations

import sys
from pathlib import Path

from orcanvas import __url__


def install_root() -> Path:
    """The packaged program's folder, or the source tree's top folder when run from source."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[3]


def examples_dir() -> Path | None:
    d = install_root() / "examples"
    return d if d.is_dir() else None


def third_party_file() -> Path | None:
    root = install_root()
    for cand in (root / "THIRD_PARTY_LICENSES.md", root / "packaging" / "THIRD_PARTY_LICENSES.md"):
        if cand.is_file():
            return cand
    return None


def guide_url(lang: str = "en") -> str:
    name = "README.zh-CN.md" if lang.startswith("zh") else "README.md"
    return f"{__url__}/blob/main/docs/guide/{name}"


def issues_url() -> str:
    return f"{__url__}/issues"
