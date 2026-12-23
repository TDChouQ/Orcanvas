"""Tests for ``orcanvas.cli`` (JSON contract, all commands, error paths, lazy imports)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import types
from pathlib import Path

import numpy as np
import pytest

from orcanvas import cli
from orcanvas.analysis import energy_table as et
from orcanvas.analysis import thermo
from orcanvas.cli import main
from orcanvas.io.orca_out import parse_orca_output
from orcanvas.io.registry import load_file
from orcanvas.runtime import jobs as jobs_mod
from orcanvas.runtime.orca_installs import OrcaInstall
from orcanvas.runtime.settings import Settings
from orcanvas.runtime.tools import ToolConfig

DATA = Path(__file__).parent / "data"
ORCA6 = DATA / "orca611"
ORCA7 = DATA / "orca700"
FORMATS = DATA / "formats"
PERIODIC = DATA / "periodic"


@pytest.fixture(autouse=True)
def _isolated_config(tmp_path, monkeypatch):
    cfg = tmp_path / "orcanvas_cfg"
    cfg.mkdir(exist_ok=True)
    monkeypatch.setenv("ORCANVAS_CONFIG_DIR", str(cfg))
    return cfg


def _run(capsysbinary, argv: list[str]) -> tuple[int, dict, str]:
    code = main(argv)
    cap = capsysbinary.readouterr()
    raw = cap.out.decode("utf-8")
    assert raw.endswith("\n")
    payload = json.loads(raw)
    assert isinstance(payload, dict)
    return code, payload, cap.err.decode("utf-8", errors="replace")


def _write_settings(cfg_dir: Path, installs: list[OrcaInstall], default_id: str = "") -> Path:
    path = cfg_dir / "settings.json"
    s = Settings(orca_installs=installs, default_orca=default_id or (installs[0].id if installs else ""))
    s.save(path)
    return path


def _py_orca(tmp_path: Path, body: str, *, name: str = "fake_orca.py", normal: bool = True) -> ToolConfig:
    end = "print('****ORCA TERMINATED NORMALLY****')" if normal else "sys.exit(1)"
    script = tmp_path / name
    script.write_text(f"import sys, time\n{body}\n{end}\n", encoding="utf-8")
    return ToolConfig(mode="native", path=sys.executable, extra_args=[str(script)])


# --------------------------------------------------------------------------- commands & format


def test_commands_describes_all_subcommands(capsysbinary):
    code, res, _ = _run(capsysbinary, ["commands"])
    assert code == 0 and res["ok"] is True and res["command"] == "commands"
    names = {c["name"] for c in res["data"]["commands"]}
    expected = {
        "commands", "info", "data", "convert", "thermo", "energies", "spectrum",
        "cube", "input", "check", "orca", "run", "status", "methods", "image",
    }
    assert expected.issubset(names)
    assert "atoms" in res["data"]["conventions"]
    assert "units" in res["data"]["conventions"]
    for c in res["data"]["commands"]:
        for arg in c["arguments"]:
            assert "%%" not in arg["help"]


def test_pretty_before_and_after_subcommand(capsysbinary):
    c1 = main(["--pretty", "info", str(ORCA6 / "h2o_optfreq.out")])
    out1 = capsysbinary.readouterr().out.decode("utf-8")
    c2 = main(["info", str(ORCA6 / "h2o_optfreq.out"), "--pretty"])
    out2 = capsysbinary.readouterr().out.decode("utf-8")
    assert c1 == c2 == 0
    assert "\n  " in out1 and "\n  " in out2
    assert json.loads(out1) == json.loads(out2)


def test_help_and_version_raise_system_exit(capsysbinary):
    with pytest.raises(SystemExit) as e1:
        main(["--help"])
    assert e1.value.code == 0
    with pytest.raises(SystemExit) as e2:
        main(["--version"])
    assert e2.value.code == 0
    capsysbinary.readouterr()


def test_nan_and_inf_serialized_as_null(capsysbinary, monkeypatch):
    def _fake(_args):
        return {
            "nan": float("nan"),
            "inf": float("inf"),
            "ninf": float("-inf"),
            "arr": np.array([1.0, np.nan, np.inf]),
            "tup": (np.int64(2), np.float64(3.5), np.bool_(True)),
            "path": Path(__file__),
        }, []

    monkeypatch.setattr(cli, "_cmd_info", _fake)
    code, res, _ = _run(capsysbinary, ["info", "ignored"])
    assert code == 0 and res["ok"] is True
    d = res["data"]
    assert d["nan"] is None and d["inf"] is None and d["ninf"] is None
    assert d["arr"] == [1.0, None, None]
    assert d["tup"] == [2, 3.5, True]
    assert Path(d["path"]).is_absolute()


def test_unexpected_exception_gives_internal_error(capsysbinary, monkeypatch):
    def _boom(_args):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(cli, "_cmd_info", _boom)
    code, res, err = _run(capsysbinary, ["info", "ignored"])
    assert code == 1 and res["ok"] is False
    assert res["error"]["code"] == "internal_error"
    assert "RuntimeError" in res["error"]["message"] and "kaboom" in res["error"]["message"]
    assert "Traceback" in err


def test_stray_stdout_redirected_to_stderr(capsysbinary, monkeypatch):
    def _noisy(_args):
        print("library noise")
        return {"clean": True}, []

    monkeypatch.setattr(cli, "_cmd_info", _noisy)
    code, res, err = _run(capsysbinary, ["info", "ignored"])
    assert code == 0 and res["data"] == {"clean": True}
    assert "library noise" in err


# --------------------------------------------------------------------------- info


def test_info_matches_raw_orca6_and_orca7(capsysbinary):
    # Values verified directly in tests/data/orca611/h2o_optfreq.out:
    # FINAL SINGLE POINT ENERGY -76.321842966722, dipole 2.004094103, ZPE 0.02120201,
    # Total Enthalpy -76.29686144, Final Gibbs -76.31830552, mode 6 = 1637.68 cm^-1
    code, res, _ = _run(capsysbinary, ["info", str(ORCA6 / "h2o_optfreq.out")])
    assert code == 0 and res["ok"] is True
    d = res["data"]
    assert d["program"] == "ORCA" and d["version"] == "6.1.1" and d["kind"] == "orca_out"
    assert d["formula"] == "H2O" and d["natoms"] == 3 and d["charge"] == 0 and d["multiplicity"] == 1
    assert d["terminated_normally"] is True and d["errors"] == [] and d["opt_status"] == "converged"
    assert d["final_energy_eh"] == pytest.approx(-76.321842966722, abs=1e-10)
    assert d["dipole_debye"] == pytest.approx(2.004094103, abs=1e-8)
    assert d["zpe_eh"] == pytest.approx(0.02120201, abs=1e-8)
    assert d["enthalpy_eh"] == pytest.approx(-76.29686144, abs=1e-8)
    assert d["gibbs_eh"] == pytest.approx(-76.31830552, abs=1e-8)
    assert d["n_imaginary"] == 0 and d["lowest_frequency_cm1"] == pytest.approx(1637.68, abs=0.05)
    assert d["homo_number"] == 4 and d["lumo_number"] == 5
    assert d["homo_energy_ev"] == pytest.approx(-7.8409, abs=1e-3)
    assert d["lumo_energy_ev"] == pytest.approx(1.2983, abs=1e-3)
    assert {"structure", "energies", "optimization", "frequencies", "orbitals", "charges", "thermo", "geometry", "input"} <= set(d["available"])

    code7, res7, _ = _run(capsysbinary, ["info", str(ORCA7 / "h2o_optfreq.out")])
    assert code7 == 0 and res7["data"]["version"] == "7.0.0" and res7["data"]["terminated_normally"] is True


def test_info_failed_imaginary_and_molden(capsysbinary):
    code, res, _ = _run(capsysbinary, ["info", str(ORCA6 / "bad_keyword.out")])
    assert code == 0 and res["ok"] is True
    assert res["data"]["terminated_normally"] is False and res["data"]["errors"]

    code, res, _ = _run(capsysbinary, ["info", str(ORCA6 / "nh3_planar_freq.out")])
    assert code == 0 and res["data"]["n_imaginary"] == 1 and res["data"]["lowest_frequency_cm1"] < -10.0

    code, res, _ = _run(capsysbinary, ["info", str(FORMATS / "h2o.molden")])
    assert code == 0 and res["data"]["terminated_normally"] is None


# --------------------------------------------------------------------------- data


def test_data_sections_and_measurements(capsysbinary):
    h2o = ORCA6 / "h2o_optfreq.out"
    code, res, _ = _run(
        capsysbinary,
        [
            "data", str(h2o),
            "structure", "energies", "optimization", "frequencies", "orbitals",
            "charges", "thermo", "geometry", "input", "nmr",
            "--modes", "--window", "2", "--measure", "0,1", "--measure", "1,0,2", "--measure", "0,1,2",
        ],
    )
    assert code == 0 and res["ok"] is True
    d = res["data"]
    assert d["structure"]["symbols"] == ["O", "H", "H"]
    assert len(d["energies"]) == 5
    assert len(d["optimization"]["cycles"]) > 0
    freqs = d["frequencies"]["modes"]
    assert len(freqs) == 3 and freqs[0]["mode"] == 6 and freqs[0]["frequency_cm1"] == pytest.approx(1637.68, abs=0.05)
    assert "displacements" in freqs[0]
    assert len(d["orbitals"]["alpha"]["orbitals"]) == 6
    assert "mulliken" in d["charges"]["charges"]
    assert d["geometry"]["point_group"]["name"] == "C2v"
    assert d["input"]
    assert d["nmr"] is None and any(n.startswith("nmr:") for n in res["notes"])
    assert len(d["measurements"]) == 3
    assert d["measurements"][0]["kind"] == "distance" and 0.9 < d["measurements"][0]["value"] < 1.1
    assert d["measurements"][1]["kind"] == "angle" and 90 < d["measurements"][1]["value"] < 120


def test_data_all_and_special_sections(capsysbinary, tmp_path):
    code, res, _ = _run(capsysbinary, ["data", str(ORCA6 / "ch2o_tddft.out"), "excited_states"])
    assert code == 0 and len(res["data"]["excited_states"]) > 0

    code, res, _ = _run(capsysbinary, ["data", str(ORCA6 / "h2o2_scan.out"), "scan"])
    assert code == 0 and res["data"]["scan"]["dimension"] == 1

    code, res, _ = _run(capsysbinary, ["data", str(ORCA6 / "h2o_scan2d.out"), "scan"])
    assert code == 0 and res["data"]["scan"]["dimension"] == 2

    code, res, _ = _run(capsysbinary, ["data", str(ORCA6 / "paths" / "hcn_irc.out"), "path"])
    assert code == 0 and res["data"]["path"]["kind"] == "irc"

    code, res, _ = _run(capsysbinary, ["data", str(ORCA6 / "md" / "zundel_md.out"), "md"])
    assert code == 0 and res["data"]["md"]["n_frames"] > 1 and res["data"]["md"]["mean_temperature_k"] is not None

    code, res, _ = _run(capsysbinary, ["data", str(ORCA6 / "goat" / "glycol_goat.out"), "ensemble"])
    assert code == 0 and len(res["data"]["ensemble"]["conformers"]) > 0

    code, res, _ = _run(capsysbinary, ["data", str(ORCA6 / "nmr" / "ch3f_nmr.out"), "nmr"])
    assert code == 0 and len(res["data"]["nmr"]["shieldings"]) > 0

    code, res, _ = _run(capsysbinary, ["data", str(ORCA6 / "nmr" / "ch3f_jcoup.out"), "nmr"])
    assert code == 0 and len(res["data"]["nmr"]["couplings"]) > 0

    # NBO section using synthetic ORCA output containing the NBO7 table from test_nbo.py
    from tests.test_nbo import NBO7

    nbo_out = tmp_path / "water_nbo.out"
    base_text = (ORCA6 / "h2o_optfreq.out").read_text(encoding="utf-8")
    nbo_out.write_text(base_text.replace("ORCA TERMINATED NORMALLY", NBO7 + "\nORCA TERMINATED NORMALLY"), encoding="utf-8")
    code, res, _ = _run(capsysbinary, ["data", str(nbo_out), "nbo", "--min-e2", "5.0"])
    assert code == 0
    assert len(res["data"]["nbo"]["interactions"]) == 1
    assert res["data"]["nbo"]["interactions"][0]["e2_kcal_mol"] == pytest.approx(12.5)
    assert len(res["data"]["nbo"]["orbitals"]) == 3


def test_data_unknown_section_and_bad_measure(capsysbinary):
    code, res, _ = _run(capsysbinary, ["data", str(ORCA6 / "h2o_optfreq.out"), "bogus"])
    assert code == 1 and res["error"]["code"] == "unknown_section"

    code, res, _ = _run(capsysbinary, ["data", str(ORCA6 / "h2o_optfreq.out"), "structure", "--measure", "0,99"])
    assert code == 1 and res["error"]["code"] == "bad_atom_index"


# --------------------------------------------------------------------------- convert


def test_convert_formats_and_overwrite_guards(capsysbinary, tmp_path):
    src = ORCA6 / "h2o_optfreq.out"
    for ext in (".xyz", ".mol", ".pdb", ".gjf"):
        dst = tmp_path / f"h2o{ext}"
        code, res, _ = _run(capsysbinary, ["convert", str(src), str(dst)])
        assert code == 0 and dst.is_file() and res["data"]["files"] == [str(dst.resolve())]

    # Refuses existing without --force; succeeds with --force
    xyz = tmp_path / "h2o.xyz"
    code, res, _ = _run(capsysbinary, ["convert", str(src), str(xyz)])
    assert code == 1 and res["error"]["code"] == "file_exists"
    code, res, _ = _run(capsysbinary, ["convert", str(src), str(xyz), "--force", "--all"])
    assert code == 0 and res["data"]["n_frames"] == 5

    # Never overwrites input even with --force
    code, res, _ = _run(capsysbinary, ["convert", str(xyz), str(xyz), "--force"])
    assert code == 1 and res["error"]["code"] == "cannot_overwrite_input"

    # Missing parent folder
    code, res, _ = _run(capsysbinary, ["convert", str(src), str(tmp_path / "missing_dir" / "a.xyz")])
    assert code == 1 and res["error"]["code"] == "no_folder"

    # Periodic CIF / POSCAR from CIF fixture
    cif_files = list(PERIODIC.glob("*.cif"))
    assert cif_files
    poscar = tmp_path / "POSCAR"
    code, res, _ = _run(capsysbinary, ["convert", str(cif_files[0]), str(poscar)])
    assert code == 0 and poscar.is_file()


def test_convert_smiles_when_rdkit_available(capsysbinary, tmp_path):
    pytest.importorskip("rdkit")
    out = tmp_path / "ethanol.xyz"
    code, res, _ = _run(capsysbinary, ["convert", "--smiles", "CCO", str(out)])
    assert code == 0 and out.is_file() and res["data"]["formula"] == "C2H6O"


# --------------------------------------------------------------------------- thermo


def test_thermo_matches_library(capsysbinary):
    h2o = ORCA6 / "h2o_optfreq.out"
    code, res, _ = _run(
        capsysbinary,
        [
            "thermo", str(h2o),
            "--temperature", "350",
            "--pressure", "2.0",
            "--scale", "0.98",
            "--no-qrrho-entropy",
            "--qrrho-enthalpy",
            "--omega0", "120",
            "--raise-low", "50",
            "--concentration", "1.0",
            "--symmetry-number", "2",
        ],
    )
    assert code == 0 and res["ok"] is True
    got = res["data"]["results"][0]["recomputed"]
    expected = thermo.from_result(
        parse_orca_output(h2o),
        thermo.ThermoOptions(
            temperature=350.0,
            pressure=2.0,
            scale=0.98,
            qrrho_entropy=False,
            qrrho_enthalpy=True,
            omega0=120.0,
            raise_low=50.0,
            concentration=1.0,
            symmetry_number=2,
        ),
    )
    assert expected is not None
    assert got["g_eh"] == pytest.approx(expected.g, abs=1e-12)
    assert got["h_eh"] == pytest.approx(expected.h, abs=1e-12)
    assert got["u_eh"] == pytest.approx(expected.u, abs=1e-12)
    assert got["ts_eh"] == pytest.approx(expected.ts, abs=1e-12)
    assert got["g_corr_eh"] == pytest.approx(expected.g_corr, abs=1e-12)
    assert res["data"]["results"][0]["program"]["gibbs_energy_eh"] == pytest.approx(-76.31830552, abs=1e-8)


# --------------------------------------------------------------------------- energies


def test_energies_matches_library_and_csv(capsysbinary, tmp_path):
    f1 = ORCA6 / "hcn_optfreq.out"
    f2 = ORCA6 / "hnc_optfreq.out"
    csv_out = tmp_path / "table.csv"
    code, res, _ = _run(
        capsysbinary,
        ["energies", str(f1), str(f2), "--quantity", "g_comb", "--reference", "0", "--unit", "kcal/mol", "--csv", str(csv_out)],
    )
    assert code == 0 and csv_out.is_file()
    rows = et.read_rows([f1, f2])
    rel = et.relative(rows, "g_comb", [0], "kcal/mol")
    assert res["data"]["rows"][0]["delta_kcal_per_mol"] == pytest.approx(0.0)
    assert res["data"]["rows"][1]["delta_kcal_per_mol"] == pytest.approx(rel[1], abs=1e-10)
    assert res["data"]["files"] == [str(csv_out.resolve())]

    # Atom balance note when comparing different formulas
    code, res2, _ = _run(capsysbinary, ["energies", str(f1), str(ORCA6 / "h2o_optfreq.out"), "--reference", "0"])
    assert code == 0 and any("atom balance" in n for n in res2["notes"])


# --------------------------------------------------------------------------- spectrum


def test_spectrum_inline_and_outputs(capsysbinary, tmp_path):
    code, res, _ = _run(capsysbinary, ["spectrum", str(ORCA6 / "h2o_optfreq.out"), "--kind", "ir", "--points", "1001"])
    assert code == 0
    assert len(res["data"]["curve"]["x"]) <= 501
    assert len(res["data"]["sticks"]) == 3

    csv_out = tmp_path / "uv.csv"
    png_out = tmp_path / "uv.png"
    code, res, _ = _run(
        capsysbinary,
        ["spectrum", str(ORCA6 / "ch2o_tddft.out"), "--kind", "uvvis", "--out", str(csv_out), "--out", str(png_out)],
    )
    assert code == 0 and "curve" not in res["data"]
    assert csv_out.is_file() and png_out.is_file() and png_out.stat().st_size > 1000

    # Raman, VCD, ECD
    code, res, _ = _run(capsysbinary, ["spectrum", str(ORCA6 / "chiro" / "ch2o_raman.out"), "--kind", "raman", "--raman-type", "intensity"])
    assert code == 0 and res["data"]["sticks"]
    code, res, _ = _run(capsysbinary, ["spectrum", str(ORCA6 / "chiro" / "methyloxirane_vcd.out"), "--kind", "vcd"])
    assert code == 0 and res["data"]["sticks"]
    code, res, _ = _run(capsysbinary, ["spectrum", str(ORCA6 / "chiro" / "methyloxirane_ecd.out"), "--kind", "ecd", "--gauge", "velocity"])
    assert code == 0 and res["data"]["sticks"]

    # Missing spectrum data
    code, res, _ = _run(capsysbinary, ["spectrum", str(ORCA6 / "h2o_optfreq.out"), "--kind", "uvvis"])
    assert code == 1 and res["error"]["code"] == "no_spectrum_data"


# --------------------------------------------------------------------------- cube


def test_cube_molden_and_orca_not_configured(capsysbinary, tmp_path):
    cube_out = tmp_path / "h2o_homo.cube"
    code, res, _ = _run(capsysbinary, ["cube", str(FORMATS / "h2o.molden"), "--what", "homo", "--grid", "16", "--out", str(cube_out)])
    assert code == 0 and cube_out.is_file()
    assert res["data"]["grid_shape"] == [16, 16, 16]
    assert res["data"]["suggested_isovalue"] > 0

    dens_out = tmp_path / "h2o_dens.cube"
    code, res, _ = _run(capsysbinary, ["cube", str(FORMATS / "h2o.molden"), "--what", "eldens", "--grid", "12", "--out", str(dens_out)])
    assert code == 0 and res["data"]["min"] >= 0.0

    # ORCA output with sibling .gbw and no tool configured
    gbw_out = tmp_path / "h2o.cube"
    code, res, _ = _run(capsysbinary, ["cube", str(ORCA6 / "h2o_optfreq.out"), "--what", "homo", "--out", str(gbw_out)])
    assert code == 1 and res["error"]["code"] == "orca_not_configured"


# --------------------------------------------------------------------------- input & check


def test_input_and_check(capsysbinary, tmp_path):
    xyz = ORCA6 / "h2o_optfreq.xyz"
    inp = tmp_path / "job.inp"
    spec_file = tmp_path / "spec.json"
    spec_file.write_text(json.dumps({"nprocs": 2, "maxcore_mb": 1000, "followup": "wB97X-D4 def2-TZVP"}), encoding="utf-8")

    code, res, _ = _run(
        capsysbinary,
        [
            "input", str(xyz),
            "--task", "opt_freq",
            "--method", "B3LYP",
            "--basis", "def2-SVP",
            "--nprocs", "4",
            "--spec", str(spec_file),
            "--out", str(inp),
        ],
    )
    assert code == 0 and inp.is_file()
    assert "%pal nprocs 4 end" in inp.read_text(encoding="utf-8")
    assert len(res["data"]["files"]) == 2  # job.inp + job_sp.inp

    code, res, _ = _run(capsysbinary, ["check", str(inp)])
    assert code == 0 and res["data"]["valid"] is True and res["data"]["natoms"] == 3

    # Without --out returns text only
    code, res, _ = _run(capsysbinary, ["input", str(xyz), "--task", "sp", "--method", "HF", "--basis", "STO-3G"])
    assert code == 0 and "text" in res["data"] and "! HF STO-3G" in res["data"]["text"]

    # Bad spec field
    bad_spec = tmp_path / "bad.json"
    bad_spec.write_text(json.dumps({"not_a_field": 123}), encoding="utf-8")
    code, res, _ = _run(capsysbinary, ["input", str(xyz), "--spec", str(bad_spec)])
    assert code == 1 and res["error"]["code"] == "bad_spec"

    # Scan, constraint and NEB product auxiliary file
    scan_inp = tmp_path / "scan.inp"
    code, res, _ = _run(
        capsysbinary,
        ["input", str(xyz), "--task", "scan", "--scan", "0,1:0.9:1.2:4", "--constraint", "1,0,2", "--out", str(scan_inp)],
    )
    assert code == 0 and scan_inp.is_file()
    stext = scan_inp.read_text(encoding="utf-8")
    assert "B 0 1" in stext and "A 1 0 2 C" in stext

    neb_inp = tmp_path / "neb.inp"
    code, res, _ = _run(
        capsysbinary,
        ["input", str(xyz), "--task", "neb_ts", "--neb-product", str(xyz), "--out", str(neb_inp)],
    )
    assert code == 0 and any(p.endswith("neb_product.xyz") for p in res["data"]["files"])

    # Invalid charge/multiplicity writes nothing
    bad_inp = tmp_path / "bad.inp"
    code, res, _ = _run(capsysbinary, ["input", str(xyz), "--charge", "0", "--multiplicity", "2", "--out", str(bad_inp)])
    assert code == 1 and res["error"]["code"] == "invalid_input" and not bad_inp.exists()
    assert any(i["level"] == "error" for i in res["error"]["issues"])

    # Checking invalid file still returns ok: true with valid: false
    broken = tmp_path / "broken.inp"
    broken.write_text("! HF\n%scf\n  MaxIter 50\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n", encoding="utf-8")
    code, res, _ = _run(capsysbinary, ["check", str(broken)])
    assert code == 0 and res["ok"] is True and res["data"]["valid"] is False


def test_input_names_and_values_that_cannot_work(capsysbinary, tmp_path):
    xyz = str(ORCA6 / "h2o_optfreq.xyz")
    for name, code in (("a b.inp", "unsafe_name"), ("job.txt", "unsupported_format")):
        rc, res, _ = _run(capsysbinary, ["input", xyz, "--out", str(tmp_path / name)])
        assert rc == 1 and res["error"]["code"] == code
    spec = tmp_path / "s.json"
    for value in ({"nprocs": "four"}, {"triplets": "yes"}, {"scans": [{"atoms": [0, 1]}]}, {"title": 3}):
        spec.write_text(json.dumps(value), encoding="utf-8")
        rc, res, _ = _run(capsysbinary, ["input", xyz, "--spec", str(spec)])
        assert rc == 1 and res["error"]["code"] == "bad_spec", value
    rc, res, _ = _run(capsysbinary, ["input", xyz, "--solvent", "water"])        # would be ignored without a model
    assert rc == 2 and res["error"]["code"] == "usage"
    rc, res, _ = _run(capsysbinary, ["input", xyz, "--task", "neb_ts"])
    assert rc == 1 and "--neb-product" in res["error"]["issues"][0]["message"]
    assert [p.name for p in tmp_path.glob("*.inp")] == []


def test_molden_has_no_charge(capsysbinary):
    molden = str(FORMATS / "h2o.molden")
    _, res, _ = _run(capsysbinary, ["info", molden])
    assert res["data"]["charge"] is None and res["data"]["multiplicity"] is None
    _, res, _ = _run(capsysbinary, ["input", molden, "--task", "sp"])
    assert res["data"]["charge"] == 0 and any("Charge" in n for n in res["notes"])


def test_frontier_orbitals_of_an_open_shell_match_the_gap(capsysbinary):
    seen = 0
    for path in sorted(DATA.rglob("*.out")):
        doc = load_file(path)
        orb = doc.result.orbitals if doc.result is not None else None
        if orb is None or orb.restricted or orb.gap_ev() is None:
            continue
        _, res, _ = _run(capsysbinary, ["info", str(path)])
        d = res["data"]
        assert d["lumo_energy_ev"] - d["homo_energy_ev"] == pytest.approx(d["gap_ev"], abs=1e-6), path.name
        assert {d["homo_spin"], d["lumo_spin"]} <= {"alpha", "beta"}
        seen += 1
        if seen == 3:
            break
    assert seen


def test_negative_view_and_missing_picture_source(capsysbinary, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setitem(sys.modules, "orcanvas.cli_image", types.SimpleNamespace(
        ImageError=RuntimeError, render=lambda *a, **kw: calls.append(kw) or {}))
    monkeypatch.setattr("orcanvas.cli_image", sys.modules["orcanvas.cli_image"], raising=False)
    xyz = str(ORCA6 / "h2o_optfreq.xyz")
    rc, _, _ = _run(capsysbinary, ["image", xyz, str(tmp_path / "a.png"), "--view=-x", "--lang", "zh"])
    assert rc == 0 and calls[0]["view"] == "-x" and calls[0]["lang"] == "zh_CN"
    rc, res, _ = _run(capsysbinary, ["image", str(tmp_path / "no.out"), str(tmp_path / "b.png")])
    assert rc == 1 and res["error"]["code"] == "file_not_found" and len(calls) == 1


def test_style_and_label_choices_are_those_of_the_viewer(capsysbinary):
    from orcanvas.gui.viewer3d import DISPLAY_STYLES, LABEL_MODES

    _, res, _ = _run(capsysbinary, ["commands"])
    args = {a["dest"]: a for c in res["data"]["commands"] if c["name"] == "image" for a in c["arguments"]}
    assert args["style"]["choices"] == list(DISPLAY_STYLES) and args["labels"]["choices"] == list(LABEL_MODES)


# --------------------------------------------------------------------------- orca, run, status


def test_orca_command(capsysbinary, _isolated_config, tmp_path):
    code, res, _ = _run(capsysbinary, ["orca"])
    assert code == 0 and res["data"]["installs"] == []

    fake = _py_orca(tmp_path, "print('Program Version 6.1.1')")
    inst = OrcaInstall(name="Fake ORCA", tool=fake, version="6.1.1")
    _write_settings(_isolated_config, [inst])
    code, res, _ = _run(capsysbinary, ["orca"])
    assert code == 0 and len(res["data"]["installs"]) == 1
    assert res["data"]["installs"][0]["default"] is True and res["data"]["installs"][0]["name"] == "Fake ORCA"


def test_run_success_failure_overwrite_timeout_followup(capsysbinary, _isolated_config, tmp_path):
    sample_out = (ORCA6 / "h2o_optfreq.out").read_text(encoding="utf-8")
    ok_body = f"print({sample_out!r})"
    fake_ok = _py_orca(tmp_path, ok_body, name="ok_orca.py", normal=False)
    inst_ok = OrcaInstall(name="OK", tool=fake_ok, version="6.1.1")

    fake_fail = _py_orca(tmp_path, "print('something went wrong')", name="fail_orca.py", normal=False)
    inst_fail = OrcaInstall(name="FAIL", tool=fake_fail, version="6.1.1")

    fake_slow = _py_orca(tmp_path, "time.sleep(10)", name="slow_orca.py", normal=True)
    inst_slow = OrcaInstall(name="SLOW", tool=fake_slow, version="6.1.1")

    _write_settings(_isolated_config, [inst_ok, inst_fail, inst_slow], default_id=inst_ok.id)

    inp = tmp_path / "calc.inp"
    inp.write_text("! HF STO-3G\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n", encoding="utf-8")

    # Normal run
    code, res, _ = _run(capsysbinary, ["run", str(inp)])
    assert code == 0 and res["ok"] is True and res["data"]["terminated_normally"] is True
    assert res["data"]["elapsed_s"] >= 0

    # Existing output refused without --overwrite; backed up with --overwrite
    code, res, _ = _run(capsysbinary, ["run", str(inp)])
    assert code == 1 and res["error"]["code"] == "output_exists"
    code, res, _ = _run(capsysbinary, ["run", str(inp), "--overwrite"])
    assert code == 0 and any("Backed up" in n for n in res["notes"])

    # Failure run returns calculation_failed with error.data.tail
    code, res, _ = _run(capsysbinary, ["run", str(inp), "--orca", "FAIL", "--overwrite"])
    assert code == 1 and res["error"]["code"] == "calculation_failed"
    assert "something went wrong" in "\n".join(res["error"]["data"]["tail"])

    # Timeout cancels job
    code, res, _ = _run(capsysbinary, ["run", str(inp), "--orca", "SLOW", "--overwrite", "--timeout", "0.2"])
    assert code == 1 and res["error"]["code"] == "timeout"

    # Follow-up input executes when opt converges, skipped with --no-followup
    from orcanvas.inputgen.builder import JobSpec, auxiliary_files, build_input

    mol = load_file(ORCA6 / "h2o_optfreq.xyz").molecule
    spec = JobSpec(task="opt", method="B3LYP", basis="def2-SVP", followup="wB97X-D4 def2-TZVP")
    fu_inp = tmp_path / "chain.inp"
    fu_inp.write_text(build_input(spec, mol, stem="chain"), encoding="utf-8")
    for fname, ftext in auxiliary_files(spec, "chain", mol).items():
        (tmp_path / fname).write_text(ftext, encoding="utf-8")
    code, res, _ = _run(capsysbinary, ["run", str(fu_inp), "--orca", "OK"])
    assert code == 0 and "followup" in res["data"]
    assert (tmp_path / "chain_sp.out").is_file()
    code, res, _ = _run(capsysbinary, ["run", str(fu_inp), "--orca", "OK", "--overwrite", "--no-followup"])
    assert code == 0 and "followup" not in res["data"]


def test_run_uses_jobs_start_job(capsysbinary, _isolated_config, tmp_path, monkeypatch):
    inst = OrcaInstall(name="Mock", tool=ToolConfig(mode="native", path=sys.executable), version="6.1.1")
    _write_settings(_isolated_config, [inst])
    inp = tmp_path / "m.inp"
    inp.write_text("! HF STO-3G\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n", encoding="utf-8")
    out = tmp_path / "m.out"
    shutil.copy2(ORCA6 / "h2o_optfreq.out", out)
    called = {}

    class _FakeJob:
        inp_path = inp
        out_path = out
        elapsed_s = 0.01

        def poll(self):
            return "finished"

        def cancel(self):
            pass

    def _fake_start(path, cfg, **kw):
        called["path"] = Path(path)
        return _FakeJob()

    monkeypatch.setattr(jobs_mod, "start_job", _fake_start)
    code, res, _ = _run(capsysbinary, ["run", str(inp), "--overwrite"])
    assert code == 0 and called["path"] == inp.resolve()


def test_status_finished_and_running(capsysbinary, tmp_path):
    code, res, _ = _run(capsysbinary, ["status", str(ORCA6 / "h2o_optfreq.out"), "--lines", "5"])
    assert code == 0
    assert res["data"]["finished"] is True and res["data"]["terminated_normally"] is True
    assert res["data"]["last_energy_eh"] == pytest.approx(-76.321842966722, abs=1e-10)
    assert len(res["data"]["tail"]) == 5

    running = tmp_path / "partial.out"
    running.write_text("Program Version 6.1.1\nFINAL SINGLE POINT ENERGY       -1.123456\n", encoding="utf-8")
    code, res, _ = _run(capsysbinary, ["status", str(running)])
    assert code == 0 and res["data"]["finished"] is False and res["data"]["terminated_normally"] is None


# --------------------------------------------------------------------------- methods & image


def test_methods_languages_and_unsupported(capsysbinary):
    h2o = ORCA6 / "h2o_optfreq.out"
    code, res, _ = _run(capsysbinary, ["methods", str(h2o), "--lang", "en"])
    assert code == 0 and "ORCA" in res["data"]["text"] and res["data"]["references"]

    code, res, _ = _run(capsysbinary, ["methods", str(h2o), "--lang", "zh"])
    assert code == 0 and "ORCA" in res["data"]["text"] and res["data"]["references"]

    code, res, _ = _run(capsysbinary, ["methods", str(h2o), "--lang", "both"])
    assert code == 0 and "en" in res["data"] and "zh" in res["data"]

    code, res, _ = _run(capsysbinary, ["methods", str(ORCA6 / "h2o_optfreq.xyz"), "--lang", "en"])
    assert code == 1 and res["error"]["code"] == "unsupported_file"


def test_image_delegates_to_cli_image(capsysbinary, tmp_path, monkeypatch):
    seen = {}

    class _ImgErr(RuntimeError):
        def __init__(self, code, message):
            super().__init__(message)
            self.code = code

    def _fake_render(file, out, **kw):
        seen["file"] = file
        seen["out"] = out
        seen.update(kw)
        return {"files": [out], "ok_mock": True}

    fake_mod = types.ModuleType("orcanvas.cli_image")
    fake_mod.ImageError = _ImgErr
    fake_mod.render = _fake_render
    monkeypatch.setitem(sys.modules, "orcanvas.cli_image", fake_mod)
    monkeypatch.setattr("orcanvas.cli_image", fake_mod, raising=False)

    out = tmp_path / "pic.png"
    code, res, _ = _run(
        capsysbinary,
        ["image", str(ORCA6 / "h2o_optfreq.xyz"), str(out), "--size", "800x600", "--view", "z", "--background", "transparent"],
    )
    assert code == 0 and res["data"]["ok_mock"] is True
    assert seen["size"] == (800, 600) and seen["view"] == "z" and seen["background"] == "transparent"

    def _fail_render(*_a, **_kw):
        raise _ImgErr("render_failed", "boom")

    fake_mod.render = _fail_render
    code, res, _ = _run(capsysbinary, ["image", str(ORCA6 / "h2o_optfreq.xyz"), str(out), "--force"])
    assert code == 1 and res["error"]["code"] == "render_failed"

    code, res, _ = _run(capsysbinary, ["image", str(ORCA6 / "h2o_optfreq.xyz"), str(out), "--size", "bad"])
    assert code == 2 and res["error"]["code"] == "usage"


# --------------------------------------------------------------------------- error paths & subprocess


def test_common_error_paths(capsysbinary, tmp_path):
    code, res, _ = _run(capsysbinary, ["info", str(tmp_path / "nope.out")])
    assert code == 1 and res["error"]["code"] == "file_not_found"

    unknown = tmp_path / "data.bin"
    unknown.write_bytes(b"\x00\x01\x02")
    code, res, _ = _run(capsysbinary, ["info", str(unknown)])
    assert code == 1 and res["error"]["code"] == "unsupported_file"

    code, res, _ = _run(capsysbinary, ["info"])
    assert code == 2 and res["error"]["code"] == "usage" and res["command"] == "info"

    code, res, _ = _run(capsysbinary, [])
    assert code == 2 and res["error"]["code"] == "usage"


def test_subprocess_no_qt_vtk_and_unicode_utf8(tmp_path):
    non_ascii = tmp_path / "水分子_h2o.out"
    shutil.copy2(ORCA6 / "h2o_optfreq.out", non_ascii)
    probe = (
        "import json, sys; from orcanvas import cli; "
        f"rc = cli.main(['info', {str(non_ascii)!r}]); "
        "assert 'PySide6' not in sys.modules, 'PySide6 imported'; "
        "assert 'vtk' not in sys.modules, 'vtk imported'; "
        "assert 'pyvista' not in sys.modules, 'pyvista imported'; "
        "sys.exit(rc)"
    )
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, check=False)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
    payload = json.loads(proc.stdout.decode("utf-8"))
    assert payload["ok"] is True
    assert "水分子_h2o.out" in payload["data"]["file"]
