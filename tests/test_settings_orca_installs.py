"""Tests for multiple ORCA installations in Settings, JobSpec.orca_version, and remote version detection."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess

from orcanvas.inputgen.builder import JobSpec
from orcanvas.inputgen.templates import TEMPLATE_FIELDS
from orcanvas.runtime.orca_installs import OrcaInstall, major_of
from orcanvas.runtime.remote import RemoteProfile, RemoteSession
from orcanvas.runtime.settings import SETTINGS_VERSION, Settings
from orcanvas.runtime.tools import ToolConfig


def test_orca_install_roundtrip_and_major_of():
    cfg = ToolConfig(
        mode="wsl",
        path="/opt/orca_7_0_0/orca",
        distro="Ubuntu",
        env_setup="source ~/env/orca7.sh",
        extra_args=["--arg"],
        mount_root="/",
    )
    inst = OrcaInstall(name="ORCA 7.0.0 GPU", tool=cfg, version="7.0.0")
    assert inst.id and len(inst.id) >= 8
    raw = inst.to_dict()
    restored = OrcaInstall.from_dict(raw)
    assert restored == inst
    assert major_of("7.0.0") == 7
    assert major_of("6.1.1") == 6
    assert major_of("7") == 7
    assert major_of("") is None
    assert major_of(None) is None
    assert major_of("unknown") is None


def test_v1_migration_with_orca_configured(tmp_path: Path):
    cfg_path = tmp_path / "settings.json"
    v1_payload = {
        "version": 1,
        "language": "en",
        "tools": {
            "orca": {
                "mode": "wsl",
                "path": "/home/user/orca_6_1_1/orca",
                "distro": "Ubuntu-22.04",
                "env_setup": "source ~/env/orca.sh",
                "extra_args": ["--flag"],
                "mount_root": "/",
            },
            "orca_plot": {"mode": "wsl", "path": "/home/user/orca_6_1_1/orca_plot"},
        },
    }
    cfg_path.write_text(json.dumps(v1_payload), encoding="utf-8")

    loaded = Settings.load(cfg_path)
    assert len(loaded.orca_installs) == 1
    inst = loaded.orca_installs[0]
    assert inst.name == "ORCA"
    assert inst.version == ""
    assert inst.tool.mode == "wsl"
    assert inst.tool.path == "/home/user/orca_6_1_1/orca"
    assert inst.tool.distro == "Ubuntu-22.04"
    assert inst.tool.env_setup == "source ~/env/orca.sh"
    assert inst.tool.extra_args == ["--flag"]
    assert inst.tool.mount_root == "/"
    assert loaded.default_orca == inst.id
    assert loaded.last_orca == inst.id
    assert loaded.default_orca_install() == inst
    assert loaded.orca_install(inst.id) == inst
    assert loaded.tools["orca"] == inst.tool

    # Save and reload: version becomes 2, tools.orca stays unchanged, single install kept
    out_path = tmp_path / "settings_v2.json"
    loaded.save(out_path)
    raw_saved = json.loads(out_path.read_text(encoding="utf-8"))
    assert raw_saved["version"] == SETTINGS_VERSION == 2
    assert raw_saved["tools"]["orca"] == inst.tool.to_dict()

    reloaded = Settings.load(out_path)
    assert len(reloaded.orca_installs) == 1
    assert reloaded.orca_installs[0] == inst
    assert reloaded.tools["orca"] == inst.tool
    assert reloaded.default_orca == inst.id
    assert reloaded.last_orca == inst.id


def test_v1_migration_without_orca_gives_empty_list(tmp_path: Path):
    cfg_path = tmp_path / "settings.json"
    v1_payload = {
        "version": 1,
        "language": "zh_CN",
        "tools": {"orca": {"mode": "native", "path": ""}},
    }
    cfg_path.write_text(json.dumps(v1_payload), encoding="utf-8")

    loaded = Settings.load(cfg_path)
    assert loaded.orca_installs == []
    assert loaded.default_orca == ""
    assert loaded.last_orca == ""
    assert loaded.default_orca_install() is None
    assert loaded.tools["orca"].path == ""


def test_three_installs_roundtrip_default_and_last_and_tools_mirror(tmp_path: Path):
    a = OrcaInstall(
        name="ORCA 6.1.1",
        tool=ToolConfig(mode="wsl", path="/opt/orca6/orca", distro="Ubuntu"),
        version="6.1.1",
    )
    b = OrcaInstall(
        name="ORCA 7.0.0 CPU",
        tool=ToolConfig(mode="wsl", path="/opt/orca7/orca", distro="Ubuntu", env_setup="source ~/orca7.sh"),
        version="7.0.0",
    )
    c = OrcaInstall(
        name="ORCA 7.0.0 GPU",
        tool=ToolConfig(mode="native", path="C:/orca7/orca.exe"),
        version="7.0.0",
    )
    s = Settings(orca_installs=[a, b, c], default_orca=b.id, last_orca=c.id)
    assert s.default_orca_install() == b
    assert s.tools["orca"] == b.tool

    cfg_path = tmp_path / "settings.json"
    s.save(cfg_path)

    # An old-style reader looking only at tools.orca sees the default install
    raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert raw["tools"]["orca"] == b.tool.to_dict()

    loaded = Settings.load(cfg_path)
    assert [i.id for i in loaded.orca_installs] == [a.id, b.id, c.id]
    assert loaded.orca_installs == [a, b, c]
    assert loaded.default_orca == b.id
    assert loaded.last_orca == c.id
    assert loaded.orca_install(c.id) == c
    assert loaded.orca_install("missing") is None
    assert loaded.tools["orca"] == b.tool


def test_removing_default_promotes_first_remaining(tmp_path: Path):
    a = OrcaInstall(name="ORCA 6", tool=ToolConfig(mode="native", path="/opt/orca6/orca"), version="6.1.1")
    b = OrcaInstall(name="ORCA 7", tool=ToolConfig(mode="native", path="/opt/orca7/orca"), version="7.0.0")
    s = Settings(orca_installs=[a, b], default_orca=b.id, last_orca=b.id)
    assert s.tools["orca"] == b.tool

    assert s.remove_orca_install(b.id)
    assert s.default_orca == a.id
    assert s.default_orca_install() == a
    assert s.last_orca == ""
    assert s.tools["orca"] == a.tool

    # Removing the last remaining install clears default and tools["orca"]
    assert s.remove_orca_install(a.id)
    assert s.orca_installs == []
    assert s.default_orca == ""
    assert s.default_orca_install() is None
    assert s.tools["orca"].path == ""

    # Removing directly via list mutation also recovers on default_orca_install / to_dict
    s2 = Settings(orca_installs=[a, b], default_orca=a.id)
    s2.orca_installs.pop(0)
    assert s2.default_orca_install() == b
    raw = s2.to_dict()
    assert raw["default_orca"] == b.id
    assert raw["tools"]["orca"] == b.tool.to_dict()


def test_broken_install_entries_are_ignored(tmp_path: Path):
    cfg_path = tmp_path / "broken.json"
    payload = {
        "version": 2,
        "orca_installs": [
            "not-a-dict",
            123,
            None,
            {"name": "missing tool"},
            {"id": "badtool", "name": "Bad", "tool": "not-a-dict"},
            {
                "id": "good1",
                "name": "ORCA 7",
                "tool": {"mode": "wsl", "path": "/opt/orca7/orca", "unknown_field": 99},
                "version": "7.0.0",
                "extra_future_key": True,
            },
            {
                "id": "good1",  # duplicate id gets regenerated
                "name": "ORCA 6",
                "tool": {"mode": "native", "path": "/opt/orca6/orca"},
                "version": "6.1.1",
            },
        ],
        "default_orca": "nonexistent",
        "last_orca": "also-missing",
    }
    cfg_path.write_text(json.dumps(payload), encoding="utf-8")

    loaded = Settings.load(cfg_path)
    assert len(loaded.orca_installs) == 2
    assert loaded.orca_installs[0].id == "good1"
    assert loaded.orca_installs[1].id != "good1"
    assert loaded.default_orca == "good1"
    assert loaded.last_orca == ""
    assert loaded.tools["orca"].path == "/opt/orca7/orca"


def test_jobspec_carries_orca_version_not_in_templates():
    spec = JobSpec()
    assert spec.orca_version == ""
    spec2 = JobSpec(orca_version="7.0.0")
    assert spec2.orca_version == "7.0.0"
    assert "orca_version" not in TEMPLATE_FIELDS


def test_remote_profile_orca_version_roundtrip(tmp_path: Path):
    prof = RemoteProfile(
        name="cluster",
        host="hpc.example.org",
        user="alice",
        orca_path="/opt/orca7/orca",
        orca_version="7.0.0",
    )
    restored = RemoteProfile.from_dict(prof.to_dict())
    assert restored.orca_version == "7.0.0"
    assert restored == prof

    # Missing orca_version in old settings defaults to ""
    old_dict = prof.to_dict()
    del old_dict["orca_version"]
    assert RemoteProfile.from_dict(old_dict).orca_version == ""

    # Round trip inside Settings
    s = Settings(remote_profiles=[prof])
    p = tmp_path / "settings.json"
    s.save(p)
    loaded = Settings.load(p)
    assert len(loaded.remote_profiles) == 1
    assert loaded.remote_profiles[0].orca_version == "7.0.0"


def test_remote_session_test_parses_orca_version():
    captured_scripts: list[str] = []

    def fake_runner(argv, timeout, cwd=None, input_bytes=None):
        captured_scripts.append((input_bytes or b"").decode("utf-8", errors="replace"))
        stdout = "\n".join([
            "@@login=ok",
            "@@orca=ok",
            "@@orca_ver_begin",
            "                                 *****************",
            "                                 * O   R   C   A *",
            "                                 *****************",
            "                  Program Version 7.0.0 -  RELEASE  -",
            "@@orca_ver_end",
            "@@scheduler=ok",
            "@@mpi=ok",
            "@@dir=ok",
        ]) + "\n"
        return subprocess.CompletedProcess(argv, 0, stdout, "")

    prof = RemoteProfile(
        name="cluster",
        host="hpc.example.org",
        user="alice",
        orca_path="/opt/orca7/orca",
        env_setup="module load orca/7.0.0",
    )
    res = RemoteSession(prof, runner=fake_runner).test()
    assert res["login"] == "ok"
    assert res["orca"] == "ok"
    assert res["orca_version"] == "7.0.0"
    assert res["scheduler"] == "ok"
    assert res["mpi"] == "ok"
    assert res["dir"] == "ok"
    # Verify script runs env_setup before --version in a temporary directory
    script = captured_scripts[0]
    assert script.index("module load orca/7.0.0") < script.index("--version")
    assert "mktemp -d" in script


def test_remote_session_test_without_version_banner():
    def fake_runner(argv, timeout, cwd=None, input_bytes=None):
        stdout = "\n".join([
            "@@login=ok",
            "@@orca=ok",
            "@@orca_ver_begin",
            "some unexpected output",
            "@@orca_ver_end",
            "@@scheduler=ok",
            "@@mpi=missing",
            "@@dir=ok",
        ]) + "\n"
        return subprocess.CompletedProcess(argv, 0, stdout, "")

    prof = RemoteProfile(name="c", host="h.example.org", orca_path="/opt/orca/orca")
    res = RemoteSession(prof, runner=fake_runner).test()
    assert res == {"login": "ok", "orca": "ok", "scheduler": "ok", "mpi": "missing", "dir": "ok"}
    assert "orca_version" not in res
