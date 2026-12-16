# Build from this checkout and install Nimwing 4.2.0 for the current Windows user.
[CmdletBinding()]
param(
    [switch] $RegisterClients,
    [switch] $MigrateData,
    [switch] $SkipBuild,
    [switch] $StageOnly
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$install = Join-Path $env:LOCALAPPDATA 'Programs\Nimwing'
if ($StageOnly) {
    if ($RegisterClients) { throw 'A staged build cannot register IDEs.' }
    $install = Join-Path $env:LOCALAPPDATA 'Programs\Nimwing-Releases\4.2.0'
}
$py = Join-Path $install 'Scripts\python.exe'
$pyw = Join-Path $install 'Scripts\pythonw.exe'
$ico = Join-Path $install 'nimwing.ico'
$native = Join-Path $install 'Scripts\nimwing-worker.exe'
$release = Join-Path $root 'clients\target\release\nimwing-worker.exe'
$testWindow = Join-Path $root 'clients\target\release\nimwing-fixture.exe'
$installedTest = Join-Path $install 'Scripts\nimwing-fixture.exe'
$bin = Join-Path $HOME '.local\bin'
$launcher = Join-Path $bin 'nimwing.cmd'
$compatLauncher = Join-Path $bin 'skydive.cmd'
$shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'Nimwing.lnk'
$taskShortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'Nimwing Task Host.lnk'
$marker = Join-Path $install 'nimwing-install.txt'
$owner = 'Nimwing for Windows'
$legacyOwner = 'SkyDive for Windows / Freefall'
$wsh = New-Object -ComObject WScript.Shell

function Assert-NimwingExit([string]$Phase) {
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
$taskLink = $wsh.CreateShortcut($taskShortcut)
if (!$StageOnly -and (Test-Path -LiteralPath $taskShortcut) -and
    ($taskLink.TargetPath -ne $pyw -or $taskLink.Arguments -ne '-I -m nimwing task-tray')) {
    throw "A different shortcut exists at $taskShortcut."
}
if (!$SkipBuild) {
    $cargoHome = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $HOME '.cargo' }
    $env:RUSTFLAGS = "--remap-path-prefix=$root=nimwing --remap-path-prefix=$cargoHome=cargo"
    try {
        cargo build --manifest-path "$root\clients\Cargo.toml" --locked --release -p freefall-windows --bin nimwing-worker --bin nimwing-fixture
        Assert-NimwingExit 'Native build'
    } finally {
        Remove-Item Env:RUSTFLAGS -ErrorAction SilentlyContinue
    }
}
if (!(Test-Path -LiteralPath $release)) { throw 'Missing release nimwing-worker.exe' }
if (!(Test-Path -LiteralPath $testWindow)) { throw 'Missing release nimwing-fixture.exe' }
if (!(Test-Path -LiteralPath $py)) {
    uv venv $install --python 3.13
    Assert-NimwingExit 'Python environment'
    Set-Content -LiteralPath $marker -Value $owner -Encoding ascii
}
uv pip install --python $py --reinstall-package nimwing $root
Assert-NimwingExit 'Windows package'
if (!(Test-Path -LiteralPath $native) -or ((Get-FileHash $native).Hash -ne (Get-FileHash $release).Hash)) {
    Copy-Item -LiteralPath $release -Destination $native -Force
}
if (!(Test-Path -LiteralPath $installedTest) -or ((Get-FileHash $installedTest).Hash -ne (Get-FileHash $testWindow).Hash)) {
    Copy-Item -LiteralPath $testWindow -Destination $installedTest -Force
}
Copy-Item -LiteralPath "$root\LICENSE" -Destination "$install\LICENSE.txt" -Force
& $py -I "$PSScriptRoot\nimwing_icon.py" $ico
Assert-NimwingExit 'Windows icon'
& $py -I -m nimwing doctor
Assert-NimwingExit 'Native preview test'
if ($StageOnly) {
    Write-Output "Staged Nimwing in $install. No launchers or IDE settings changed."
    return
}
New-Item -ItemType Directory -Path $bin -Force | Out-Null
$body = @'
@echo off
rem Nimwing for Windows
if "%~1"=="" goto gui
if /i "%~1"=="bar" goto gui
"%LOCALAPPDATA%\Programs\Nimwing\Scripts\python.exe" -I -m nimwing %*
exit /b %errorlevel%
:gui
start "" "%LOCALAPPDATA%\Programs\Nimwing\Scripts\pythonw.exe" -I -m nimwing bar
'@
Set-Content -LiteralPath $launcher -Value $body -Encoding ascii

# Temporary compatibility wrapper for `skydive` -> `nimwing`
if (!(Test-Path -LiteralPath $compatLauncher) -or
    (Select-String -LiteralPath $compatLauncher -SimpleMatch $legacyOwner -Quiet) -or
    (Select-String -LiteralPath $compatLauncher -SimpleMatch $owner -Quiet)) {
    $compatBody = @'
@echo off
rem Nimwing for Windows (temporary skydive compatibility alias)
if "%~1"=="" goto gui
if /i "%~1"=="bar" goto gui
"%LOCALAPPDATA%\Programs\Nimwing\Scripts\python.exe" -I -m freefall.skydive %*
exit /b %errorlevel%
:gui
start "" "%LOCALAPPDATA%\Programs\Nimwing\Scripts\pythonw.exe" -I -m nimwing bar
'@
    Set-Content -LiteralPath $compatLauncher -Value $compatBody -Encoding ascii
}

$link.TargetPath = $pyw
$link.Arguments = '-I -m nimwing bar'
$link.WorkingDirectory = $install
$link.Description = 'Nimwing — Your AI has hands now.'
$link.IconLocation = "$ico,0"
$link.Save()
$taskLink.TargetPath = $pyw
$taskLink.Arguments = '-I -m nimwing task-tray'
$taskLink.WorkingDirectory = $install
$taskLink.Description = 'Receive locally reviewed Windows tasks from your IDE'
$taskLink.IconLocation = "$ico,0"
$taskLink.Save()
Write-Output "Installed $shortcut, $taskShortcut and $launcher"

if ($MigrateData) {
    & $py -I -m nimwing migrate --apply
    Assert-NimwingExit 'Data migration'
}
if ($RegisterClients) {
    $backupDir = Join-Path $env:LOCALAPPDATA 'Programs\Nimwing-Releases\client-backups'
    & $py -I "$PSScriptRoot\nimwing_clients.py" --python $py --backup-dir $backupDir --apply --verify
    Assert-NimwingExit 'Client registration'
}
