"""Entry script used by PyInstaller to build the Orcanvas executable."""

from orcanvas.app import main

if __name__ == "__main__":
    raise SystemExit(main())
