# Supervised Windows tasks in Nimwing 4.1.0

**Candidate for attended testing.** Keep your current installation until [the verification report](nimwing-verification.md) shows that your client has passed. These instructions are for the Windows candidate. Existing phone, app-scoped, preview and individual desktop actions keep their current controls.

## Ask your IDE

> Nimwing, draw a smiling cat in a new Paint window and describe it in a new Notepad tab. Use one local task. Leave both documents open without saving.

The IDE checks `nimwing_status` for version `4.1.0` and `windows_tasks.version == 1`. The drawing alone uses `cat`. The two-app request uses `cat-and-note`. An IDE sends the following as **one** `nimwing_connect` call.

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

Some IDEs restrict child process lifetime. If Nimwing reports that the IDE closes its children, start `nimwing task-host` in a separate Windows terminal **using the same candidate runtime as the IDE** before requesting the task. It waits two minutes for one request, shows the same review, and exits after that task. There is no permanent service. Use the full path below if the command on PATH still launches a different release.

```powershell
& $candidate -I -B -m nimwing task-host
```

Reconnect uses a logon-restricted Windows named pipe, per-session authentication and a check of the initiating process ancestry. This is coordination between local clients. It cannot protect against arbitrary software acting as the same Windows user. A local DPAPI-protected locator is replaced on shutdown with a read-only result usable for 60 seconds. That receipt contains counters, timing records and outcome, with no authority to resume.

After a crash, look for `recoverable_tasks` in disconnected status. Supply the same `plan` and goal in a new live request with `recovery_id` set to the exact listed ID. Review the remaining work locally. The controller verifies the original plan digest, binds to the approved document when continuing a step and checks whether uncertain input already landed. Completed work is skipped. Missing or ambiguous results pause the task. An uncertain Paint launch cannot be reconstructed after controller loss. Recovery of an interrupted Notepad launch can request a fresh tab in an already open instance. Never guess a document by title.

Checkpoints under `%LOCALAPPDATA%\Nimwing\Tasks` are sealed for the current Windows user. They hold a salted plan digest, hashed document identities, last verified and pending step numbers, and expiry. They contain no image, window title, command, note text or approval. They expire after 24 hours and are pruned on a subsequent recovery scan. Declining recovery preserves the record until expiry. An interrupted task never restarts automatically.

## Test an isolated candidate

Build with [the MSI guide](installation.md). From the repository root, select the staged runtime. For an administrative MSI extraction, select the equivalent extracted `runtime\python\python.exe`. Do not point a production client at a temporary build directory.

```powershell
$candidate = (Resolve-Path .\clients\windows\packaging\out\4.1.0\stage\runtime\python\python.exe).Path
& $candidate -I -B .\scripts\ci\check_nimwing.py 4.1.0
& $candidate -I -B .\scripts\ci\check_task_profiles.py
& $candidate -I -B .\scripts\nimwing_task_check.py --python $candidate
```

The profile check uses temporary configuration files and restores their original bytes. The last command validates the plan by default. In a disposable interactive workspace, start the separate host above if required. From a second terminal with the same `$candidate` variable add `--live` for an attended run. Add `--recover` only for the single matching interrupted test. The helper has a 180-second test timeout. It does not click approvals. A direct MCP test does not count as an IDE pass.

For each IDE, use a disposable user profile and register the candidate interpreter with arguments `["-I","-m","nimwing","mcp"]`. Check all 15 tools and the version from within that IDE. Use [the registration and rollback instructions](installation.md) and keep the backup manifest. Test each active Antigravity profile separately. Avoid configuring two versions under the same name.

## Release checks

Generate a blank evidence file and evaluate completed copies using the candidate runtime. A missing row, skipped run or absent required measurement leaves the result blocked. Never fill one client's row from a standalone test.

```powershell
& $candidate -I -B .\scripts\nimwing_task_report.py --template | Set-Content -Encoding utf8 .\build\windows-runs.json
& $candidate -I -B .\scripts\nimwing_task_report.py .\build\windows-runs.json
```

Record one row for each IDE, scenario and run. Use a non-sensitive profile label and a unique run ID per scenario. Attach the controller's raw `metrics` from status. Only mark `live` and the result, duplicate and release checks true after observing them. For full runs record `strokes`, `notes`, first actual drawing motion (`first_stroke_ns`) and end (`ended_ns`) using the same host monotonic nanosecond clock. Check presentation independently on screen. Record `local_resume` for a mid-stroke physical takeover. Report the actual outcome without personal data. An empty data set exits 2. A failure exits 1. Only complete passing evidence exits 0.

The report recomputes the worst observed feedback, ready-action gap and physical takeover times. Each must be strictly below 500, 300 and 100 ms respectively. Only measured app, user or missing IDE decision waits may be removed from an overlapping gap. Inspect verification time, user waits, Pause visibility, first stroke and total time separately. The automated checks validate event consistency. An operator must still verify what happened on screen.

For rollback, stop the active task, confirm the helper and bar have closed, restore the previous client registrations from their backup and remove the candidate from the disposable profile. If using an installed MSI, uninstall it and reinstall the previous verified package before restoring registrations. Check the prior version, tools and disconnected status and verify no old approval works. Leave existing user documents open throughout.
