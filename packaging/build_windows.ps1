# Build the folder-style Windows package of Orcanvas with PyInstaller, check it and zip it.
# Usage (from the repository root):  powershell -File packaging\build_windows.ps1 [-Out <dir>]
# Result: <Out>\dist\Orcanvas\ and <Out>\Orcanvas-<version>-win64.zip (+ .sha256)
param([string]$Out = "..\Orcanvas_build")

$ErrorActionPreference = "Stop"
$py = ".venv\Scripts\python.exe"
& $py -m pip install -q pyinstaller
$version = (& $py -c "import sys; sys.path.insert(0, 'src'); import orcanvas; print(orcanvas.__version__)").Trim()
$dist = Join-Path $Out "dist"
$work = Join-Path $Out "work"
# the window program and the command line, sharing one _internal folder
& $py -m PyInstaller --noconfirm --clean --distpath $dist --workpath $work packaging\orcanvas.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
$app = Join-Path $dist "Orcanvas"
# what PyInstaller's hooks still pull in for these modules
Get-ChildItem (Join-Path $app "_internal\PySide6") -Recurse -File -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -match '^(Qt6(Pdf|Quick|Qml|VirtualKeyboard|DataVisualization|WebEngine)|qtvirtualkeyboard)' } |
    Remove-Item -Force
foreach ($d in @("qml", "translations")) {
    $p = Join-Path $app "_internal\PySide6\$d"
    if (Test-Path $p) { Remove-Item $p -Recurse -Force }
}
# VTK is half of the package: keep only what Orcanvas uses (list: packaging\vtk_modules.txt)
& $py packaging\slim_vtk.py $app
if ($LASTEXITCODE -ne 0) { throw "slimming VTK failed" }
# licences, documents and examples next to the program
Copy-Item LICENSE, packaging\THIRD_PARTY_LICENSES.md, README.md, README.zh-CN.md, CHANGELOG.md $app
& $py packaging\collect_licenses.py $app
if ($LASTEXITCODE -ne 0) { throw "collecting licences failed" }
& $py tools\make_examples.py
Copy-Item examples (Join-Path $app "examples") -Recurse -Force
New-Item -ItemType Directory -Force (Join-Path $app "docs") | Out-Null
Copy-Item docs\CLI.md (Join-Path $app "docs")
Copy-Item docs\guide (Join-Path $app "docs\guide") -Recurse -Force
Copy-Item docs\screenshots (Join-Path $app "docs\screenshots") -Recurse -Force
Get-ChildItem (Join-Path $app "docs\screenshots") -Filter "iter1b_*" | Remove-Item -Force
# check, then zip
& $py packaging\check_package.py $app --run
if ($LASTEXITCODE -ne 0) { throw "package check failed" }
$zip = Join-Path $Out "Orcanvas-$version-win64.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path $app -DestinationPath $zip -CompressionLevel Optimal
$hash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
"$hash  $(Split-Path $zip -Leaf)" | Set-Content -Encoding ascii "$zip.sha256"
Write-Host "Built: $app\Orcanvas.exe"
Write-Host "Zip:   $zip  ($([math]::Round((Get-Item $zip).Length / 1MB)) MB)  sha256 $hash"
