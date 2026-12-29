"""Model Context Protocol (MCP) server for Orcanvas on stdio.

Uses only the Python standard library for the protocol (Pillow is used when resizing
images returned inline).  Each tool call executes ``orcanvas-cli`` in a child process
so a crash inside VTK or another native library cannot stop the server.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import logging
import math
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, Sequence

from orcanvas import __version__
from orcanvas.cli import _build_parser

log = logging.getLogger("orcanvas.mcp")

#: MCP protocol versions accepted by this server, oldest to newest.
SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = (
    "2024-11-05",
    "2025-03-26",
    "2025-06-18",
    "2025-11-25",
)

#: Short instructions sent in ``initialize``.
SERVER_INSTRUCTIONS = (
    "Orcanvas reads, analyses, converts, builds inputs for and runs ORCA calculations.\n"
    "- Atom indices are 0-based everywhere (input and output).\n"
    "- Value keys carry their units: _eh, _ev, _cm1, _angstrom, _deg, _debye, _km_mol, "
    "_nm, _ppm, _hz, _fs, _s, _k, _atm.\n"
    "- Start with `info` on a file before extracting sections with `data`.\n"
    "- One output file can hold several calculations ($new_job, %compound); `info` lists "
    "them in steps and step is 1-based.\n"
    "- ok: true means the file was read, not that the calculation converged or succeeded. "
    "Always check terminated_normally, errors, opt_status and n_imaginary.\n"
    "- Ask the user before starting a calculation with `run`."
)

#: Tools excluded from MCP generation.
_EXCLUDED_COMMANDS = frozenset({"commands", "mcp"})

#: Where a tool does not do the same as the command.
_DESCRIPTIONS = {
    "run": "Start the calculation of an ORCA input file. A short one is answered with its results; after 20 s the "
           "answer is a job id and the calculation goes on by itself.",
}

#: Read-only tools (matching MCP annotations).
READ_ONLY_TOOLS = frozenset({"info", "data", "thermo", "check", "orca", "status", "methods", "jobs"})

#: Destructive tools (matching MCP annotations).
DESTRUCTIVE_TOOLS = frozenset({"run", "stop_job"})

#: Arguments that hold file or folder paths.
_PATH_ARGS = frozenset({
    "file",
    "files",
    "out",
    "csv",
    "relocate",
    "save",
    "diagram",
    "si",
    "neb_product",
    "spec",
})

#: Image extensions returned inline when listed in ``data.files``.
_IMAGE_EXTS = frozenset({".png", ".tif", ".tiff"})

#: Maximum number of inline images attached to a single tool answer.
MAX_INLINE_IMAGES = 2

#: Maximum length of the longer image side in pixels.
MAX_IMAGE_SIDE = 1200

#: Seconds ``run`` waits for the child process before returning ``state: running``.
RUN_WAIT_S = 20.0

#: Seconds ``stop_job`` waits for the child process after writing the stop file.
STOP_WAIT_S = 15.0

#: Number of stderr tail lines returned when a child dies without JSON.
_STDERR_TAIL_LINES = 20


# --------------------------------------------------------------------------- errors


class _JsonRpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


# --------------------------------------------------------------------------- schema generation


@dataclass(frozen=True)
class _ArgSpec:
    name: str
    dest: str
    positional: bool
    flag: str | None
    kind: str  # "string" | "integer" | "number" | "boolean" | "array"
    required: bool
    is_flag_action: bool
    nargs: Any
    schema: dict[str, Any]


@dataclass(frozen=True)
class _ToolSpec:
    name: str
    title: str
    description: str
    args: tuple[_ArgSpec, ...]
    input_schema: dict[str, Any]
    annotations: dict[str, Any]

    def mcp_dict(self, prefix: str = "") -> dict[str, Any]:
        return {
            "name": prefix + self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
            "annotations": dict(self.annotations),
        }


def _is_plain_default(value: Any) -> bool:
    if isinstance(value, (bool, int, str)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, (list, tuple)):
        return all(_is_plain_default(x) for x in value)
    return False


def _json_default(value: Any) -> Any:
    if isinstance(value, tuple):
        return [_json_default(x) for x in value]
    if isinstance(value, list):
        return [_json_default(x) for x in value]
    return value


def _arg_prop_name(act: argparse.Action) -> tuple[str, bool, str | None]:
    if act.option_strings:
        # Prefer the longest long flag (matches --opt-convergence, --no-qrrho-entropy, ...).
        long_flags = [f for f in act.option_strings if f.startswith("--")]
        flag = max(long_flags, key=len) if long_flags else act.option_strings[0]
        return flag.lstrip("-").replace("-", "_"), False, flag
    return act.dest, True, None


def _build_arg_spec(cmd_name: str, act: argparse.Action) -> _ArgSpec:
    prop_name, positional, flag = _arg_prop_name(act)
    is_store_flag = isinstance(act, (argparse._StoreTrueAction, argparse._StoreFalseAction))
    is_array = isinstance(act, argparse._AppendAction) or act.nargs == "+"
    help_text = (act.help or "").replace("%%", "%").strip()

    if prop_name in _PATH_ARGS and "absolute path" not in help_text.lower():
        sep = " " if help_text else ""
        help_text = f"{help_text}{sep}An absolute path is best."

    if cmd_name == "image" and prop_name == "out":
        extra = " Omit to return the picture inline as image content."
        if "inline" not in help_text.lower():
            help_text = f"{help_text}{extra}"

    schema: dict[str, Any] = {}
    if is_store_flag:
        kind = "boolean"
        schema["type"] = "boolean"
        schema["default"] = False
    elif is_array:
        kind = "array"
        item_type = "string"
        if act.type is int:
            item_type = "integer"
        elif act.type is float:
            item_type = "number"
        items: dict[str, Any] = {"type": item_type}
        if act.choices is not None:
            items["enum"] = list(act.choices)
        schema["type"] = "array"
        schema["items"] = items
        if act.nargs == "+":
            schema["minItems"] = 1
        if act.default is not argparse.SUPPRESS and act.default is not None and _is_plain_default(act.default):
            schema["default"] = _json_default(act.default)
    elif act.type is int:
        kind = "integer"
        schema["type"] = "integer"
    elif act.type is float:
        kind = "number"
        schema["type"] = "number"
    else:
        kind = "string"
        schema["type"] = "string"

    if not is_store_flag and not is_array:
        if act.choices is not None:
            schema["enum"] = list(act.choices)
        if act.default is not argparse.SUPPRESS and act.default is not None and _is_plain_default(act.default):
            schema["default"] = _json_default(act.default)

    if help_text:
        schema["description"] = help_text

    if positional:
        required = act.nargs not in ("?", "*")
    else:
        required = bool(act.required)
    if cmd_name == "image" and prop_name == "out":
        required = False

    return _ArgSpec(
        name=prop_name,
        dest=act.dest,
        positional=positional,
        flag=flag,
        kind=kind,
        required=required,
        is_flag_action=is_store_flag,
        nargs=act.nargs,
        schema=schema,
    )


def _annotations(name: str, title: str) -> dict[str, Any]:
    return {
        "title": title,
        "readOnlyHint": name in READ_ONLY_TOOLS,
        "destructiveHint": name in DESTRUCTIVE_TOOLS,
        "openWorldHint": False,
    }


def _make_title(name: str) -> str:
    titles = {
        "info": "File info",
        "data": "Extract data",
        "convert": "Convert structure",
        "thermo": "Thermochemistry",
        "energies": "Compare energies",
        "reaction": "Reaction project",
        "restart": "Restart input",
        "spectrum": "Spectrum",
        "cube": "Cube file",
        "input": "Build ORCA input",
        "check": "Check ORCA input",
        "orca": "List ORCA installations",
        "run": "Run ORCA",
        "status": "Job status",
        "methods": "Methods text",
        "image": "Render image",
        "jobs": "List jobs",
        "stop_job": "Stop job",
    }
    return titles.get(name, name.replace("_", " ").capitalize())


def build_tool_specs() -> dict[str, _ToolSpec]:
    """Generate MCP tool definitions from ``cli._build_parser()`` plus ``jobs`` and ``stop_job``."""
    _parser, registry = _build_parser()
    tools: dict[str, _ToolSpec] = {}
    for cmd_name, (help_text, subparser) in registry.items():
        if cmd_name in _EXCLUDED_COMMANDS:
            continue
        arg_specs: list[_ArgSpec] = []
        properties: dict[str, Any] = {}
        required: list[str] = []
        for act in subparser._actions:
            if isinstance(act, (argparse._HelpAction, argparse._VersionAction)):
                continue
            if act.help is argparse.SUPPRESS:
                continue
            if act.dest == "pretty" or "--pretty" in act.option_strings:
                continue
            spec = _build_arg_spec(cmd_name, act)
            arg_specs.append(spec)
            properties[spec.name] = spec.schema
            if spec.required:
                required.append(spec.name)
        input_schema: dict[str, Any] = {
            "type": "object",
            "properties": properties,
            "additionalProperties": False,
        }
        if required:
            input_schema["required"] = required
        tools[cmd_name] = _ToolSpec(
            name=cmd_name,
            title=_make_title(cmd_name),
            description=_DESCRIPTIONS.get(cmd_name, help_text.replace("%%", "%")),
            args=tuple(arg_specs),
            input_schema=input_schema,
            annotations=_annotations(cmd_name, _make_title(cmd_name)),
        )

    tools["jobs"] = _ToolSpec(
        name="jobs",
        title=_make_title("jobs"),
        description="List ORCA calculations started by this server with their state and results.",
        args=(),
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        annotations=_annotations("jobs", _make_title("jobs")),
    )
    tools["stop_job"] = _ToolSpec(
        name="stop_job",
        title=_make_title("stop_job"),
        description="Stop a running ORCA job started by this server cleanly.",
        args=(),
        input_schema={
            "type": "object",
            "properties": {
                "job": {
                    "type": "string",
                    "description": "Job id, as given when the calculation was started.",
                },
            },
            "required": ["job"],
            "additionalProperties": False,
        },
        annotations=_annotations("stop_job", _make_title("stop_job")),
    )
    return tools


# --------------------------------------------------------------------------- validation & argv


def _name_tools(text: str, prefix: str) -> str:
    """The tools a text names in backticks, with the prefix they have for the client."""
    return re.sub(r"`(\w+)`", rf"`{prefix}\1`", text) if prefix else text


def _native_path(value: str) -> str:
    """On Windows: ``/e/folder/file`` and ``/mnt/e/folder/file``, as an AI program in WSL, Git Bash or a virtual
    machine names them, are ``E:/folder/file``."""
    found = re.match(r"(?:/mnt)?/([A-Za-z])(/.*)?$", value) if sys.platform == "win32" else None
    if found and not Path(value).exists() and Path(f"{found[1]}:/").exists():
        return f"{found[1].upper()}:{found[2] or '/'}"
    return value


def _check_scalar_type(name: str, value: Any, expected: str) -> Any:
    if expected == "boolean":
        if not isinstance(value, bool):
            raise _JsonRpcError(-32602, f"Argument '{name}' must be a boolean.")
        return value
    if expected == "integer":
        if isinstance(value, bool):
            raise _JsonRpcError(-32602, f"Argument '{name}' must be an integer.")
        if isinstance(value, int):
            return value
        if isinstance(value, float) and math.isfinite(value) and value.is_integer():
            return int(value)
        raise _JsonRpcError(-32602, f"Argument '{name}' must be an integer.")
    if expected == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise _JsonRpcError(-32602, f"Argument '{name}' must be a number.")
        return value
    if expected == "string":
        if not isinstance(value, str):
            raise _JsonRpcError(-32602, f"Argument '{name}' must be a string.")
        return value
    raise _JsonRpcError(-32602, f"Argument '{name}' has unsupported schema type '{expected}'.")


def validate_arguments(tool: _ToolSpec, raw_args: Any) -> dict[str, Any]:
    """Validate ``raw_args`` against ``tool.input_schema``; raise ``_JsonRpcError(-32602)`` on error."""
    if raw_args is None:
        raw_args = {}
    if not isinstance(raw_args, dict):
        raise _JsonRpcError(-32602, f"Arguments for tool '{tool.name}' must be an object.")

    schema = tool.input_schema
    properties: dict[str, dict[str, Any]] = schema.get("properties", {})
    required: list[str] = schema.get("required", [])

    for key in raw_args:
        if key not in properties:
            raise _JsonRpcError(-32602, f"Unknown argument '{key}' for tool '{tool.name}'.")

    for req in required:
        if req not in raw_args:
            raise _JsonRpcError(-32602, f"Missing required argument '{req}' for tool '{tool.name}'.")

    cleaned: dict[str, Any] = {}
    for key, value in raw_args.items():
        ps = properties[key]
        expected = ps.get("type", "string")
        if expected == "array":
            if not isinstance(value, list):
                raise _JsonRpcError(-32602, f"Argument '{key}' must be an array.")
            min_items = ps.get("minItems", 0)
            if len(value) < min_items:
                raise _JsonRpcError(-32602, f"Argument '{key}' must have at least {min_items} item(s).")
            item_schema = ps.get("items", {})
            item_type = item_schema.get("type", "string")
            item_enum = item_schema.get("enum")
            checked_items: list[Any] = []
            for idx, item in enumerate(value):
                cv = _check_scalar_type(f"{key}[{idx}]", item, item_type)
                if item_enum is not None and cv not in item_enum:
                    raise _JsonRpcError(
                        -32602,
                        f"Argument '{key}[{idx}]' must be one of {item_enum}, got {cv!r}.",
                    )
                checked_items.append(cv)
            cleaned[key] = [_native_path(v) for v in checked_items] if key in _PATH_ARGS else checked_items
        else:
            cv = _check_scalar_type(key, value, expected)
            if "enum" in ps and cv not in ps["enum"]:
                raise _JsonRpcError(
                    -32602,
                    f"Argument '{key}' must be one of {ps['enum']}, got {cv!r}.",
                )
            cleaned[key] = _native_path(cv) if key in _PATH_ARGS else cv
    return cleaned


def build_argv(tool: _ToolSpec, arguments: dict[str, Any]) -> list[str]:
    """Build CLI subcommand arguments (without executable or command name)."""
    opts: list[str] = []
    positionals: list[str] = []
    for spec in tool.args:
        if spec.name not in arguments:
            continue
        val = arguments[spec.name]
        if spec.positional:
            if spec.kind == "array":
                positionals.extend(str(x) for x in val)
            else:
                positionals.append(str(val))
        else:
            assert spec.flag is not None
            if spec.is_flag_action:
                if val:
                    opts.append(spec.flag)
            elif spec.kind == "array":
                for item in val:
                    opts.append(f"{spec.flag}={item}")
            else:
                opts.append(f"{spec.flag}={val}")
    if positionals:
        return [*opts, "--", *positionals]
    return opts


def _cli_base_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, "-m", "orcanvas.cli"]


def _child_creation_kwargs(*, detach: bool = False) -> dict[str, Any]:
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if detach:
            flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            kwargs["close_fds"] = True
        if flags:
            kwargs["creationflags"] = flags
    elif detach:
        kwargs["start_new_session"] = True
        kwargs["close_fds"] = True
    return kwargs


# --------------------------------------------------------------------------- images


def _encode_image_png(path: Path, max_side: int = MAX_IMAGE_SIDE) -> dict[str, Any]:
    from PIL import Image

    with Image.open(path) as img:
        if img.mode == "P" and "transparency" in img.info:
            out_img = img.convert("RGBA")
        elif img.mode in ("1", "L", "LA", "P", "RGB", "RGBA"):
            out_img = img.copy()
        else:
            has_alpha = "A" in img.getbands()
            out_img = img.convert("RGBA" if has_alpha else "RGB")
        if max(out_img.size) > max_side:
            out_img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        out_img.save(buf, format="PNG")
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return {"type": "image", "mimeType": "image/png", "data": encoded}


def _collect_inline_images(payload: dict[str, Any]) -> list[dict[str, Any]]:
    data = payload.get("data")
    if not isinstance(data, dict):
        return []
    files = data.get("files")
    if not isinstance(files, list):
        return []
    items: list[dict[str, Any]] = []
    for raw in files:
        if len(items) >= MAX_INLINE_IMAGES:
            break
        if not isinstance(raw, str):
            continue
        p = Path(raw)
        if p.suffix.lower() not in _IMAGE_EXTS or not p.is_file():
            continue
        try:
            items.append(_encode_image_png(p))
        except Exception as exc:  # noqa: BLE001 - image encoding must not break the tool reply
            log.warning("Could not encode image %s: %s", p, exc)
    return items


# --------------------------------------------------------------------------- jobs & execution


@dataclass
class _ManagedJob:
    id: str
    input_path: str
    output_path: str
    proc: subprocess.Popen[bytes]
    temp_dir: Path
    stdout_path: Path
    stderr_path: Path
    stop_file: Path
    started_monotonic: float = field(default_factory=time.monotonic)
    ended_monotonic: float | None = None
    stop_requested: bool = False
    state: str = "running"  # running | finished | failed | stopped
    result: dict[str, Any] | None = None
    cleaned: bool = False


def _stderr_tail(text: str, n: int = _STDERR_TAIL_LINES) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return ""
    return "\n".join(lines[-n:])


def _parse_cli_output(
    command: str,
    returncode: int,
    stdout_bytes: bytes,
    stderr_bytes: bytes,
) -> tuple[str, dict[str, Any] | None, bool]:
    """Return ``(text, parsed_dict_or_none, is_error)`` from CLI output bytes."""
    out_text = stdout_bytes.decode("utf-8", errors="replace").strip()
    err_text = stderr_bytes.decode("utf-8", errors="replace")
    if out_text:
        try:
            parsed = json.loads(out_text)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            return out_text, parsed, not bool(parsed.get("ok"))
    tail = _stderr_tail(err_text)
    msg = f"{command} exited with code {returncode} without JSON output."
    if tail:
        msg = f"{msg}\n{tail}"
    return msg, None, True


def _json_text(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, allow_nan=False)


def _request_key(req_id: Any) -> tuple[str, Any]:
    return (type(req_id).__name__, req_id)


def _is_valid_id(req_id: Any) -> bool:
    if req_id is None:
        return True
    if isinstance(req_id, bool):
        return False
    return isinstance(req_id, (str, int))


class _RequestHandle:
    """Tracks cancellation state and active child process for one JSON-RPC request."""

    def __init__(self) -> None:
        self.cancel_event = threading.Event()
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._stop_file: Path | None = None

    def attach_process(self, proc: subprocess.Popen[bytes], stop_file: Path | None = None) -> None:
        cancel_now = False
        with self._lock:
            self._proc = proc
            self._stop_file = stop_file
            cancel_now = self.cancel_event.is_set()
        if cancel_now:
            self._terminate()

    def cancel(self) -> None:
        self.cancel_event.set()
        self._terminate()

    def _terminate(self) -> None:
        with self._lock:
            proc = self._proc
            stop_file = self._stop_file
        if stop_file is not None:
            try:
                stop_file.parent.mkdir(parents=True, exist_ok=True)
                stop_file.write_text("stop\n", encoding="utf-8")
            except OSError:
                pass
            return
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.terminate()
        except OSError:
            return


# --------------------------------------------------------------------------- server


class McpServer:
    """Stateful MCP server handling JSON-RPC 2.0 requests and managed ``run`` jobs."""

    def __init__(self, prefix: str = "") -> None:
        self.prefix = prefix            # for clients that put the tools of all their servers in one list
        self.tools: dict[str, _ToolSpec] = build_tool_specs()
        self._jobs: dict[str, _ManagedJob] = {}
        self._jobs_lock = threading.Lock()
        self._active: dict[tuple[str, Any], _RequestHandle] = {}
        self._active_lock = threading.Lock()
        self._write_lock = threading.Lock()

    # -- jobs

    def _finalize_job(self, job: _ManagedJob) -> None:
        if job.cleaned:
            return
        rc = job.proc.poll()
        if rc is None:
            return
        job.ended_monotonic = time.monotonic()
        try:
            stdout_bytes = job.stdout_path.read_bytes() if job.stdout_path.is_file() else b""
        except OSError:
            stdout_bytes = b""
        try:
            stderr_bytes = job.stderr_path.read_bytes() if job.stderr_path.is_file() else b""
        except OSError:
            stderr_bytes = b""
        text, parsed, _is_err = _parse_cli_output("run", rc, stdout_bytes, stderr_bytes)
        if parsed is None:
            parsed = {
                "ok": False,
                "command": "run",
                "error": {"code": "process_failed", "message": text},
            }
        job.result = parsed
        if job.stop_requested:
            job.state = "stopped"
        elif parsed.get("ok") is True:
            job.state = "finished"
        elif isinstance(parsed.get("error"), dict) and parsed["error"].get("code") == "cancelled":
            job.state = "stopped"
        else:
            job.state = "failed"
        shutil.rmtree(job.temp_dir, ignore_errors=True)
        job.cleaned = True

    def _job_snapshot(self, job: _ManagedJob) -> dict[str, Any]:
        self._finalize_job(job)
        end = job.ended_monotonic if job.ended_monotonic is not None else time.monotonic()
        return {
            "id": job.id,
            "input": job.input_path,
            "output": job.output_path,
            "state": job.state,
            "seconds": round(max(0.0, end - job.started_monotonic), 2),
            "result": job.result,
        }

    def _call_jobs(self) -> dict[str, Any]:
        with self._jobs_lock:
            items = [self._job_snapshot(job) for job in self._jobs.values()]
        payload = {"ok": True, "command": "jobs", "data": {"jobs": items}, "notes": []}
        return {"content": [{"type": "text", "text": _json_text(payload)}], "isError": False}

    def _call_stop_job(self, arguments: dict[str, Any]) -> dict[str, Any]:
        job_id = arguments["job"]
        with self._jobs_lock:
            job = self._jobs.get(job_id)
        if job is None:
            payload = {
                "ok": False,
                "command": "stop_job",
                "error": {"code": "job_not_found", "message": f"Unknown job id: {job_id}"},
            }
            return {"content": [{"type": "text", "text": _json_text(payload)}], "isError": True}

        with self._jobs_lock:
            self._finalize_job(job)
            if job.state != "running":
                snap = self._job_snapshot(job)
                payload = {
                    "ok": True,
                    "command": "stop_job",
                    "data": {"job": job_id, "state": snap["state"], "already_ended": True, "result": snap["result"]},
                    "notes": [],
                }
                return {"content": [{"type": "text", "text": _json_text(payload)}], "isError": False}
            job.stop_requested = True
            stop_file = job.stop_file

        try:
            stop_file.parent.mkdir(parents=True, exist_ok=True)
            stop_file.write_text("stop\n", encoding="utf-8")
        except OSError as exc:
            payload = {
                "ok": False,
                "command": "stop_job",
                "error": {"code": "io_error", "message": f"Could not create stop file: {exc}"},
            }
            return {"content": [{"type": "text", "text": _json_text(payload)}], "isError": True}

        deadline = time.monotonic() + STOP_WAIT_S
        while time.monotonic() < deadline:
            if job.proc.poll() is not None:
                break
            time.sleep(0.05)

        with self._jobs_lock:
            snap = self._job_snapshot(job)
        if snap["state"] == "running":
            payload = {
                "ok": False,
                "command": "stop_job",
                "error": {
                    "code": "stop_timeout",
                    "message": f"Job {job_id} did not stop within {STOP_WAIT_S:g} s.",
                },
                "data": {"job": job_id, "state": "running"},
            }
            return {"content": [{"type": "text", "text": _json_text(payload)}], "isError": True}

        payload = {
            "ok": True,
            "command": "stop_job",
            "data": {
                "job": job_id,
                "state": snap["state"],
                "seconds": snap["seconds"],
                "result": snap["result"],
            },
            "notes": [],
        }
        return {"content": [{"type": "text", "text": _json_text(payload)}], "isError": False}

    def _call_run(
        self,
        tool: _ToolSpec,
        arguments: dict[str, Any],
        handle: _RequestHandle | None,
    ) -> dict[str, Any] | None:
        inp_path = str(Path(arguments["file"]).absolute())
        out_path = str(Path(arguments["file"]).absolute().with_suffix(".out"))
        temp_dir = Path(tempfile.mkdtemp(prefix="orcanvas_mcp_run_"))
        stdout_path = temp_dir / "stdout.json"
        stderr_path = temp_dir / "stderr.log"
        stop_file = temp_dir / "stop"

        cli_args = [*_cli_base_command(), "run", f"--stop-file={stop_file}", *build_argv(tool, arguments)]
        stdout_fh = stdout_path.open("wb")
        stderr_fh = stderr_path.open("wb")
        try:
            proc = subprocess.Popen(
                cli_args,
                stdin=subprocess.DEVNULL,
                stdout=stdout_fh,
                stderr=stderr_fh,
                shell=False,
                **_child_creation_kwargs(detach=True),
            )
        except OSError as exc:
            stdout_fh.close()
            stderr_fh.close()
            shutil.rmtree(temp_dir, ignore_errors=True)
            payload = {
                "ok": False,
                "command": "run",
                "error": {"code": "launch_failed", "message": f"Failed to start CLI: {exc}"},
            }
            return {"content": [{"type": "text", "text": _json_text(payload)}], "isError": True}
        finally:
            # Child holds its own handles; close parent copies so stdout stays a real file.
            stdout_fh.close()
            stderr_fh.close()

        job_id = uuid.uuid4().hex[:8]
        job = _ManagedJob(
            id=job_id,
            input_path=inp_path,
            output_path=out_path,
            proc=proc,
            temp_dir=temp_dir,
            stdout_path=stdout_path,
            stderr_path=stderr_path,
            stop_file=stop_file,
        )
        with self._jobs_lock:
            self._jobs[job_id] = job
        if handle is not None:
            handle.attach_process(proc, stop_file=stop_file)

        deadline = time.monotonic() + RUN_WAIT_S
        while time.monotonic() < deadline:
            if handle is not None and handle.cancel_event.is_set():
                job.stop_requested = True
                return None
            if proc.poll() is not None:
                break
            time.sleep(0.05)

        if handle is not None and handle.cancel_event.is_set():
            job.stop_requested = True
            return None

        if proc.poll() is not None:
            with self._jobs_lock:
                self._finalize_job(job)
                parsed = job.result
            assert parsed is not None
            return {
                "content": [{"type": "text", "text": _json_text(parsed)}],
                "isError": not bool(parsed.get("ok")),
            }

        payload = {
            "ok": True,
            "command": "run",
            "data": {
                "state": "running",
                "job": job_id,
                "output": out_path,
            },
            "notes": [_name_tools(note, self.prefix) for note in (
                "The calculation is still running and will continue if this server exits.",
                "Look at progress with `status` on the output file from time to time, not in a tight loop.",
                "Use `jobs` to check server-started runs and `stop_job` to stop one cleanly.",
            )],
        }
        return {"content": [{"type": "text", "text": _json_text(payload)}], "isError": False}

    def _call_cli_tool(
        self,
        tool: _ToolSpec,
        arguments: dict[str, Any],
        handle: _RequestHandle | None,
    ) -> dict[str, Any] | None:
        temp_img_dir: tempfile.TemporaryDirectory[str] | None = None
        temp_out_path: str | None = None
        run_args = dict(arguments)
        if tool.name == "image" and "out" not in run_args:
            temp_img_dir = tempfile.TemporaryDirectory(prefix="orcanvas_mcp_img_")
            temp_out_path = str(Path(temp_img_dir.name) / "image.png")
            run_args["out"] = temp_out_path

        try:
            cmd = [*_cli_base_command(), tool.name, *build_argv(tool, run_args)]
            if handle is not None and handle.cancel_event.is_set():
                return None
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    shell=False,
                    **_child_creation_kwargs(detach=False),
                )
            except OSError as exc:
                payload = {
                    "ok": False,
                    "command": tool.name,
                    "error": {"code": "launch_failed", "message": f"Failed to start CLI: {exc}"},
                }
                return {"content": [{"type": "text", "text": _json_text(payload)}], "isError": True}

            if handle is not None:
                handle.attach_process(proc)

            stdout_bytes, stderr_bytes = proc.communicate()
            if handle is not None and handle.cancel_event.is_set():
                return None

            text, parsed, is_error = _parse_cli_output(tool.name, proc.returncode, stdout_bytes, stderr_bytes)
            content: list[dict[str, Any]] = []
            images: list[dict[str, Any]] = []
            if parsed is not None:
                images = _collect_inline_images(parsed)
                if temp_out_path is not None:
                    data = parsed.get("data")
                    if isinstance(data, dict) and isinstance(data.get("files"), list):
                        tmp_abs = str(Path(temp_out_path).absolute())
                        remaining = [
                            f for f in data["files"]
                            if f != temp_out_path and f != tmp_abs
                        ]
                        if remaining:
                            data["files"] = remaining
                        else:
                            data.pop("files", None)
                    text = _json_text(parsed)
            content.append({"type": "text", "text": text})
            content.extend(images)
            return {"content": content, "isError": is_error}
        finally:
            if temp_img_dir is not None:
                temp_img_dir.cleanup()

    def call_tool(
        self,
        name: str,
        raw_args: Any,
        handle: _RequestHandle | None = None,
    ) -> dict[str, Any] | None:
        """Validate arguments and execute a named MCP tool."""
        tool = self.tools.get(name[len(self.prefix):]) if name.startswith(self.prefix) else None
        if tool is None:
            raise _JsonRpcError(-32602, f"Unknown tool: {name}")
        name = tool.name
        arguments = validate_arguments(tool, raw_args)
        if name == "jobs":
            return self._call_jobs()
        if name == "stop_job":
            return self._call_stop_job(arguments)
        if name == "run":
            return self._call_run(tool, arguments, handle)
        return self._call_cli_tool(tool, arguments, handle)

    # -- protocol

    def _handle_initialize(self, params: Any) -> dict[str, Any]:
        req_ver = params.get("protocolVersion") if isinstance(params, dict) else None
        if req_ver in SUPPORTED_PROTOCOL_VERSIONS:
            protocol_version = req_ver
        else:
            protocol_version = SUPPORTED_PROTOCOL_VERSIONS[-1]
        return {
            "protocolVersion": protocol_version,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "orcanvas", "version": __version__},
            "instructions": _name_tools(SERVER_INSTRUCTIONS, self.prefix),
        }

    def _handle_single(self, msg: Any, handle: _RequestHandle | None = None) -> tuple[dict[str, Any] | None, bool]:
        """Handle one JSON-RPC message. Returns ``(response_or_none, should_suppress)``."""
        if not isinstance(msg, dict):
            return self._error_response(None, -32600, "Invalid Request: expected an object."), False
        if msg.get("jsonrpc") != "2.0":
            raw_id = msg.get("id")
            err_id = raw_id if _is_valid_id(raw_id) else None
            return self._error_response(err_id, -32600, "Invalid Request: jsonrpc must be '2.0'."), False

        has_id = "id" in msg
        req_id = msg.get("id")
        if has_id and not _is_valid_id(req_id):
            return self._error_response(None, -32600, "Invalid Request: invalid id type."), False

        method = msg.get("method")
        if not isinstance(method, str) or not method:
            return self._error_response(req_id if has_id else None, -32600, "Invalid Request: missing method."), False

        params = msg.get("params")
        if params is not None and not isinstance(params, (dict, list)):
            if not has_id:
                return None, False
            return self._error_response(req_id, -32600, "Invalid Request: params must be an object or array."), False

        if not has_id:
            if method == "notifications/cancelled" and isinstance(params, dict):
                cancel_id = params.get("requestId")
                if cancel_id is not None and _is_valid_id(cancel_id):
                    self._cancel_request(cancel_id)
            return None, False

        try:
            if method == "initialize":
                result = self._handle_initialize(params)
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": [spec.mcp_dict(self.prefix) for spec in self.tools.values()]}
            elif method == "tools/call":
                if not isinstance(params, dict):
                    raise _JsonRpcError(-32602, "params must be an object for tools/call.")
                tool_name = params.get("name")
                if not isinstance(tool_name, str) or not tool_name:
                    raise _JsonRpcError(-32602, "Missing or invalid tool 'name'.")
                result = self.call_tool(tool_name, params.get("arguments"), handle=handle)
                if result is None:
                    return None, True
            else:
                raise _JsonRpcError(-32601, f"Method not found: {method}")
        except _JsonRpcError as exc:
            if handle is not None and handle.cancel_event.is_set():
                return None, True
            return self._error_response(req_id, exc.code, exc.message, exc.data), False
        except Exception as exc:  # noqa: BLE001 - keep server alive
            log.exception("Unhandled error in method %s", method)
            if handle is not None and handle.cancel_event.is_set():
                return None, True
            return self._error_response(req_id, -32603, f"Internal error: {type(exc).__name__}: {exc}"), False

        if handle is not None and handle.cancel_event.is_set():
            return None, True
        return {"jsonrpc": "2.0", "id": req_id, "result": result}, False

    @staticmethod
    def _error_response(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
        err: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            err["data"] = data
        return {"jsonrpc": "2.0", "id": req_id, "error": err}

    def _register_request(self, req_id: Any) -> _RequestHandle:
        handle = _RequestHandle()
        with self._active_lock:
            self._active[_request_key(req_id)] = handle
        return handle

    def _unregister_request(self, req_id: Any) -> None:
        with self._active_lock:
            self._active.pop(_request_key(req_id), None)

    def _cancel_request(self, req_id: Any) -> None:
        with self._active_lock:
            handle = self._active.get(_request_key(req_id))
        if handle is not None:
            handle.cancel()

    def _write_message(self, stream: BinaryIO, payload: dict[str, Any] | list[dict[str, Any]]) -> None:
        line = (json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
        with self._write_lock:
            stream.write(line)
            stream.flush()

    def _run_tool_worker(self, out_stream: BinaryIO, msg: dict[str, Any]) -> None:
        req_id = msg.get("id")
        has_id = "id" in msg and _is_valid_id(req_id) and req_id is not None
        handle = self._register_request(req_id) if has_id else None
        try:
            resp, suppressed = self._handle_single(msg, handle=handle)
            if not suppressed and resp is not None:
                self._write_message(out_stream, resp)
        finally:
            if has_id:
                self._unregister_request(req_id)

    def _run_batch_worker(self, out_stream: BinaryIO, batch: list[Any]) -> None:
        responses: list[dict[str, Any]] = []
        for item in batch:
            req_id = item.get("id") if isinstance(item, dict) else None
            has_id = isinstance(item, dict) and "id" in item and _is_valid_id(req_id) and req_id is not None
            handle = self._register_request(req_id) if has_id else None
            try:
                resp, suppressed = self._handle_single(item, handle=handle)
                if not suppressed and resp is not None:
                    responses.append(resp)
            finally:
                if has_id:
                    self._unregister_request(req_id)
        if responses:
            self._write_message(out_stream, responses)

    def serve(self, in_stream: BinaryIO | None = None, out_stream: BinaryIO | None = None) -> int:
        """Read JSON-RPC lines from ``in_stream`` until EOF and write responses to ``out_stream``."""
        if in_stream is None:
            in_stream = getattr(sys.stdin, "buffer", sys.stdin)
        if out_stream is None:
            out_stream = getattr(sys.stdout, "buffer", sys.stdout)

        workers: list[threading.Thread] = []
        while True:
            raw_line = in_stream.readline()
            if not raw_line:
                break
            if isinstance(raw_line, str):
                text = raw_line.strip()
            else:
                text = raw_line.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            try:
                msg = json.loads(text)
            except json.JSONDecodeError as exc:
                self._write_message(out_stream, self._error_response(None, -32700, f"Parse error: {exc.msg}"))
                continue

            if isinstance(msg, list):
                if not msg:
                    self._write_message(out_stream, self._error_response(None, -32600, "Invalid Request: empty batch."))
                    continue
                t = threading.Thread(target=self._run_batch_worker, args=(out_stream, msg), daemon=True)
                workers.append(t)
                t.start()
            elif isinstance(msg, dict) and msg.get("method") == "tools/call" and "id" in msg:
                t = threading.Thread(target=self._run_tool_worker, args=(out_stream, msg), daemon=True)
                workers.append(t)
                t.start()
            else:
                resp, suppressed = self._handle_single(msg)
                if not suppressed and resp is not None:
                    self._write_message(out_stream, resp)

            # Prune finished worker references so long sessions do not grow unboundedly.
            workers = [t for t in workers if t.is_alive()]

        for t in workers:
            t.join()
        with self._jobs_lock:
            for job in self._jobs.values():
                self._finalize_job(job)     # removes the temporary folder of those that have ended
        return 0


def serve(in_stream: BinaryIO | None = None, out_stream: BinaryIO | None = None, *, prefix: str = "") -> int:
    """Start the Orcanvas MCP server on stdio; ``prefix`` goes before every tool name."""
    return McpServer(prefix).serve(in_stream=in_stream, out_stream=out_stream)


__all__: Sequence[str] = (
    "MAX_IMAGE_SIDE",
    "MAX_INLINE_IMAGES",
    "RUN_WAIT_S",
    "SERVER_INSTRUCTIONS",
    "STOP_WAIT_S",
    "SUPPORTED_PROTOCOL_VERSIONS",
    "McpServer",
    "build_argv",
    "build_tool_specs",
    "serve",
    "validate_arguments",
)
