# Build from this checkout and register a per-user Windows installation.
[CmdletBinding()]
param([switch] $RegisterClients, [switch] $SkipBuild, [switch] $StageOnly)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$install = Join-Path $env:LOCALAPPDATA 'Programs\SkyDive'
if ($StageOnly) {
    if ($RegisterClients) { throw 'A staged build cannot register IDEs.' }
    $install = Join-Path $env:LOCALAPPDATA 'Programs\SkyDive-Releases\2.2.0'
}
$py = Join-Path $install 'Scripts\python.exe'
$pyw = Join-Path $install 'Scripts\pythonw.exe'
$ico = Join-Path $install 'skydive.ico'
$native = Join-Path $install 'Scripts\skydive-worker.exe'
$release = Join-Path $root 'clients\target\release\skydive-worker.exe'
$testWindow = Join-Path $root 'clients\target\release\freefall-fixture.exe'
$installedTest = Join-Path $install 'Scripts\freefall-fixture.exe'
$bin = Join-Path $HOME '.local\bin'
$launcher = Join-Path $bin 'skydive.cmd'
$shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'SkyDive.lnk'
$marker = Join-Path $install 'skydive-install.txt'
$owner = 'SkyDive for Windows / Freefall'
$wsh = New-Object -ComObject WScript.Shell

function Assert-SkyDiveExit([string]$Phase) {
    if ($LASTEXITCODE -ne 0) { throw "$Phase failed (exit $LASTEXITCODE)" }
}

if ((Test-Path -LiteralPath $install) -and
    (!(Test-Path -LiteralPath $marker) -or (Get-Content -LiteralPath $marker -TotalCount 1) -ne $owner)) {
    throw "An unrelated install already occupies $install."
}
if ((Test-Path -LiteralPath $launcher) -and !(Select-String -LiteralPath $launcher -SimpleMatch $owner -Quiet)) {
    throw "A different launcher exists at $launcher."
}
$link = $wsh.CreateShortcut($shortcut)
if (!$StageOnly -and (Test-Path -LiteralPath $shortcut) -and $link.TargetPath -ne $pyw) {
    throw "A different shortcut exists at $shortcut."
}
if (!$SkipBuild) {
    cargo build --manifest-path "$root\clients\Cargo.toml" --locked --release -p freefall-windows --bin skydive-worker --bin freefall-fixture
    Assert-SkyDiveExit 'Native build'
}
if (!(Test-Path -LiteralPath $release)) { throw 'Missing release worker' }
if (!(Test-Path -LiteralPath $testWindow)) { throw 'Missing release test window' }
if (!(Test-Path -LiteralPath $py)) {
    uv venv $install --python 3.13
    Assert-SkyDiveExit 'Python environment'
    Set-Content -LiteralPath $marker -Value $owner -Encoding ascii
}
uv pip install --python $py --reinstall-package freefall $root 'pyyaml==6.0.3'
Assert-SkyDiveExit 'Windows package'
if (!(Test-Path -LiteralPath $native) -or ((Get-FileHash $native).Hash -ne (Get-FileHash $release).Hash)) {
    Copy-Item -LiteralPath $release -Destination $native -Force
}
if (!(Test-Path -LiteralPath $installedTest) -or ((Get-FileHash $installedTest).Hash -ne (Get-FileHash $testWindow).Hash)) {
    Copy-Item -LiteralPath $testWindow -Destination $installedTest -Force
}
Copy-Item -LiteralPath "$root\LICENSE" -Destination "$install\LICENSE.txt" -Force
& $py -I "$PSScriptRoot\skydive_icon.py" $ico
Assert-SkyDiveExit 'Windows icon'
& $py -I -m freefall.skydive doctor
Assert-SkyDiveExit 'Native preview test'
if ($StageOnly) {
    Write-Output "Staged SkyDive in $install. No launchers or IDE settings changed."
    return
}
New-Item -ItemType Directory -Path $bin -Force | Out-Null
$body = @'
@echo off
rem SkyDive for Windows / Freefall
if "%~1"=="" goto gui
if /i "%~1"=="bar" goto gui
"%LOCALAPPDATA%\Programs\SkyDive\Scripts\python.exe" -I -m freefall.skydive %*
exit /b %errorlevel%
:gui
start "" "%LOCALAPPDATA%\Programs\SkyDive\Scripts\pythonw.exe" -I -m freefall.skydive bar
'@
Set-Content -LiteralPath $launcher -Value $body -Encoding ascii
$link.TargetPath = $pyw
$link.Arguments = '-I -m freefall.skydive bar'
$link.WorkingDirectory = $install
$link.Description = 'SkyDive for Windows'
$link.IconLocation = "$ico,0"
$link.Save()
Write-Output "Installed $shortcut and $launcher"
if ($RegisterClients) {
    & $py -I "$PSScriptRoot\skydive_clients.py" --python $py --apply --verify
    Assert-SkyDiveExit 'Client registration'
}
