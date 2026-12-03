"""Indexed, lazily-read multi-frame XYZ for very large trajectories (long AIMD runs).

A trajectory of a few GB is never read into memory: one pass over the file (in chunks, with
numpy) records where every frame starts and reads its comment line; the coordinates of a frame
are parsed only when that frame is shown. Memory use is a few numbers per frame.

Qt-free. ``progress(fraction)`` is called during indexing; ``cancel()`` returning True stops it
(:class:`LoadCancelled` is raised).
"""

from __future__ import annotations

import mmap
from collections import OrderedDict
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np

from orcanvas.core.molecule import Frame, Molecule

#: files above this size are indexed instead of read whole
LAZY_THRESHOLD_BYTES = 32 * 1024 * 1024
_CHUNK = 16 * 1024 * 1024


class LoadCancelled(Exception):
    """The user cancelled loading a large file."""


class XyzIndexError(ValueError):
    """The file is not a regular multi-frame XYZ (use the normal reader)."""


class LazyFrames(Sequence):
    """Frames of an indexed XYZ file, parsed on demand (small LRU cache).

    Besides the :class:`Frame` objects it exposes ``comments`` (one string per frame) and
    ``energies`` (Eh or NaN), so callers can scan the whole trajectory without parsing it.
    """

    def __init__(self, path: Path, natoms: int, symbols: list[str], offsets: np.ndarray, ends: np.ndarray,
                 comment_start: np.ndarray, energies: np.ndarray, md: dict[str, np.ndarray] | None = None,
                 truncated: bool = False) -> None:
        self.path = Path(path)
        self.natoms = natoms
        self.symbols = symbols
        self._offsets = offsets   # byte offset of each frame's first coordinate line
        self._ends = ends         # byte offset just after each frame
        self._cstart = comment_start  # comment line = [cstart, offsets - 1)
        self.energies = energies
        #: MD trajectories: ``{"step", "time" (fs), "e_pot" (Eh)}`` parsed from every comment
        self.md = md
        self.truncated = truncated
        self._fh = open(self.path, "rb")  # noqa: SIM115 - kept open for random access
        self._mm = mmap.mmap(self._fh.fileno(), 0, access=mmap.ACCESS_READ)
        self._cache: OrderedDict[int, Frame] = OrderedDict()
        self.comments = _Comments(self)
        #: extended XYZ with a cell: used for frames whose comment has no Lattice= of its own
        self.default_cell: np.ndarray | None = None

    def comment(self, i: int) -> str:
        return self._mm[int(self._cstart[i]):int(self._offsets[i]) - 1].decode("utf-8", "replace").strip()

    def __len__(self) -> int:
        return len(self._offsets)

    def __getitem__(self, index):  # type: ignore[override]
        if isinstance(index, slice):
            return [self[i] for i in range(*index.indices(len(self)))]
        i = int(index)
        if i < 0:
            i += len(self)
        if not 0 <= i < len(self):
            raise IndexError(index)
        hit = self._cache.get(i)
        if hit is not None:
            self._cache.move_to_end(i)
            return hit
        block = self._mm[int(self._offsets[i]):int(self._ends[i])]
        fields = block.split()
        n = self.natoms
        if len(fields) < 4 * n:
            raise ValueError(f"frame {i + 1} of {self.path.name} is incomplete")
        arr = np.asarray(fields[: 4 * n]).reshape(n, 4)
        coords = arr[:, 1:4].astype(np.float64)
        e = float(self.energies[i])
        comment = self.comment(i)
        cell = None
        if self.default_cell is not None:      # extended XYZ: each frame's own Lattice= (variable cell)
            from orcanvas.io.periodic import lattice_from_comment

            cell = lattice_from_comment(comment)
            if cell is None:
                cell = self.default_cell.copy()
        frame = Frame(molecule=Molecule(symbols=list(self.symbols), coords=coords, cell=cell),
                      energy=None if np.isnan(e) else e, comment=comment)
        self._cache[i] = frame
        if len(self._cache) > 64:
            self._cache.popitem(last=False)
        return frame

    def copy_to(self, dest: str | Path) -> None:
        """Write all frames to ``dest`` without parsing them (byte copy of the source)."""
        import shutil

        shutil.copyfile(self.path, dest)

    def close(self) -> None:
        try:
            self._mm.close()
            self._fh.close()
        except Exception:  # noqa: BLE001
            pass

    def __del__(self) -> None:  # pragma: no cover - best effort
        self.close()


class _Comments(Sequence):
    """Comment lines of a :class:`LazyFrames`, read from the file when asked for."""

    def __init__(self, frames: "LazyFrames") -> None:
        self._f = frames

    def __len__(self) -> int:
        return len(self._f)

    def __getitem__(self, index):  # type: ignore[override]
        if isinstance(index, slice):
            return [self._f.comment(i) for i in range(*index.indices(len(self)))]
        i = int(index)
        if i < 0:
            i += len(self)
        if not 0 <= i < len(self):
            raise IndexError(index)
        return self._f.comment(i)


def _extract_energy(comment: str) -> float:
    from orcanvas.io.md import frame_info
    from orcanvas.io.xyz import _extract_energy as plain

    info = frame_info(comment)
    if info is not None and info[2] is not None:
        return float(info[2])
    e = plain(comment)
    return float("nan") if e is None else float(e)


