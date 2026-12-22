"""Draw the 3-D view on the CPU (Mesa llvmpipe) when the graphics driver cannot.

Old Intel drivers, remote desktops and virtual machines often have no working OpenGL 3.2: the 3-D
view stays black or empty although the file was read. With software rendering the same picture is
computed on the processor: slower, but it does not depend on the graphics card or its driver.

Windows: Qt ships Mesa as ``opengl32sw.dll``. Qt and VTK both look for ``opengl32.dll`` by name, and
Windows gives them the module of that name that is already in the process, so a copy (hard link)
named ``opengl32.dll`` is loaded before either of them asks. That has to happen before the
``QApplication`` is created and before VTK is imported; a change of the setting needs a restart.
Qt's Mesa 11.2 announces OpenGL 3.0 for the kind of context Qt asks for although it implements 3.3,
hence the ``MESA_GL_VERSION_OVERRIDE``.

Linux: Mesa is the system's OpenGL; ``LIBGL_ALWAYS_SOFTWARE`` selects its software driver.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
from pathlib import Path
import shutil
import sys

logger = logging.getLogger("orcanvas")

ENV_FLAG = "ORCANVAS_SOFTWARE_GL"
_active = False
_error = ""


def is_active() -> bool:
    """Software rendering was switched on for this run."""
    return _active


def last_error() -> str:
    """Why software rendering was asked for but could not be switched on ("" if it was)."""
    return _error


def requested(settings_path: str | Path | None, flag: bool = False) -> bool:
    """Asked for on the command line, by ``ORCANVAS_SOFTWARE_GL`` (1 / 0) or in the settings file.

    The settings file is read directly: this runs before the rest of the program is imported."""
    if flag:
        return True
    env = os.environ.get(ENV_FLAG, "").strip().lower()
    if env:
        return env not in ("0", "false", "no", "off")
    if settings_path is None:
        return False
    try:
        data = json.loads(Path(settings_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("software_rendering") is True


def mesa_dll() -> Path | None:
    """Qt's ``opengl32sw.dll`` (in the PySide6 folder, also in the packaged program)."""
    import PySide6

    for base in (Path(PySide6.__file__).resolve().parent, Path(getattr(sys, "_MEIPASS", ".")) / "PySide6"):
        dll = base / "opengl32sw.dll"
        if dll.is_file():
            return dll
    return None


def _as_opengl32(source: Path, folder: Path) -> Path:
    """``source`` under the name ``opengl32.dll`` in ``folder`` (hard link, else a copy)."""
    target = folder / "opengl32.dll"
    want = source.stat()
    if target.is_file():
        have = target.stat()
        if have.st_size == want.st_size and int(have.st_mtime) == int(want.st_mtime):
            return target
        target.unlink()
    folder.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)
    return target


def activate(cache_dir: str | Path) -> bool:
    """Switch this process to software rendering. False (see :func:`last_error`) if it cannot be."""
    global _active, _error
    if _active:
        return True
    try:
        if sys.platform == "win32":
            source = mesa_dll()
            if source is None:
                raise OSError("opengl32sw.dll is not part of this PySide6 installation")
            os.environ.setdefault("MESA_GL_VERSION_OVERRIDE", "3.3")
            os.environ.setdefault("MESA_GLSL_VERSION_OVERRIDE", "330")
            wanted = _as_opengl32(source, Path(cache_dir) / "software_gl")
            loaded = _loaded_opengl32()
            if loaded is not None and loaded.resolve() != wanted.resolve():
                raise OSError(f"{loaded} is already loaded")
            ctypes.WinDLL(str(wanted))
        else:
            os.environ["LIBGL_ALWAYS_SOFTWARE"] = "1"
    except OSError as exc:
        _error = str(exc)
        logger.warning("Software rendering could not be switched on: %s", exc)
        return False
    _active = True
    _error = ""
    logger.info("Software rendering (Mesa) is on")
    return True


def reset_environment() -> None:
    """Before starting the program again: the new process decides for itself."""
    for name in ("MESA_GL_VERSION_OVERRIDE", "MESA_GLSL_VERSION_OVERRIDE", "LIBGL_ALWAYS_SOFTWARE"):
        if _active:
            os.environ.pop(name, None)
    os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"     # the packaged program starting itself


def _loaded_opengl32() -> Path | None:
    """The file behind the ``opengl32.dll`` already in this process, if there is one (Windows)."""
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetModuleHandleW.restype = ctypes.c_void_p
    kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
    kernel32.GetModuleFileNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32]
    handle = kernel32.GetModuleHandleW("opengl32.dll")
    if not handle:
        return None
    buf = ctypes.create_unicode_buffer(1024)
    kernel32.GetModuleFileNameW(handle, buf, 1024)
    return Path(buf.value)
