"""Files saved by Windows PowerShell 5.1 (UTF-16) or with a UTF-8 BOM read like plain ones."""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

from orcanvas.io.registry import load_file
from orcanvas.io.textenc import decode_head, encoding_of, encoding_of_bytes

DATA = Path(__file__).parent / "data" / "orca611"


def _recode(src: Path, dst: Path, codec: str) -> Path:
    text = src.read_text(encoding="utf-8")
    if codec == "utf-16-ps":            # what "orca x.inp > x.out" gives in Windows PowerShell 5.1
        dst.write_bytes(b"\xff\xfe" + text.replace("\n", "\r\n").encode("utf-16-le"))
    elif codec == "utf-16-le-nobom":
        dst.write_bytes(text.encode("utf-16-le"))
    elif codec == "utf-8-bom":
        dst.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
    return dst


def test_detection():
    assert encoding_of_bytes(b"\xff\xfeO\x00R\x00") == "utf-16"
    assert encoding_of_bytes(b"\xef\xbb\xbf! B3LYP") == "utf-8-sig"
    assert encoding_of_bytes("! B3LYP def2-SVP Opt\n".encode("utf-16-le")) == "utf-16-le"
    assert encoding_of_bytes("! B3LYP def2-SVP Opt\n".encode("utf-16-be")) == "utf-16-be"
    assert encoding_of_bytes("! B3LYP 优化\n".encode("utf-8")) == "utf-8"
    assert encoding_of_bytes(b"") == "utf-8"
    assert decode_head(b"\xff\xfe" + "ORCA".encode("utf-16-le") + b"O") == "ORCA"   # odd cut dropped


@pytest.mark.parametrize("codec", ["utf-16-ps", "utf-16-le-nobom", "utf-8-bom"])
def test_output_reads_the_same(tmp_path, codec):
    plain = load_file(DATA / "benzene_optfreq.out")
    # siblings (.hess, .xyz, _trj.xyz) come along as ORCA wrote them
    for sib in DATA.glob("benzene_optfreq*"):
        if sib.suffix != ".out":
            shutil.copy(sib, tmp_path / sib.name)
    p = _recode(DATA / "benzene_optfreq.out", tmp_path / "benzene_optfreq.out", codec)
    if codec != "utf-8-bom":
        assert encoding_of(p).startswith("utf-16")
    doc = load_file(p)
    r0, r1 = plain.result, doc.result
    assert r1.final_energy == r0.final_energy and r1.terminated_normally
    assert r1.gibbs_energy == r0.gibbs_energy and r1.symmetry_number == 12
    assert np.allclose(r1.vibrations.frequencies, r0.vibrations.frequencies)
    assert len(r1.geometries) == len(r0.geometries)
    codes = [n.code for n in doc.notes]
    assert ("utf16_output" in codes) == codec.startswith("utf-16")


@pytest.mark.parametrize("name", ["orca611/benzene_optfreq.inp", "orca611/benzene_optfreq.xyz",
                                  "orca611/benzene_optfreq.hess", "orca611/h2o_homo.mo4a.cube",
                                  "formats/ethanol.pdb", "formats/water_cart_frozen.gjf", "formats/acetic_acid.mol2",
                                  "formats/ethanol_v2000.mol", "periodic/POSCAR", "periodic/rutile.cif"])
def test_inputs_and_structures(tmp_path, name):
    """Inputs, structures, cubes (REVIEW_FABLE_4 S18) and periodic files in UTF-16 or with a BOM."""
    src = DATA.parent / name
    plain = load_file(src)
    name = src.name
    for codec in ("utf-16-ps", "utf-8-bom"):
        doc = load_file(_recode(src, tmp_path / name, codec))
        assert doc.molecule.symbols == plain.molecule.symbols
        assert np.allclose(doc.molecule.coords, plain.molecule.coords)


def test_untested_orca_version_is_noted(tmp_path):
    text = (DATA / "h2o_optfreq.out").read_text(encoding="utf-8")
    assert "Program Version 6.1.1" in text
    p = tmp_path / "h2o_optfreq.out"
    p.write_text(text.replace("Program Version 6.1.1", "Program Version 8.0.0", 1), encoding="utf-8")
    doc = load_file(p)
    note = next(n for n in doc.notes if n.code == "orca_version_untested")
    assert note.params["v"] == "8.0.0" and doc.result.final_energy is not None
    assert not any(n.code == "orca_version_untested" for n in load_file(DATA / "h2o_optfreq.out").notes)


