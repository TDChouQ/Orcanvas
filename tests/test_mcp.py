"""Tests for ``orcanvas.mcp_server`` and ``orcanvas-cli mcp``."""

from __future__ import annotations

import base64
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from orcanvas import __version__, cli, mcp_server
from orcanvas.runtime.orca_installs import OrcaInstall
from orcanvas.runtime.settings import Settings
from orcanvas.runtime.tools import ToolConfig

DATA = Path(__file__).parent / "data"
ORCA6 = DATA / "orca611"


@pytest.fixture(autouse=True)
def _isolated_config(tmp_path, monkeypatch):
    cfg = tmp_path / "orcanvas_cfg"
    cfg.mkdir(exist_ok=True)
    monkeypatch.setenv("ORCANVAS_CONFIG_DIR", str(cfg))
    return cfg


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


def _start_server(env: dict[str, str] | None = None) -> subprocess.Popen[bytes]:
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen(
        [sys.executable, "-m", "orcanvas.cli", "mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        **kwargs,
    )


def _send(proc: subprocess.Popen[bytes], payload: Any) -> None:
    assert proc.stdin is not None
    raw = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
    proc.stdin.write(raw)
    proc.stdin.flush()


def _recv(proc: subprocess.Popen[bytes]) -> Any:
    assert proc.stdout is not None
    line = proc.stdout.readline()
    if not line:
        err = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        raise AssertionError(f"Server closed stdout early. stderr={err}")
    assert line.endswith(b"\n") and not line.endswith(b"\r\n"), f"Expected LF-only JSON line, got {line!r}"
    return json.loads(line.decode("utf-8"))


def _stop_server(proc: subprocess.Popen[bytes]) -> tuple[int, bytes]:
    if proc.stdin and not proc.stdin.closed:
        proc.stdin.close()
    rc = proc.wait(timeout=8)
    err = proc.stderr.read() if proc.stderr else b""
    return rc, err


def _cli_command_names() -> set[str]:
    _parser, registry = cli._build_parser()
    return set(registry)


# --------------------------------------------------------------------------- subprocess protocol tests


def test_mcp_subprocess_initialize_ping_and_clean_exit(tmp_path):
    proc = _start_server()
    try:
        # Known protocol version is echoed back.
        _send(proc, {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test"}},
        })
        r1 = _recv(proc)
        assert r1["id"] == 1
        res = r1["result"]
        assert res["protocolVersion"] == "2025-03-26"
        assert res["capabilities"] == {"tools": {}}
        assert res["serverInfo"] == {"name": "orcanvas", "version": __version__}
        assert "0-based" in res["instructions"]
        assert "info" in res["instructions"]
        assert "terminated_normally" in res["instructions"]

        # Unknown protocol version falls back to newest supported.
        _send(proc, {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "initialize",
            "params": {"protocolVersion": "1999-01-01"},
        })
        r2 = _recv(proc)
        assert r2["result"]["protocolVersion"] == mcp_server.SUPPORTED_PROTOCOL_VERSIONS[-1]

        # Notification produces no answer.
        _send(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        _send(proc, {"jsonrpc": "2.0", "method": "notifications/unknown_thing"})

        # Ping answered immediately.
        _send(proc, {"jsonrpc": "2.0", "id": "p1", "method": "ping"})
        rp = _recv(proc)
        assert rp == {"jsonrpc": "2.0", "id": "p1", "result": {}}

        # Unknown method with id -> -32601.
        _send(proc, {"jsonrpc": "2.0", "id": 3, "method": "no/such_method"})
        r3 = _recv(proc)
        assert r3["error"]["code"] == -32601

        rc, _err = _stop_server(proc)
        assert rc == 0
    finally:
        if proc.poll() is None:
            proc.kill()


def test_mcp_subprocess_tools_list_matches_cli():
    proc = _start_server()
    try:
        _send(proc, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        resp = _recv(proc)
        tools = resp["result"]["tools"]
        names = {t["name"] for t in tools}
        expected = (_cli_command_names() - {"commands", "mcp"}) | {"jobs", "stop_job"}
        assert names == expected

        by_name = {t["name"]: t for t in tools}
        for name, tool in by_name.items():
            schema = tool["inputSchema"]
            assert schema["type"] == "object"
            assert schema["additionalProperties"] is False
            props = schema["properties"]
            assert "pretty" not in props
            assert "stop_file" not in props
            for req in schema.get("required", []):
                assert req in props
            for pname, pspec in props.items():
                assert "type" in pspec, f"{name}.{pname} missing type"
                assert "%%" not in pspec.get("description", "")
                if pname in mcp_server._PATH_ARGS:
                    assert "absolute path" in pspec.get("description", "").lower(), f"{name}.{pname}"
            ann = tool["annotations"]
            assert ann["title"]
            assert ann["openWorldHint"] is False
            if name in ("info", "data", "thermo", "check", "orca", "status", "methods", "jobs"):
                assert ann["readOnlyHint"] is True
                assert ann["destructiveHint"] is False
            elif name in ("run", "stop_job"):
                assert ann["readOnlyHint"] is False
                assert ann["destructiveHint"] is True
            else:
                assert ann["readOnlyHint"] is False
                assert ann["destructiveHint"] is False

        assert "out" not in by_name["image"]["inputSchema"].get("required", [])
        assert "stop_file" not in by_name["run"]["inputSchema"]["properties"]

        rc, _err = _stop_server(proc)
        assert rc == 0
    finally:
        if proc.poll() is None:
            proc.kill()


def test_mcp_subprocess_info_errors_broken_json_batch_and_unicode(tmp_path):
    non_ascii = tmp_path / "水分子_h2o.out"
    shutil.copy2(ORCA6 / "h2o_optfreq.out", non_ascii)
    missing = tmp_path / "missing_file.out"

    proc = _start_server()
    try:
        # Broken JSON -> -32700, server stays alive.
        assert proc.stdin is not None
        proc.stdin.write(b"{broken json\n")
        proc.stdin.flush()
        r_bad = _recv(proc)
        assert r_bad["error"]["code"] == -32700 and r_bad["id"] is None

        # Invalid request -> -32600.
        _send(proc, {"jsonrpc": "1.0", "id": 10, "method": "ping"})
        r_inv = _recv(proc)
        assert r_inv["error"]["code"] == -32600 and r_inv["id"] == 10

        # Empty batch -> -32600.
        _send(proc, [])
        r_eb = _recv(proc)
        assert r_eb["error"]["code"] == -32600

        # Wrong argument -> -32602 naming the argument.
        _send(proc, {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {"name": "info", "arguments": {"file": str(non_ascii), "bogus_opt": 1}},
        })
        r_arg = _recv(proc)
        assert r_arg["error"]["code"] == -32602
        assert "bogus_opt" in r_arg["error"]["message"]

        # Unknown tool -> -32602.
        _send(proc, {
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {"name": "does_not_exist", "arguments": {}},
        })
        r_unk = _recv(proc)
        assert r_unk["error"]["code"] == -32602

        # Missing file -> normal tool result with isError: True.
        _send(proc, {
            "jsonrpc": "2.0",
            "id": 13,
            "method": "tools/call",
            "params": {"name": "info", "arguments": {"file": str(missing)}},
        })
        r_miss = _recv(proc)
        assert r_miss["result"]["isError"] is True
        miss_payload = json.loads(r_miss["result"]["content"][0]["text"])
        assert miss_payload["ok"] is False
        assert miss_payload["error"]["code"] == "file_not_found"

        # Non-ASCII path -> succeeds with exact JSON.
        _send(proc, {
            "jsonrpc": "2.0",
            "id": 14,
            "method": "tools/call",
            "params": {"name": "info", "arguments": {"file": str(non_ascii)}},
        })
        r_info = _recv(proc)
        assert r_info["result"]["isError"] is False
        info_payload = json.loads(r_info["result"]["content"][0]["text"])
        assert info_payload["ok"] is True
        assert info_payload["data"]["formula"] == "H2O"
        assert "水分子_h2o.out" in info_payload["data"]["file"]

        # JSON-RPC batch array (2025-03-26).
        _send(proc, [
            {"jsonrpc": "2.0", "id": 20, "method": "ping"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 21, "method": "ping"},
        ])
        r_batch = _recv(proc)
        assert isinstance(r_batch, list) and len(r_batch) == 2
        assert {item["id"] for item in r_batch} == {20, 21}

        rc, _err = _stop_server(proc)
        assert rc == 0
    finally:
        if proc.poll() is None:
            proc.kill()


def test_mcp_subprocess_stdout_only_json_lines(tmp_path):
    raw_in = (
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) + "\n"
    ).encode("utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "orcanvas.cli", "mcp"],
        input=raw_in,
        capture_output=True,
        timeout=10,
        check=False,
    )
    assert proc.returncode == 0
    assert b"\r\n" not in proc.stdout
    lines = [ln for ln in proc.stdout.decode("utf-8").split("\n") if ln]
    assert len(lines) == 2
    for ln in lines:
        obj = json.loads(ln)
        assert obj["jsonrpc"] == "2.0"


def test_commands_hides_suppressed_stop_file(capsysbinary):
    code = cli.main(["commands"])
    assert code == 0
    payload = json.loads(capsysbinary.readouterr().out.decode("utf-8"))
    run_cmd = next(c for c in payload["data"]["commands"] if c["name"] == "run")
    dests = {a["dest"] for a in run_cmd["arguments"]}
    assert "stop_file" not in dests


# --------------------------------------------------------------------------- in-process unit tests


def test_schema_round_trips_every_cli_command():
    parser, registry = cli._build_parser()
    tools = mcp_server.build_tool_specs()
    assert set(tools) == (set(registry) - {"commands", "mcp"}) | {"jobs", "stop_job"}

    for name, tool in tools.items():
        if name in ("jobs", "stop_job"):
            continue
        # Fill every property (optional and required) to verify the full schema round-trips.
        sample: dict[str, Any] = {}
        for spec in tool.args:
            ps = tool.input_schema["properties"][spec.name]
            if spec.kind == "array":
                item_schema = ps["items"]
                val = item_schema["enum"][0] if "enum" in item_schema else "x"
                sample[spec.name] = [val]
            elif "enum" in ps:
                sample[spec.name] = ps["enum"][0]
            elif spec.kind == "integer":
                sample[spec.name] = 1
            elif spec.kind == "number":
                sample[spec.name] = 1.5
            elif spec.kind == "boolean":
                sample[spec.name] = True
            else:
                sample[spec.name] = "x"
        cleaned = mcp_server.validate_arguments(tool, sample)
        argv = [name, *mcp_server.build_argv(tool, cleaned)]
        ns = parser.parse_args(argv)
        assert ns.command == name

        # Also verify the minimal required set round-trips (image.out is filled by the server).
        minimal = {k: v for k, v in sample.items() if k in tool.input_schema.get("required", [])}
        if name == "image":
            minimal["out"] = "x.png"
        cleaned_min = mcp_server.validate_arguments(tool, minimal)
        ns_min = parser.parse_args([name, *mcp_server.build_argv(tool, cleaned_min)])
        assert ns_min.command == name


def test_build_argv_and_validation_edge_cases():
    tools = mcp_server.build_tool_specs()

    # Negative value, boolean flag, optional positionals.
    restart = tools["restart"]
    cleaned = mcp_server.validate_arguments(restart, {
        "file": "a.out",
        "out": "b.inp",
        "displace": True,
        "amplitude": -0.2,
        "mode": 6.0,  # integral float accepted for integer
    })
    assert cleaned["mode"] == 6 and isinstance(cleaned["mode"], int)
    argv = mcp_server.build_argv(restart, cleaned)
    assert argv == ["--displace", "--mode=6", "--amplitude=-0.2", "--", "a.out", "b.inp"]

    # Repeated options and positionals.
    data = tools["data"]
    cleaned_d = mcp_server.validate_arguments(data, {
        "file": "h2o.out",
        "sections": ["structure", "energies"],
        "measure": ["0,1", "1,0,2"],
        "min_e2": 5,  # int accepted for number
    })
    assert mcp_server.build_argv(data, cleaned_d) == [
        "--min-e2=5", "--measure=0,1", "--measure=1,0,2", "--", "h2o.out", "structure", "energies",
    ]

    # Optional positional omitted for convert, image, input, restart.
    assert mcp_server.build_argv(tools["convert"], {"smiles": "CCO", "out": "-o.xyz"}) == [
        "--smiles=CCO", "--", "-o.xyz",
    ]
    assert mcp_server.build_argv(tools["image"], {"smiles": "CCO", "out": "p.png", "view": "-x"}) == [
        "--smiles=CCO", "--view=-x", "--", "p.png",
    ]
    assert mcp_server.build_argv(tools["input"], {"smiles": "CCO"}) == ["--smiles=CCO"]
    assert mcp_server.build_argv(tools["restart"], {"file": "a.out"}) == ["--", "a.out"]

    # --no-qrrho-entropy defaults to False and emits the flag when True.
    thermo = tools["thermo"]
    assert thermo.input_schema["properties"]["no_qrrho_entropy"]["default"] is False
    assert mcp_server.build_argv(thermo, {"files": ["a.out"], "no_qrrho_entropy": True}) == [
        "--no-qrrho-entropy", "--", "a.out",
    ]

    # Validation errors name the offending argument.
    for bad_args, expected_word in [
        ({"file": "a.out", "mode": 1.5}, "mode"),
        ({"file": "a.out", "task": "invalid_task"}, "task"),
        ({"file": "a.out", "unknown_x": True}, "unknown_x"),
        ({}, "file"),
        ({"file": "a.out", "displace": "yes"}, "displace"),
    ]:
        with pytest.raises(mcp_server._JsonRpcError) as exc_info:
            mcp_server.validate_arguments(restart, bad_args)
        assert exc_info.value.code == -32602
        assert expected_word in exc_info.value.message


def test_image_resize_preserves_alpha_and_temp_out_removed(tmp_path, monkeypatch):
    # Create a large RGBA PNG with transparent background.
    large_png = tmp_path / "big.png"
    img = Image.new("RGBA", (2400, 1200), (0, 0, 0, 0))
    for x in range(100, 500):
        img.putpixel((x, 600), (255, 0, 0, 255))
    img.save(large_png, format="PNG")

    item = mcp_server._encode_image_png(large_png, max_side=1200)
    assert item["type"] == "image" and item["mimeType"] == "image/png"
    decoded = Image.open(io.BytesIO(base64.b64decode(item["data"])))
    assert decoded.size == (1200, 600)
    assert decoded.mode == "RGBA"
    assert decoded.getpixel((0, 0))[3] == 0

    # At most 2 images are attached when data.files lists more.
    p2 = tmp_path / "p2.png"
    p3 = tmp_path / "p3.png"
    img.resize((100, 50)).save(p2)
    img.resize((100, 50)).save(p3)
    items = mcp_server._collect_inline_images({"ok": True, "data": {"files": [str(large_png), str(p2), str(p3)]}})
    assert len(items) == 2

    # image tool without out writes to a temp file, returns image content, deletes file, omits path from text.
    seen: dict[str, Any] = {}

    class _FakeProc:
        returncode = 0

        def __init__(self, cmd, **_kw):
            idx = cmd.index("--")
            out_path = Path(cmd[idx + 2])
            seen["out_path"] = out_path
            shutil.copy2(large_png, out_path)
            payload = {
                "ok": True,
                "command": "image",
                "data": {"files": [str(out_path.absolute())], "natoms": 3},
                "notes": [],
            }
            self._stdout = json.dumps(payload).encode("utf-8")

        def communicate(self):
            return self._stdout, b""

        def poll(self):
            return 0

    monkeypatch.setattr(mcp_server.subprocess, "Popen", _FakeProc)
    server = mcp_server.McpServer()
    result = server.call_tool("image", {"file": str(ORCA6 / "h2o_optfreq.xyz")})
    assert result is not None and result["isError"] is False
    assert len(result["content"]) == 2
    text_obj = json.loads(result["content"][0]["text"])
    assert "files" not in text_obj["data"]
    assert str(seen["out_path"]) not in result["content"][0]["text"]
    assert result["content"][1]["type"] == "image"
    assert not seen["out_path"].exists()


def test_child_crash_without_json_reports_stderr(monkeypatch):
    class _CrashProc:
        returncode = 139

        def __init__(self, *_a, **_kw):
            pass

        def communicate(self):
            return b"", b"line1\nVTK fatal segfault\n"

        def poll(self):
            return 139

    monkeypatch.setattr(mcp_server.subprocess, "Popen", _CrashProc)
    server = mcp_server.McpServer()
    result = server.call_tool("info", {"file": "anything.out"})
    assert result is not None and result["isError"] is True
    assert "VTK fatal segfault" in result["content"][0]["text"]


def test_run_returns_early_jobs_and_stop_job(_isolated_config, tmp_path, monkeypatch):
    fake_slow = _py_orca(tmp_path, "time.sleep(15)", name="slow_orca.py", normal=True)
    inst = OrcaInstall(name="SLOW", tool=fake_slow, version="6.1.1")
    _write_settings(_isolated_config, [inst])

    inp = tmp_path / "long_job.inp"
    inp.write_text("! HF STO-3G\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n", encoding="utf-8")

    monkeypatch.setattr(mcp_server, "RUN_WAIT_S", 0.4)
    monkeypatch.setattr(mcp_server, "STOP_WAIT_S", 10.0)

    server = mcp_server.McpServer()
    r_run = server.call_tool("run", {"file": str(inp)})
    assert r_run is not None and r_run["isError"] is False
    run_payload = json.loads(r_run["content"][0]["text"])
    assert run_payload["ok"] is True
    assert run_payload["data"]["state"] == "running"
    job_id = run_payload["data"]["job"]
    assert run_payload["data"]["output"] == str(inp.with_suffix(".out").absolute())
    assert any("status" in n for n in run_payload["notes"])

    r_jobs = server.call_tool("jobs", {})
    assert r_jobs is not None and r_jobs["isError"] is False
    jobs_list = json.loads(r_jobs["content"][0]["text"])["data"]["jobs"]
    assert len(jobs_list) == 1
    assert jobs_list[0]["id"] == job_id
    assert jobs_list[0]["state"] == "running"

    r_stop = server.call_tool("stop_job", {"job": job_id})
    assert r_stop is not None and r_stop["isError"] is False
    stop_payload = json.loads(r_stop["content"][0]["text"])
    assert stop_payload["ok"] is True
    assert stop_payload["data"]["state"] == "stopped"

    r_jobs2 = server.call_tool("jobs", {})
    jobs_list2 = json.loads(r_jobs2["content"][0]["text"])["data"]["jobs"]
    assert jobs_list2[0]["state"] == "stopped"
    assert jobs_list2[0]["result"] is not None

    # Unknown job id returns isError: True.
    r_bad = server.call_tool("stop_job", {"job": "no_such_id"})
    assert r_bad is not None and r_bad["isError"] is True


def test_settings_of_the_window_are_found_without_a_config_dir():
    """Qt names the settings folder after the program; the command line has to give the same names."""
    env = {k: v for k, v in os.environ.items() if k != "ORCANVAS_CONFIG_DIR"}
    out = subprocess.run([sys.executable, "-m", "orcanvas.cli", "orca"], env=env, capture_output=True, timeout=60)
    found = Path(json.loads(out.stdout)["data"]["settings_file"])
    assert found.parts[-3:] == ("Orcanvas", "Orcanvas", "settings.json")


def test_dialog_gives_a_command_that_starts_the_server(qtbot):
    from orcanvas.gui.dialogs.ai_connect import AiConnectDialog

    dlg = AiConnectDialog()
    qtbot.addWidget(dlg)
    entry = json.loads(dlg.texts[0].toPlainText())["mcpServers"]["orcanvas"]
    ask = b'{"jsonrpc": "2.0", "id": 1, "method": "ping"}\n'
    out = subprocess.run([entry["command"], *entry["args"]], input=ask, capture_output=True, timeout=60)
    assert json.loads(out.stdout) == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert entry["command"] in dlg.texts[1].toPlainText() and entry["command"] in dlg.texts[2].toPlainText()


def test_prefix_for_clients_with_one_list_of_tools():
    ask = [{"method": "initialize"}, {"method": "tools/list"},
           {"method": "tools/call", "params": {"name": "orcanvas_info", "arguments": {"file": str(ORCA6 / "h2o_optfreq.out")}}},
           {"method": "tools/call", "params": {"name": "info", "arguments": {}}}]
    lines = "".join(json.dumps({"jsonrpc": "2.0", "id": i, **a}) + "\n" for i, a in enumerate(ask))
    out = subprocess.run([sys.executable, "-m", "orcanvas.cli", "mcp", "--prefix", "orcanvas_"], input=lines.encode(),
                         capture_output=True, timeout=60)
    got = {a["id"]: a for a in map(json.loads, out.stdout.splitlines())}
    assert "`orcanvas_info`" in got[0]["result"]["instructions"]
    names = [t["name"] for t in got[1]["result"]["tools"]]
    assert "orcanvas_stop_job" in names and all(n.startswith("orcanvas_") for n in names)
    assert got[2]["result"]["isError"] is False
    assert "Unknown tool" in got[3]["error"]["message"]


@pytest.mark.skipif(sys.platform != "win32", reason="drive letters")
def test_paths_named_as_in_wsl_are_found():
    spec = mcp_server.build_tool_specs()["info"]
    real = (ORCA6 / "h2o_optfreq.out").absolute()
    for lead in ("", "/mnt"):
        wsl = f"{lead}/{real.drive[0].lower()}{real.as_posix()[2:]}"
        assert Path(mcp_server.validate_arguments(spec, {"file": wsl})["file"]) == real
    assert mcp_server.validate_arguments(spec, {"file": "relative/a.out"})["file"] == "relative/a.out"


def test_notifications_cancelled_stops_child_without_response(monkeypatch):
    terminated = threading.Event()
    started = threading.Event()

    class _SlowProc:
        returncode = None

        def __init__(self, *_a, **_kw):
            started.set()

        def communicate(self):
            terminated.wait(timeout=5)
            self.returncode = -15
            return b"", b""

        def poll(self):
            return self.returncode

        def terminate(self):
            terminated.set()

    monkeypatch.setattr(mcp_server.subprocess, "Popen", _SlowProc)
    server = mcp_server.McpServer()
    out_buf = io.BytesIO()
    in_r, in_w = __import__("os").pipe()
    in_reader = open(in_r, "rb", buffering=0)
    in_writer = open(in_w, "wb", buffering=0)

    def _writer_thread():
        in_writer.write((json.dumps({
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {"name": "info", "arguments": {"file": "slow.out"}},
        }) + "\n").encode("utf-8"))
        in_writer.flush()
        assert started.wait(timeout=3)
        in_writer.write((json.dumps({
            "jsonrpc": "2.0",
            "id": 100,
            "method": "ping",
        }) + "\n").encode("utf-8"))
        in_writer.write((json.dumps({
            "jsonrpc": "2.0",
            "method": "notifications/cancelled",
            "params": {"requestId": 99},
        }) + "\n").encode("utf-8"))
        in_writer.flush()
        assert terminated.wait(timeout=3)
        in_writer.close()

    wt = threading.Thread(target=_writer_thread, daemon=True)
    wt.start()
    try:
        rc = server.serve(in_stream=in_reader, out_stream=out_buf)
        assert rc == 0
    finally:
        in_reader.close()
        wt.join(timeout=3)

    lines = [json.loads(ln) for ln in out_buf.getvalue().decode("utf-8").splitlines() if ln]
    assert lines == [{"jsonrpc": "2.0", "id": 100, "result": {}}]
