"""Parser for ORCA relaxed surface scan ``.dat`` files."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from orcanvas.io.textenc import open_text


def read_relaxscan_dat(path: str | Path) -> tuple[np.ndarray, np.ndarray]:
    """Read an ORCA ``.relaxscanact.dat`` or ``.relaxscanscf.dat`` file.

    Each line is ``coord_1 [coord_2 ...] energy``; the energy (Hartree) is always the last
    column. Returns ``(x, energy)`` where ``x`` has shape ``(n,)`` for a 1-D scan and
    ``(n, k)`` for a k-parameter scan (Angstrom or degrees).
    """
    p = Path(path)
    rows: list[list[float]] = []
    with open_text(p) as fh:
        for lineno, raw in enumerate(fh, start=1):
            stripped = raw.strip()
            if not stripped or stripped.startswith("#"):
                continue
            parts = stripped.split()
            if len(parts) < 2:
                raise ValueError(f"Expected at least 2 columns on line {lineno} of {p.name}")
            if rows and len(parts) != len(rows[0]):
                raise ValueError(f"Inconsistent column count on line {lineno} of {p.name}")
            rows.append([float(t) for t in parts])

    if not rows:
        raise ValueError(f"No scan data points found in {p.name}")
    arr = np.asarray(rows, dtype=np.float64)
    x = arr[:, 0] if arr.shape[1] == 2 else arr[:, :-1]
    return x, arr[:, -1]
