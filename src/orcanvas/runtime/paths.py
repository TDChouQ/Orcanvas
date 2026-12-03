"""Windows <-> WSL path conversion utilities (pure string logic plus wslpath helper)."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys

_DRIVE_RE = re.compile(r"^([A-Za-z]):(?:[\\/](.*))?$")
_WSL_UNC_RE = re.compile(
    r"^(?:\\\\|//)(?:wsl\.localhost|wsl\$)[\\/]([^\\/]+)(?:[\\/](.*))?$",
    re.IGNORECASE,
)
_MNT_RE = re.compile(r"^/mnt/([A-Za-z])(?:/(.*))?$")


class PathConversionError(ValueError):
    """Raised when a Windows path cannot be reached from WSL (e.g. a ``\\\\server\\share`` path)."""


def win_to_wsl(path: str | Path, mount_root: str = "/mnt") -> str:
    """Convert a Windows path to a WSL Linux path using pure string logic.

    Supported inputs:
    - Drive paths: ``E:\\a\\b`` or ``C:/Users/x`` -> ``/mnt/e/a/b``, ``/mnt/c/Users/x``
    - WSL UNC paths: ``\\\\wsl.localhost\\Ubuntu\\home\\u`` and ``\\\\wsl$\\Ubuntu\\home\\u``
      -> ``/home/u``
    - Already-POSIX paths (starting with ``/``): returned unchanged.
    """
    raw = str(path).strip()
    if not raw:
        return ""

    # Already a POSIX absolute path
    if raw.startswith("/") and not raw.startswith("//"):
        return raw

    # \\wsl.localhost\Distro\... or \\wsl$\Distro\...
    m_unc = _WSL_UNC_RE.match(raw)
    if m_unc:
        rest = (m_unc.group(2) or "").replace("\\", "/").lstrip("/")
        return f"/{rest}" if rest else "/"

    # Other UNC paths (network shares) are not mounted in WSL by default
    if raw.startswith("\\\\") or raw.startswith("//"):
        raise PathConversionError(f"Network path {raw!r} is not reachable from WSL; use a local drive.")

    # Drive letter path e.g. E:\data\a b\x.inp or C:/Users/x
    root = "/" + mount_root.strip("/") if mount_root.strip("/") else ""
    m_drv = _DRIVE_RE.match(raw)
    if m_drv:
        drive = m_drv.group(1).lower()
        rest = (m_drv.group(2) or "").replace("\\", "/").strip("/")
        if rest:
            return f"{root}/{drive}/{rest}"
        return f"{root}/{drive}"

    # Fallback: normalize backslashes for relative paths
    return raw.replace("\\", "/")


def wsl_to_win(path: str | Path, distro: str | None = None) -> str:
    """Convert a WSL Linux path to a Windows path using pure string logic.

    - ``/mnt/e/foo/bar`` -> ``E:\\foo\\bar``
    - ``/home/user/a.out`` (requires ``distro``) -> ``\\\\wsl.localhost\\<distro>\\home\\user\\a.out``
    """
    raw = str(path).strip()
    if not raw:
        return ""

    # Already a Windows drive or UNC path
    if _DRIVE_RE.match(raw) or raw.startswith("\\\\"):
        return raw.replace("/", "\\")

    m_mnt = _MNT_RE.match(raw)
    if m_mnt:
        drive = m_mnt.group(1).upper()
        rest = (m_mnt.group(2) or "").replace("/", "\\").lstrip("\\")
        return f"{drive}:\\{rest}" if rest else f"{drive}:\\"

    if raw.startswith("/"):
        if not distro or not distro.strip():
            raise ValueError(
                f"A WSL distro name is required to convert non-/mnt Linux path {raw!r} to Windows."
            )
        rest = raw.lstrip("/").replace("/", "\\")
        d = distro.strip()
        return f"\\\\wsl.localhost\\{d}\\{rest}" if rest else f"\\\\wsl.localhost\\{d}"

    return raw.replace("/", "\\")


def detect_wsl_mount_root(distro: str | None = None, timeout: float = 15.0) -> str:
    """Ask WSL where Windows drives are mounted (``/mnt`` unless ``wsl.conf`` changes it)."""
    out = wslpath_via_wsl("C:\\", distro, timeout=timeout)
    out = out.rstrip("/")
    if out.lower().endswith("/c"):
        return out[:-2] or "/"
    return "/mnt"


def wslpath_via_wsl(
    path: str | Path,
    distro: str | None = None,
    *,
    to_windows: bool = False,
    timeout: float = 15.0,
) -> str:
    """Convert a path by invoking ``wsl.exe wslpath -a`` for edge cases (symlinks, mounts).

    Parameters
    ----------
    path:
        Input path string.
    distro:
        Optional WSL distribution name.
    to_windows:
        If ``True``, pass ``-w`` (Linux -> Windows); otherwise pass ``-u`` (Windows -> Linux).
    """
    flag = "-w" if to_windows else "-u"
    cmd: list[str] = ["wsl.exe"]
    if distro:
        cmd.extend(["-d", distro])
    cmd.extend(["--exec", "wslpath", "-a", flag, str(path)])

    kwargs: dict[str, object] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=True,
        **kwargs,  # type: ignore[arg-type]
    )
    return proc.stdout.strip()
