# Software, AI workflows and devices

## Choose the first probe

Start with an authorized artifact, a feature and a question. Check whether existing documentation, a supported extension point or an open implementation already answers it. Do not run unknown target files. Use copies. A packaged client can reveal its own decisions while leaving server logic unknowable.

Use the connected REA server's current schema. The names below are MCP tools. An explicit path means the path visible to the REA host. Use the installed `rea` CLI and its command help if MCP is unavailable. Do not change configuration merely because an analyzer is missing.

| Evidence | First useful read |
| --- | --- |
| Complete repository | Trace callers and tests with normal source tools. Switch to REA for a packaging or runtime question the source cannot answer. |
| Electron, JavaScript directory or ASAR | `analyze_javascript_application` with `input_path` and `detail="summary"` for large inputs. Follow the relevant event, module or resource. |
| Shipped archive or package | `open_binary` and `inspect_artifact` for member inventory. Distinguish resources and application code from the wrapper. |
| Local .NET assembly or APK | `inspect_managed_artifact` or `inspect_android_package`. Identify the specific type, method and resource that affect the behavior. |
| Windows executable or native library | Prefer focused metadata such as `inspect_pe_imports` for an explicit PE path. For deeper analysis use `open_binary` and the available provider's focused views. An import establishes a dependency, never that the feature executed. |
| Supplied browser or device recording | `inspect_web_network_capture`, `inspect_packet_capture` or `decode_signal_recording` where supported. Restrict analysis to sanitized captures from the permitted workflow. |

Save the tool, versions, artifact digest, exact locator, returned Evidence ID, partial coverage and unknowns. With a retained `parent_evidence_id` use `inspect_analysis_view` for focused pages. Cite only records you inspected. Export needed evidence before releasing a target you opened with `close_binary`. In a dedicated investigation, follow the installed REA guidance for checkpointing before cleanup. Never reset unrelated sessions. Retained IDs alone may not survive a new process.

## App behavior and exported files

Map the entry point, packaging, relevant configuration, user event, state change and result. Record the file, symbol or address, input, output, callers and references for each link. Distinguish delivered source, decompiler reconstruction and inferred behavior.

For example, two clicks might be debounced for a fixed interval or ignored during an animation. Change the animation duration while keeping click spacing fixed. Predict which second click should work under each hypothesis. Repeat and check the resulting state. A successful input dispatch alone proves little.

For an export, compare an empty document, a single object and a single-property change. Repeat an identical export to isolate variable metadata. Locate differences by byte offset, container member or structured path. Keep uncertain fields opaque. Start with a read-only parser. Test nested data, unknown versions, truncation, lengths and an unseen valid sample. Report what can be decoded safely. Never equate parsing one sample with full compatibility.

For a client exchange, correlate one action to a sanitized method, data shape, status, initiating module and visible outcome. Strip headers, cookies, private payloads and unique tokens. Mock unavailable backend behavior and label the substitute. Keep requests within the normal authorized interface.

## AI feature

Map input → context selection → model call → tool action → retained state. Cite a file or event per edge. Use synthetic facts and fresh, isolated sessions to distinguish retrieval from visible conversation history. Compare records present, absent and changed in a disposable copy. Repeat under the same settings and report run counts. Log tool completion separately from evidence that a goal was met. Observable behavior cannot establish private instructions, model weights or a hidden architecture.

## Ordinary device or peripheral

Use the exact model, documented interfaces and public compatibility information. Work offline on supplied recordings or a simulator first. For one action per trial, log initial state, input, message, response, resulting state and timing. Repeat an unchanged action before attributing a varying byte to a button, counter or checksum. Preserve unknown data. Test a narrow decoder or adapter against held-out captures and malformed messages. Require authorization and a recovery route for any live transmission, settings change or actuation. Verify device state independently of a successful send.
