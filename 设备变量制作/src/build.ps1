# Windows x64, Python 3.13.  Build dependencies: pypdf==7.2.0 and PyInstaller==6.22.3.
[CmdletBinding()]
param([string]$Python = 'python')

$ErrorActionPreference = 'Stop'
$distDir = Split-Path -Parent $PSScriptRoot
$buildDir = Join-Path ([System.IO.Path]::GetTempPath()) 'wcs-device-variable-build'
New-Item -ItemType Directory -Path $buildDir -Force | Out-Null
$referenceData = (Join-Path $PSScriptRoot '1F_DB601.csv') + ';.'
$icon = Join-Path $PSScriptRoot 'table-mark.ico'
$mark = Join-Path $PSScriptRoot 'table-mark.png'
& $Python -m PyInstaller --noconfirm --onefile --windowed --name (Split-Path $distDir -Leaf) `
    --distpath $distDir --workpath (Join-Path $buildDir 'build') --specpath $buildDir `
    --icon $icon --add-data ($icon + ';.') --add-data ($mark + ';.') --add-data $referenceData `
    --exclude-module numpy --exclude-module PIL --exclude-module pytest `
    --exclude-module IPython --exclude-module cryptography (Join-Path $PSScriptRoot 'app.py')
exit $LASTEXITCODE
