# Orcanvas MCP Server (`orcanvas-cli mcp`)

`orcanvas-cli mcp` runs a Model Context Protocol (MCP) server over stdio.
AI programs that support MCP can use it to read, analyse, convert, build inputs for and run ORCA calculations.
The server uses newline-delimited UTF-8 JSON-RPC 2.0 and runs each tool call in a child process.
A crash in a native library such as VTK does not stop the server.

## How to connect

**Help → Connect an AI Assistant** in the Orcanvas window shows the texts below with the path of your copy.

### Claude Desktop

Add this entry to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "orcanvas": {
      "command": "C:\\Tools\\Orcanvas\\orcanvas-cli.exe",
      "args": ["mcp"]
    }
  }
}
```

Replace the path with where `orcanvas-cli.exe` is installed on your computer.

### Claude Code

```sh
claude mcp add orcanvas -- "C:\Tools\Orcanvas\orcanvas-cli.exe" mcp
```

### Other programs

Point your MCP client to the `orcanvas-cli` executable (stdio transport):

- Command: `C:\Tools\Orcanvas\orcanvas-cli.exe` (or `orcanvas-cli` on Linux/macOS)
- Arguments: `["mcp"]`

Some programs put the tools of all their servers in one list. `orcanvas-cli mcp --prefix orcanvas_` puts `orcanvas_`
before every tool name, so that `run` or `info` cannot be mistaken for the tool of another server.

### Running from source

Use the Python interpreter in your Orcanvas environment:

- Command: `python` (or the path to your virtual environment's Python)
- Arguments: `["-m", "orcanvas.cli", "mcp"]`

In `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "orcanvas": {
      "command": "/path/to/venv/bin/python",
      "args": ["-m", "orcanvas.cli", "mcp"]
    }
  }
}
```

## Tools

Tool schemas are generated directly from `orcanvas-cli`, except `commands` and `mcp` are excluded and `jobs` and
`stop_job` are added.

| Tool | Purpose | Writes files |
| --- | --- | --- |
| `info` | Summary of a calculation or structure file (start here) | No |
| `data` | Extract named data sections (`structure`, `energies`, `frequencies`, `orbitals`, etc.) | No |
| `convert` | Convert a structure (or SMILES) to `.xyz`, `.mol`, `.sdf`, `.pdb`, `.gjf`, `.cif`, `.vasp` | Yes |
| `thermo` | Recompute thermochemistry for other temperatures, pressures or qRRHO settings | No |
| `energies` | Compare energies across outputs and optionally write a CSV table | Only with `csv` |
| `reaction` | Build or inspect a reaction project, diagram and SI files | Only with `save`, `diagram` or `si` |
| `restart` | Write a new `.inp` that continues from an ORCA output | Yes |
| `spectrum` | Compute IR, Raman, UV-Vis, ECD or VCD sticks and curve | Only with `out` |
| `cube` | Generate an orbital or density `.cube` file | Yes |
| `input` | Build and validate an ORCA input (text only if no `out`) | Only with `out` |
| `check` | Parse and validate an existing `.inp` file | No |
| `orca` | List configured ORCA installations | No |
| `run` | Start an ORCA calculation using the configured ORCA installation | Yes (writes `.out` and job files) |
| `status` | Read-only check of a running or finished `.out` file | No |
| `methods` | Generate a computational-details paragraph and formatted references | No |
| `image` | Render a structure, surface or vibration; omit `out` to return the picture inline only | Only with `out` |
| `jobs` | List calculations started by this server during the session | No |
| `stop_job` | Stop a running calculation started by this server cleanly | No (signals the job) |

When a tool writes `.png`, `.tif` or `.tiff` files in `data.files`, up to 2 pictures are returned inline as PNG
images with the longer side scaled to at most 1200 px (transparency is preserved).

## Notes

- **ORCA settings**: `run`, `orca`, `image` and `cube` (for a `.gbw`) use the ORCA installations set in the Orcanvas
  window. Set `ORCANVAS_CONFIG_DIR` to point to another settings folder.
- **Long calculations**: `run` waits up to 20 s. If the calculation is still running, it returns
  `{"state": "running", "job": "...", "output": "..."}` and the calculation keeps running even after the server exits.
  Check progress with `status` from time to time (not in a tight loop), list server-started runs with `jobs`, and stop
  one cleanly with `stop_job`.
- **Paths**: on Windows, `/e/folder/file` and `/mnt/e/folder/file` are read as `E:\folder\file`.
- **Overwrite safety**: writing tools refuse existing target files unless `force` is true, and never overwrite their
  own input files.
- **Validation**: `ok: true` from `info` means the file was read, not that the calculation converged or succeeded. Check
  `terminated_normally`, `errors`, `opt_status` and `n_imaginary`.
- **Atom indices and units**: atoms are 0-based everywhere. Value keys carry their units (`_eh`, `_ev`, `_cm1`,
  `_angstrom`, `_deg`, `_debye`, `_km_mol`, `_nm`, `_ppm`, `_hz`, `_fs`, `_s`, `_k`, `_atm`).
- **Privacy**: Orcanvas runs everything locally on your computer and sends nothing over the network. The AI program
  itself decides what tool results it sends to its service.
