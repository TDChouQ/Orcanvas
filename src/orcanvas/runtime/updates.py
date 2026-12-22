"""Is there a newer release on GitHub?

One plain GET of the public "latest release" entry; no data about the user or the computer goes with it
(the User-Agent only says "Orcanvas"). At start it is asked at most once a day, in the background, and a
failure (offline, GitHub not reachable) is silent. Nothing is downloaded or installed.
"""

from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass
from datetime import date

from orcanvas import __url__, __version__

API_URL = __url__.replace("https://github.com/", "https://api.github.com/repos/") + "/releases/latest"
RELEASES_URL = __url__ + "/releases/latest"
_MAX_BYTES = 1_000_000


class UpdateCheckError(RuntimeError):
    """GitHub could not be asked or gave no usable answer."""


@dataclass(frozen=True)
class Release:
    version: str
    url: str


def version_key(text: str) -> tuple[int, ...] | None:
    """``v0.8.1`` → (0, 8, 1); None for anything that is not a plain final version."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.(\d+))?", text.strip())
    return tuple(int(x or 0) for x in m.groups()) if m else None


def is_newer(candidate: str, current: str = __version__) -> bool:
    new = version_key(candidate)
    if new is None:
        return False
    m = re.match(r"(\d+)\.(\d+)(?:\.(\d+))?(.*)$", current)
    if not m:
        return False
    now = tuple(int(x or 0) for x in m.groups()[:3])
    # 0.8.0.dev0 comes before 0.8.0
    return new > now or (new == now and bool(m.group(4).strip()))


def latest_release(timeout: float = 8.0) -> Release:
    request = urllib.request.Request(API_URL, headers={"User-Agent": "Orcanvas",
                                                       "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:  # noqa: S310 - fixed https address
            data = json.loads(answer.read(_MAX_BYTES).decode("utf-8"))
        tag = str(data["tag_name"])
    except Exception as exc:  # noqa: BLE001 - network, TLS, JSON ... all mean "unknown"
        raise UpdateCheckError(str(exc)) from exc
    if version_key(tag) is None:
        raise UpdateCheckError(f"unexpected release tag {tag!r}")
    # only an address inside the project is ever opened, whatever the answer says
    return Release(tag.lstrip("v"), f"{__url__}/releases/tag/{tag}")


def due(last_check: str, today: date | None = None) -> bool:
    """True when the last check (ISO date) was not today."""
    return last_check != (today or date.today()).isoformat()
