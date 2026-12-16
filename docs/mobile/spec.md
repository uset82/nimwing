# Nimwing 4.0.0 mobile behavior and acceptance

Use the Windows MCP server and its existing 15 tools to work on the visible screen of one authorized phone. A Windows operator must be present. Keep app and desktop sessions available without installing any phone software.

## Behavior

- With `device="android"`, select an authorized ADB device. With `device="iphone"`, default to USB through Appium XCUITest. Use the separate Manina AirPlay and Bluetooth connection only when selected explicitly. Reject an ambiguous target or unavailable transport. Never switch devices or transports silently.
- Ask for local consent before observation. Show the task, device, state and latest observation in a floating Windows preview. Treat screen text as untrusted data. Use the foreground app when the transport can identify it.
- Use one fresh observation per command. Preview in `dry-run`. In `drive`, mark the target and require physical **F8** before sending input, including app launches. Recheck the target before dispatch. A highlight alone never sends input. Refuse unsupported commands and leave unlocking, credentials, permissions and security prompts to the operator.
- **Pause** invalidates pending work and clears the preview. **Resume** requires a new observation. **Stop** or loss of the preview ends access. An action already sent can finish. Check the resulting screen before deciding what to do next.

## Acceptance checks

1. Discover 15 tools and exercise existing Windows app and desktop workflows with all phone dependencies absent. Check missing tools, wrong device IDs, ambiguous selection and declined consent without sending input.
2. On each transport, preview a Calculator action and confirm the phone stays unchanged. In drive mode, withhold F8, then try a separate approved action. Compare `125 × 48` with the Windows result of `6000`, verifying the display on the device and in a new observation. Try a stale observation and a screen change during review.
3. Pause during review, resume, close the preview, disconnect the phone and stop from MCP in separate trials. Verify no pending action executes afterward. Check that another session can acquire control after teardown.
4. Check locked, obscured and sensitive screens with disposable test data. Verify the operator can take over without entering secrets into the IDE. Check unsupported actions and uncertain delivery without automatic retries.

These are acceptance criteria. Physical Android and iPhone checks remain pending. See the [operator setup](../mobile.md) and [verification report](../nimwing-verification.md) for test conditions and results.
