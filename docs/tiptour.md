# What Nimwing can learn from TipTour

**Start with the New tab button.** A restored Notepad window can change while Nimwing is deciding where to click. Check that the intended button is still the only eligible one just before requesting input. This works with text instructions from any IDE and needs no extra model.

This is a source review of [TipTour for macOS at `f2740fc0`](https://github.com/milind-soni/tiptour-macos/tree/f2740fc0f54dc5eabd231b0975aa934faad216a9) and an offline Windows experiment. The 4.2 candidate now applies these target checks to Notepad, Paint and Calculator. The installed 4.1 controller is unchanged. The test starts no app, reads no screen and sends no input.

## How to translate the design

| TipTour behavior | Windows adaptation |
| --- | --- |
| The [pointer engine](https://github.com/milind-soni/tiptour-macos/blob/f2740fc0f54dc5eabd231b0975aa934faad216a9/TipTour/Core/TipTourEngine.swift#L1146-L1224) refreshes detections. For a prior selection it needs a unique match. The [geometry check](https://github.com/milind-soni/tiptour-macos/blob/f2740fc0f54dc5eabd231b0975aa934faad216a9/TipTour/Perception/LocalTargetContinuity.swift#L3-L20) compares label, detection source, display and at least 60% intersection over union. | Prefer Windows UI Automation identity. For New tab, restrict the search to the approved window and tab strip. Require one visible, enabled button with the expected Automation ID and type. Recheck its runtime ID, bounds and the control under the click point. A similar rectangle alone cannot establish identity. |
| [Voice choices](https://github.com/milind-soni/tiptour-macos/blob/f2740fc0f54dc5eabd231b0975aa934faad216a9/TipTour/Voice/VoiceDecision.swift#L39-L105) include an explicit no-match outcome. [App context preparation](https://github.com/milind-soni/tiptour-macos/blob/f2740fc0f54dc5eabd231b0975aa934faad216a9/TipTour/App/CompanionManager.swift#L2401-L2462) overlaps perception with speech and checks the foreground app again. | Keep the IDE in charge and speech off by default. After local approval, prepare the next read-only check while the current UI settles. Discard results on window changes, pause or cancellation. Serialize all input. |
| The [workflow runner](https://github.com/milind-soni/tiptour-macos/blob/f2740fc0f54dc5eabd231b0975aa934faad216a9/TipTour/Workflow/WorkflowRunner.swift#L1557-L1616) distinguishes canvas objects from text and menu labels in several creative apps. | Keep Paint tool selection separate from ink verification. Nimwing already [checks the visible canvas](../src/nimwing/tasks/windows.py#L479-L502), [compares individual paths](../src/nimwing/tasks/windows.py#L65-L87) and [reads back the note](../src/nimwing/tasks/windows.py#L504-L518). A changed screen cannot prove the cat or the note is correct. |

## Offline Notepad experiment

Run the [probe](../scripts/nimwing_target_probe.py) from a Nimwing development environment with the project installed in editable mode.

```powershell
.\.venv\Scripts\python.exe -B scripts\nimwing_target_probe.py
```

The probe exercises the actual [New tab path](../src/nimwing/tasks/windows.py#L258-L271) and [click checks](../src/nimwing/tasks/windows.py#L421-L470) with synthetic Windows controls. It records requests before the native input helper. In the refresh cases, the old UI Automation object deliberately continues reporting its earlier properties. The 4.2 adapter reads a second set of candidates and holds the request if identity, uniqueness or bounds changed.

| Scenario | Original 4.1 experiment | 4.2 regression check |
| --- | --- | --- |
| Stable target or hidden duplicate | Request in both cases | Request in both cases |
| Already disabled or covered by another window | Hold in both cases | Hold in both cases |
| Second visible match, replacement at the same position, movement, disappearance or stale enabled flag | Request in all five cases | Hold in all five cases |

All nine outcomes matched the expected decisions in the [automated tests](../tests/test_task_targets.py). The current probe runs the 4.2 adapter only. The fixture assumes one tab strip and models a stale provider. Real providers can update the original object or invalidate it. These results measure decisions in this fixture. They cannot explain a particular desktop failure or estimate its frequency.

## Where the Paint time went

The [earlier development pilot](verification/nimwing-4.1-pilot.json) reached step 16 of 18 before Notepad activation failed. From the first verified step through the last stroke, the 15 strokes took **7.383 seconds**. Summing the [controller events](../src/nimwing/tasks/controller.py#L187-L291) for steps 2 through 16 gives the following breakdown.

| Interval per stroke | Total |
| --- | ---: |
| Previous step verified to action ready | 0.737 s |
| Ready to verification starting, including input and feedback | 6.090 s |
| Verification starting to step verified | 0.555 s |

The middle interval includes [deliberate pointer pacing](../src/nimwing/native.py#L318-L352). Measure each segment's elapsed time before tuning those delays. Keep interruption checks, guaranteed button release and stroke verification. This single partial run provides a baseline for comparison. It establishes no speedup.

## Live checks before release

1. Check New tab and Paint's pencil under different display scales, with the window moved and with a second matching control. Refresh on movement. Hold on ambiguity, an obscured point or a replaced control.
2. Keep the [existing one-click limit](../src/nimwing/tasks/windows.py#L258-L271). If delivery is uncertain, inspect for a fresh blank editor before any further input. Preserve prior documents, local approval, immediate takeover and manual Resume.
3. Repeat the [18-step task](windows-tasks.md) with a real IDE. Require all 15 strokes, exact note read-back, and zero writes into restored documents. Record elapsed time and takeover latency separately. Treat host discovery as an independent prerequisite.

The [upstream MIT license](https://github.com/milind-soni/tiptour-macos/blob/f2740fc0f54dc5eabd231b0975aa934faad216a9/LICENSE) names Milind Soni and Farza. Preserve its notices if incorporating substantial portions. Review [driver](https://github.com/milind-soni/tiptour-macos/blob/f2740fc0f54dc5eabd231b0975aa934faad216a9/TipTour/CUA-LICENSE.txt) and speech dependencies separately before distribution. This experiment includes no upstream source, weights, macOS components, provider requests or new service.
