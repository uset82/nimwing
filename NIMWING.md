# Nimwing 3.0.0 for Windows — Operator Guide

[README](README.md) · [Installation & MSI Guide](docs/installation.md) · [Verification Report](docs/nimwing-verification.md) · [References](docs/github-repositories.md)

**Nimwing — Your AI has hands now.**

Give your request to **Codex**, **Claude Code**, **WorkBuddy AI**, **Antigravity**, or **DeepSeek Harness**. Each client launches the local `nimwing` MCP server on demand over stdio. One client owns the Windows desktop at a time. The standalone Start menu app (`Nimwing`) is optional.

## Check your IDE setup

Reload the `nimwing` MCP server in each open IDE (or restart the IDE) and open a fresh chat. Confirm **15 `nimwing_*` tools** and version **3.0.0** via `nimwing_status`:

1. `nimwing_status` — session, studio, team, and capability status
2. `nimwing_demo` — synthetic 2-control self-check (no desktop or audio access)
3. `nimwing_test_control` — disposable Win32 window typing, read-back, and click verification
4. `nimwing_open` — open Notepad/Calculator, restore a single minimized app, or bring one window forward
5. `nimwing_apps` — list visible Windows executables
6. `nimwing_connect` — bind one app (`dry-run` / `background`) or full desktop (`scope="desktop"`, `dry-run` / `drive`)
7. `nimwing_observe` — capture fresh single-use observation token, controls, and optional JPEG
8. `nimwing_act` — execute one verified action (`show`, `click`, `double`, `drag`, `scroll`, `type`, `press`)
9. `nimwing_stop` — end session and release desktop ownership
10. `nimwing_voice` — OpenRouter free speech (`nadine` default), optional offline SAPI, or one-shot local dictation
11. `nimwing_rea` — static analysis via optional local REA add-on (never executes target)
12. `nimwing_create` — create a Nimwing Studio project with frozen comparison cases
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
nimwing --version        # Print Nimwing 3.0.0
```

Temporary compatibility: the legacy `skydive` command forwards to `nimwing` during transition.

## Desktop control & safety

- `nimwing_connect(scope="desktop", mode="drive", task="...")` opens the local permission dialog and displays the non-activating floating control bar (excluded from capture via `SetWindowDisplayAffinity`).
- Moving the physical mouse or pressing a key pauses capture and input immediately. Click **Resume** on the bar and call `nimwing_observe` again before acting.
- Press **F8** to approve each marked review action (expires in 35 seconds).
- Press **Esc twice** or click **Stop** to terminate access. Five idle minutes disconnects automatically.
- `nimwing_act(..., defer=true, operation_id="...")` lets the coordinating IDE plan while an action runs; check `nimwing_status.operation` before observing again.

## Voice (`nimwing_voice`)

- Default voice: **Nadine** via OpenRouter's free `heygen/heygen-voice-1-turbo:free` model.
- Stock voices: `nadine`, `tabitha`, `bram`, `gareth`, `noelle`, `meredith`, `sabrina`, `lucian`, `weston`, `vincent`.
- Both the speech catalog and HeyGen endpoint metadata are verified strictly zero-priced before every call, with zero paid fallback.
- Explicitly select an installed voice from `offline_voices` for offline Windows SAPI speech.
- Disconnect any active desktop session before speaking or listening.

## Migrating from SkyDive 2.x

All existing data is preserved non-destructively:

- Projects and teams in `%USERPROFILE%\PROYECTOS\SkyDive Studio` are copied to `%USERPROFILE%\PROYECTOS\Nimwing Studio` with a `.nimwing-migration.json` manifest. Legacy `dive-*` project IDs and `.skydive.json` build manifests remain fully verifiable.
- Credentials in `SkyDive/OpenRouter/free` are copied to `Nimwing/OpenRouter/free` in Windows Credential Manager while leaving the legacy entry intact for rollback.
- Client registrations in Codex, Claude Code, WorkBuddy AI, Antigravity, and DeepSeek Harness replace `skydive` with `nimwing` in-place with `.bak` copies and a rollback manifest.
