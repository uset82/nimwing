# Installing, Upgrading, and Uninstalling Nimwing (Windows x64)

Nimwing distributes as a standalone per-user Windows Installer package (`Nimwing-3.0.0-x64.msi`) that bundles its own CPython 3.13 x64 runtime, pinned Windows dependencies, and native Rust workers (`nimwing-worker.exe` and `nimwing-fixture.exe`). **End users do not need Python or Rust installed.**

## 1. Verify the SHA-256 checksum

Before installing `Nimwing-3.0.0-x64.msi`, verify its SHA-256 hash against `SHA256SUMS.txt`:

```powershell
Get-FileHash .\dist\Nimwing-3.0.0-x64.msi -Algorithm SHA256
Get-Content .\dist\SHA256SUMS.txt
```

Confirm the two 64-character hex digests match identically.

## 2. Clean installation (per-user, no administrator rights required)

Interactive installation:

```powershell
msiexec /i .\dist\Nimwing-3.0.0-x64.msi
```

Silent installation with log:

```powershell
msiexec /i .\dist\Nimwing-3.0.0-x64.msi /qn /l*v nimwing-install.log
```

The installer places files in `%LOCALAPPDATA%\Programs\Nimwing`:

- `runtime\python\` — bundled standalone CPython 3.13 + Nimwing package
- `bin\nimwing-worker.exe`, `bin\nimwing-fixture.exe` — native Windows UIA/capture workers
- `bin\nimwing.cmd` (and temporary `bin\skydive.cmd` compatibility alias) — added to user `PATH`
- `nimwing.ico` and Start Menu shortcut **Nimwing**
- `share\nimwing\rea-reconstruct\` — Nimwing Studio scaffold & case-comparison helpers
- `scripts\nimwing_clients.py` — IDE MCP registration & migration tool

Open a new PowerShell window and verify:

```powershell
nimwing doctor
```

## 3. Register your AI clients (no duplicate servers)

To register `nimwing` across Codex, Claude Code, WorkBuddy AI, Antigravity, and DeepSeek Harness (replacing any legacy `skydive` entry in-place and saving byte-exact backups):

```powershell
nimwing register-clients --apply --verify
```

To target specific clients only:

```powershell
nimwing register-clients --client Antigravity --client Codex --apply --verify
```

Reload each IDE after registration so it discovers all 15 `nimwing_*` tools and version `3.0.0`.

## 4. Configure free OpenRouter voice & advisors (optional)

```powershell
nimwing setup-key
```

This stores a dedicated OpenRouter key in Windows Credential Manager under `Nimwing/OpenRouter/free`. No network request is made during setup.

## 5. Optional REA add-on

Static analysis of JavaScript apps, `.asar` archives, and Windows PE binaries (`nimwing_rea`) uses an optional local installation of REA under `%LOCALAPPDATA%\Programs\REA`. Nimwing desktop control, voice, teams, and Nimwing Studio project creation work without REA installed.

## 6. Upgrade, Uninstall, and Rollback

### Upgrade

Run the newer `Nimwing-<version>-x64.msi`. Windows Installer performs an in-place major upgrade while preserving `%USERPROFILE%\PROYECTOS\Nimwing Studio` and your credentials.

### Uninstall

Uninstall via **Windows Settings → Apps → Installed apps → Nimwing**, or from PowerShell:

```powershell
msiexec /x .\dist\Nimwing-3.0.0-x64.msi /qn
```

Uninstalling removes `%LOCALAPPDATA%\Programs\Nimwing`, the Start Menu shortcut, and the user `PATH` entry. Your projects in `%USERPROFILE%\PROYECTOS\Nimwing Studio` and Windows Credential Manager entries are preserved.

### Rollback to legacy SkyDive 2.2.0

If you migrated from SkyDive 2.2.0 using the local migration scripts:

1. Restore IDE client registrations from the backup manifest printed during migration:
   ```powershell
   python scripts\nimwing_clients.py --rollback "<path-to-clients-backup-manifest.json>"
   ```
2. Optionally roll back unmodified migrated files in Nimwing Studio (legacy `SkyDive Studio` and `SkyDive/OpenRouter/free` are never deleted during migration):
   ```powershell
   nimwing migrate --rollback
   ```
3. Restore legacy `skydive.cmd` and `SkyDive.lnk` from `%LOCALAPPDATA%\Programs\Nimwing-Releases\skydive-backup-*` if desired, then reload your IDEs.

## 7. Building the MSI from source

```powershell
powershell -ExecutionPolicy Bypass -File .\clients\windows\packaging\build-msi.ps1 -Version 3.0.0 -VerifyExtract
```

This builds `dist\Nimwing-3.0.0-x64.msi`, writes `dist\SHA256SUMS.txt`, checks that zero build-machine or personal paths remain in the staged tree, and verifies an administrative extraction with `nimwing doctor`. Nothing is signed or published externally.
