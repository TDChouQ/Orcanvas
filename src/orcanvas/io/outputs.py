"""Read an output file of any supported program (ORCA, Gaussian)."""

from __future__ import annotations

from pathlib import Path

from orcanvas.io.gaussian_log import is_gaussian_output, parse_gaussian_log
from orcanvas.io.orca_out import parse_orca_output, parse_orca_steps
from orcanvas.io.orca_types import OrcaResult
from orcanvas.io.textenc import decode_head


def is_gaussian_file(path: str | Path) -> bool:
    with Path(path).open("rb") as fh:
        return is_gaussian_output(decode_head(fh.read(20000)))


def parse_output(path: str | Path) -> OrcaResult:
    return parse_gaussian_log(path) if is_gaussian_file(path) else parse_orca_output(path)


def parse_steps(path: str | Path) -> list[OrcaResult]:
    """Every calculation of an output, in order (one element for an ordinary output)."""
    return [parse_gaussian_log(path)] if is_gaussian_file(path) else parse_orca_steps(path)
