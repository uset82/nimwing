# Read the compiled MSI in read-only mode. No product registration or custom action is run.
param(
    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string]$Version = "4.2.0"
)
$ErrorActionPreference = "Stop"
$dist = Join-Path $PSScriptRoot "..\..\dist"
$file = "Nimwing-$Version-x64.msi"
$path = (Resolve-Path -LiteralPath (Join-Path $dist $file)).Path
$hash = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
$sums = Get-Content -LiteralPath (Join-Path $dist "SHA256SUMS.txt")
if ($sums -notcontains "$hash  $file") { throw "Mismatched MSI checksum" }

$installer = New-Object -ComObject WindowsInstaller.Installer
$database = $installer.OpenDatabase($path, 0)
function Read-NimwingInstallerTable([string]$query) {
    $view = $database.OpenView($query)
    try {
        $null = $view.Execute()
        while ($entry = $view.Fetch()) { ,$entry }
    } finally {
        $null = $view.Close()
    }
}

$properties = @{}
foreach ($row in Read-NimwingInstallerTable 'SELECT * FROM Property') {
    $properties[$row.StringData(1)] = $row.StringData(2)
}
if ($properties.ProductVersion -ne $Version -or $properties.UpgradeCode -ne '{9F4E2B61-7D3A-4E8B-A15C-3E8D9B448008}') {
    throw "Unexpected version or upgrade family"
}

$expected = @{ "Nimwing" = "-I -m nimwing bar"; "Nimwing Task Host" = "-I -m nimwing task-tray" }
foreach ($row in Read-NimwingInstallerTable 'SELECT * FROM Shortcut') {
    $name = $row.StringData(3).Split('|')[-1]
    if ($row.StringData(2) -ne "ProgramMenuFolder" -or
        $row.StringData(5) -ne '[INSTALLFOLDER]runtime\python\pythonw.exe' -or
        -not $expected.ContainsKey($name) -or $row.StringData(6) -cne $expected[$name]) {
        throw "Unexpected MSI shortcut"
    }
    $expected.Remove($name)
}
if ($expected.Count) { throw "Missing Start menu shortcut" }
$sequence = @{}
foreach ($row in Read-NimwingInstallerTable 'SELECT * FROM InstallExecuteSequence') {
    $sequence[$row.StringData(1)] = $row
}
$cleanup = $sequence.RemoveOwnedTaskStartup
if (-not $cleanup -or -not $sequence.RemoveFiles -or
    $cleanup.StringData(2) -ne 'Installed AND REMOVE="ALL" AND NOT UPGRADINGPRODUCTCODE' -or
    $cleanup.IntegerData(3) -ge $sequence.RemoveFiles.IntegerData(3)) {
    throw "Unexpected task host shortcut cleanup sequence"
}
Write-Output "Verified $file checksum, upgrade family, Start menu targets and uninstall condition."
