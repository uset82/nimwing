# WorkBuddy test for Nimwing 4.2.0

Run this check in a **disposable Windows profile** with no personal documents. Use the [verified candidate](nimwing-verification.md) and the [installation guide](installation.md). WorkBuddy and the tray must run under the same Windows login, at normal privilege, with the same installed Nimwing runtime. Start WorkBuddy with its 4.2.0 MCP registration loaded. The release remains blocked until the attended checks pass.

## First pair from the Start menu

1. Open **Nimwing Task Host** once from Start. Leave **Start at sign-in** unchecked. Wait for **Waiting for an IDE** in the notification area.
2. Ask WorkBuddy to run the prompt below. Review the drawing and note locally. Only click **Allow task** if the proposed work is correct.
3. Check the 15-stroke drawing, the exact note in a fresh tab and the disconnected final status. Leave both documents open and unsaved.
4. Repeat the prompt once without restarting the host or opening a terminal. Verify the first documents remain unchanged. Require a new task ID and a new local approval. The same `host_session` must serve both requests.

## Prompt for one run

> Use only Nimwing MCP in this WorkBuddy session. Keep everything text-only. Call nimwing_status. Require version 4.2.0, windows_tasks.version 1, connected false, task_host.ready true, task_host.mode supervised, supervisor_state waiting and storage user_profile. If any requirement is missing, a task is busy, or delivery is uncertain, report the exact status and do not start or repeat a task.
>
> Record the host_session. Submit exactly one nimwing_connect request with device windows, scope desktop, mode drive, task "Draw a cat in Paint and describe it in a fresh Notepad tab" and plan "cat-and-note". I will review it locally. Monitor the same task ID with nimwing_status. If paused, wait for my local Resume. Never approve, resume, start a second task, send extra actions or use another automation tool. Leave documents open and unsaved.
>
> Report the terminal state, task ID, host_session, last_verified, pending_phase, reason_code and raw timing metrics. If disconnected after success, check whether the same host returns to waiting with ready true. Distinguish missing evidence from a failed action. Only report completion for done with 18 verified steps.

## Additional attended checks

- **First-launch interruption** — In a separate run, move the physical mouse during the first Paint launch. Wait for Paused. If another app is covering Paint, reveal the intended window yourself. Click **Resume** on the local bar. Confirm one Paint launch, one drawing, one note and 18 verified steps. A takeover before step 1 or during drawing cannot establish this case.
- **Sign-in pair** — In the disposable profile only, opt into **Start at sign-in** and sign in again. Repeat the pair without manually launching the host. Restore the previous sign-in preference afterward.
- **Shared registration** — Check status from packaged Codex and native WorkBuddy while the listener is idle. Compare the host session and verify both use the same physical registration under the user's profile. Keep the registration files private. Only the initiating IDE controls the task.
- **Unconfirmed result** — Inspect the existing task and local bar. Do not issue another connect request to resolve uncertainty. A stopped or incomplete task cannot count as success.

Record each independent run in the [release matrix](windows-tasks.md#release-checks). The operator verifies the actual documents, timing and input release. Leave unobserved fields blocked.
