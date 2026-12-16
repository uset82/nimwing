# Nimwing 4.2.0 for Windows — Operator Guide

[README](README.md) · [Installation & MSI Guide](docs/installation.md) · [Android and iPhone](docs/mobile.md) · [Verification Report](docs/nimwing-verification.md) · [References](docs/github-repositories.md)

**Nimwing — Your AI has hands now.**

Give your request to **Codex**, **Claude Code**, **WorkBuddy AI**, **Antigravity**, or **DeepSeek Harness**. Each client launches the local `nimwing` MCP server on demand over stdio. One client controls one Windows app, the desktop or a phone at a time. The standalone Start menu app (`Nimwing`) is optional.

## Run a supervised Windows task

For WorkBuddy and other IDEs that restrict child processes, open **Nimwing Task Host** from Start. Its tray menu can optionally enable **Start at sign-in**. Check `task_host.storage="user_profile"`, `mode="supervised"`, `ready=true` and no active or busy session before requesting a new task. After a task ends, wait for readiness again. A new task always needs its own local approval.

Check that `nimwing_status` returns version 4.2.0 and `windows_tasks.version` 1. For a request to draw a cat in Paint and describe it in Notepad, send one `nimwing_connect(device="windows", scope="desktop", mode="drive", task="Draw a cat in Paint and describe it in a new Notepad tab", plan="cat-and-note")`. For the drawing alone choose `plan="cat"`. Set `mode="dry-run"` to validate the plan without accessing the desktop.

Poll status for progress. Leave approval and Resume to the user. After a transport failure, check status before doing anything else. Avoid launching a second task or issuing additional clicks. Only claim success when the controller returns `state="done"` and all steps are verified. See [task format, recovery and limitations](docs/windows-tasks.md). This feature is a candidate pending live verification.

## Check your IDE setup

Reload the `nimwing` MCP server in each open IDE (or restart the IDE) and open a fresh chat. Confirm version **4.2.0** via `nimwing_status` and check for these **15 `nimwing_*` tools**.

1. `nimwing_status` — session, studio, team, and capability status
2. `nimwing_demo` — synthetic 2-control self-check (no desktop or audio access)
3. `nimwing_test_control` — disposable Win32 window typing, read-back, and click verification
4. `nimwing_open` — open Notepad or Calculator, restore a minimized app, bring one window forward or request a reviewed phone launch
5. `nimwing_apps` — list visible Windows executables or identify the connected phone's foreground app when available
6. `nimwing_connect` — select one Windows app, the full desktop, an Android phone or an iPhone
7. `nimwing_observe` — capture fresh single-use observation token, controls, and optional JPEG
8. `nimwing_act` — submit one action against the latest observation, such as `show #2`, `click #3` or a phone gesture
9. `nimwing_stop` — end the session and release control
10. `nimwing_voice` — OpenRouter free speech (`nadine` default), optional offline SAPI, or one-shot local dictation
11. `nimwing_rea` — static analysis via optional local REA add-on (never executes target)
12. `nimwing_create` — create a Nimwing Studio project with frozen comparison cases and optional layout evidence
13. `nimwing_build` — publish an immutable text revision (up to 40 files / 1 MiB)
14. `nimwing_verify` — verify manifest file hashes and compare measured results to frozen baseline/holdout cases
15. `nimwing_team` — persistent SQLite task lists (up to 128 tasks) and optional free-only OpenRouter advisor consultations

## CLI commands

```powershell
nimwing                  # Open the Nimwing Windows app & Nimwing Studio
nimwing doctor           # Verify installation, runtime, voice, and native worker
nimwing demo             # Safe synthetic preview check (no desktop access)
nimwing test-control     # Interactive disposable-window control verification
nimwing setup-key        # Store OpenRouter API key in Windows Credential Manager
nimwing migrate          # Preview migration from legacy SkyDive Studio & credentials
nimwing migrate --apply  # Copy legacy projects, teams DB, and credentials reversibly
nimwing migrate --rollback
nimwing --version        # Print Nimwing 4.2.0
nimwing task-tray        # Start the optional Windows task host for this login
nimwing task-host        # Wait up to two minutes for a single request
```

The legacy `skydive` command temporarily forwards to `nimwing`.

## Choose the device in your IDE

Use `nimwing_connect` with a short `task` for desktop or phone access. The following are MCP calls. Substitute the real phone identifier where shown. Stop before changing device, scope or mode.

