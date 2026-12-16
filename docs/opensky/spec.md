# SkyDive desktop feedback

The IDE needs to distinguish sending input from seeing its effect. Keep the existing Windows worker, local review, user takeover and one action per observation.

## Evidence

- **O1, observed.** [OpenSky's control guard](https://github.com/saadkamal/opensky/blob/a838a07d1c24d1f1a445f79e7a1f7fa44fb6ddb8/app/controls/guard.js#L197-L223) checks a frame after input and samples again after 120 ms if unchanged. The [MIT-licensed project](https://github.com/saadkamal/opensky/blob/a838a07d1c24d1f1a445f79e7a1f7fa44fb6ddb8/LICENSE) is a design reference. No OpenSky runtime or source is bundled.
- **O2, observed.** SkyDive 2.0.0 in `Screen._perform` reports a send without checking subsequent pixels. `Screen.observe` compares a shared thumbnail across display switches. `Desktop._act` labels background highlights as live actions.
- **I1, inferred.** An IDE could repeat an already successful click if it misinterprets an unchanged screen. A slow response, a background operation or a temporary animation could also explain the pixels.
- **U1, unknown.** Whether the intended operation succeeded requires checking the application or output. A display change alone cannot establish this.

## Acceptance checks

Compare synthetic displays with identical actions. Use the last validated frame immediately before dispatch as the baseline, so changes during F8 review don't count. Check only the selected display, once immediately and once more after 120 ms if unchanged. Report changed, unchanged or unknown. No screenshots in receipts, retries of input, extra observation tokens or sharing after interruption. Check cancellation and loss of capture separately. A failed check after dispatch must preserve a confirmed send. A partially dispatched action needs an uncertainty warning.

Switching between static displays must report no change. A subsequent update must still register. Pointing at a unique app control or a valid desktop coordinate must only highlight, even in a live session. Reject ambiguous labels, invalid coordinates and compound commands. Recheck operation replay with a second display as a separate test.
