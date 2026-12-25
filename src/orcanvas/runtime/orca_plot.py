"""Make orbital and density cube files with ORCA's ``orca_plot`` (interactive mode, answers on stdin).

``orca_plot job.gbw -i`` renumbered its main menu between ORCA 6 and ORCA 7 because ORCA 7.0.0
inserted item 5 ("Enter grid boundaries"), shifting all later entries by one:

- ORCA 6.1.1: 1 = plot type, 2 = orbital number, 3 = operator (0 alpha / 1 beta),
  4 = grid intervals, 5 = output format, 6 = CIS/TD-DFT difference densities,
  7 = CIS/TD-DFT transition densities, 8 = AO vs MO, 9 = list densities,
  10 = density algebra, 11 = generate the plot, 12 = exit.
- ORCA 7.0.0: 1 = plot type, 2 = orbital number, 3 = operator (0 alpha / 1 beta),
  4 = grid intervals, 5 = grid boundaries, 6 = output format,
  7 = CIS/TD-DFT difference densities, 8 = CIS/TD-DFT transition densities,
  9 = AO vs MO, 10 = list densities, 11 = density algebra, 12 = generate the plot,
  13 = exit.

Rather than guessing by version, Orcanvas probes ``orca_plot <gbw> -i`` once per configured
tool (sending ``13\\n12\\n`` so ORCA 7 exits on 13 and ORCA 6.1.1 exits on 12), parses the main
menu block between ``1 - Enter type of plot`` and ``exit this program`` into a role-to-number
mapping, and caches it in the process.

The sub-dialogs and output file names are the same in ORCA 6.1.1 and 7.0.0:

- Molecular orbitals (default plot type, default format cube): ``<stem>.mo<N><a|b>.cube`` next
  to the ``.gbw``, with 0-based orbital numbers as in ORCA's orbital-energy table. Other
  gbw-format orbital files (``.nto``, ``.uno``, ``.unso``, ``.qro``) are plotted the same way
  (see :func:`plot_mo_cube`).
- SCF densities: plot type ``2`` (``(scf) electron density`` → ``<stem>.eldens.cube``) or ``3``
  (spin density → ``<stem>.spindens.cube``), then ``y`` to accept the proposed density file
  (``<stem>.scfp`` / ``<stem>.scfr``). Any other answer is taken as a file name, and when that
  file does not exist ``orca_plot`` silently falls back to the *total* density, so ``y``
  matters. These need the ``.densities`` and ``.densitiesinfo`` files ORCA writes next to the ``.gbw``.
- TD-DFT/CIS densities: the difference/transition density dialog asks
  ``Is this the one you want (y/n)?`` for ``<stem>.cis``, then the state list, and writes
  ``<stem>.cisdpNN.cube`` / ``<stem>.cistpNN.cube`` (see :func:`plot_cis_density`).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
from collections.abc import Callable, Mapping
from pathlib import Path

from orcanvas.io.cube import read_cube_header_shape
from orcanvas.runtime.companion import gbw_version_mismatch
from orcanvas.runtime.tools import (
    ToolCancelled,
    ToolConfig,
    ToolOutputLimitExceeded,
    run_tool,
)


class OrcaPlotError(RuntimeError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


#: role -> case-insensitive substring expected in ``orca_plot``'s main menu (ORCA 6.1.1 & 7.0.0)
EXPECTED_MENU: dict[str, str] = {
    "type": "type of plot",
    "orbital": "no of orbital",
    "operator": "operator",
    "grid": "grid intervals",
    "diff": "difference densit",
    "trans": "transition densit",
    "generate": "generate the plot",
    "exit": "exit",
}
#: ORCA 6.1.1 menu numbering, kept as default for callers/tests that pass no menu mapping
DEFAULT_MENU: dict[str, int] = {
    "type": 1,
    "orbital": 2,
    "operator": 3,
    "grid": 4,
    "diff": 6,
    "trans": 7,
    "generate": 11,
    "exit": 12,
}
_MENU_RE = re.compile(r"^\s*(\d{1,2})\s+-\s+(.+?)\s*$")
#: 13 exits ORCA 7 at once; ORCA 6.1.1 ignores invalid 13 and exits on 12
_PROBE_INPUT = "13\n12\n"
_PROBE_TIMEOUT = 30.0
#: normal orca_plot stdout is <15 KB; cap at 1 MiB so an EOF-looping binary cannot exhaust memory
_MAX_PLOT_OUTPUT_BYTES = 1024 * 1024

_MENU_CACHE_LOCK = threading.Lock()
_MENU_CACHE: dict[tuple[str, str, str, str], dict[str, int]] = {}


def _menu_cache_key(cfg: ToolConfig) -> tuple[str, str, str, str]:
    return (cfg.mode, cfg.path.strip(), cfg.distro.strip(), cfg.env_setup.strip())


def clear_menu_cache() -> None:
    """Clear the cached ``orca_plot`` menu mappings (intended for tests)."""
    with _MENU_CACHE_LOCK:
        _MENU_CACHE.clear()


def _extract_main_menu(stdout: str) -> dict[int, str]:
    """Return ``{number: lower_text}`` for the first main menu block in ``stdout``.

    Reads only the block starting at ``1 - Enter type of plot`` and ending at
    ``... - exit this program`` (stopping early at a non-menu line or a restarted list if
    ``exit`` is missing), so later sub-menus such as the plot-type list never overwrite it.
    """
    lines = (stdout or "").splitlines()
    start: int | None = None
    for i, line in enumerate(lines):
        m = _MENU_RE.match(line)
        if m and int(m.group(1)) == 1 and EXPECTED_MENU["type"] in m.group(2).lower():
            start = i
            break
    if start is None:
        # Fallback when item 1 ("type of plot") itself was altered or removed.
        for i, line in enumerate(lines):
            m = _MENU_RE.match(line)
            if m and any(frag in m.group(2).lower() for frag in EXPECTED_MENU.values()):
                j = i
                while j > 0:
                    prev = lines[j - 1]
                    if not prev.strip() or _MENU_RE.match(prev):
                        j -= 1
                    else:
                        break
                start = j
                break
    if start is None:
        return {}
    menu: dict[int, str] = {}
    last_num = -1
    for line in lines[start:]:
        if not line.strip():
            continue
        m = _MENU_RE.match(line)
        if not m:
            break
        num = int(m.group(1))
        text = m.group(2).lower()
        if num <= last_num:
            break
        menu[num] = text
        last_num = num
        if "exit this program" in text:
            break
    return menu


def _match_roles(entries: dict[int, str]) -> tuple[dict[str, int], list[str]]:
    roles: dict[str, int] = {}
    missing: list[str] = []
    for role, frag in EXPECTED_MENU.items():
        found = [num for num, text in entries.items() if frag in text]
        if len(found) == 1:
            roles[role] = found[0]
        else:
            missing.append(role)
    return roles, missing


def parse_menu(stdout: str) -> dict[str, int]:
    """Parse ``orca_plot``'s main menu into ``{role: number}``; raise :class:`OrcaPlotError`
    with code ``"menu"`` if the menu is absent or any required role is missing."""
    entries = _extract_main_menu(stdout)
    if not entries:
        raise OrcaPlotError("menu", "no menu printed")
    roles, missing = _match_roles(entries)
    if missing:
        summary = "; ".join(f"{role}: missing '{EXPECTED_MENU[role]}'" for role in missing)
        printed = "\n".join(f"  {n} - {text}" for n, text in entries.items())
        raise OrcaPlotError("menu", f"{summary}\n{printed}")
    return roles


def menu_mismatch(stdout: str) -> str:
    """'' when orca_plot's printed menu has every expected role, else what is missing
    (also '' when no menu was printed, e.g. a stand-in program in tests)."""
    entries = _extract_main_menu(stdout)
    if not entries:
        return ""
    _, missing = _match_roles(entries)
    if not missing:
        return ""
    return "; ".join(f"{role}: missing '{EXPECTED_MENU[role]}'" for role in missing)


def probe_menu(cfg: ToolConfig, gbw: Path, *, timeout: float = _PROBE_TIMEOUT,
               cancel=None) -> dict[str, int] | None:
    """Run ``orca_plot <gbw> -i`` with exit choices and parse its main menu.

    Returns ``{role: number}``, or ``None`` when the executable printed no menu at all
    (e.g. a stand-in test script). Raises :class:`OrcaPlotError` (code ``"menu"``) when a
    printed menu is missing any expected role.
    """
    probe_timeout = min(timeout, _PROBE_TIMEOUT)
    try:
        proc = run_tool(cfg, [gbw.name, "-i"], gbw.parent, input_text=_PROBE_INPUT,
                        timeout=probe_timeout, cancel=cancel,
                        max_output_bytes=_MAX_PLOT_OUTPUT_BYTES)
        stdout = proc.stdout
    except ToolCancelled as exc:
        raise OrcaPlotError("cancelled") from exc
    except subprocess.TimeoutExpired as exc:
        raise OrcaPlotError("timeout", str(probe_timeout)) from exc
    except ToolOutputLimitExceeded as exc:
        # Even if an unknown version looped on EOF, the first block still holds its menu.
        if _extract_main_menu(exc.stdout):
            return parse_menu(exc.stdout)
        if gbw_version_mismatch(exc.stdout + exc.stderr):
            raise OrcaPlotError("gbw_version", _tail(exc.stdout + exc.stderr)) from exc
        raise OrcaPlotError("failed", str(exc)) from exc
    except OSError as exc:
        raise OrcaPlotError("failed", str(exc)) from exc
    if not _extract_main_menu(stdout):
        # no menu: a .gbw from an ORCA version this orca_plot cannot read (6.1.1 on 7.0.0 files)
        if gbw_version_mismatch(stdout + proc.stderr):
            raise OrcaPlotError("gbw_version", _tail(stdout + proc.stderr))
        return None
    return parse_menu(stdout)


def _tail(text: str, n: int = 12) -> str:
    return "\n".join(text.strip().splitlines()[-n:])


#: what orca_vpot reads next to the .gbw (the SCF density sits in the .densities container)
_VPOT_INPUT_SUFFIXES = (".gbw", ".densities", ".densitiesinfo")


def _vpot_workdir(g: Path) -> Path:
    """A fresh folder ``.orcanvas_vpot_<random>`` next to ``g`` holding links (or copies) of the files
    orca_vpot reads. orca_vpot reads and deletes ``<stem>.SHARKINP.tmp`` in its working folder, which is
    the file a running ORCA job of the same name needs (deleting it aborts the job), and a stale one left
    by a failed orca_vpot makes the next fail ("Failed to read Thresh, TCut ..."); in its own folder it
    touches neither. Checked with orca_vpot 6.1.1 and 7.0.0: same values as in the result folder."""
    import tempfile

    work = Path(tempfile.mkdtemp(prefix=".orcanvas_vpot_", dir=g.parent))
    try:
        for suffix in _VPOT_INPUT_SUFFIXES:
            src = g.with_suffix(suffix)
            if not src.is_file():
                continue
            dst = work / src.name
            try:
                os.link(src, dst)  # no copy of a large .densities when the file system allows it
            except OSError:
                shutil.copy2(src, dst)
    except OSError:
        shutil.rmtree(work, ignore_errors=True)
        raise
    return work


def get_menu(cfg: ToolConfig, gbw: Path, *, timeout: float = _PROBE_TIMEOUT,
             cancel=None) -> dict[str, int]:
    """Return the cached role-to-number menu for ``cfg``, probing ``orca_plot`` once if needed."""
    key = _menu_cache_key(cfg)
    with _MENU_CACHE_LOCK:
        cached = _MENU_CACHE.get(key)
    if cached is not None:
        return dict(cached)
    probed = probe_menu(cfg, gbw, timeout=timeout, cancel=cancel)
    if probed is None:
        return dict(DEFAULT_MENU)
    with _MENU_CACHE_LOCK:
        _MENU_CACHE[key] = dict(probed)
    return dict(probed)


def mo_cube_path(gbw: str | Path, index: int, spin: str = "alpha") -> Path:
    g = Path(gbw)
    return g.with_name(f"{g.stem}.mo{index}{'a' if spin == 'alpha' else 'b'}.cube")


def mo_answers(index: int, spin: str = "alpha", grid: int = 60,
               menu: Mapping[str, int] | None = None) -> str:
    """Keyboard answers for one orbital plot, then exit."""
    m = DEFAULT_MENU if menu is None else menu
    op = 0 if spin == "alpha" else 1
    return (f"{m['orbital']}\n{index}\n{m['operator']}\n{op}\n"
            f"{m['grid']}\n{grid}\n{m['generate']}\n{m['exit']}\n")


DENSITY_KINDS = {"eldens": 2, "spindens": 3}


def density_cube_path(gbw: str | Path, kind: str) -> Path:
    g = Path(gbw)
    return g.with_name(f"{g.stem}.{kind}.cube")


def density_answers(kind: str, grid: int = 60,
                    menu: Mapping[str, int] | None = None) -> str:
    """Answers for the SCF electron density (``eldens``) or spin density (``spindens``)."""
    # after the type, orca_plot offers the density file named in .densitiesinfo
    # ("default name ... ch3.scfp. Is this the one you want (y/n)?"): answer y
    m = DEFAULT_MENU if menu is None else menu
    return (f"{m['type']}\n{DENSITY_KINDS[kind]}\ny\n"
            f"{m['grid']}\n{grid}\n{m['generate']}\n{m['exit']}\n")


def cis_answers(kind: str, vector: int, grid: int = 60,
                menu: Mapping[str, int] | None = None) -> str:
    """Answers for a TD-DFT/CIS difference (``diff``) or transition (``trans``) density."""
    if kind not in ("diff", "trans"):
        raise ValueError(kind)
    m = DEFAULT_MENU if menu is None else menu
    code = m["diff"] if kind == "diff" else m["trans"]
    return f"{m['grid']}\n{grid}\n{code}\ny\n{vector}\n{m['exit']}\n"


def missing_density_files(gbw: str | Path) -> list[str]:
    """Names of the files next to the ``.gbw`` that orca_plot and orca_vpot need for densities and are not
    there: ``.densities`` (the data) and ``.densitiesinfo`` (its index)."""
    files = [Path(gbw).with_suffix(s) for s in (".densities", ".densitiesinfo")]
    return [f.name for f in files if not f.is_file()]


def densities_available(gbw: str | Path) -> bool:
    return not missing_density_files(gbw)


def own_cube_path(out: Path, grid: int) -> Path:
    """Where Orcanvas keeps a cube when ORCA's file name is already taken by another grid:
    ``<stem>.mo4a.g80.cube`` next to ``<stem>.mo4a.cube``."""
    return out.with_name(f"{out.stem}.g{grid}.cube")


def _usable(path: Path, g: Path, grid: int) -> bool:
    try:
        return (path.is_file() and path.stat().st_mtime >= g.stat().st_mtime
                and read_cube_header_shape(path) == (grid, grid, grid))
    except OSError:
        return False


def _hold_name(out: Path) -> Path:
    hold = out.with_name(out.name + ".orcanvas-hold")
    n = 2
    while hold.exists():
        hold = out.with_name(f"{out.name}.orcanvas-hold{n}")
        n += 1
    return hold


def _run_plot(cfg: ToolConfig, g: Path, make_answers: Callable[[Mapping[str, int]], str],
              out: Path, grid: int, reuse: bool, timeout: float,
              cancel=None, final: Path | None = None) -> Path:
    """Run orca_plot so that it writes ``out``; never deletes a cube that is already there.

    orca_plot always writes ORCA's file name. When that file exists (the user's own cube, or
    one made earlier on another grid) it is moved aside while orca_plot runs and put back
    afterwards; the new cube is kept as :func:`own_cube_path`. With ``final`` the new cube is
    renamed to that path instead (orbitals from .uno/.qro files get names of their own).
    """
    if not cfg.path.strip():
        raise OrcaPlotError("not_configured")
    if not g.is_file():
        raise OrcaPlotError("no_gbw", str(g))
    target = final if final is not None else out
    own = own_cube_path(target, grid)
    if reuse:
        for cand in (target, own):
            if _usable(cand, g, grid):
                return cand
    held: Path | None = None
    if out.exists():
        held = _hold_name(out)
        out.rename(held)
    result = out
    try:
        menu = get_menu(cfg, g, timeout=timeout, cancel=cancel)
        answers = make_answers(menu)
        # Repeat the exit choice so one unexpected prompt cannot leave orca_plot looping on EOF.
        stdin_text = answers + f"{menu['exit']}\n" * 2
        try:
            proc = run_tool(cfg, [g.name, "-i"], g.parent, input_text=stdin_text, timeout=timeout,
                            cancel=cancel, max_output_bytes=_MAX_PLOT_OUTPUT_BYTES)
        except ToolCancelled as exc:
            raise OrcaPlotError("cancelled") from exc
        except subprocess.TimeoutExpired as exc:
            raise OrcaPlotError("timeout", str(timeout)) from exc
        except ToolOutputLimitExceeded as exc:
            if out.is_file():
                out.unlink()
            changed = menu_mismatch(exc.stdout)
            if changed:
                raise OrcaPlotError("menu_changed", changed) from exc
            raise OrcaPlotError("failed", str(exc)) from exc
        except OSError as exc:
            raise OrcaPlotError("failed", str(exc)) from exc
        changed = menu_mismatch(proc.stdout)
        if changed:                          # another orca_plot version: never keep what it made
            if out.is_file():
                out.unlink()
            raise OrcaPlotError("menu_changed", changed)
        if not out.is_file():
            # ORCA 7.0.0's orca_plot prints the "different ORCA version" warning for a 6.1.1 .gbw too,
            # and then plots it fine: only a missing cube makes the warning an error
            if gbw_version_mismatch(proc.stdout + proc.stderr):
                raise OrcaPlotError("gbw_version", _tail(proc.stdout + proc.stderr))
            tail = "\n".join((proc.stdout + proc.stderr).strip().splitlines()[-12:])
            raise OrcaPlotError("no_output", tail)
        if final is not None and final != out:
            if final.exists() and not _usable(final, g, grid):
                final = own                    # keep a cube on another grid
            out.replace(final)
            result = final
        elif held is not None:
            out.replace(own)
            result = own
    except BaseException:
        if held is None and out.is_file():
            try:
                out.unlink()
            except OSError:
                pass
        raise
    finally:
        if held is not None:
            if out.exists():      # a partial file from a cancelled or failed run
                try:
                    out.unlink()
                except OSError:
                    pass
            held.rename(out)
    return result


def orbital_file_cube_path(orbitals: str | Path, index: int, spin: str = "alpha") -> Path:
    """Cube name for an orbital of a gbw-format file: ORCA's own name for ``.gbw`` and ``.nto``
    (``job.s1.mo7a.cube`` is already distinct); ``job.uno.mo4a.cube`` for other files, which
    would otherwise share the name of the ``.gbw``'s orbital cube."""
    f = Path(orbitals)
    if f.suffix.lower() in (".gbw", ".nto"):
        return mo_cube_path(f, index, spin)
    return f.with_name(f"{f.stem}{f.suffix}.mo{index}{'a' if spin == 'alpha' else 'b'}.cube")


