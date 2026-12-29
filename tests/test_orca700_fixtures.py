"""ORCA 7.0.0 sample outputs (tests/data/orca700, see FIXTURES.md): the set is complete, every file is a
7.0.0 output, and the ones that should end normally do."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from orcanvas.io.orca_out import parse_orca_output

DATA = Path(__file__).parent / "data" / "orca700"
OUTS = sorted(DATA.rglob("*.out"))


def test_fixture_set_is_present():
    names = {p.relative_to(DATA).as_posix() for p in OUTS}
    assert names == {
        "h2o_optfreq.out", "paths/hcn_irc.out", "paths/hcn_irc_fwd.out",
        "failures/bad_keyword.out", "failures/h2o_scf_fail.out", "failures/intcheck_error.out",
        "failures/xtb_missing.out", "failures/killed_opt.out", "methods/m1_cpcm_optfreq.out",
        "methods/water_smartscf.out", "methods/water_gsolv.out",
        "surff/surff_mol.out",
        "gpu/caf_rijcosx.out", "gpu/caf_rijk_cpu.out", "gpu/caf_rijk_gpu.out", "gpu/caf_engrad_gpu.out",
        "steps/newjob.out", "steps/compound.out", "steps/optfreq_sp.out", "states/casscf.out", "states/soc.out",
        "unread/chelpg.out", "unread/epr3.out", "unread/o2zfs.out", "unread/led.out",
        *(f"failures/{n}.out" for n in ("badbasis", "badblock", "badkey", "badmult", "badopt", "close", "eprnmr_first",
                                        "mem", "noaux", "nobasiselem", "noend", "nogbw", "noxyz", "scfmax")),
    }


@pytest.mark.parametrize("path", OUTS, ids=lambda p: p.relative_to(DATA).as_posix())
def test_every_orca700_output_is_version_7(path):
    r = parse_orca_output(path)
    assert r.version == "7.0.0"
    assert r.terminated_normally == (path.parent.name != "failures")


def test_no_personal_names_in_orca700_files():
    # same rule as tools/check_public.py: only placeholder home folders (and ORCA's own build paths)
    home = re.compile(r"/home/(?!(?:user|usr|frankw)\b)[A-Za-z0-9_.-]{3,}")
    for p in DATA.rglob("*"):
        if p.is_file():
            text = p.read_text(encoding="utf-8", errors="replace")
            assert not home.search(text), p
            assert "LAPTOP-" not in text and "DESKTOP-" not in text, p
