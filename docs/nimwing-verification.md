# Nimwing verification report

## 4.2.0 Windows x64 candidate

**Release blocked.** This December 16, 2026 candidate keeps the patched 4.1.0 installation, live IDE registrations and sign-in preference in place. The [task plan](nimwing-4.2-plan.md) separates automated checks from the attended release criteria. No speed improvement has been established. Experimental pointer pacing and preparation of Paint verification data remain disabled by default.

| Local artifact | SHA-256 |
| --- | --- |
| `Nimwing-4.2.0-x64.msi` (unsigned) | `3a64b146d267b31fd3f3c2167c2a368c3eada59c62355b7da511c93bfcc20f02` |

The source comparison rejected an earlier build when the checkout changed during packaging. This rebuild incorporates the later edits. Physical mouse movement pauses the task even over the bar after Resume. A read-only recheck leaves window focus alone. Correcting a client launcher path preserves its environment and timeouts. The separate Notepad typing experiment remains disabled by default.

### Checks performed

| Check | Result and scope |
| --- | --- |
| Automated suite | 2,268 passed and 89 skipped on Windows. Skips include platform-specific tests, unavailable fixtures and local dependencies. A separate run of the task, mobile and client tests with the bundled interpreter passed all 516 checks. The two counts overlap. |
| Packaging | All 7,787 extracted files matched the staged payload by SHA-256. Staged and extracted runtimes passed source checks, doctor, discovery of all 15 MCP tools, mobile routing and an 18-step Paint and Notepad preview. Windows Installer tables confirm both Start menu shortcuts, the upgrade family and the uninstall condition for the sign-in shortcut. |
| Tray and handoff | A real Windows notification icon ran with an idle test supervisor. Native menu creation, temporary shortcut creation and removal passed. A [separate stdio test](../scripts/ci/check_task_handoff.py) sent two requests to isolated workers. Both were deliberately declined. The supervisor opened three distinct authenticated listeners in sequence and shut down cleanly. No desktop input was armed. |
| Client registration | Temporary WorkBuddy AI, Codex, Claude Code, DeepSeek Harness and three Antigravity profiles passed direct stdio previews. All seven original fixture files were restored byte for byte. |
| Launch recovery | Simulated takeovers during enumeration, at dispatch, after dispatch, at binding and again during recovery reached 18 verified steps with one Paint launch. The 149 ms replay uses a synthetic clock. Tests also covered Stop, unknown delivery and recovery without a usable target identity. |
| Target selection | The [offline probe](tiptour.md) matched all nine expected decisions. Only a stable button and a stable button with a hidden duplicate reached the simulated input boundary. |
| Rollback rehearsal | A verified backup captured the patched runtime, seven IDE settings files and disabled sign-in. A disposable copy restored 11 runtime differences and one changed synthetic client setting after first refusing an unreviewed overwrite. All 7,782 runtime files matched the backup byte for byte. The final preview reported zero differences. |

### Remaining evidence

