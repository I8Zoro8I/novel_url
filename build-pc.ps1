param(
    [Parameter(Mandatory)][string]$Runtime,
    [Parameter(Mandatory)][string]$Output
)
$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath $Output) { throw 'Choose a new output directory.' }
$python = Join-Path $Runtime 'python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Missing embedded Python runtime.' }
$root = Join-Path $Output 'Shijuan'
New-Item -ItemType Directory -Path $root | Out-Null
foreach ($item in 'backend','docs','pc-web','README.md','start.py','start.cmd') {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $item) -Destination $root -Recurse -Exclude '__pycache__','*.pyc'
}
Copy-Item -LiteralPath $Runtime -Destination (Join-Path $root 'runtime') -Recurse -Exclude '__pycache__','*.pyc'
Push-Location -LiteralPath $root
try {
    & '.\runtime\python.exe' -B -c "from pathlib import Path; import backend.api, playwright.sync_api; from backend.crawler.registry import HINTS; assert HINTS and Path(backend.api.__file__).resolve().parent == Path.cwd()/'backend'"
    if ($LASTEXITCODE) { throw 'Portable runtime check failed.' }
} finally {
    Pop-Location
}
$files = Get-ChildItem -LiteralPath $root -File -Recurse -Force
if ($files | Where-Object { $_.Name -match '(\.sqlite|\.jks|\.log|\.pyc|\.env|keystore-password|book\.(txt|html))' }) {
    throw 'Unexpected local files in package.'
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = Join-Path $Output 'Shijuan-Windows-x64.zip'
[System.IO.Compression.ZipFile]::CreateFromDirectory($root, $archive, 'Optimal', $true)
$hash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
"$hash  Shijuan-Windows-x64.zip" | Set-Content -LiteralPath (Join-Path $Output 'SHA256SUMS.txt') -Encoding Ascii
Write-Output "$hash  $archive"
