<#
.SYNOPSIS
  Build Nimwing-<version>-x64.msi for Windows x64 with bundled standalone Python and native workers.

.DESCRIPTION
  1. cargo build --locked --release of nimwing-worker and nimwing-fixture with path remapping.
  2. Verified standalone CPython (python-build-standalone "install_only" for x86_64-pc-windows-msvc).
  3. Install Nimwing 3.0.0 + exact Windows-only dependencies (wheels only) and strip build paths.
  4. Bundle Nimwing icon, CLI launchers (nimwing.cmd + skydive.cmd compat), IDE migrator, and REA
     Reconstruct helpers (REA itself remains an optional add-on).
  5. WiX Toolset 5 (pinned) builds dist\Nimwing-<version>-x64.msi and dist\SHA256SUMS.txt.

  Builds locally only. Does not sign, upload, or publish externally.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File clients/windows/packaging/build-msi.ps1 -Version 3.0.0 -VerifyExtract
#>
param(
  [string] $PythonUrl = "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18%2B20261215-x86_64-pc-windows-msvc-install_only.tar.gz",
  [ValidatePattern('^[0-9a-fA-F]{64}$')]
  [string] $PythonSha256 = "92289fa6f7d1a60d0f2d16518af4e18061a6a2f9408876ff8b74a7c7e87c212b",
  [string] $Version = "3.0.0",
  [string] $WixVersion = "5.0.2",
  [switch] $SkipBuild,
  [switch] $VerifyExtract
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$Here = $PSScriptRoot
$Root = (Resolve-Path (Join-Path $Here "..\..\..")).Path
$Out = Join-Path $Here "out"
$Dist = Join-Path $Root "dist"
$Stage = Join-Path $Out "stage"

New-Item -ItemType Directory -Force -Path $Out, $Dist | Out-Null
if (Test-Path $Stage) { Remove-Item -Recurse -Force $Stage }
New-Item -ItemType Directory -Force -Path (Join-Path $Stage "bin"), (Join-Path $Stage "runtime"), (Join-Path $Stage "scripts") | Out-Null

Write-Host "1/5 native Windows workers (release)"
$CargoHome = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $HOME ".cargo" }
if (-not $SkipBuild) {
  $env:RUSTFLAGS = "--remap-path-prefix=$Root=nimwing --remap-path-prefix=$CargoHome=cargo"
  try {
    cargo build --locked --release --manifest-path (Join-Path $Root "clients\Cargo.toml") -p freefall-windows --bin nimwing-worker --bin nimwing-fixture
    if ($LASTEXITCODE -ne 0) { throw "cargo build failed" }
  } finally {
    Remove-Item Env:RUSTFLAGS -ErrorAction SilentlyContinue
  }
}
$WorkerBin = Join-Path $Root "clients\target\release\nimwing-worker.exe"
$FixtureBin = Join-Path $Root "clients\target\release\nimwing-fixture.exe"
if (-not (Test-Path $WorkerBin) -or -not (Test-Path $FixtureBin)) {
  throw "Missing release native binaries in clients\target\release"
}
Copy-Item $WorkerBin (Join-Path $Stage "bin\nimwing-worker.exe")
Copy-Item $FixtureBin (Join-Path $Stage "bin\nimwing-fixture.exe")
Copy-Item (Join-Path $Here "nimwing.cmd") (Join-Path $Stage "bin\nimwing.cmd")
Copy-Item (Join-Path $Here "skydive.cmd") (Join-Path $Stage "bin\skydive.cmd")

Write-Host "2/5 standalone CPython x64 (SHA-256 verified)"
$Archive = Join-Path $Out "python-$($PythonSha256.Substring(0, 12)).tar.gz"
if (-not (Test-Path $Archive)) {
  Invoke-WebRequest -Uri $PythonUrl -OutFile $Archive -UseBasicParsing
}
$Actual = (Get-FileHash -Algorithm SHA256 $Archive).Hash
if ($Actual -ne $PythonSha256.ToUpperInvariant()) {
  Remove-Item -Force $Archive -ErrorAction SilentlyContinue
  throw "Python archive SHA-256 is $Actual, expected $PythonSha256"
}
tar -xzf $Archive -C (Join-Path $Stage "runtime")
if ($LASTEXITCODE -ne 0) { throw "cannot extract the standalone Python archive" }
$PyDir = Join-Path $Stage "runtime\python"
$Python = Join-Path $PyDir "python.exe"
if (-not (Test-Path $Python)) { throw "the archive has no runtime\python\python.exe (use an install_only build)" }