def plot_mo_cube(cfg: ToolConfig, gbw: str | Path, index: int, spin: str = "alpha", *,
                 grid: int = 60, reuse: bool = True, timeout: float = 600.0, cancel=None) -> Path:
    """Run orca_plot for one orbital and return the cube path.

    ``gbw`` may be any gbw-format orbital file (``.gbw``, ``.nto``, ``.uno``, ``.unso``,
    ``.qro``). An existing cube with the same grid that is newer than the file is reused
    unless ``reuse`` is False. Raises :class:`OrcaPlotError` (codes: ``not_configured``,
    ``no_gbw``, ``menu``, ``menu_changed``, ``failed``, ``timeout``, ``no_output``).
    """
    g = Path(gbw)
    final = orbital_file_cube_path(g, index, spin)
    out = mo_cube_path(g, index, spin)
    return _run_plot(cfg, g, lambda m: mo_answers(index, spin, grid, m), out, grid, reuse, timeout, cancel,
                     final=None if final == out else final)


def cis_state_number(state: int, tda: bool | None) -> int:
    """orca_plot's vector number for excited state ``state`` (1-based): with full TD-DFT the
    .cis file holds X+Y and X−Y vectors, so state n is vector 2n−1."""
    return state if tda is not False else 2 * state - 1


