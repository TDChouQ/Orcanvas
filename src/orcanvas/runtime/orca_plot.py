"""Make orbital cube files with ORCA 6.1's ``orca_plot`` (interactive mode, answers on stdin).

Menu of ``orca_plot job.gbw -i`` in ORCA 6.1 (checked against 6.1.1): 2 = orbital number,
3 = operator (0 alpha / 1 beta), 4 = number of grid points per axis, 11 = generate,
12 = exit. The default plot type is an MO plot and the default format is cube; the file
is written next to the ``.gbw`` as ``<stem>.mo<N><a|b>.cube``. Orbital numbers are
0-based, as in ORCA's orbital-energy table.

TD-DFT: 6 = difference densities, 7 = transition densities (see :func:`plot_cis_density`).
Other gbw-format orbital files (``.nto``, ``.uno``, ``.unso``, ``.qro``) are plotted like the
``.gbw`` (see :func:`plot_mo_cube`).

Densities: 1 = plot type, then 2 (SCF electron density → ``<stem>.eldens.cube``) or
3 (spin density → ``<stem>.spindens.cube``), then ``y`` to accept the density file it
proposes (``<stem>.scfp`` / ``<stem>.scfr``). Any other answer is taken as a file name, and
when that file does not exist orca_plot silently falls back to the *total* density, so
the ``y`` matters. These need the ``.densitiesinfo`` file that ORCA 6 writes next to the
``.gbw``.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from orcanvas.io.cube import read_cube_header_shape
from orcanvas.runtime.tools import ToolCancelled, ToolConfig, run_tool


class OrcaPlotError(RuntimeError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


#: the menu entries the answers rely on (orca_plot 6.1.1); checked against what orca_plot printed,
#: so a version that renumbers its menu fails loudly instead of plotting something else
EXPECTED_MENU: dict[int, str] = {
    1: "type of plot", 2: "no of orbital", 3: "operator", 4: "grid intervals",
    6: "difference densit", 7: "transition densit", 11: "generate the plot", 12: "exit",
}
_MENU_RE = re.compile(r"^\s*(\d{1,2})\s+-\s+(.+?)\s*$", re.MULTILINE)


def menu_mismatch(stdout: str) -> str:
    """'' when orca_plot's printed menu has the entries Orcanvas answers, else what differs
    (also '' when no menu was printed, e.g. a stand-in program in tests)."""
    menu = {int(n): text.lower() for n, text in _MENU_RE.findall(stdout or "")}
    if not menu:
        return ""
    bad = [f"{n}: expected '{want}', got '{menu.get(n, '—')}'" for n, want in EXPECTED_MENU.items()
           if want not in menu.get(n, "")]
    return "; ".join(bad)


def mo_cube_path(gbw: str | Path, index: int, spin: str = "alpha") -> Path:
    g = Path(gbw)
    return g.with_name(f"{g.stem}.mo{index}{'a' if spin == 'alpha' else 'b'}.cube")


def mo_answers(index: int, spin: str = "alpha", grid: int = 60) -> str:
    """Keyboard answers for one orbital plot, then exit."""
    op = 0 if spin == "alpha" else 1
    return f"2\n{index}\n3\n{op}\n4\n{grid}\n11\n12\n"


DENSITY_KINDS = {"eldens": 2, "spindens": 3}


def density_cube_path(gbw: str | Path, kind: str) -> Path:
    g = Path(gbw)
    return g.with_name(f"{g.stem}.{kind}.cube")


def density_answers(kind: str, grid: int = 60) -> str:
    """Answers for the SCF electron density (``eldens``) or spin density (``spindens``)."""
    # after the type, orca_plot offers the density file named in .densitiesinfo
    # ("default name ... ch3.scfp. Is this the one you want (y/n)?"): answer y
    return f"1\n{DENSITY_KINDS[kind]}\ny\n4\n{grid}\n11\n12\n"


def densities_available(gbw: str | Path) -> bool:
    """orca_plot 6.1 needs the ``.densitiesinfo`` file ORCA writes next to the ``.gbw``."""
    return Path(gbw).with_suffix(".densitiesinfo").is_file()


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


def _run_plot(cfg: ToolConfig, g: Path, answers: str, out: Path, grid: int, reuse: bool, timeout: float,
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
        try:
            proc = run_tool(cfg, [g.name, "-i"], g.parent, input_text=answers, timeout=timeout, cancel=cancel)
        except ToolCancelled as exc:
            raise OrcaPlotError("cancelled") from exc
        except subprocess.TimeoutExpired as exc:
            raise OrcaPlotError("timeout", str(timeout)) from exc
        except OSError as exc:
            raise OrcaPlotError("failed", str(exc)) from exc
        changed = menu_mismatch(proc.stdout)
        if changed:                          # another orca_plot version: never keep what it made
            if out.is_file():
                out.unlink()
            raise OrcaPlotError("menu_changed", changed)
        if not out.is_file():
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
    finally:
        if held is not None:
            if out.exists():      # a partial file from a cancelled run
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
    ``no_gbw``, ``failed``, ``timeout``, ``no_output``).
    """
    g = Path(gbw)
    final = orbital_file_cube_path(g, index, spin)
    out = mo_cube_path(g, index, spin)
    return _run_plot(cfg, g, mo_answers(index, spin, grid), out, grid, reuse, timeout, cancel,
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

    orca_plot menu (6.1.1): 6 = difference densities, 7 = transition densities; it proposes
    ``<stem>.cis`` (answer y), asks for the state list and writes ``<stem>.cisdpNN.cube`` /
    ``<stem>.cistpNN.cube`` at once."""
    g = Path(gbw)
    if kind not in ("diff", "trans"):
        raise ValueError(kind)
    if g.is_file() and not g.with_suffix(".cis").is_file():
        raise OrcaPlotError("no_cis", g.with_suffix(".cis").name)
    vec = cis_state_number(state, tda)
    code = 6 if kind == "diff" else 7
    answers = f"4\n{grid}\n{code}\ny\n{vec}\n12\n"
    return _run_plot(cfg, g, answers, cis_cube_path(g, kind, vec), grid, reuse, timeout, cancel)


def plot_density_cube(cfg: ToolConfig, gbw: str | Path, kind: str = "eldens", *,
                      grid: int = 60, reuse: bool = True, timeout: float = 600.0, cancel=None) -> Path:
    """SCF electron density or spin density cube (needs :func:`densities_available`)."""
    g = Path(gbw)
    if kind not in DENSITY_KINDS:
        raise ValueError(kind)
    if not densities_available(g) and g.is_file():
        raise OrcaPlotError("no_densities", str(g.with_suffix(".densitiesinfo").name))
    return _run_plot(cfg, g, density_answers(kind, grid), density_cube_path(g, kind), grid, reuse, timeout,
                     cancel)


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
        raise OrcaPlotError("no_densities", g.with_suffix(".densitiesinfo").name)
    pts = np.asarray(points_angstrom, dtype=np.float64).reshape(-1, 3) / BOHR_TO_ANGSTROM
    pfile = g.with_name(f"{g.stem}.orcanvas_vpot_points.txt")
    ofile = g.with_name(f"{g.stem}.orcanvas_vpot_out.txt")
    lines = [str(len(pts))] + [f"{x:.8f} {y:.8f} {z:.8f}" for x, y, z in pts]
    pfile.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")
    if ofile.exists():
        ofile.unlink()
    try:
        proc = run_tool(cfg, [g.name, f"{g.stem}.scfp", pfile.name, ofile.name], g.parent,
                        timeout=timeout, cancel=cancel)
    except ToolCancelled as exc:
        pfile.unlink(missing_ok=True)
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
        tail = "\n".join((proc.stdout + proc.stderr).strip().splitlines()[-12:])
        raise OrcaPlotError("no_output", tail) from exc
    finally:
        for f in (pfile, ofile):  # Orcanvas' own scratch files
            try:
                f.unlink()
            except OSError:
                pass
    if len(values) != len(pts):
        raise OrcaPlotError("no_output", f"{len(values)} values for {len(pts)} points")
    return values