The [attended matrix](windows-tasks.md#release-checks) has 158 required rows across seven client profiles. Missing observations produce a blocked verdict. Start with the [WorkBuddy checklist and prompt](workbuddy-4.2.md). It requires two consecutive tasks using the shortcut and another pair after opt-in sign-in, with one approval per task and no terminal. Confirm physical takeover at first launch and mid-stroke, local Resume, verified strokes, the exact note and no duplicate actions. Repeat the applicable checks in every IDE.

The clean install, upgrade, uninstall and full rollback exercise requires a disposable interactive Windows profile. Administrative extraction and the file-level rehearsal do not establish those results. The timing limits and matched baseline comparisons also require live measurements. No candidate has been published.

## 4.1.0 Windows x64 candidate (historical)

**Release blocked.** Checked on December 16, 2026. The working Nimwing 3.0.0 installation and primary IDE registrations are unchanged. No build was installed over the working version or published. This candidate uses the existing native worker binaries and updated Python controller. Mobile components are unchanged.

| Artifact | SHA-256 |
| --- | --- |
| `dist/Nimwing-4.1.0-x64.msi` (unsigned) | `a9fca25260f77be9d2e7b3f97436b4175ccf70bb9742158260d99eab04698fb8` |

### Attended pilot

One pre-packaging development run through a standalone MCP client on Windows build 22621 received local approval. Nimwing opened Paint and verified all 15 strokes of the cat, reaching step 16 of 18 in **8.59 seconds** from approval. The first presentation acknowledgment was **64.19 ms** after approval. The longest measured gap between a verified step and the next ready action was **63.18 ms**. These values come from [the recorded monotonic events](verification/nimwing-4.1-pilot.json). They are specific to this partial run. Physical mouse takeover and independent visual timing were unmeasured.

Notepad showed an existing document and the controller could not confirm the intended foreground editor. It paused at the opening step, then the controller ended with an interrupted status. The exact cause of the interruption is unconfirmed. No note was typed or saved. The checkpoint reported step 16 verified and 17 pending. Recovery loaded that progress and ended without a new approval or input.

The candidate adds a foreground activation request and a verified New tab path when Windows restores a document. Automated tests cover rejection of the old editor, a single New tab click and the blank editor requirement. The revised behavior needs an attended retest. The controller will refuse ambiguous results. Never count this run as a completed two-app benchmark.

### Packaging and client checks

The staged runtime and administrative MSI extraction passed source comparison, dependency imports, doctor, 15-tool MCP discovery, Windows plan preview and phone routing checks. A harmless helper survived normal and abrupt requester exits in Windows tests. The test client's restricted child-process policy prevented an initial independent launch. Running a separate one-task host allowed the attended pilot. Client-specific process-tree termination and crash recovery still need live verification.

| IDE | Disposable registration and stdio preview | Live scenarios | Feedback, gap and takeover limits |
| --- | --- | --- | --- |
| Antigravity | Passed for primary, IDE and legacy profiles | Blocked | Unverified |
| Codex | Passed | Blocked | Unverified |
| WorkBuddy AI | Passed | Blocked | Unverified |
| Claude Code | Passed | Blocked | Unverified |
| DeepSeek Harness | Passed | Blocked | Unverified |

The disposable profile check restored all seven files byte for byte. It launched the candidate's stdio server directly. No live client was reconfigured, and a disposable per-user MSI install and uninstall drill remains outstanding.

The complete automated Windows run finished with **2,118 passed, 89 skipped and zero failures**. The first run could not find `sh` for five inherited installer tests. Adding Git's shell to that test process's PATH resolved all five and the complete rerun passed. The staged runtime also instantiated Windows UI Automation, started and closed the dormant input helper and round-tripped a temporary DPAPI-protected checkpoint. Ruff, dependency pins, workflow checks, the repository leak scan and SHA-256 verification passed.

### Remaining acceptance work

Run [the attended test matrix](windows-tasks.md#release-checks) in each IDE. Verify both cold and warm starts, scaling, window movement, tab changes, the restored-document case, interruptions, lost controls, disconnection, ownership, crash recovery, protected prompts and rollback. Every applicable measurement must meet its strict limit. The blank evidence file correctly produces a blocked result. A synthetic test, registration check or partial pilot cannot establish release readiness.

## 4.0.0 Windows x64 and experimental phone connections

Checked locally on Windows x64 on December 16, 2026. **Physical device acceptance is still open.** The installed 3.0.0 runtime and IDE registrations stayed in place. This build was extracted for testing. It was never installed over 3.0.0 or published.

| Local artifact | SHA-256 |
| --- | --- |
| `dist/Nimwing-4.0.0-x64.msi` (unsigned) | `a2d781e9bd872e6bbbbeac4ce956018f2cb0344bd9fde50a40df21b65c1e42a1` |
| `dist/Nimwing-Controls-4.0.0.apk` (optional, development signature) | `a0d23fe5f2ca1afc0696c3a4b0bf8f20a32518fe149e060faa0ec15ef6d3724c` |

The SHA-256 digests of both files and the previous Windows installer matched `dist/SHA256SUMS.txt`. A rebuild can produce different digests.

| Check | Result and scope |
| --- | --- |
| Python | 668 passed, 4 skipped, 1,497 deselected with `pytest -o addopts="" tests -k "mobile or nimwing or skydive"`. Skips covered two opt-in desktop fixtures, a symlink permission and an optional legacy REA integration. |
| Rust | 89 passed in the client core, Windows library and two worker binaries. Two interactive rendering checks were ignored. |
| Calculator over MCP | The real in-memory MCP server and benchmark completed `125 × 48 = 6000`, Pause, Resume and Stop using synthetic Android, iPhone USB and AirPlay screens, simulated input and a test operator. Separate benchmark tests cover Windows and partial or failed outcomes. |
| Windows package | Staging and administrative MSI extraction passed the isolated runtime check. Nimwing Python sources matched the checkout byte for byte. Doctor, all 15 stdio MCP tools, device selection fields and rejection of an invalid iPhone transport passed. |
| Android companion | JVM connection tests, APK contents and local signature checks passed. The companion adds Pause and Stop. No APK was installed on a device. |
| Other checks | Ruff lint and formatting, dependency pin, workflow and leak checks passed. The Windows OCR helper recognized a synthetic Calculator image. The [Orca setup example](orca.md) was checked locally. Orca itself was not installed or tested. |

### Still to verify

No Android or iPhone was detected for the attended benchmark. Run the [Calculator check](mobile.md#attended-calculator-check) on Windows, Android and iPhone, then follow the [acceptance checklist](mobile/spec.md) on physical hardware. Include real F8 approval, mouse and touch interruption, the marker, text entry, protected screens, device removal and recovery. Screen recognition can miss sensitive content. Test with disposable data.

The 4.0.0 clean install, in-place upgrade, uninstall, IDE reloads and real phone pairing still need separate checks. Results in the following section apply only to 3.0.0.

## Historical 3.0.0 Windows x64 report

Verification performed locally on Windows x64 on December 15, 2026. No builds, tags, or releases were published externally.

### Release artifact & checksum

- **Installer:** `dist/Nimwing-3.0.0-x64.msi` (unsigned local build)
- **Checksum file:** `dist/SHA256SUMS.txt`
- **SHA-256:** `db9c94a725a5b72c52e230f65fc662572adffd52e5896cf7426c25b1b607a7e3`
- **Bundled runtime:** Standalone CPython `3.13.18` (`x86_64-pc-windows-msvc-install_only`, SHA-256 `92289fa6f7d1a60d0f2d16518af4e18061a6a2f9408876ff8b74a7c7e87c212b`)
- **Native workers:** `nimwing-worker.exe`, `nimwing-fixture.exe` (Rust release build with `--remap-path-prefix`)
- **Packager:** WiX Toolset `5.0.2`, per-user scope (`%LOCALAPPDATA%\Programs\Nimwing`), zero ICE errors or warnings
- **Optional REA add-on:** Detected separately at `%LOCALAPPDATA%\Programs\REA` (`7.1.0`), not required for core installation

### Checks performed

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

### Rollback instructions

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
