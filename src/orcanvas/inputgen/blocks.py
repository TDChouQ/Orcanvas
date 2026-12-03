"""Split ORCA ``%`` input blocks written by the user, for placement and checks (no Qt).

ORCA reads ``%name … end`` blocks; a few take a single value and no ``end`` (``%maxcore 2000``,
``%moinp "x.gbw"``). Inside a block, sub-blocks (``Scan … end``, ``Constraints … end``,
``NewGTO … end``) have their own ``end``. The splitter tracks that nesting with a list of
known sub-block openers; anything it does not know is still kept with the block it follows,
so no text is ever lost or reordered within a block.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

#: blocks that take one value on the ``%`` line and have no ``end``
ONE_LINE_BLOCKS = frozenset({"maxcore", "moinp", "base", "pointcharges"})

#: sub-block openers inside blocks; each is closed by its own ``end``
SUB_BLOCK_OPENERS = frozenset({
    "scan", "constraints", "coords", "newgto", "newauxjgto", "newauxcgto", "newauxjkgto",
    "newecp", "modify_internal", "invertconstraints", "fragments", "hybrid_hess", "cartfallback",
    "geometry", "addgto", "states", "bonds", "angles", "dihedrals",
})

#: blocks ORCA only accepts after the coordinates (they refer to atoms, e.g. %eprnmr Nuclei)
AFTER_COORDS_BLOCKS = frozenset({"eprnmr"})

_END_RE = re.compile(r"(^|\s)end\s*$", re.IGNORECASE)


@dataclass
class Block:
    """One ``%`` block: its lower-case name and its full text (no trailing newline)."""

    name: str
    lines: list[str] = field(default_factory=list)
    closed: bool = True

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def after_coords(self) -> bool:
        return self.name in AFTER_COORDS_BLOCKS


def _strip_comment(line: str) -> str:
    pos = line.find("#")
    return line[:pos] if pos != -1 else line


def split_blocks(text: str) -> tuple[list[Block], list[str]]:
    """Split ``text`` into blocks. Returns ``(blocks, stray)`` where ``stray`` are non-empty
    lines that precede any ``%`` line (they are not part of a block)."""
    blocks: list[Block] = []
    stray: list[str] = []
    cur: Block | None = None
    depth = 0
    for raw in text.splitlines():
        line = raw.rstrip()
        code = _strip_comment(line).strip()
        if cur is None or (depth == 0 and cur.closed):
            if code.startswith("%"):
                name = code[1:].split(None, 1)[0].lower() if len(code) > 1 else ""
                cur = Block(name, [line])
                blocks.append(cur)
                if name in ONE_LINE_BLOCKS:
                    depth = 0
                    cur.closed = True
                elif _END_RE.search(code) and len(code.split()) > 1:
                    depth = 0                       # %pal nprocs 4 end
                    cur.closed = True
                else:
                    depth = 1
                    cur.closed = False
                continue
            if cur is None:
                if code:
                    stray.append(line)
                continue
            # text after a block was closed (an unknown sub-block ended it early): keep it there
            if code:
                cur.lines.append(line)
                if code.lower() == "end":
                    pass
                else:
                    cur.closed = False
                    depth = 1
            continue
        cur.lines.append(line)
        if not code:
            continue
        first = code.split(None, 1)[0].lower()
        ends = bool(_END_RE.search(code))
        if first in SUB_BLOCK_OPENERS and ends and code.lower() != "end":
            continue                                   # one-line sub-block: Scan … end
        if ends:                                       # "end" or "MaxIter 5 end"
            depth -= 1
            if depth <= 0:
                depth = 0
                cur.closed = True
        elif first in SUB_BLOCK_OPENERS:
            depth += 1
    return blocks, stray


def block_names(text: str) -> list[str]:
    return [b.name for b in split_blocks(text)[0]]
