"""Write the application icon files used by the packages, from the icon drawn in the program.

Run from the repository root:  python tools/make_icon.py
Writes packaging/orcanvas.ico (Windows: every size the shell asks for) and packaging/orcanvas.png
(256 px, for the Linux desktop entry). Re-run after changing gui/icons.app_icon_pixmap.
"""

from __future__ import annotations

import io
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def main() -> int:
    from PIL import Image
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtWidgets import QApplication

    from orcanvas.gui.icons import APP_ICON_SIZES, app_icon_pixmap

    _app = QApplication.instance() or QApplication([])
    images = []
    for s in APP_ICON_SIZES:
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        app_icon_pixmap(s).save(buf, "PNG")
        images.append(Image.open(io.BytesIO(bytes(buf.data()))).convert("RGBA"))
    out = ROOT / "packaging"
    big = images[-1]
    # each size drawn separately (not scaled down from 256), so small sizes stay sharp
    big.save(out / "orcanvas.ico", format="ICO", sizes=[im.size for im in images], append_images=images[:-1])
    big.save(out / "orcanvas.png")
    print(f"wrote {out / 'orcanvas.ico'} ({', '.join(str(s) for s in APP_ICON_SIZES)} px) and orcanvas.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
