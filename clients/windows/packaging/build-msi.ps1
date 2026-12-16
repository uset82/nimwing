<#
.SYNOPSIS
  Build Nimwing-<version>-x64.msi for Windows x64 with bundled standalone Python and native workers.

.DESCRIPTION
  1. cargo build --locked --release of nimwing-worker and nimwing-fixture with path remapping.
  2. Verified standalone CPython (python-build-standalone "install_only" for x86_64-pc-windows-msvc).
  3. Install Nimwing 4.2.0 with mobile adapters and exact Windows dependencies. Strip build paths.
  4. Bundle Nimwing icon, CLI launchers (nimwing.cmd + skydive.cmd compat), IDE migrator, and REA
     Reconstruct helpers (REA itself remains an optional add-on).
  5. WiX Toolset 5 (pinned) builds dist\Nimwing-<version>-x64.msi and dist\SHA256SUMS.txt.

  Optionally copy just the Android companion APK beside the MSI. See android/build.py.
  Builds locally only. Does not install, sign, upload, or publish externally.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File clients/windows/packaging/build-msi.ps1 -Version 4.2.0 -VerifyExtract
.EXAMPLE
  python android/build.py
  .\clients\windows\packaging\build-msi.ps1 -VerifyExtract -AndroidApk .\build\android\Nimwing-Controls.apk
#>
param(
  [string] $PythonUrl = "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18%2B20261215-x86_64-pc-windows-msvc-install_only.tar.gz",
  [ValidatePattern('^[0-9a-fA-F]{64}$')]
  [string] $PythonSha256 = "92289fa6f7d1a60d0f2d16518af4e18061a6a2f9408876ff8b74a7c7e87c212b",
  [ValidatePattern('^\d+\.\d+\.\d+$')]
  [string] $Version = "4.2.0",
  [string] $WixVersion = "5.0.2",
  [string] $AndroidApk,
  [switch] $SkipBuild,
  [switch] $VerifyExtract
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$Here = $PSScriptRoot
$Root = (Resolve-Path (Join-Path $Here "..\..\..")).Path
$Out = Join-Path $Here "out"
$Dist = Join-Path $Root "dist"
$Work = Join-Path $Out $Version
$Stage = Join-Path $Work "stage"
$Check = Join-Path $Root "scripts\ci\check_nimwing.py"

if ($AndroidApk) {
  $Apk = Get-Item -LiteralPath $AndroidApk
  if ($Apk.PSIsContainer -or $Apk.Extension -ne ".apk") { throw "Specify the built Android .apk file." }
}

New-Item -ItemType Directory -Force -Path $Work, $Dist | Out-Null
function Remove-BuildDirectory([string]$Path) {
  if (!(Test-Path -LiteralPath $Path)) { return }
  $resolved = (Resolve-Path -LiteralPath $Path).Path
  if ($resolved -ne $Path -or !(($resolved).StartsWith("$Work\", [StringComparison]::OrdinalIgnoreCase))) {
    throw "Unexpected build directory: $resolved"
  }
  Remove-Item -LiteralPath $resolved -Recurse -Force
}
Remove-BuildDirectory $Stage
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
& $Python -I -m pip install --disable-pip-version-check --no-compile --no-warn-script-location --only-binary=:all: $Root
if ($LASTEXITCODE -ne 0) { throw "pip install of Nimwing failed" }

# Strip build-machine paths and non-portable caches
Get-ChildItem -Path (Join-Path $PyDir "Lib\site-packages") -Recurse -Filter "direct_url.json" | Remove-Item -Force
$PyScripts = Join-Path $PyDir "Scripts"
Remove-BuildDirectory $PyScripts
Get-ChildItem -Path $PyDir -Recurse -Directory -Filter "__pycache__" | ForEach-Object { Remove-BuildDirectory $_.FullName }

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

# Isolated runtime only. No IDE registration or real desktop/phone session.
& $Python -I -B $Check $Version
if ($LASTEXITCODE -ne 0) { throw "staged Nimwing check failed" }
if ($AndroidApk) {
  # This directory also holds build tools and the local signing key. Copy one file only.
  $DeliveryApk = Join-Path $Work "Nimwing-Controls-$Version.apk"
  Copy-Item -LiteralPath $Apk.FullName -Destination $DeliveryApk -Force
  & $Python -I -B $Check --apk $DeliveryApk
  if ($LASTEXITCODE -ne 0) { throw "invalid Android companion" }
}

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
$Msi = Join-Path $Work "Nimwing-$Version-x64.msi"
& $WixExe build (Join-Path $Here "Nimwing.wxs") -arch x64 -d "Version=$Version" -d "StageDir=$Stage" -o $Msi
if ($LASTEXITCODE -ne 0) { throw "wix build failed" }

if ($VerifyExtract) {
  Write-Host "5/5 Verifying MSI administrative extract, mobile adapters and stdio MCP"
  $VerifyDir = Join-Path $Work "msi-verify"
  Remove-BuildDirectory $VerifyDir
  New-Item -ItemType Directory -Force -Path $VerifyDir | Out-Null
  $LogFile = Join-Path $Work "msi-extract.log"
  $proc = Start-Process -FilePath "msiexec.exe" -ArgumentList @("/a", "`"$Msi`"", "/qn", "TARGETDIR=`"$VerifyDir`"", "/l*v", "`"$LogFile`"") -WindowStyle Hidden -Wait -PassThru
  if ($proc.ExitCode -ne 0) { throw "msiexec /a failed with exit $($proc.ExitCode). See $LogFile" }
  $ExtractedPy = Get-ChildItem -Path $VerifyDir -Recurse -Filter "python.exe" | Select-Object -First 1
  if (-not $ExtractedPy) { throw "Extracted MSI did not contain python.exe" }
  & $ExtractedPy.FullName -I -B $Check $Version --compare-stage $Stage
  if ($LASTEXITCODE -ne 0) { throw "Extracted MSI Nimwing check failed" }
  Remove-BuildDirectory $VerifyDir
}

# Replace only artifacts from this build after verification. Keep all older checksums.
$Artifacts = @($Msi)
if ($AndroidApk) { $Artifacts += $DeliveryApk }
$SumsPath = Join-Path $Dist "SHA256SUMS.txt"
$Sums = @()
if (Test-Path -LiteralPath $SumsPath) { $Sums = @(Get-Content -LiteralPath $SumsPath) }
foreach ($Source in $Artifacts) {
  $Name = Split-Path -Leaf $Source
  $Target = Join-Path $Dist $Name
  Copy-Item -LiteralPath $Source -Destination $Target -Force
  $Hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $Target).Hash.ToLowerInvariant()
  $Sums = @($Sums | Where-Object { $_ -notmatch ('^[a-f0-9]{64}\s+\*?' + [regex]::Escape($Name) + '$') })
  $Sums += "$Hash  $Name"
  Write-Host "Built:   $Target"
  Write-Host "SHA-256: $Hash"
}
Set-Content -LiteralPath $SumsPath -Value $Sums -Encoding ascii
Write-Host "Sums:    $SumsPath"
Write-Host "The MSI is unsigned. Nothing was installed or published."