Write-Host "3/5 Nimwing package and exact Windows wheels"
# Build a clean wheel from this checkout first so pip installs without referencing build paths
$WheelDir = Join-Path $Out "wheels"
if (Test-Path $WheelDir) { Remove-Item -Recurse -Force $WheelDir }
New-Item -ItemType Directory -Force -Path $WheelDir | Out-Null
& $Python -I -m pip install --disable-pip-version-check --no-cache-dir --no-compile --no-warn-script-location --only-binary=:all: $Root
if ($LASTEXITCODE -ne 0) { throw "pip install of Nimwing failed" }

# Strip build-machine paths and non-portable caches
Get-ChildItem -Path (Join-Path $PyDir "Lib\site-packages") -Recurse -Filter "direct_url.json" | Remove-Item -Force
$PyScripts = Join-Path $PyDir "Scripts"
if (Test-Path $PyScripts) { Remove-Item -Recurse -Force $PyScripts }
Get-ChildItem -Path $PyDir -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

# Move setuptools share/nimwing data-files cleanly to stage\share\nimwing if placed inside runtime\python\share
$PyShare = Join-Path $PyDir "share\nimwing"
if (Test-Path $PyShare) {
  New-Item -ItemType Directory -Force -Path (Join-Path $Stage "share") | Out-Null
  Move-Item -Force $PyShare (Join-Path $Stage "share\nimwing")
}
# Ensure REA Reconstruct helpers are present
$ReaDest = Join-Path $Stage "share\nimwing\rea-reconstruct"
if (-not (Test-Path (Join-Path $ReaDest "scripts\init_case.py"))) {
  New-Item -ItemType Directory -Force -Path (Join-Path $ReaDest "scripts"), (Join-Path $ReaDest "references") | Out-Null
  Copy-Item (Join-Path $Root "rea\skills\rea-reconstruct\SKILL.md") $ReaDest
  Copy-Item (Join-Path $Root "rea\skills\rea-reconstruct\scripts\init_case.py") (Join-Path $ReaDest "scripts")
  Copy-Item (Join-Path $Root "rea\skills\rea-reconstruct\scripts\compare_cases.py") (Join-Path $ReaDest "scripts")
  Copy-Item (Join-Path $Root "rea\skills\rea-reconstruct\references\*.md") (Join-Path $ReaDest "references")
}

# Copy client migrator helper, license, install marker, and generate Windows icon
Copy-Item (Join-Path $Root "scripts\nimwing_clients.py") (Join-Path $Stage "scripts\nimwing_clients.py")
Copy-Item (Join-Path $Root "LICENSE") (Join-Path $Stage "LICENSE.txt")
Set-Content -LiteralPath (Join-Path $Stage "nimwing-install.txt") -Value "Nimwing for Windows" -Encoding ascii
& $Python -I -B (Join-Path $Root "scripts\nimwing_icon.py") (Join-Path $Stage "nimwing.ico")
if ($LASTEXITCODE -ne 0) { throw "nimwing.ico generation failed" }

# Precompile bytecode with neutral prefix
& $Python -I -B -m compileall -f -q -j 0 --invalidation-mode unchecked-hash -s $PyDir -p "runtime\python" (Join-Path $PyDir "Lib")
if ($LASTEXITCODE -ne 0) { throw "compileall failed" }

# Smoke-test staged standalone runtime (including tkinter, sqlite3, ssl, and Nimwing doctor)
& $Python -I -B -c "import tkinter, sqlite3, ssl, nimwing; print('runtime', nimwing.APP_NAME, nimwing.VERSION)"
if ($LASTEXITCODE -ne 0) { throw "bundled Python runtime check failed" }
& $Python -I -B -m nimwing doctor
if ($LASTEXITCODE -ne 0) { throw "staged nimwing doctor failed" }

