# Contributing to Orcanvas

Thank you for helping. Bug reports with the ORCA output attached are the most useful contribution.

## Reporting a problem

Open an [issue](https://github.com/TDChouQ/Orcanvas/issues) and include:

- the Orcanvas version (Help → About), the ORCA version and the operating system;
- the file that misbehaves (an ORCA output, input or structure) — remove anything private first;
- what you expected and what happened.

## Running the tests

```bash
python -m venv .venv
.venv/bin/python -m pip install -e ".[dev,smiles]"
.venv/bin/python -m pytest -q
```

Tests that run the real ORCA are skipped unless you point them at it (Windows with ORCA in WSL):

```powershell
$env:ORCANVAS_TEST_WSL = "1"
$env:ORCANVAS_WSL_DISTRO = "Ubuntu"
$env:ORCANVAS_WSL_ORCA = "/home/<user>/orca_6_1_1/orca"
$env:ORCANVAS_WSL_ENV = "source ~/env/orca.sh"     # optional
```

`tests/integration/validate_inputgen.py` runs every input the setup dialog can write through ORCA
(single core, low priority) and is the first thing to run against a new ORCA version.

## Test data

- Outputs in `tests/data` are real ORCA 6.1.1 runs. Before adding one, replace host names, user names and
  paths (`orcanvas-host`, `/home/user/…`, `/tmp/orcanvas_…` are used throughout) — `tools/check_public.py`
  fails on anything that looks personal.
- `examples/` is copied from `tests/data` by `tools/make_examples.py`; do not edit it by hand.

## Code

- Python ≥ 3.10, PySide6, VTK/PyVista. Parsing and analysis live in `orcanvas.io` and `orcanvas.analysis`
  and do not import Qt.
- Every user-visible string goes through `tr()` with both a Chinese and an English text
  (`tests/test_gui_panels.py::test_i18n_tables_complete_and_matching` checks this).
- Atom indices are 0-based internally, as ORCA counts; the GUI shows them from 0 or 1 as the user chose.
