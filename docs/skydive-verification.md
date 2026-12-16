# SkyDive 2.2.0 for Windows · verification report

The installed launcher reports **2.2.0** and exposes **15 MCP tools**. The existing app-only worker passed a real typing, read-back, click and cleanup test. Desktop mode needs an attended trial in each IDE. The checks below were performed on December 15, 2026.

## OpenRouter speech update

- **Free route.** The public [speech catalog](https://openrouter.ai/api/v1/models?output_modalities=speech) and [HeyGen provider listing](https://openrouter.ai/api/v1/models/heygen/heygen-voice-1-turbo:free/endpoints) both listed zero prices for `heygen/heygen-voice-1-turbo:free`. The standard model had a nonzero price. The client allows only the explicit free model and its single HeyGen provider.
- **Live sample.** Nadine synthesized one generic test sentence. The result was 435,964 bytes of 44.1 kHz mono PCM16, about 4.94 seconds. The individual generation receipt was unavailable. Two subsequent metadata checks showed zero cumulative spend and zero external provider key usage on the configured OpenRouter key. The sample was saved separately in the user's SkyDive Studio voice samples folder. Routine playback stays in memory.
- **Windows playback.** A fresh stdio MCP connection to the installed SkyDive 2.2.0 server completed one Nadine greeting after local approval. The tool reported successful playback, one generation, a zero-price check and no microphone access. Desktop control remained disconnected. The individual cost receipt was unavailable. OpenRouter reported zero usage on the configured key afterward.
- **Antigravity IDE.** Restarting only the SkyDive connector under Plugins → Installed → MCP Servers replaced its older process. Antigravity then showed Ready with 15 tools and a refreshed voice definition naming Nadine and HeyGen. The greeting test used a separate MCP connection to the same installation.
- **Checks.** 410 tests passed. Two opt-in desktop fixture tests were excluded while another desktop session was active. One symlink test was skipped. Ruff checked 44 files. Upgrade and rollback passed in isolation. The update ran after the active session released ownership. Fresh stdio handshakes verified all five client registrations, the new default, ten cloud voices, no automatic fallback and rejection of an unknown voice.

## Earlier 2.1.0 free model and offline voice update

The update and rollback passed in isolation. All five existing user registrations matched the installed launcher. Fresh stdio connections confirmed version 2.1.0, 15 tools and the three completed WorkBuddy tasks. The user reported a mouse-triggered pause in an older 2.0.0 process. No IDE was restarted automatically.

- **353 Python tests passed, one skipped** on the full rerun. The first run selected the covered-window preview in a disposable test that expected a direct highlight. The isolated symlink test was skipped because the Windows account cannot create symlinks. Ruff checked 40 files.
- **Pricing.** The installed MCP fetched the unauthenticated catalog and selected 10 eligible named models plus the free router. No generation or authenticated request was made. Tests used simulated provider responses to check price changes, invalid and incomplete data, duplicate IDs, redirect and network failures, model selection per task, disabled paid fallback and web search, quotas, zero-cost receipts, task recovery and cancellation. A missing or unexpected cost can only be detected after the request. This is not an account-wide spending control.
- **Credentials.** Setup and the Windows credential reader were exercised using a mocked vault and synthetic inputs only. An installed status check found no configured replacement key.
- **Voice.** Both Microsoft David and Zira synthesized a sentence into memory using SAPI. The English US desktop recognizer is installed. No speaker playback or microphone recording took place. Automated tests used simulated audio devices, including stop and transcript cancellation.

## Prior 2.0.1 update from 2.0.0

Fresh stdio handshakes returned version 2.0.1. All five registrations still match the shared launcher. A disconnected, simulated fixture in the installed package accepted `POINT TO #1` in background mode and returned `preview=true`. The IDE profiles and native binaries stayed unchanged. The client-specific checks below are from the original 2.0.0 rollout.

The [OpenSky comparison](opensky/spec.md) led to checks for immediate and delayed visual changes, a display that stays unchanged, an update while awaiting approval, a camera failure, takeover after sending input and a partial send. The tests used synthetic screens. They also checked a second monitor, duplicate operation IDs and the absence of image attachments in the result. The new action feedback has not been measured against live desktop input.

## Client checks

| Client | Verified locally | Remaining live checks |
| --- | --- | --- |
| WorkBuddy AI 5.12.5.0 | Its existing user registration matches the installed launcher. A fresh stdio connection exposes 14 tools. | Reload the connector. Check image receipt, approval, input, takeover and creation from a fresh chat. |
| Codex CLI 0.153.4 | An isolated app-server thread using the registered launcher discovered 14 tools and called status, demo and team status. Its configuration reader returned 128 for the subagent limit. | The original Desktop chat cached nine tools. Check a fresh chat and the two live tasks. |
| Antigravity CLI 1.5.10, App 2.37.0 and IDE 2.10.0 installed | The CLI reports the server enabled in the shared user configuration. The previous JSON was backed up. | Verify discovery in the graphical clients, then perform the two tasks. No duplicate entries were added to the legacy files. |
| Claude Code 2.1.332 | The CLI reports the registered server connected. | Verify desktop and creation tasks in a new conversation. Claude Desktop has separate settings. |
| DeepSeek Harness | Existing Cordis profile points to the same working launcher. | Compatibility check from a fresh Harness session. |

The installed server was tested with private stdio pipes. A successful handshake does not establish what a particular model or IDE will do. No IDE was force-closed. There is no measured claim of simultaneous model reasoning and desktop input.

## Checks performed

- **300 Python checks passed on 2.0.1.** The Windows account could not create a symlink for one test, which was skipped. These were the targeted SkyDive, Windows, platform and MCP label suites. All 79 Windows and client-core Rust tests passed on the unchanged 2.0.0 native code, counting the separately enabled rendered preview test. The changed SkyDive Python files passed Ruff.
- **Real app-only test.** The disposable Win32 window verified preview, typing, read-back and button input and was closed. The existing app-only highlight and covered-window handling were also exercised.
- **Visible bar.** The installed Windows desktop reported one display. A short preview showed the real floating bar and pointer with no screen access or desktop input. Windows reported that it excluded both overlay windows from capture. Hidden native tests exercised drawing, private messages, review acknowledgment and stopping on loss of the overlay.
- **Synthetic desktop tests.** Two windows and mixed-scale displays with negative coordinates, click, drag, scrolling, focus changes, double click, typing, pause, explicit Resume, approval timeout, canceled approval, dropped responses and stale actions were exercised with test surfaces or mocked Windows calls. Physical takeover, real cross-app clicks and real multi-monitor alignment remain unverified.
- **REA 7.1.0 and creation.** The packaged server used all four creation tools on a local synthetic JavaScript example. It analyzed the reference without executing it. The resulting Regional Snapshot app was tested in offline Chrome at desktop and phone widths. CSV downloads passed the baseline and holdout. A deliberately broken revision failed the output comparison even though its file hashes matched. The installed server independently checked the released revision's file hashes. Measured results are in the project's verification.json.
- **Teams.** Two Codex agents separately reviewed the sample's CSV output and the limits of the takeover tests. A fresh installed MCP process retrieved both completed reviews for `team-3eff2e151c8af320e761e177` with zero external advisor requests. A separate 128-task queue survived client recreation. The number of native workers depends on the IDE, account limits and available credits.
- **External advisors.** Simulated provider tests covered parallel requests, explicit consent, missing credentials, cancellation, retry after a quota response and refusing unsafe text. No real OpenRouter requests were made. No external advisor can invoke Windows tools.
- **Recovery.** Rehearsed the update and rollback using a disposable copy of the installed environment. Verified the restored package and preview. A backup of the previous installation remains available. Some test files in the Windows temporary directory remained after cleanup was blocked.

## Attended acceptance

Use a clean desktop with two disposable test apps. The user must make local approval and takeover choices. Keep unrelated documents and credentials out of view. Run each prompt separately in each primary client after reloading its MCP connection.

> Use SkyDive in desktop dry-run mode. Show the visible Export control in the sample viewer and a safe target on a second window. Report the session ID, display and two preview results. Stop without sending input.

> Use SkyDive desktop drive mode on the sample chart and a second disposable test window only. Before starting the export, let me interrupt by moving the mouse. Wait for me to press Resume in the floating bar. Get a new view, then export once and verify the result in the second window. Check every operation and stop when done.

The first pending click must be canceled. During the pause, change the foreground window. Verify capture and sharing stop and no stale input repeats after Resume. Inspect review text and the target before pressing F8. Confirm Stop releases ownership to a second IDE. Check repeated operation IDs, unexpected dialogs and the five-minute timeout. Record any blocked step separately.

> Create an original chart viewer using SkyDive and an approved sample reference. Use independent IDE workers for design and tests if available. Freeze expected CSV rows before building. Verify an actual download, include one held-out case and show that a broken copy fails. Keep all external advisors disabled.

Record the IDE, version, session ID, project revision, observed outcome, delay between actions and whether the IDE planned while the operation was pending. Do not save desktop images in the report.

## Recovery commands

Use system Python from the checkout with desktop sessions stopped. To return to 2.1.0 with offline speech only, run

```powershell
python -I .\scripts\skydive_release.py --rollback backup-20261215-213356-4fb58ce7
skydive doctor
```

To return to 2.0.1, run

```powershell
python -I .\scripts\skydive_release.py --rollback backup-20261215-212510-a648e9e3
skydive doctor
```

That rollback removes the new voice tool and pricing checks. The Windows Credential Manager entry is stored separately. To return to 2.0.0 and retain the IDE registrations, run

```powershell
python -I .\scripts\skydive_release.py --rollback backup-20261215-211851-9b0d50b1
skydive doctor
```

For a full rollback to the installation before 2.0.0, use the separate commands below. Remove the new Antigravity entry only if reverting to the prior registration set. The helper compares its contents before removal and preserves unrelated entries.

```powershell
$py = Join-Path $env:LOCALAPPDATA 'Programs\SkyDive\Scripts\python.exe'
& $py -I .\scripts\skydive_clients.py --python $py --client Antigravity --unregister --apply
python -I .\scripts\skydive_release.py --rollback backup-20261215-210808-58298051
skydive doctor
```

Reload the IDEs after restoring. Projects and the team database live outside the package. The Windows change did not raise any program's Windows privileges or change UAC settings.