def cis_cube_path(gbw: str | Path, kind: str, vector: int) -> Path:
    g = Path(gbw)
    return g.with_name(f"{g.stem}.cis{'d' if kind == 'diff' else 't'}p{vector:02d}.cube")


def plot_cis_density(cfg: ToolConfig, gbw: str | Path, state: int, kind: str = "diff", *, tda: bool | None = True,
                     grid: int = 60, reuse: bool = True, timeout: float = 900.0, cancel=None) -> Path:
    """TD-DFT/CIS difference density (``kind="diff"``: excited minus ground state) or
    transition density (``"trans"``) of ``state``; needs the ``.cis`` file next to the ``.gbw``.

    ``orca_plot`` proposes ``<stem>.cis`` (answer ``y``), asks for the state list and writes
    ``<stem>.cisdpNN.cube`` / ``<stem>.cistpNN.cube`` at once (menu items 6/7 in ORCA 6.1.1,
    7/8 in ORCA 7.0.0, discovered by probing the menu).
    """
    g = Path(gbw)
    if kind not in ("diff", "trans"):
        raise ValueError(kind)
    if g.is_file() and not g.with_suffix(".cis").is_file():
        raise OrcaPlotError("no_cis", g.with_suffix(".cis").name)
    vec = cis_state_number(state, tda)
    return _run_plot(cfg, g, lambda m: cis_answers(kind, vec, grid, m), cis_cube_path(g, kind, vec),
                     grid, reuse, timeout, cancel)


