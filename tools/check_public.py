"""Fail when a file meant for the public repository holds something personal.

Run from the repository root before publishing (and in CI):  python tools/check_public.py
It reads every file git tracks (or, outside git, every file under the given folders), text and
binary alike, and reports personal paths, host names, e-mail addresses and private folder names.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: (what, pattern) – patterns run on the raw bytes
PATTERNS: list[tuple[str, re.Pattern[bytes]]] = [
    ("a user's home folder",
     # usr / frankw: build paths ORCA itself writes into .gbw files and its MD output header
     re.compile(rb"/home/(?!(?:user|me|runner|foo|bar|you|alice|bob|usr|frankw)\b)[A-Za-z0-9_.-]{3,}")),
    ("a Windows user folder",
     re.compile(rb"[A-Za-z]:[\\/]{1,2}Users[\\/]{1,2}(?!(?:<user>|Public|Default|you|foo)\b)[A-Za-z0-9_.-]{3,}", re.I)),
    ("a laptop host name", re.compile(rb"\bLAPTOP-[A-Z0-9]{5,}|\bDESKTOP-[A-Z0-9]{5,}")),
    ("a personal name", re.compile(rb"\bjty\b|jty1351|Lenovo\b")),
    ("an e-mail address", re.compile(rb"[A-Za-z0-9._%+-]+@(?!users\.noreply\.github\.com|anthropic\.com|example\.(?:org|com))"
                                     rb"[A-Za-z0-9-]+\.[A-Za-z]{2,}")),
    ("a private folder name", re.compile(rb"Cage_data|01_ORCA|CC_Study")),
]
#: files that may name these things on purpose
ALLOWED = {"tools/check_public.py"}


def repository_files(roots: list[str]) -> list[Path]:
    if not roots:
        try:
            out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT, capture_output=True, check=True).stdout
            return [ROOT / p for p in out.decode("utf-8").split("\0") if p]
        except (OSError, subprocess.CalledProcessError):
            roots = ["."]
    out: list[Path] = []
    for r in roots:
        base = ROOT / r
        out += [base] if base.is_file() else [p for p in base.rglob("*") if p.is_file() and ".git" not in p.parts]
    return out


def main(argv: list[str]) -> int:
    problems = 0
    for f in repository_files(argv):
        rel = f.relative_to(ROOT).as_posix()
        if rel in ALLOWED or "__pycache__" in rel or not f.is_file():
            continue
        data = f.read_bytes()
        for what, pat in PATTERNS:
            for m in pat.finditer(data):
                if b"example" in m.group(0):           # documentation addresses (RFC 2606)
                    continue
                line = data.count(b"\n", 0, m.start()) + 1
                print(f"{rel}:{line}: {what}: {m.group(0)[:60].decode('utf-8', 'replace')}")
                problems += 1
    print(f"{problems} problem(s)" if problems else "clean")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