def index_xyz(path: str | Path, *, progress: Callable[[float], None] | None = None,
              cancel: Callable[[], bool] | None = None) -> LazyFrames:
    """Index a multi-frame XYZ with a constant atom count (MD trajectories)."""
    p = Path(path)
    size = p.stat().st_size
    with open(p, "rb") as fh:
        head = fh.read(1 << 20)
    lines = head.split(b"\n")
    try:
        natoms = int(lines[0].strip())
    except (ValueError, IndexError) as exc:
        raise XyzIndexError(f"{p.name}: first line is not an atom count") from exc
    if natoms <= 0 or len(lines) < natoms + 2:
        raise XyzIndexError(f"{p.name}: first frame is incomplete")
    symbols = [ln.split()[0].decode("ascii", "replace") for ln in lines[2: 2 + natoms]]
    per = natoms + 2

    starts: list[np.ndarray] = []  # byte offset of every frame's count line
    line_no = 0                    # global index of the next line to be started
    next_start = 0                 # byte offset where the current line starts
    with open(p, "rb") as fh:
        mm = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) if size else None
        try:
            pos = 0
            while pos < size:
                if cancel is not None and cancel():
                    raise LoadCancelled(p.name)
                # a view on the mapping (no copy); released before the mapping is closed
                chunk = np.frombuffer(mm, dtype=np.uint8, count=min(_CHUNK, size - pos), offset=pos)
                nl = np.flatnonzero(chunk == 10) + pos      # newline offsets in this chunk
                del chunk
                # line k (global) starts at offset of newline k-1 plus one; line 0 starts at 0
                line_starts = np.concatenate([[next_start], nl[:-1] + 1]) if len(nl) else np.array([next_start])
                ids = line_no + np.arange(len(line_starts))
                if len(nl):
                    sel = line_starts[ids % per == 0]
                    starts.append(sel)
                    line_no += len(nl)
                    next_start = int(nl[-1]) + 1
                pos += _CHUNK
                if progress is not None:
                    progress(min(1.0, pos / max(1, size)) * 0.8)
            if next_start < size and line_no % per == 0:  # last line without a newline
                starts.append(np.array([next_start]))
        finally:
            if mm is not None:
                mm.close()
    frame_starts = np.concatenate(starts) if starts else np.zeros(0, dtype=np.int64)
    # drop an incomplete last frame (file still being written)
    complete_lines = line_no + (1 if next_start < size else 0)
    n_frames = min(len(frame_starts), complete_lines // per)
    if n_frames == 0:
        raise XyzIndexError(f"{p.name}: no complete frame")
    frame_starts = frame_starts[:n_frames].astype(np.int64)

    # comment line and coordinate offsets; check the atom count of every frame. Only numbers are
    # kept (no comment strings: millions of frames would otherwise cost hundreds of MB).
    from orcanvas.io.md import frame_info

    offsets = np.empty(n_frames, dtype=np.int64)
    ends = np.empty(n_frames, dtype=np.int64)
    cstart = np.empty(n_frames, dtype=np.int64)
    energies = np.full(n_frames, np.nan)
    md_step = np.full(n_frames, np.nan)
    md_time = np.full(n_frames, np.nan)
    is_md = True
    with open(p, "rb") as fh:
        mm = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            for k in range(n_frames):
                if k % 20000 == 0:
                    if cancel is not None and cancel():
                        raise LoadCancelled(p.name)
                    if progress is not None:
                        progress(0.8 + 0.2 * k / n_frames)
                s = int(frame_starts[k])
                e1 = mm.find(b"\n", s)
                e2 = mm.find(b"\n", e1 + 1)
                if e1 < 0 or e2 < 0:
                    n_frames = k
                    break
                try:
                    count = int(mm[s:e1].strip())
                except ValueError as exc:
                    raise XyzIndexError(f"{p.name}: frame {k + 1} has no atom count") from exc
                if count != natoms:
                    raise XyzIndexError(f"{p.name}: atom count changes at frame {k + 1}")
                comment = mm[e1 + 1:e2].decode("utf-8", "replace").strip()
                info = frame_info(comment) if is_md else None
                if info is not None:
                    md_step[k], md_time[k] = info[0], info[1]
                    energies[k] = np.nan if info[2] is None else info[2]
                else:
                    is_md = False
                    energies[k] = _extract_energy(comment)
                cstart[k] = e1 + 1
                offsets[k] = e2 + 1
                ends[k] = int(frame_starts[k + 1]) if k + 1 < len(frame_starts) else size
        finally:
            mm.close()
    if progress is not None:
        progress(1.0)
    md = ({"step": md_step[:n_frames], "time": md_time[:n_frames], "e_pot": energies[:n_frames]}
          if is_md and n_frames >= 2 else None)
    truncated = len(frame_starts) * per < complete_lines or n_frames < len(frame_starts)
    return LazyFrames(p, natoms, symbols, offsets[:n_frames], ends[:n_frames], cstart[:n_frames],
                      energies[:n_frames], md=md, truncated=bool(truncated))


def read_trajectory(path: str | Path, *, progress: Callable[[float], None] | None = None,
                    cancel: Callable[[], bool] | None = None, force_lazy: bool = False):
    """Frames of an XYZ trajectory: a plain list for ordinary files, :class:`LazyFrames` for big
    ones. Returns ``(frames, truncated)`` like :func:`orcanvas.io.xyz.read_xyz_ex`."""
    from orcanvas.io.xyz import read_xyz_ex

    from orcanvas.io.textenc import encoding_of

    p = Path(path)
    # the byte index works on single-byte text only; a UTF-16 file is read the ordinary way
    if (force_lazy or p.stat().st_size > LAZY_THRESHOLD_BYTES) and not encoding_of(p).startswith("utf-16"):
        try:
            frames = index_xyz(p, progress=progress, cancel=cancel)
            return frames, frames.truncated
        except XyzIndexError:
            pass  # varying atom count or .allxyz separators: read it the ordinary way
    return read_xyz_ex(p)