def plot_density_cube(cfg: ToolConfig, gbw: str | Path, kind: str = "eldens", *,
                      grid: int = 60, reuse: bool = True, timeout: float = 600.0, cancel=None) -> Path:
    """SCF electron density or spin density cube (needs :func:`densities_available`)."""
    g = Path(gbw)
    if kind not in DENSITY_KINDS:
        raise ValueError(kind)
    if not densities_available(g) and g.is_file():
        raise OrcaPlotError("no_densities", ", ".join(missing_density_files(g)))
    return _run_plot(cfg, g, lambda m: density_answers(kind, grid, m), density_cube_path(g, kind),
                     grid, reuse, timeout, cancel)


# --------------------------------------------------------------------------- electrostatic potential
def esp_on_points(cfg: ToolConfig, gbw: str | Path, points_angstrom, *, timeout: float = 900.0, cancel=None):
    """Total electrostatic potential (Hartree/e, nuclei + SCF density) at points, with ``orca_vpot``.

    ``orca_vpot job.gbw job.scfp points out``: the point file is a count followed by x y z
    in Bohr; the SCF density ``job.scfp`` is read from the ``.densities`` container that ORCA
    6 writes next to the ``.gbw``. Returns a numpy array (one value per point).
    """
    import numpy as np

    from orcanvas.core.units import BOHR_TO_ANGSTROM

    g = Path(gbw)
    if not cfg.path.strip():
        raise OrcaPlotError("not_configured")
    if not g.is_file():
        raise OrcaPlotError("no_gbw", str(g))
    if not densities_available(g):
        raise OrcaPlotError("no_densities", ", ".join(missing_density_files(g)))
    pts = np.asarray(points_angstrom, dtype=np.float64).reshape(-1, 3) / BOHR_TO_ANGSTROM
    try:
        work = _vpot_workdir(g)
    except OSError as exc:
        raise OrcaPlotError("failed", str(exc)) from exc
    pfile = work / "points.txt"
    ofile = work / "out.txt"
    lines = [str(len(pts))] + [f"{x:.8f} {y:.8f} {z:.8f}" for x, y, z in pts]
    try:
        pfile.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")
        try:
            proc = run_tool(cfg, [g.name, f"{g.stem}.scfp", pfile.name, ofile.name], work,
                            timeout=timeout, cancel=cancel)
        except ToolCancelled as exc:
            raise OrcaPlotError("cancelled") from exc
        except subprocess.TimeoutExpired as exc:
            raise OrcaPlotError("timeout", str(timeout)) from exc
        except OSError as exc:
            raise OrcaPlotError("failed", str(exc)) from exc
        try:
            rows = ofile.read_text(encoding="latin-1").split()
            n = int(rows[0])
            values = np.array(rows[1:1 + 4 * n], dtype=np.float64).reshape(n, 4)[:, 3]
        except (OSError, ValueError, IndexError) as exc:
            # unlike orca_plot, orca_vpot needs the ORCA version that wrote the .gbw: 7.0.0's fails on a
            # 6.1.1 file ("Error (SharkBasis): The shell pair pointer ... is zero"), 6.1.1's on a 7.0.0 file
            if gbw_version_mismatch(proc.stdout + proc.stderr):
                raise OrcaPlotError("gbw_version_vpot", _tail(proc.stdout + proc.stderr)) from exc
            raise OrcaPlotError("no_output", _tail(proc.stdout + proc.stderr)) from exc
    finally:
        # the links, Orcanvas' point files and whatever orca_vpot left behind, whatever happened
        shutil.rmtree(work, ignore_errors=True)
    if len(values) != len(pts):
        raise OrcaPlotError("no_output", f"{len(values)} values for {len(pts)} points")
    return values
