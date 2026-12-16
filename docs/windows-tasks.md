# Supervised Windows tasks in Nimwing 4.2.0

**Candidate for attended testing.** Keep your current installation until [the verification report](nimwing-verification.md) shows that your client has passed. These instructions are for the Windows candidate. Existing phone, app-scoped, preview and individual desktop actions keep their current controls.

## Ask your IDE

> Nimwing, draw a smiling cat in a new Paint window and describe it in a new Notepad tab. Use one local task. Leave both documents open without saving.

The IDE checks `nimwing_status` for version `4.2.0` and `windows_tasks.version == 1`. The drawing alone uses `cat`. The two-app request uses `cat-and-note`. An IDE sends the following as **one** `nimwing_connect` call.

```json
{
  "device": "windows",
  "scope": "desktop",
  "mode": "drive",
  "task": "Draw a cat in Paint and describe it in a new Notepad tab",
  "plan": "cat-and-note"
}
```

With `mode="dry-run"` the tool validates the steps, reports the revision and opens nothing. A live call starts local review. Check the requested apps, drawing preview and exact note before clicking **Allow task**. The dialog expires after 60 seconds. Windows apps can restore existing documents when launched. A restored document is ineligible for editing.

The local controller executes the approved order and checks each result. The cat uses 15 separate pointer strokes and the note is one line. The two launches count as steps, for 18 in total. The controller requests no further F8 confirmations for these steps. Each individual desktop action outside this mode still uses the ordinary review policy. This mode has no shell, arbitrary executable, overwrite, delete, send, payment, password, unlock or security approval step. It does not speak or call an external model.

- **Progress** appears on the floating bar. The initiating IDE can poll `nimwing_status` or `nimwing_observe()` without images. Read `state`, `step` (last verified), `total`, `reason` and `metrics`. `connected=true` during review is not approval. Only `state="done"` with all steps verified is success.
- **Take over** by moving the physical mouse or pressing Pause. Resume is local to the bar. No agent, voice command or MCP operation can approve or resume a task. The controller waits for up to five minutes while paused. A changed canvas, partial line or uncertain text can require manual inspection. Stop if it is unclear what happened.
- **Stop** on the bar, press Escape twice during control or call `nimwing_stop` from the initiating IDE. The controller cancels input and clears the task checkpoint on orderly Stop or completion. It never closes or saves the documents.
- **If the IDE disconnects**, only the steps already supplied can continue. Check the bar. Reconnect from the original IDE and query status before trying anything else. An unknown client may only be recognized for its original process lifetime. Another IDE cannot issue commands through the original channel. An identical retry of an ordinary desktop action returns the recorded result. A changed observation or command under the same ID is rejected. During a local task, extra `nimwing_act` calls are refused. Changes require a new reviewed task.

## Supply a custom drawing or note

For another design, the IDE can replace the recipe name with this object. Coordinates are fractions of an inset square inside the visible canvas. The first point starts the stroke, each further point extends it and the last point releases the button.

```json
{
  "version": 1,
  "steps": [
    {"op": "open", "app": "paint"},
    {"op": "stroke", "points": [[0.2, 0.7], [0.5, 0.3], [0.8, 0.7], [0.2, 0.7]]},
    {"op": "open", "app": "notepad"},
    {"op": "type", "text": "A triangle drawn in one stroke."}
  ]
}
```

Open each supported app at most once, followed by its own work. A task can use a subset. The adapters determine the checks. The [cat coordinates](../src/nimwing/tasks/plan.py) are editable examples.

| App | Accepted work | Verification |
| --- | --- | --- |
| Paint | 1–64 strokes, 2–128 points each, 2,048 points total | New untitled window, Pencil selected, stable canvas and zoom. Compare expected paths with dark ink on a light background and reject unexpected marks in the working area. |
| Notepad | One printable line up to 160 characters | Require a new blank untitled editor. When an old document is restored, only the identified New tab button is eligible. Check focus while typing and compare the entire line afterward. |
| Calculator | One `{"op":"calculate","expression":"125*48"}` step with one to four digits per operand | Require a new zeroed Calculator, use its controls and read the numeric result. |

The Windows adapters assume supported Microsoft desktop app versions, a visible interactive desktop, recognizable untitled captions and accessible UI Automation controls. Unsupported layouts and other apps can still use normal IDE-directed desktop control. Automatic task mode currently covers only the three adapters above. It cannot reconstruct a lost canvas, guarantee that every mark outside the working square is unchanged, or safely infer the missing part of a half-drawn stroke.

## Independent process and recovery

Nimwing starts a controller for the task. The controller holds the exclusive desktop lock. A separate input helper watches for cancellation and releases held input when the controller pipe closes. The overlay sends heartbeats and reports when Windows has presented updates. Loss of controls interrupts the task. Simultaneous failure of the input helper and controller still needs a live fault test.

