"""Where the files that ship with Orcanvas are: the example outputs, the licence texts and the
user guide (next to Orcanvas.exe in the packages, at the top of the source tree otherwise)."""

from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import quote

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


#: GitHub (and some browsers) refuse much longer addresses
MAX_ISSUE_URL = 7000


def new_issue_url(title: str, body: str) -> str:
    """The "new issue" page with title and text filled in; a long text is cut at the start of its
    middle part, so the environment and the end of the traceback (the error itself) stay."""
    head = f"{__url__}/issues/new?title={quote(title[:120])}&body="
    intro = "What I did:\n\n(please describe)\n\n```\n"
    room = MAX_ISSUE_URL - len(head) - len(quote(intro + "\n```\n"))
    text = body.strip()
    if len(quote(text)) > room:
        lines = text.splitlines()
        keep = min(8, len(lines) // 2)
        top, rest = lines[:keep], lines[keep:]
        while rest and len(quote("\n".join([*top, "[...]", *rest]))) > room:
            rest.pop(0)
        text = "\n".join([*top, "[...]", *rest])
        while len(quote(text)) > room:
            text = text[: int(len(text) * 0.8)]
    return head + quote(f"{intro}{text}\n```\n")
