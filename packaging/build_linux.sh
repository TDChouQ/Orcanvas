#!/usr/bin/env bash
# Build a folder-style Linux package of Orcanvas with PyInstaller, plus a desktop entry.
# Usage (from the repository root):  bash packaging/build_linux.sh [OUT_DIR]
# Needs a Python 3.10+ virtual environment in .venv with Orcanvas installed:
#   python3 -m venv .venv && .venv/bin/pip install -e .
# Run on the oldest distribution you want to support (glibc is not bundled).
set -euo pipefail
OUT="${1:-../Orcanvas_build_linux}"
PY=".venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3)"
"$PY" -m pip install -q pyinstaller
"$PY" -m PyInstaller --noconfirm --clean --onedir --windowed \
    --name Orcanvas \
    --icon packaging/orcanvas.png \
    --distpath "$OUT/dist" --workpath "$OUT/work" --specpath "$OUT" \
    --collect-submodules vtkmodules \
    --collect-data pyvista \
    --collect-data matplotlib \
    --collect-data orcanvas \
    --hidden-import pyvistaqt \
    --exclude-module tkinter --exclude-module mypy \
    --exclude-module imageio_ffmpeg \
    --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick --exclude-module PySide6.QtPdf \
    --exclude-module PySide6.QtVirtualKeyboard --exclude-module PySide6.QtDataVisualization \
    packaging/launcher.py
APP="$(cd "$OUT/dist/Orcanvas" && pwd)"
# licences, documents and examples next to the program (Qt is LGPL: say what is inside and how to
# replace it; ffmpeg is not shipped — MP4 export uses the system's)
cp LICENSE packaging/THIRD_PARTY_LICENSES.md README.md README.zh-CN.md CHANGELOG.md packaging/orcanvas.png "$APP/"
"$PY" packaging/collect_licenses.py "$APP"
"$PY" tools/make_examples.py
cp -r examples "$APP/examples"
mkdir -p "$APP/docs" && cp -r docs/guide docs/screenshots "$APP/docs/" && rm -f "$APP"/docs/screenshots/iter1b_*
"$PY" packaging/check_package.py "$APP"
# desktop entry: copy to ~/.local/share/applications/ to get a menu item and "Open with" for ORCA files
cat > "$APP/orcanvas.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Orcanvas
Comment=Viewer and input builder for ORCA 6
Exec="$APP/Orcanvas" %f
Icon=$APP/orcanvas.png
Terminal=false
Categories=Science;Chemistry;Education;
MimeType=chemical/x-xyz;text/plain;
DESKTOP
echo "Built: $APP/Orcanvas"
echo "Menu entry: cp \"$APP/orcanvas.desktop\" ~/.local/share/applications/"
