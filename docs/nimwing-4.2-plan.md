# Nimwing 4.2 task plan | Windows reliability and speed

**Goal** — Start two consecutive tasks from WorkBuddy without PowerShell, approve each once, interrupt the first Paint launch, resume locally and finish the drawing and note exactly once. Apply the same standard to all five IDEs.

**Candidate status** — The checked items below cover implementation and automated tests. Live acceptance remains open. Pointer pacing and read-only preparation are opt-in experiments. See the [verification report](nimwing-verification.md).

## Evidence and limits

- The original 4.1.0 installer predates the local host fixes. Windows redirected a registration into Codex's private cache. The local patch moved new records to `%USERPROFILE%\.nimwing\Tasks`. WorkBuddy subsequently connected at 22:04 on December 16, 2026.
- The later task recorded a takeover about 149 ms after approval, ten interrupted attempts at step 1 and a final Stop with **0/18 verified**. The controller can mark a launch as dispatched before window enumeration finishes. This is a reproducible risk to test. The receipt cannot prove whether Windows received this particular launch.
- The [TipTour experiment](tiptour.md) held five questionable requests in nine simulated cases. The [previous Paint pilot](verification/nimwing-4.1-pilot.json) spent 6.09 of 7.38 drawing seconds between action readiness and verification starting. Neither result establishes a live 4.2 improvement.

## 1. Fix Resume before optimizing speed

- [x] Reproduce a takeover during window enumeration, immediately before the Windows launch call, after the call and before binding. Include a second interruption during recovery. Use deterministic barriers, with the observed 149 ms timing as a separate replay case.
- [x] Split launch into preparation, dispatch and inspection. Persist a sealed launch phase alongside the pending step. Complete enumeration and check cancellation before recording possible dispatch immediately before the OS call. Treat a crash across that boundary as uncertain. Keep the timing event `ready` independent of dispatch evidence.
- [x] On local Resume, repeat preparation only for a proven unsent launch. If a launch may have happened, inspect the original candidate without launching again. Preserve the pre-launch window exclusions. If target identity is lost, refuse adoption of an existing document. Treat older pending launches as uncertain.
- [x] Give inspection the existing 10-second launch budget and at most two read-only rechecks. If still ambiguous, end as interrupted with an actionable reason and retain recovery evidence. Never loop through identical Resume prompts. Stop clears the task. Crash recovery requires a new local review.
- [x] Report the last verified step, pending phase and a non-sensitive reason code through the floating bar and `nimwing_status`. Record takeover, local Resume, launch attempt and binding times. Keep physical takeover immediate, including right after approval. Never add a grace period or remote Resume.

## 2. Make WorkBuddy startup predictable

- [x] Package the shared-folder fix, authenticated readiness probe, one-shot timeout option and lost-acknowledgment handling already in the working tree. Preserve legacy checkpoint reads, current-user encryption, login isolation, runtime matching and original IDE ownership. Never copy old live channels.
- [x] Add **Nimwing Task Host** to the Start menu. Run a single unelevated tray supervisor per login, with an explicit **Start at sign-in** option off by default. Provide Start, Stop accepting tasks and Exit. Exit during a task requires local Stop and confirmed input release first.
- [x] Have the supervisor run one isolated waiting host at a time. Re-arm after timeout, decline, Stop or completion. Use a fresh key each time. Never replay a request after a lost response or crash. Stop automatic restarts after three unexpected exits within a minute and show a local diagnostic. Idle waiting performs no screen capture, input or network calls.
- [x] Preserve all 15 MCP tools and existing task plans. Add host mode and supervisor state to `task_host`, retaining `ready`, `state`, `storage` and the current listener's `remaining_seconds`. Require an authenticated response before declaring readiness. Distinguish a stale server, busy owner, missing host and unconfirmed submission. Keep standalone one-shot use available.

## 3. Improve target selection and Paint timing

- [x] Promote the [nine synthetic cases](../scripts/nimwing_target_probe.py) into regression tests. Replace first-match selection for Notepad New tab, Paint Pencil and Calculator keys with a fresh, unique, visible and enabled Windows UI Automation match in the approved window and expected parent.
- [x] Recheck role, Automation ID, runtime identity, bounds and the element under the click point. Refresh moved controls before acting. Hold on replacement, obstruction or ambiguity. Permit at most one New tab click. Require a new blank editor and exact read-back. Keep canvas geometry, missing-stroke and unexpected-ink checks.
- [x] Measure launch, first visible motion, input, verification, pause and elapsed time separately. Schedule pointer segments against elapsed time while retaining every point, cancellation check and guaranteed button release. Avoid bursts when behind schedule.
- [x] After approval, overlap only read-only preparation with UI settling. Discard stale work on focus, geometry or session changes, pause or Stop. Keep final checks fresh and all input serialized. Enable each optimization only if matched live runs improve median drawing time without worsening the slowest run, accuracy or takeover response.

## 4. Acceptance and rollout

| Gate | Required evidence |
| --- | --- |
| WorkBuddy first | Native client after sign-in with opt-in startup enabled, then a second task using the re-armed host. No terminal or manual host restart. Repeat with startup disabled using the shortcut. Verify packaged Codex and native WorkBuddy see the same physical registration. |
| First-launch takeover | The [reporter](../scripts/nimwing_task_report.py) now checks `launch_takeover` as a full-completion scenario. Require physical interruption during step 1, local Resume, one Paint launch, 18 ordered verifications, 17 gaps, 15 strokes, one exact note and terminal `done`. A stopped task cannot pass. |
| Safety and recovery | Test lost acknowledgments, two IDEs racing, crash before and after dispatch, disconnected IDE, covered controls, tab switches, restored documents, mid-stroke takeover, lost bar and double Escape. Require no duplicate input or changes to prior documents. Leave test documents open and unsaved. |
| Performance | Worst feedback below 500 ms, ready-action gap below 300 ms and physical takeover below 100 ms. Compare five matched baseline and candidate Paint runs at the same canvas size and scale. Report first stroke, total duration and exclusions. Missing evidence stays blocked. |
| Compatibility | Run the [attended matrix](windows-tasks.md#release-checks) in WorkBuddy, Codex, Claude Code, Antigravity and DeepSeek Harness. Track each active profile separately, including the three Antigravity registrations. Keep automated, preview and live results distinct. |

- [x] Build an isolated 4.2.0 MSI candidate. Run the full automated suite, doctor, source and checksum checks, profile previews and mobile routing regressions.
- [ ] Validate clean install, upgrade, uninstall and rollback in a disposable profile before replacing the working installation.
- [x] Back up the patched 4.1.0 runtime, profile files and startup preference.
- [ ] Verify the installed rollback can restore that exact working state, remove the candidate helper and reject old approvals. Keep release status blocked until all mandatory live gates pass.

**Defaults** — Text-first, IDE-led execution, local approval and manual Resume. No new paid APIs, voice requirements, mobile features or external services. Regional screenshots and reusable app guidance are follow-up work. This plan does not enable startup, install software or publish a release.
