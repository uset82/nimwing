# Nimwing 3.0.0 for Windows x64 — Verification Report

Verification performed locally on Windows x64 on December 15, 2026. No builds, tags, or releases were published externally.

## Release artifact & checksum

- **Installer:** `dist/Nimwing-3.0.0-x64.msi` (unsigned local build)
- **Checksum file:** `dist/SHA256SUMS.txt`
- **SHA-256:** `db9c94a725a5b72c52e230f65fc662572adffd52e5896cf7426c25b1b607a7e3`
- **Bundled runtime:** Standalone CPython `3.13.18` (`x86_64-pc-windows-msvc-install_only`, SHA-256 `92289fa6f7d1a60d0f2d16518af4e18061a6a2f9408876ff8b74a7c7e87c212b`)
- **Native workers:** `nimwing-worker.exe`, `nimwing-fixture.exe` (Rust release build with `--remap-path-prefix`)
- **Packager:** WiX Toolset `5.0.2`, per-user scope (`%LOCALAPPDATA%\Programs\Nimwing`), zero ICE errors or warnings
- **Optional REA add-on:** Detected separately at `%LOCALAPPDATA%\Programs\REA` (`7.1.0`), not required for core installation

## Checks performed

| Check | Result | Details |
| --- | --- | --- |
| Python test suite | **348 passed, 4 skipped** | Covers brand constants/assets, README links/sections, 5-client migration & rollback, reversible Studio migration, desktop screen/overlay/native hooks, OpenRouter free pricing & Nadine voice, and teams |
| Rust unit tests | **89 passed, 0 failed** | `freefall-client-core` (22), `freefall-windows` lib (45), `nimwing-worker` (11), `skydive-worker` compat (11); 0 warnings |
| CI & security gates | **Pass** | `pins: ok`, `leaks: ok`, `workflows: ok`; 0 machine paths, credentials, or personal emails across 213 public files and the staged MSI tree |
| MSI clean install | **Pass** | `msiexec /i Nimwing-3.0.0-x64.msi /qn` installed to `%LOCALAPPDATA%\Programs\Nimwing`; `nimwing doctor` returned `ok: true`, `version: "3.0.0"`, `python: "3.13.18"` |
| MSI in-place upgrade | **Pass** | Reinstall/upgrade over live MSI succeeded with `nimwing doctor` passing |
| MSI clean uninstall | **Pass** | `msiexec /x Nimwing-3.0.0-x64.msi /qn` removed `%LOCALAPPDATA%\Programs\Nimwing` while leaving legacy `%LOCALAPPDATA%\Programs\SkyDive` intact |
| Administrative extract check | **Pass** | `msiexec /a` extracted cleanly and passed standalone `nimwing doctor` |
| 5-client MCP migration | **Pass** | Codex, Claude Code, DeepSeek Harness, WorkBuddy AI, and Antigravity updated in-place from `skydive` to `nimwing` with 0 duplicate servers, byte-exact `.bak` copies, and a rollback manifest |
| MCP stdio discovery | **Pass** | Fresh stdio handshake returned **15 `nimwing_*` tools** and `version: "3.0.0"` |
| Preserved projects & teams | **Pass** | Reversible migration copied 18 files from `%USERPROFILE%\PROYECTOS\SkyDive Studio` to `%USERPROFILE%\PROYECTOS\Nimwing Studio`; legacy project `dive-regional-snapshot-45b59461a2` verified (`integrity_match: true`, `changed: []`) and both completed teams (`3/3` and `2/2`) survived intact |
| OpenRouter free Nadine voice | **Pass** | Credential migrated cleanly to `Nimwing/OpenRouter/free` (preserving `SkyDive/OpenRouter/free`); live unauthenticated catalog and HeyGen endpoint zero-price check passed for `heygen/heygen-voice-1-turbo:free` + `nadine` |
| Floating bar, marker & pause/resume | **Pass** | Real Win32 layered overlay launched on `DISPLAY1`, reported `capture_excluded: true` (`SetWindowDisplayAffinity`), rendered Nimwing's winged infinity-cursor emblem, transitioned across `preview` → `paused` → `active` with marker coordinates, and closed cleanly |
| Clean-copy README & CLI check | **Pass** | Copied public docs and assets to a clean temp directory; verified all 12 local README links/images, `nimwing --version`, `nimwing demo`, and temporary `skydive --version` compatibility alias |

## Rollback instructions

All backups were stored locally without altering legacy SkyDive files or credentials:

1. Restore IDE registrations back to SkyDive 2.2.0:
   ```powershell
   python scripts\nimwing_clients.py --rollback "%LOCALAPPDATA%\Programs\Nimwing-Releases\client-backups\clients-backup-20261215-223323-493a9579.json"
   ```
2. Optionally remove unmodified migrated copies from Nimwing Studio (legacy `%USERPROFILE%\PROYECTOS\SkyDive Studio` and `SkyDive/OpenRouter/free` remain intact):
   ```powershell
   nimwing migrate --rollback
   ```
3. Uninstall Nimwing MSI if desired (`msiexec /x dist\Nimwing-3.0.0-x64.msi /qn`) and restore legacy `skydive.cmd` / `SkyDive.lnk` from `%LOCALAPPDATA%\Programs\Nimwing-Releases\skydive-backup-*`.
4. Reload affected IDEs.
