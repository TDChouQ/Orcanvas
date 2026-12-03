"""Focused unit tests for orcanvas.runtime.settings."""

from __future__ import annotations

import json
from pathlib import Path

from orcanvas.runtime.settings import MAX_RECENT_FILES, Settings
from orcanvas.runtime.tools import ToolConfig


def test_settings_roundtrip_and_recent_files(tmp_path: Path):
    cfg_path = tmp_path / "subdir" / "settings.json"
    s = Settings(
        language="zh_CN",
        atom_index_base=1,
        energy_unit="kcal/mol",
    )
    s.tools["orca"] = ToolConfig(
        mode="wsl",
        path="/home/user/apps/orca.6.1.1/orca",
        distro="Ubuntu",
        env_setup="source ~/env/orca.sh",
        extra_args=["--test"],
    )
    for i in range(20):
        s.add_recent_file(f"E:/work/job_{i}.out")
    # Re-add an existing item -> moves to front without duplicates
    s.add_recent_file("E:/work/job_10.out")
    assert len(s.recent_files) == MAX_RECENT_FILES
    assert s.recent_files[0] == "E:/work/job_10.out"
    assert len(set(s.recent_files)) == MAX_RECENT_FILES

    s.save(cfg_path)
    loaded = Settings.load(cfg_path)

    assert loaded.language == "zh_CN"
    assert loaded.atom_index_base == 1
    assert loaded.energy_unit == "kcal/mol"
    assert loaded.tools["orca"] == s.tools["orca"]
    assert "orca_plot" in loaded.tools and "orca_2mkl" in loaded.tools
    assert loaded.recent_files == s.recent_files


def test_settings_missing_and_unknown_keys(tmp_path: Path):
    cfg_path = tmp_path / "partial.json"
    cfg_path.write_text(
        json.dumps({"language": "en", "unknown_future_key": 123, "tools": {"orca": {"mode": "wsl", "path": "/opt/orca", "future_opt": True}}}),
        encoding="utf-8",
    )
    loaded = Settings.load(cfg_path)
    assert loaded.language == "en"
    assert loaded.atom_index_base == 0
    assert loaded.energy_unit == "Eh"
    assert loaded.tools["orca"].mode == "wsl"
    assert loaded.tools["orca"].path == "/opt/orca"
    assert "orca_plot" in loaded.tools


def test_settings_corrupt_file_creates_backup_and_defaults(tmp_path: Path):
    cfg_path = tmp_path / "settings.json"
    bad_content = "{not valid json!!!"
    cfg_path.write_text(bad_content, encoding="utf-8")

    loaded = Settings.load(cfg_path)
    assert loaded.language == "auto"
    assert loaded.atom_index_base == 0

    bak_path = tmp_path / "settings.json.bak"
    assert bak_path.is_file()
    assert bak_path.read_text(encoding="utf-8") == bad_content


def test_settings_nonexistent_returns_defaults(tmp_path: Path):
    loaded = Settings.load(tmp_path / "does_not_exist.json")
    assert loaded.language == "auto"
    assert loaded.energy_unit == "Eh"
    assert loaded.display_style == "ball_and_stick"
    assert loaded.background_color.startswith("#")
    assert set(loaded.tools.keys()) == {"orca", "orca_plot", "orca_vpot", "orca_2mkl"}


def test_settings_display_style_and_background_roundtrip(tmp_path: Path):
    cfg_path = tmp_path / "settings.json"
    s = Settings(display_style="spacefill", background_color="#1e2430")
    s.save(cfg_path)
    loaded = Settings.load(cfg_path)
    assert loaded.display_style == "spacefill"
    assert loaded.background_color == "#1e2430"

    # Invalid values fall back safely
    bad = Settings(display_style="invalid_mode", background_color="not-a-color")
    assert bad.display_style == "ball_and_stick"
    assert bad.background_color.startswith("#")