| Target | Example preview |
| --- | --- |
| Windows app | `nimwing_connect(device="windows", app="notepad.exe", single_window=true, mode="dry-run")` |
| Windows desktop | `nimwing_connect(device="windows", scope="desktop", mode="dry-run", task="Check the export controls")` |
| Android | `nimwing_connect(device="android", mode="dry-run", task="Inspect Calculator")` |
| iPhone over USB | `nimwing_connect(device="iphone", device_id="UDID", mode="dry-run", task="Inspect Calculator")` |
| iPhone over AirPlay | `nimwing_connect(device="iphone", device_id="main", transport="airplay", mode="dry-run", task="Inspect Calculator")` |

Windows remains the default device. With `scope` omitted, Windows uses `app` unless you request `drive` without an app, which selects `desktop`. Only Windows app scope supports `background`. Phones use `scope="phone"` on the visible screen, with `dry-run` for previews or `drive` for live actions. Omit `app` and `single_window` for phones. The default `transport="auto"` chooses `adb` on Android and `usb` on iPhone. Select `airplay` explicitly for a paired wireless iPhone.

## Phone control

Read the [phone setup and acceptance guide](docs/mobile.md) first. Physical device tests are pending.

1. Confirm the device and task in the Windows approval dialog. Keep the floating preview visible.
2. Request `nimwing_observe()` for controls and a single-use `observation`. Add `image=true` only if the IDE needs the screen image.
3. Send one command with `nimwing_act(observation="<latest token>", command="show #2")`. Use the actual number from the current view. `show` highlights without tapping. Other examples include `open calculator`, `click #3`, `swipe up`, `drag 100 300 100 180`, `type "text"`, `home` and `back` where supported.
4. In `drive`, check the target and press physical **F8** on Windows for each input. `nimwing_open(app="calculator")` on a connected phone takes its own fresh observation and follows the same review. Prefer `nimwing_act` so the observation is explicit.
5. Observe again after every attempt and verify the visible result. Avoid repeating an uncertain action. Use **Pause** to take over and **Resume** locally before observing again. Click **Stop** or call `nimwing_stop()` when finished.

Only the operator handles unlocking, credentials, permissions and security prompts. Stop screen sharing before any sensitive step. Team coordination, Studio and optional voice remain on Windows. Request speech explicitly after disconnecting. A [Studio layout handoff](docs/mobile.md#use-a-phone-layout-in-studio) consumes a fresh phone observation and ends control before the project approval.

## Desktop control & safety

- `nimwing_connect(scope="desktop", mode="drive", task="...")` opens the local permission dialog and displays the non-activating floating control bar (excluded from capture via `SetWindowDisplayAffinity`).
- Moving the physical mouse or pressing a key pauses capture and input immediately. Click **Resume** on the bar and call `nimwing_observe` again before acting.
- Press **F8** to approve each marked review action (expires in 35 seconds).
- Press **Esc twice** or click **Stop** to terminate access. Five idle minutes disconnects automatically.
- `nimwing_act(..., defer=true, operation_id="...")` lets the coordinating IDE plan while a desktop action runs. Check `nimwing_status.operation` before observing again.

## Voice (`nimwing_voice`)

- The default voice is **Nadine** via OpenRouter's free `heygen/heygen-voice-1-turbo:free` model.
- Stock voices include `nadine`, `tabitha`, `bram`, `gareth`, `noelle`, `meredith`, `sabrina`, `lucian`, `weston` and `vincent`.
- Both the speech catalog and HeyGen endpoint metadata are verified strictly zero-priced before every call, with zero paid fallback.
- Explicitly select an installed voice from `offline_voices` for offline Windows SAPI speech.
- Disconnect any active session before speaking or listening.

## Migrating from SkyDive 2.x

Migration keeps the original SkyDive data available for rollback.

- Projects and teams in `%USERPROFILE%\PROYECTOS\SkyDive Studio` are copied to `%USERPROFILE%\PROYECTOS\Nimwing Studio` with a `.nimwing-migration.json` manifest. Legacy `dive-*` project IDs and `.skydive.json` build manifests remain fully verifiable.
- Credentials in `SkyDive/OpenRouter/free` are copied to `Nimwing/OpenRouter/free` in Windows Credential Manager while leaving the legacy entry intact for rollback.
- Client registrations in Codex, Claude Code, WorkBuddy AI, Antigravity, and DeepSeek Harness replace `skydive` with `nimwing` in-place with `.bak` copies and a rollback manifest.
