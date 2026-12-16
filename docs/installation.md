# Installing, Upgrading, and Uninstalling Nimwing (Windows x64)

Nimwing ships as a per-user Windows Installer package (`Nimwing-4.2.0-x64.msi`) with CPython 3.13 x64, pinned Windows dependencies and native Rust workers (`nimwing-worker.exe` and `nimwing-fixture.exe`). **End users do not need Python or Rust installed.** The MSI installs software on Windows only. Android and iPhone connections require [separate setup](mobile.md).

## 1. Verify the SHA-256 checksum

Before installing, compare each file's SHA-256 hash with its entry in `SHA256SUMS.txt`.

```powershell
Get-FileHash .\dist\Nimwing-4.2.0-x64.msi -Algorithm SHA256
Get-Content .\dist\SHA256SUMS.txt
```

Confirm the 64-character hex digests match. This Windows candidate has no new Android companion. If using the optional Android companion, verify its own checksum separately.

**4.2.0 is a test candidate.** Use an isolated runtime or disposable user profile for [task acceptance and rollback](windows-tasks.md). Leave your working installation in place until all five IDEs pass.

## 2. Clean installation (per-user, no administrator rights required)

For an interactive installation, run the MSI from PowerShell.

```powershell
msiexec /i .\dist\Nimwing-4.2.0-x64.msi
```

For a silent installation with a log, add `/qn` and `/l*v`.

```powershell
msiexec /i .\dist\Nimwing-4.2.0-x64.msi /qn /l*v nimwing-install.log
```

The installer uses `%LOCALAPPDATA%\Programs\Nimwing` for the following files.