### IDEs that restrict child processes

Open **Nimwing Task Host** from the Windows Start menu once per login. This runs an unelevated tray app with a separate listener for each task. Select **Start at sign-in** in its tray menu to opt in to automatic startup. The installer leaves this off. The idle host does not record the screen, inject input or contact a provider.

1. Call `nimwing_status` inside the requesting IDE. For WorkBuddy, wait for `task_host.mode="supervised"`, `supervisor_state="waiting"`, `storage="user_profile"` and `ready=true`. Check that the desktop is disconnected and there is no busy, unavailable or unconfirmed handoff. Only a successful authenticated probe counts as ready.
2. Submit one task, review it locally and monitor the task ID. During the task, a busy supervisor is expected. Check `last_verified`, `pending_phase` and `reason_code`. If `handoff_unconfirmed` is set, check the bar and poll the same session. Never submit again to resolve a lost reply.
3. After completion, decline, Stop or timeout, a fresh listener appears automatically. Wait for readiness before the next independent request. The non-secret `host_session` identifies the same tray process across requests. Each new task has a separate approval.

**Stop accepting tasks** withdraws the idle listener. **Start** opens it again. To exit during an active task, stop it on the floating bar, wait for input release and choose **Exit** again. Three unexpected exits within one minute suspend restarts. If the tray reports unconfirmed input release, verify the actual mouse buttons and keys locally before using the confirmation menu. This does not resume any work.

In a staged build, `task-host --supervise` and `task-tray` both select the tray. For an isolated one-shot test, exit the tray and use **the same runtime as the IDE** in a normal Windows terminal. The default wait is two minutes. The maximum is 1,800 seconds. The example below waits 15 minutes for one task. This leaves the local approval deadline unchanged.

```powershell
& $candidate -I -B -m nimwing task-host --wait-seconds 900
```

For a separate host, wait for the listening message and call `nimwing_status` from **the requesting IDE**. `task_host.ready=true` means the IDE received an authenticated response. `remaining_seconds` shows how much time is left. This probe leaves the host available for the actual request. `connected=false` is normal until a task begins. A missing `task_host` field means the client needs the updated server. Reload the MCP server and open a fresh task.

On Windows, `task_host.storage="user_profile"` identifies the shared registration update. Both the host and the IDE server need this update. Restart an older waiting host and reload an older MCP server before requesting a new task. Leave an active task alone until it finishes or you stop it. Windows can redirect files written under Local AppData by a packaged launcher into its private cache. Nimwing now places live registrations and task channels under `%USERPROFILE%\.nimwing\Tasks` using the Windows profile known folder. Never copy a live registration into another directory.

If readiness is false, check `task_host.state` before sending a live request. `missing` and `expired` indicate that the current Windows login has no live registration. `different_runtime` or `different_version` means both processes need to use the same installation. `process_unverified`, `unreadable` or `unreachable` means Nimwing could not verify the process, registration or pipe. Check for an active task and the local bar before retrying any interrupted handoff. Leave the registration and Windows access controls intact.

Reconnect uses a logon-restricted Windows named pipe, per-session authentication and a check of the initiating process ancestry. This is coordination between local clients. It cannot protect against arbitrary software acting as the same Windows user. A local DPAPI-protected locator is replaced on shutdown with a read-only result usable for 60 seconds. That receipt contains counters, timing records and outcome, with no authority to resume.

After a crash, look for `recoverable_tasks` in disconnected status. Supply the same `plan` and goal in a new live request with `recovery_id` set to the exact listed ID. Review the remaining work locally. The controller verifies the original plan digest, binds to the approved document and checks whether uncertain input already landed. Completed work is skipped.

| Pending phase | Behavior after local Resume |
| --- | --- |
| `preparing` | Enumerate again. Windows has not received the launch request. |
| `launch_possible` or `tab_possible` | Inspect the original target only. Never repeat the launch or New tab click. The original 10 seconds of active inspection allow at most two read-only rechecks. |
| `input_pending` | Recheck the approved document for the effect before deciding whether input is needed. |

An ambiguous launch ends as `interrupted` with `launch_unconfirmed`. Check the window before starting any new task. Older pending launches have no proof they were unsent. If the original window identity is lost in a crash, the controller cannot safely recover it by title.

New checkpoints under `%USERPROFILE%\.nimwing\Tasks` are sealed for the current Windows user. The recovery scan also checks the previous `%LOCALAPPDATA%\Nimwing\Tasks` folder for older checkpoints visible to that process. The shared copy takes precedence. Checkpoints hold a salted plan digest, hashed document identities, last verified and pending step numbers, and expiry. They contain no image, window title, command, note text or approval. They expire after 24 hours and are pruned on a subsequent recovery scan. Declining recovery preserves the record until expiry. An interrupted task never restarts automatically.