# Verify zero build-machine or personal paths leaked into staged artifacts
$Needles = @($Root, $Stage, $HOME) | ForEach-Object { $_; $_.Replace('\', '/') } | Select-Object -Unique
$CargoNeedles = @($CargoHome) | ForEach-Object { $_; $_.Replace('\', '/') } | Select-Object -Unique
$SitePackages = Join-Path $PyDir "Lib\site-packages"
$Own = @(Get-ChildItem -Path (Join-Path $Stage "bin") -Recurse -File) +
  @(Get-ChildItem -Path (Join-Path $Stage "scripts") -Recurse -File) +
  @(Get-ChildItem -Path (Join-Path $Stage "share") -Recurse -File) +
  @(Get-ChildItem -Path $SitePackages -Directory | Where-Object { $_.Name -in @("nimwing", "freefall") -or $_.Name -like "nimwing-*.dist-info" } |
    Get-ChildItem -Recurse -File)
if ($Own.Count -lt 10) { throw "expected staged Nimwing files were not found" }
$Hits = @(Get-ChildItem -Path $Stage -Recurse -File | Where-Object { $_.Extension -notin @(".pyd", ".dll") } | Select-String -SimpleMatch -Pattern $Needles -List) +
  @($Own | Select-String -SimpleMatch -Pattern $CargoNeedles -List)
if ($Hits) {
  $Hits | ForEach-Object { Write-Host "build path in: $($_.Path)" }
  throw "build-machine or personal paths left in the package (see above)"
}

Write-Host "4/5 MSI (WiX $WixVersion)"
$Tools = Join-Path $Out "tools"
$WixExe = Join-Path $Tools "wix.exe"
if (-not (Test-Path $WixExe)) {
  dotnet tool install --tool-path $Tools wix --version $WixVersion
  if ($LASTEXITCODE -ne 0) { throw "cannot install WiX $WixVersion" }
}
$Msi = Join-Path $Dist "Nimwing-$Version-x64.msi"
if (Test-Path $Msi) { Remove-Item -Force $Msi }
& $WixExe build (Join-Path $Here "Nimwing.wxs") -arch x64 -d "Version=$Version" -d "StageDir=$Stage" -o $Msi
if ($LASTEXITCODE -ne 0) { throw "wix build failed" }

$Hash = (Get-FileHash -Algorithm SHA256 $Msi).Hash.ToLowerInvariant()
$SumsPath = Join-Path $Dist "SHA256SUMS.txt"
Set-Content -LiteralPath $SumsPath -Value "$Hash  Nimwing-$Version-x64.msi" -Encoding ascii

if ($VerifyExtract) {
  Write-Host "5/5 Verifying MSI administrative extract and standalone doctor"
  $VerifyDir = Join-Path $Out "msi-verify"
  if (Test-Path $VerifyDir) { Remove-Item -Recurse -Force $VerifyDir }
  New-Item -ItemType Directory -Force -Path $VerifyDir | Out-Null
  $LogFile = Join-Path $Out "msi-extract.log"
  $proc = Start-Process -FilePath "msiexec.exe" -ArgumentList @("/a", "`"$Msi`"", "/qn", "TARGETDIR=`"$VerifyDir`"", "/l*v", "`"$LogFile`"") -Wait -PassThru
  if ($proc.ExitCode -ne 0) { throw "msiexec /a failed with exit $($proc.ExitCode). See $LogFile" }
  $ExtractedPy = Get-ChildItem -Path $VerifyDir -Recurse -Filter "python.exe" | Select-Object -First 1
  if (-not $ExtractedPy) { throw "Extracted MSI did not contain python.exe" }
  $DocJson = & $ExtractedPy.FullName -I -B -m nimwing doctor
  if ($LASTEXITCODE -ne 0) { throw "Extracted MSI nimwing doctor failed" }
  $Doc = $DocJson | ConvertFrom-Json
  if (-not $Doc.ok -or $Doc.version -ne $Version) { throw "Extracted MSI doctor reported unexpected status" }
  Write-Host "Extracted MSI verified: Nimwing $($Doc.version), ok=$($Doc.ok)"
  Remove-Item -Recurse -Force $VerifyDir
}

Write-Host "Built:   $Msi"
Write-Host "SHA-256: $Hash"
Write-Host "Sums:    $SumsPath"
Write-Host "Not signed and not published. Install locally with: msiexec /i `"$Msi`""
