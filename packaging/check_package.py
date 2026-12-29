"""Check a built package before it is published (REVIEW_FABLE_4 B7).

Usage:  python packaging/check_package.py <dist folder> [--run]
Checks: the licence files are there; the third-party list names what is inside; no ffmpeg (GPL)
is shipped; the examples are there; the program reports the expected version (--run starts it with
``--version``).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

#: components THIRD_PARTY_LICENSES.md must name, with a file that shows each is in the package
MUST_NAME = {"PySide6": "PySide6", "VTK": "vtkmodules", "NumPy": "numpy", "Matplotlib": "matplotlib",
             "Pillow": "PIL", "PyVista": "pyvista"}
#: licence folders that must exist under licenses/ (prefix match)
MUST_LICENSE = ("PySide6", "shiboken6", "vtk", "numpy", "matplotlib", "pillow", "pyvista", "Python")


def _check_cli(dist: Path, molden: Path) -> list[str]:
    """The command-line program next to the window: a result read, a picture drawn."""
    exe = dist / ("orcanvas-cli.exe" if sys.platform == "win32" else "orcanvas-cli")
    example = dist / "examples" / "02_benzene_optfreq" / "benzene_optfreq.out"
    picture = dist.parent / "orcanvas_smoke_cli.png"
    problems = []
    for args in (["info", str(example)], ["image", str(molden), str(picture), "--plot", "homo", "--force"],
                 ["input", "--smiles", "CCO", "--task", "opt"]):         # the last one needs RDKit
        try:
            done = subprocess.run([str(exe), *args], capture_output=True, timeout=300)
            answer = json.loads(done.stdout.decode("utf-8"))
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            problems.append(f"orcanvas-cli {args[0]}: {exc}")
            continue
        if done.returncode != 0 or not answer.get("ok"):
            problems.append(f"orcanvas-cli {args[0]}: {answer.get('error')}")
        else:
            print(f"smoke test: orcanvas-cli {args[0]}")
    # the MCP server: its list of tools, and one tool that starts the program again
    ask = [{"method": "tools/list"}, {"method": "tools/call", "params": {"name": "info", "arguments": {"file": str(example)}}}]
    lines = "".join(json.dumps({"jsonrpc": "2.0", "id": i, **a}) + "\n" for i, a in enumerate(ask))
    try:
        done = subprocess.run([str(exe), "mcp"], input=lines.encode(), capture_output=True, timeout=300)
        got = {a["id"]: a["result"] for a in map(json.loads, done.stdout.decode("utf-8").splitlines())}
        if len(got[0]["tools"]) < 10 or got[1]["isError"]:
            problems.append("orcanvas-cli mcp: wrong answer")
        else:
            print(f"smoke test: orcanvas-cli mcp, {len(got[0]['tools'])} tools")
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        problems.append(f"orcanvas-cli mcp: {type(exc).__name__}: {exc}")
    return problems


def main(argv: list[str]) -> int:
    dist = Path(argv[0])
    internal = dist / "_internal"
    problems: list[str] = []
    for f in ("LICENSE", "THIRD_PARTY_LICENSES.md", "licenses/INDEX.txt", "licenses/LGPL-3.0.txt",
              "licenses/GPL-3.0.txt", "examples/README.md"):
        if not (dist / f).is_file():
            problems.append(f"missing {f}")
    lic = dist / "licenses"
    have = {p.name.lower() for p in lic.iterdir()} if lic.is_dir() else set()
    for name in MUST_LICENSE:
        ok = ("python" in have) if name == "Python" else any(h.startswith(name.lower() + "-") for h in have)
        if not ok:
            problems.append(f"no licence text for {name}")
    third = (dist / "THIRD_PARTY_LICENSES.md").read_text(encoding="utf-8") if (dist / "THIRD_PARTY_LICENSES.md").is_file() else ""
    for comp, folder in MUST_NAME.items():
        if (internal / folder).exists() and comp not in third:
            problems.append(f"THIRD_PARTY_LICENSES.md does not name {comp}")
    if (internal / "rdkit").exists() and "RDKit" not in third:
        problems.append("THIRD_PARTY_LICENSES.md does not name RDKit")
    for p in dist.rglob("*"):
        if "ffmpeg" in p.name.lower() and p.is_file():
            problems.append(f"ffmpeg is shipped: {p.relative_to(dist)}")
    size = sum(p.stat().st_size for p in dist.rglob("*") if p.is_file()) / 1e6
    print(f"package: {size:.0f} MB")
    if "--run" in argv:
        exe = dist / ("Orcanvas.exe" if sys.platform == "win32" else "Orcanvas")
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
        import orcanvas

        vfile = dist.parent / "orcanvas_version_check.txt"
        try:
            # the Windows program has no console: it writes its version to a file
            subprocess.run([str(exe), "--version-file", str(vfile)], capture_output=True, timeout=180)
            text = vfile.read_text(encoding="utf-8").strip()
        except (OSError, subprocess.TimeoutExpired) as exc:
            text = str(exc)
        finally:
            if vfile.exists():
                vfile.unlink()
        # one real start: open an example and render it (catches modules left out by mistake)
        shot = dist.parent / "orcanvas_smoke.png"
        example = dist / "examples" / "02_benzene_optfreq" / "benzene_optfreq.out"
        if example.is_file():
            try:
                subprocess.run([str(exe), str(example), "--screenshot", str(shot), "--tab", "spectra"],
                               capture_output=True, timeout=300)
            except (OSError, subprocess.TimeoutExpired):
                pass
            if not shot.is_file() or shot.stat().st_size < 10000:
                problems.append("the program did not open the benzene example and save a screenshot")
            else:
                print(f"smoke test: {shot.name} {shot.stat().st_size // 1000} kB")
        # an orbital from a .molden file: basis functions, isosurface and picture inside the package
        orbital = dist.parent / "orcanvas_smoke_orbital.png"
        molden = Path(__file__).resolve().parents[1] / "tests" / "data" / "formats" / "h2o.molden"
        try:
            done = subprocess.run([str(exe), str(molden), "--screenshot", str(orbital), "--tab", "orbitals",
                                   "--plot", "homo"], capture_output=True, timeout=300).returncode
        except (OSError, subprocess.TimeoutExpired):
            done = -1
        if done != 0 or not orbital.is_file():
            problems.append(f"the program did not draw an orbital (exit code {done})")
        else:
            print(f"smoke test: {orbital.name} {orbital.stat().st_size // 1000} kB")
        problems += _check_cli(dist, molden)
        if orcanvas.__version__ not in text:
            problems.append(f"--version printed {text[:80]!r}, expected {orcanvas.__version__}")
        else:
            print(f"version: {text}")
    for p in problems:
        print("PROBLEM:", p)
    print("ok" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
