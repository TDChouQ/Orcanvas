"""Text encoding of files ORCA users hand us.

ORCA writes plain ASCII, but Windows PowerShell 5.1 (the PowerShell built into Windows) saves
``orca x.inp > x.out`` and ``| Out-File`` as UTF-16 with a byte-order mark, and some editors
save inputs as UTF-8 with a BOM.  Every text reader opens files through :func:`encoding_of`, so
such files read like any other; nothing is ever rewritten.
"""

from __future__ import annotations

from pathlib import Path

_PROBE = 4096


def encoding_of(path: str | Path) -> str:
    """The codec to read ``path`` with: utf-16 (BOM or NUL-interleaved ASCII), utf-8-sig or utf-8."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(_PROBE)
    except OSError:
        return "utf-8"
    return encoding_of_bytes(head)


def encoding_of_bytes(head: bytes) -> str:
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"                         # the BOM tells the byte order
    if head.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    sample = head[: len(head) - len(head) % 2]
    if len(sample) >= 16:
        even, odd = sample[0::2], sample[1::2]
        # ASCII text in UTF-16 without a BOM: every other byte is NUL
        if odd.count(0) > 0.9 * len(odd) and even.count(0) < 0.1 * len(even):
            return "utf-16-le"
        if even.count(0) > 0.9 * len(even) and odd.count(0) < 0.1 * len(odd):
            return "utf-16-be"
    return "utf-8"


def open_text(path: str | Path):
    """``open(path)`` for reading text in the file's own encoding (bad bytes replaced)."""
    return open(path, "r", encoding=encoding_of(path), errors="replace")


def read_text(path: str | Path) -> str:
    with open_text(path) as fh:
        return fh.read()


def decode_head(head: bytes) -> str:
    """The first bytes of a file as text (a cut-off last character is dropped)."""
    enc = encoding_of_bytes(head)
    if enc.startswith("utf-16") and len(head) % 2:
        head = head[:-1]
    return head.decode(enc, errors="replace")