## Test an isolated candidate

Build with [the MSI guide](installation.md). From the repository root, select the staged runtime. For an administrative MSI extraction, select the equivalent extracted `runtime\python\python.exe`. Do not point a production client at a temporary build directory.

```powershell
$candidate = (Resolve-Path .\clients\windows\packaging\out\4.2.0\stage\runtime\python\python.exe).Path
& $candidate -I -B .\scripts\ci\check_nimwing.py 4.2.0
& $candidate -I -B .\scripts\ci\check_task_profiles.py
& $candidate -I -B .\scripts\ci\check_task_handoff.py
& $candidate -I -B .\scripts\nimwing_task_check.py --python $candidate
```

The profile check uses temporary configuration files and restores their original bytes. The last command validates the plan by default. In a disposable interactive workspace, start the separate host above if required. From a second terminal with the same `$candidate` variable add `--live` for an attended run. Add `--recover` only for the single matching interrupted test. The helper has a 180-second test timeout. Its terminal JSON includes `ended_ns` from the local monotonic clock when the final status arrives. This is an upper bound that includes polling delay. It does not click approvals. A direct MCP test does not count as an IDE pass.

For each IDE, use a disposable user profile and register the candidate interpreter with arguments `["-I","-m","nimwing","mcp"]`. Check all 15 tools and the version from within that IDE. Use [the registration and rollback instructions](installation.md) and keep the backup manifest. Test each active Antigravity profile separately. Avoid configuring two versions under the same name.

## Release checks

Start with the [WorkBuddy checklist and prompt](workbuddy-4.2.md) in a disposable interactive Windows profile.

Generate a blank evidence file and evaluate completed copies using the candidate runtime. A missing row, skipped run or absent required measurement leaves the result blocked. Never fill one client's row from a standalone test.

```powershell
& $candidate -I -B .\scripts\nimwing_task_report.py --template | Set-Content -Encoding utf8 .\build\windows-runs.json
& $candidate -I -B .\scripts\nimwing_task_report.py .\build\windows-runs.json
```

Keep the profile labels in the template. Record independent runs for every active client and all three Antigravity profiles. Each row needs a unique run ID, terminal state and the raw `metrics` from status. Only mark `live` and the result, duplicate and release checks true after observing them. Record `strokes`, `notes` and `ended_ns` from the same Windows monotonic clock. The input helper records first stroke motion. Independently confirm visual feedback. An empty data set exits 2. A failure exits 1. Only complete passing evidence exits 0.

- For `launch_takeover`, move the mouse during step 1, then Resume locally. Require one Paint launch and all 18 verified steps. Keep mid-stroke takeover separate.
- In WorkBuddy, collect two consecutive tasks per startup method. Fill in `host_signin` and `host_signin_next` after opting in and signing in. Disable startup, exit the helper and launch it once from Start for `host_shortcut` and `host_shortcut_next`. Use the same `host_session` within each pair. Record `no_terminal` and `shared_registration` only after verifying both.
- In an isolated test host, enable only one of `NIMWING_EXPERIMENTAL_PACING=1` or `NIMWING_EXPERIMENTAL_PREFETCH=1` at a time. Both are off by default. For each experiment, collect five matched warm pairs and one matched mid-stroke takeover pair. Each row adds a string `pair`, `variant` (`baseline`, `pacing` or `prefetch`) and physical `canvas_px` side length. Keep client, build, scale and canvas size fixed. Run `scripts/nimwing_task_report.py --compare trials.json` with the candidate runtime. Require lower median drawing time with unchanged or better slowest time, accuracy and takeover latency.

The report recomputes the worst observed feedback, ready-action gap and physical takeover times. Each must be strictly below 500, 300 and 100 ms respectively. Only measured app, user or missing IDE decision waits may be removed from an overlapping gap. Inspect verification time, user waits, Pause visibility, first stroke and total time separately. The automated checks validate event consistency. An operator must still verify what happened on screen.

Leave `NIMWING_EXPERIMENTAL_TYPING` unset during the Paint comparisons. This separate, disabled-by-default Notepad experiment adds time between keys. It has no live performance result.

For a patched 4.1.0 installation, [back up the runtime and settings](installation.md#preserve-a-patched-410-installation) before upgrading. To roll back, stop the active task, confirm the helper and bar have closed and remove the candidate from the disposable profile. If using an installed MSI, uninstall it and reinstall the previous verified package before restoring registrations. Check the prior version, tools and disconnected status and verify no old approval works. Leave existing user documents open throughout.