def test_runs_refuse_an_input_orca_cannot_read(tmp_path):
    from orcanvas.runtime.jobs import JobError, start_job
    from orcanvas.runtime.remote import RemoteError, RemoteProfile, RemoteSession
    from orcanvas.runtime.tools import ToolConfig

    p = _recode(DATA / "h2o_optfreq.inp", tmp_path / "w.inp", "utf-16-ps")
    with pytest.raises(JobError) as e:
        start_job(p, ToolConfig(mode="native", path="/opt/orca/orca"))
    assert e.value.code == "input_encoding"
    prof = RemoteProfile(name="c", host="h", orca_path="/opt/orca/orca")
    with pytest.raises(RemoteError) as e:
        RemoteSession(prof, runner=lambda *a, **k: None).submit(p)
    assert e.value.code == "input_encoding"


def test_orca_version_of_the_program(tmp_path):
    import sys

    from orcanvas import orca_versions
    from orcanvas.runtime.tools import ToolConfig, orca_version

    if sys.platform == "win32":
        pytest.skip("fake program is a shell script")
    fake = tmp_path / "orca"
    fake.write_text("#!/bin/sh\necho '                 Program Version 8.0.0  -   RELEASE  -'\n")
    fake.chmod(0o755)
    assert orca_version(ToolConfig(mode="native", path=str(fake))) == "8.0.0"
    assert not orca_versions.is_tested("8.0.0")
    assert orca_versions.is_tested("7.0.0") and orca_versions.is_tested("6.1.1")
    assert orca_version(ToolConfig(mode="native", path=str(tmp_path / "missing"))) is None
    fake.write_text("#!/bin/sh\necho 'no banner'\n")
    assert orca_version(ToolConfig(mode="native", path=str(fake))) is None


@pytest.mark.skipif(__import__("os").environ.get("ORCANVAS_TEST_WSL") != "1"
                    or not __import__("os").environ.get("ORCANVAS_WSL_ORCA"),
                    reason="set ORCANVAS_TEST_WSL=1 and ORCANVAS_WSL_ORCA on a machine with ORCA in WSL")
def test_orca_version_through_wsl():
    import os

    from orcanvas.runtime.tools import ToolConfig, orca_version

    cfg = ToolConfig(mode="wsl", path=os.environ["ORCANVAS_WSL_ORCA"],
                     distro=os.environ.get("ORCANVAS_WSL_DISTRO", "Ubuntu"),
                     env_setup=os.environ.get("ORCANVAS_WSL_ENV", ""))
    v = orca_version(cfg)
    assert v is not None and v.split(".")[0].isdigit()


def test_settings_test_button_names_the_version(tmp_path, qtbot):
    import sys

    from orcanvas.gui.dialogs.settings import _translated_check
    from orcanvas.runtime.tools import ToolConfig

    if sys.platform == "win32":
        pytest.skip("fake program is a shell script")
    fake = tmp_path / "orca"
    fake.write_text("#!/bin/sh\necho 'Program Version 8.0.1  -  RELEASE  -'\n")
    fake.chmod(0o755)
    ok, msg = _translated_check(ToolConfig(mode="native", path=str(fake)), with_version=True)
    assert ok and "8.0.1" in msg and "6.0 / 6.1 / 7.0" in msg
    ok, msg = _translated_check(ToolConfig(mode="native", path=str(fake)))
    assert "8.0.1" not in msg


def test_big_utf16_trajectory_is_read_whole(tmp_path):
    """The byte index of big trajectories works on single-byte text; UTF-16 is read normally."""
    from orcanvas.io.xyz_index import read_trajectory

    p = _recode(DATA / "benzene_optfreq_trj.xyz", tmp_path / "t.xyz", "utf-16-ps")
    frames, _ = read_trajectory(p, force_lazy=True)
    plain, _ = read_trajectory(DATA / "benzene_optfreq_trj.xyz")
    assert len(frames) == len(plain)
    assert np.allclose(frames[-1].molecule.coords, plain[-1].molecule.coords)
