"""Entry script used by PyInstaller to build the command-line program (orcanvas-cli)."""

from orcanvas.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