- `runtime\python\` — bundled standalone CPython 3.13 + Nimwing package
- `bin\nimwing-worker.exe`, `bin\nimwing-fixture.exe` — native Windows UIA/capture workers
- `bin\nimwing.cmd` (and temporary `bin\skydive.cmd` compatibility alias) — added to user `PATH`
- `nimwing.ico` and Start menu shortcuts **Nimwing** and **Nimwing Task Host**
- `share\nimwing\rea-reconstruct\` — Nimwing Studio scaffold & case-comparison helpers
- `scripts\nimwing_clients.py` — IDE MCP registration & migration tool

Open a new PowerShell window to check the installation.

```powershell
nimwing doctor
```

For WorkBuddy or another IDE that closes its child processes, open **Nimwing Task Host** once from Start under the same Windows login. Its tray icon shows when the host is waiting. **Start at sign-in** is optional and off by default. Each task still needs local approval. See [host status and recovery](windows-tasks.md).

## 3. Register your AI clients (no duplicate servers)

Register `nimwing` across Codex, Claude Code, WorkBuddy AI, Antigravity and DeepSeek Harness. This command replaces any legacy `skydive` entry in place and saves byte-exact backups.

```powershell
nimwing register-clients --apply --verify
```

To target specific clients, list them individually.

```powershell
nimwing register-clients --client Antigravity --client Codex --apply --verify
```

Reload each IDE after registration so it discovers all 15 `nimwing_*` tools and version `4.2.0`. The same registration covers phones.

### Optional phone setup

Choose one connection in the [phone guide](mobile.md). Set the required environment variables where your IDE launches the MCP server and restart the IDE after changing them. `nimwing doctor` reports available mobile dependencies. A successful Windows check alone cannot confirm a working phone session.

| Phone | Install or configure separately |
| --- | --- |
| [Android](mobile.md#android-over-adb) | Android SDK Platform-Tools and an authorized device. The Android controls APK and scrcpy are optional. |
| [iPhone over USB](mobile.md#iphone-over-usb) | Apple Mobile Device drivers, Appium XCUITest, a RemoteXPC tunnel and a signed WebDriverAgent on a development iPhone. |
| [iPhone over AirPlay](mobile.md#iphone-over-airplay) | Manina on Windows, a paired iPhone, AssistiveTouch, Bluetooth and screen mirroring. |

Phone support is experimental. Real-device checks remain pending. Keep the Windows preview visible for review, **Pause**, **Resume** and **Stop**.

## 4. Configure free OpenRouter voice & advisors (optional)

```powershell
nimwing setup-key
```

This stores a dedicated OpenRouter key in Windows Credential Manager under `Nimwing/OpenRouter/free`. No network request is made during setup.

## 5. Optional REA add-on

Static analysis of JavaScript apps, `.asar` archives, and Windows PE binaries (`nimwing_rea`) uses an optional local installation of REA under `%LOCALAPPDATA%\Programs\REA`. Nimwing desktop control, voice, teams, and Nimwing Studio project creation work without REA installed.

## 6. Upgrade, Uninstall, and Rollback

### Upgrade

Stop all sessions, close Nimwing and exit the IDEs. Run the newer `Nimwing-<version>-x64.msi`. Windows Installer performs an in-place major upgrade while preserving `%USERPROFILE%\PROYECTOS\Nimwing Studio` and your credentials. Recheck `nimwing doctor` and reload your clients so they discover the new device arguments.

### Uninstall

Use **Windows Settings → Apps → Installed apps → Nimwing** or run the uninstall command from PowerShell.

```powershell
msiexec /x .\dist\Nimwing-4.2.0-x64.msi /qn
```

Before uninstalling, stop tasks on the floating bar, wait for input release and exit the tray. Uninstall targets the installed files in `%LOCALAPPDATA%\Programs\Nimwing`, both Start menu shortcuts and the user `PATH` entry. It checks the ownership of the optional sign-in shortcut before removing it. Verify cleanup in the disposable profile. Projects in `%USERPROFILE%\PROYECTOS\Nimwing Studio` and Windows Credential Manager entries are separate.

Phone software, device authorizations and external services are separate. [End mirroring and stop phone services](mobile.md#take-over-and-disconnect), then remove any optional companion on the phone if you no longer need it.

### Preserve a patched 4.1.0 installation

Before a test upgrade, close the IDE servers and the tray. Use the checkout's development Python outside the installation. Keep the original 4.1.0 MSI and the backup ID printed by the first command.

```powershell
.\.venv\Scripts\python.exe -B scripts\nimwing_task_backup.py create
.\.venv\Scripts\python.exe -B scripts\nimwing_task_backup.py verify <backup-id>
```

Replace `<backup-id>` with the printed ID. The backup keeps the installed runtime in a ZIP and seals the IDE settings, sign-in preference and archive digest with Windows DPAPI. Keep this directory private. The same Windows account and installation path are required. The backup excludes task approvals and live channels.

To roll back, stop the task, wait for release, exit the tray and IDE servers, uninstall the candidate, then reinstall the verified original 4.1.0 MSI. Preview the differences before applying them.

```powershell
.\.venv\Scripts\python.exe -B scripts\nimwing_task_backup.py restore <backup-id>
.\.venv\Scripts\python.exe -B scripts\nimwing_task_backup.py restore <backup-id> --apply
```

If a profile or sign-in shortcut changed, review the differences first. Only add `--replace-settings` to the apply command when restoring those saved settings is intended. The script makes a pre-restore backup for this case. Repeat the preview and require zero differences. Confirm that the candidate tray and listeners have exited, check the prior version and tools in each IDE, and verify a new task still requires local approval.

### Rollback to legacy SkyDive 2.2.0

These steps cover systems migrated from SkyDive 2.2.0 using the local migration scripts.

1. Restore IDE client registrations from the backup manifest printed during migration.
   ```powershell
   python scripts\nimwing_clients.py --rollback "<path-to-clients-backup-manifest.json>"
   ```
2. Optionally roll back unmodified migrated files in Nimwing Studio. Migration keeps the legacy `SkyDive Studio` and `SkyDive/OpenRouter/free` entries.
   ```powershell
   nimwing migrate --rollback
   ```
3. Restore legacy `skydive.cmd` and `SkyDive.lnk` from `%LOCALAPPDATA%\Programs\Nimwing-Releases\skydive-backup-*` if desired, then reload your IDEs.

## 7. Building the MSI from source

```powershell
powershell -ExecutionPolicy Bypass -File .\clients\windows\packaging\build-msi.ps1 -Version 4.2.0 -VerifyExtract
```

This builds `dist\Nimwing-4.2.0-x64.msi`, writes `dist\SHA256SUMS.txt`, checks the staged tree for build-machine or personal paths and verifies an administrative extraction with `nimwing doctor`. The MSI is unsigned. The script does not publish it.

To package the Android companion alongside the MSI, install the [Android build prerequisites](../android/README.md) and run the following from the repository root.

```powershell
python .\android\build.py
powershell -ExecutionPolicy Bypass -File .\clients\windows\packaging\build-msi.ps1 -Version 4.2.0 -VerifyExtract -AndroidApk .\build\android\Nimwing-Controls.apk
```

This adds `dist\Nimwing-Controls-4.2.0.apk` to the distribution and checksum file. The APK uses a local development signing key. A different builder's key can require a manual uninstall of the older Android companion before installation.
