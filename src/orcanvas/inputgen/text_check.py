"""Checks of an input as text, whoever wrote it (the form's text mode, the command line)."""

from __future__ import annotations

import re

from orcanvas.inputgen.blocks import split_blocks
from orcanvas.inputgen.builder import Issue, gpu_errors
from orcanvas.inputgen.versions import is_range_separated, needs_orca7, target_major


def manual_text_issues(text: str, *, orca_version: str = "") -> list[Issue]:
    """Basic checks of an input typed by hand: a ! line, a structure, closed % blocks."""
    from orcanvas.runtime.remote import input_uses_gpu

    issues = []
    lines = [ln.split("#", 1)[0].strip() for ln in text.splitlines()]
    if not any(ln.startswith("!") for ln in lines):
        issues.append(Issue("error", "manual_no_keywords"))
    star = [i for i, ln in enumerate(lines) if ln.startswith("*")]
    if not star:
        issues.append(Issue("error", "manual_no_structure"))
    else:
        head = "\n".join(ln for ln in text.splitlines()[:star[0]] if not ln.strip().startswith(("!", "#")))
        for b in split_blocks(head)[0]:
            if not b.closed:
                issues.append(Issue("error", "blocks_unclosed", {"name": b.name}))
        kind = lines[star[0]].lstrip("*").split()[:1]
        if kind and kind[0].lower() in ("xyz", "int", "gzmt") and len(star) < 2:
            issues.append(Issue("error", "manual_structure_open"))
    if target_major(orca_version) < 7:
        orca7_words = needs_orca7(text)
        if orca7_words:
            issues.append(Issue("warning", "orca7_syntax_on_orca6", {"words": ", ".join(orca7_words)}))
    if input_uses_gpu(text):
        # a range-separated hybrid on the GPU ends normally with energies several Eh off; the method may
        # also be named in %method (``functional wB97X`` works in ORCA 7.0.0)
        words = [w for ln in lines if ln.startswith("!") for w in ln[1:].split()]
        words += re.findall(r"^\s*functional\s+(\S+)", "\n".join(lines), re.I | re.M)
        bad = next((w for w in words if is_range_separated(w)), None)
        if bad is not None:
            issues.append(Issue("error", "gpu_range_separated", {"method": bad}))
        elif not any(not gpu_errors(w, "7.0.0") for w in words):
            # the form offers the GPU only for checked methods; here none of the words is one
            issues.append(Issue("warning", "gpu_text_unverified"))
    issues.append(Issue("info", "manual_mode"))
    return issues
