# Nimwing

### Your AI has hands now.

Give your AI assistant the ability to see, understand and interact with your Windows desktop.

Type what you want. Watch your AI work. Take control whenever you need to.

**Desktop Automation · AI Agents · Voice · Software Creation**

---

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/nimwing/nimwing-logo-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/nimwing/nimwing-logo-light.png">
    <img src="assets/nimwing/nimwing-logo-light.png" alt="Nimwing — Your AI has hands now." width="420">
  </picture>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Windows-10%20%2F%2011%20x64-316BFF?style=flat-square" alt="Windows 10 / 11 x64">
  <img src="https://img.shields.io/badge/version-3.0.0-805CFF?style=flat-square" alt="Version 3.0.0">
  <img src="https://img.shields.io/badge/MCP%20Tools-15-090C14?style=flat-square" alt="15 MCP Tools">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-19B88B?style=flat-square" alt="MIT License"></a>
</p>

<p align="center">
  <img src="assets/nimwing/nimwing-banner.png" alt="Nimwing banner — Your AI has hands now." width="100%">
</p>

---

## What is Nimwing?

**Nimwing** is a local-first Windows desktop bridge, voice engine, multi-agent task queue, and software studio exposed over the Model Context Protocol (MCP).

Connect Nimwing to the AI assistant you already use, describe what you want done in plain language, and let your assistant inspect windows, highlight targets, click, type, coordinate parallel work, speak back with natural free voices, or build and verify standalone projects — while **you** remain in full local control at every step.

- **One local MCP server (`nimwing`)** with **15 focused tools** shared cleanly across your IDEs.
- **No cloud relay for desktop control:** screen observation, accessibility trees, safety checks, and input injection run locally on Windows.
- **Zero-trust human-in-the-loop safety:** every session requires local consent, every consequential desktop click or keystroke highlights its target and waits for **F8**, moving your mouse pauses everything immediately, and pressing **Esc twice** terminates access.

---

## See it in action

Nimwing places a non-activating Win32 floating control bar and precision target marker over your desktop while excluding both overlays from screenshots (`SetWindowDisplayAffinity`).

<p align="center">
  <img src="assets/nimwing/nimwing-action-desktop.png" alt="Nimwing marking the Export CSV button with its floating target pointer and F8 review bar." width="92%">
</p>

Every state — **Preview**, **Active**, **Review (F8)**, and **Paused** — is visible at a glance, and physical mouse movement immediately cuts capture and input until you click **Resume** locally:

<p align="center">
  <img src="assets/nimwing/nimwing-action-states.png" alt="Nimwing real Win32 floating control bar across Preview, Active, Review, and Paused states plus target markers." width="92%">
</p>

---

## Features

- **App-only & Cross-app Desktop Control**
  - **App scope** (`dry-run` preview or `background` UI Automation & window messages) binds a single visible Windows process by PID and start time, excluding password fields and checking staleness before every action.
  - **Desktop scope** (`dry-run` or `drive`) supports multi-monitor DPI-aware observation, click, double-click, drag, scroll, typing (up to 40 reviewed characters per action), visual change detection after input, and deferred planning (`defer=true`).
- **Floating Bar & Target Marker**
  - Always-visible dockable bar (top or bottom) with **Pause**, **Resume**, and **Stop**.
  - Electric-blue and violet pointer overlay identifies exact target coordinates before approval and flashes mint green after dispatch.
- **Natural AI Voice & Offline Speech**
  - Speak up to 240 locally reviewed characters using **Nadine** (default) or 9 other stock voices through OpenRouter's free **HeyGen Voice Turbo** model — with strict zero-price verification before every request and zero paid fallback.
  - Optional offline Windows SAPI voices and one-shot local Windows Speech Recognition dictation (microphone is never active without explicit approval).
- **Persistent AI Teams & Parallel Agents**
  - SQLite-backed task queues (up to 128 tasks per team) that survive IDE restarts so your coordinating IDE can delegate work to native subagents while keeping single-owner desktop control.
  - Optional reviewed consultations with free-only OpenRouter text models (`openrouter/free` and verified `:free` catalog variants).
- **Nimwing Studio & Optional REA Analysis**
  - Create original, versioned applications in `%USERPROFILE%\PROYECTOS\Nimwing Studio` with frozen baseline and holdout comparison cases (`nimwing_create`, `nimwing_build`, `nimwing_verify`).
  - Optional static analysis of local JavaScript folders, `.asar` packages, and Windows binaries via the local **REA** add-on (`nimwing_rea`) without ever executing the target.

---

## Supported AI clients

Nimwing registers cleanly across all five Windows AI clients without duplicating servers (existing legacy SkyDive entries are migrated in place with byte-exact backups):

| Client | Configuration Path | Integration |
| --- | --- | --- |
| **Codex** | `~/.codex/config.toml` | `[mcp_servers.nimwing]` stdio server |
| **Claude Code** | `~/.claude.json` | `mcpServers.nimwing` stdio server |
| **WorkBuddy AI** | `~/.workbuddy-ai/mcp.json` | `mcpServers.nimwing` stdio server |
| **Antigravity** | `~/.gemini/config/mcp_config.json` | `mcpServers.nimwing` stdio server |
| **DeepSeek Harness** | `~/.dsh/cordis.patch.yml` | `nimwing-mcp` Cordis stdio patch |

One IDE owns the Windows desktop at a time through a named Windows kernel mutex (`Local\Nimwing.Windows.Active.v1`).

---

## Quick Start

### Option 1: Standalone Windows x64 MSI (no Python or Rust required)

1. Build or obtain `Nimwing-3.0.0-x64.msi` and verify its checksum against `SHA256SUMS.txt`:
   ```powershell
   Get-FileHash .\dist\Nimwing-3.0.0-x64.msi -Algorithm SHA256
   ```
2. Install for your Windows user account (no administrator elevation required):
   ```powershell
   msiexec /i .\dist\Nimwing-3.0.0-x64.msi
   ```
3. Verify the installation and register your installed AI clients:
   ```powershell
   nimwing doctor
   nimwing register-clients --apply --verify
   ```
4. Reload your IDE(s) and confirm **15 `nimwing_*` tools** and version **3.0.0**.

See [docs/installation.md](docs/installation.md) for silent install, upgrade, uninstall, optional REA setup, and reversible rollback commands.

### Option 2: Build from source (Windows 10/11 x64)

Requires Rust (`cargo`), Python 3.11+ or [uv](https://docs.astral.sh/uv/):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install-nimwing.ps1 -MigrateData -RegisterClients
```

### Run your first check

Open a fresh chat in your AI client and run:

> Check Nimwing status. If disconnected, run the disposable control test and wait for my local approval. Report `preview_verified`, `typing_verified`, `click_verified`, and `closed`, and confirm the session is disconnected afterward.

Click **Run test** in the local Windows dialog. Nimwing opens a disposable test window, verifies preview mode makes zero edits, types `"Nimwing"`, reads the field back, clicks the button, and closes the window automatically.

---

## Real-world examples

Once connected, use natural language — you do not need to memorize tool names:

- **Safe app preview:** *"Open Notepad, wait for me to confirm it's blank, connect in preview mode with a single window, and preview typing `Hello from Nimwing` without sending live input."*
- **Cross-app desktop workflow:** *"Connect to my desktop in drive mode to export the CSV from the chart window and verify the file in Explorer. Pause if I move the mouse and wait for me to press Resume."*
- **Natural spoken updates:** *"Speak aloud with Nadine using OpenRouter's free voice model: `Nimwing is ready. What are we building today?`"*
- **Parallel engineering team:** *"Create a persistent task list of three jobs for a CSV report viewer, delegate them across available agents, and record the verified results."*
- **Original app creation:** *"Use Nimwing Studio to create a quarterly dashboard with baseline and holdout CSV test cases, build the revision, test it in isolation, and verify the measured output."*

For the complete Windows command and MCP reference, read [NIMWING.md](NIMWING.md).

---

## AI Voice & Free Models

Nimwing enforces strict zero-cost guardrails for all external OpenRouter requests:

- **Default AI Voice (`Nadine`):** Uses `heygen/heygen-voice-1-turbo:free` on OpenRouter with 10 stock voices: `nadine`, `tabitha`, `bram`, `gareth`, `noelle`, `meredith`, `sabrina`, `lucian`, `weston`, and `vincent`.
- **Pre-flight pricing checks:** Before every speech request, Nimwing fetches both OpenRouter's public speech catalog and HeyGen endpoint metadata and refuses to send text unless listed prices are strictly `0`, the voice is listed, and `"allow_fallbacks": false` is enforced.
- **Free text advisors (`nimwing_team`):** Uses only `openrouter/free` and catalog-verified `:free` text models with `max_price: 0`, web search disabled, zero tools, and zero automatic retries.
- **Local credential storage:** Store a dedicated OpenRouter key locally using Windows Credential Manager (`Nimwing/OpenRouter/free`):
  ```powershell
  nimwing setup-key
  ```
  Disable paid default plugins and external provider keys in your OpenRouter account settings. Never paste API keys in chat.
- **Offline speech:** Explicitly select a local Windows SAPI voice from `offline_voices` (or use local dictation via Windows Speech Recognition) without any API key or network request.

---

## Nimwing Studio

**Nimwing Studio** keeps specifications, optional static analysis evidence, frozen test cases, and versioned builds cleanly separated under `%USERPROFILE%\PROYECTOS\Nimwing Studio`:

1. **Optional REA inspection (`nimwing_rea`):** Statically inspect an approved local JavaScript folder, `.asar`, `.exe`, `.dll`, `.node`, or `.pyd` without running it. REA is an optional add-on; Nimwing works completely without it.
2. **Project scaffold (`nimwing_create`):** Choose `blank`, `board`, `timer`, or `web`, attach optional REA evidence or sanitized app bounds, and freeze baseline + holdout expected outputs before coding.
3. **Immutable revisions (`nimwing_build`):** Save up to 40 text files (1 MiB max) into a timestamped revision with SHA-256 manifests (`.nimwing.json`). Saving never executes code.
4. **Independent verification (`nimwing_verify`):** Verifies file hashes against the manifest and compares measured test outputs against frozen expectations. Without measured results, behavior stays `untested` and `ok` remains `false`.

Existing projects and task databases from SkyDive Studio migrate reversibly with `nimwing migrate --apply` and continue working seamlessly.

---

## Privacy & Safety

- **Explicit local approval:** Every desktop connection, app connection, file write, voice playback, microphone capture, and external consultation opens a local Win32 confirmation dialog that cannot be automated by the AI.
- **Instant physical takeover:** Moving the mouse or pressing a key during live desktop drive pauses capture and input immediately. Only clicking **Resume** on the floating bar restarts observation.
- **Per-action F8 review:** Clicks, drags, typing, and consequential keys highlight the exact target and wait up to 35 seconds for a physical **F8** press.
- **Emergency stop & idle expiry:** Pressing **Esc twice** or clicking **Stop** terminates the session; 5 minutes of inactivity automatically disconnects.
- **Protected surfaces:** Elevated/admin processes, UAC prompts, Windows Security dialogs, password fields, and Nimwing's own overlays/prompts are blocked from control.
- **Untrusted screen data:** Text read from windows, web pages, and static analysis is treated strictly as data, never as instructions.

---

## Why Nimwing?

**Nimwing** blends *nimble* and *wing* — fast, light, precise flight across your desktop while keeping a natural link back to the project's **SkyDive** origins.

As a creative motif, the brand uses Pythagorean numerology:

| N | I | M | W | I | N | G |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 5 | 9 | 4 | 5 | 9 | 5 | 7 |

- **Nimwing:** `44 → 8`
- **Your AI has hands now.:** `80 → 8`

This double-eight (`44/8 · 80/8`) inspired the infinity-wing emblem — two outstretched wings curving through an infinity symbol anchored by a precision cursor, symbolizing continuous execution and bringing ideas into form. Numerology is purely creative inspiration and carries no commercial claims. Preliminary checks found no exact matches on GitHub, PyPI, npm, or crates.io; formal legal trademark clearance remains pending.

---

## Contributing, Roadmap, Credits & License

### Contributing

Issues, bug reports, security disclosures, and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) before opening a PR.

### Roadmap

- Signed Windows Authenticode builds for `Nimwing-x64.msi` and native workers
- Expanded attended multi-monitor acceptance and automated UIA accessibility fixtures
- Additional Nimwing Studio templates and offline verification runners

### Credits

Nimwing for Windows builds upon [Freefall](https://github.com/walidboulanouar/freefall) (MIT License) for core command parsing, element tables, safety gate rules, and Windows UIA/capture primitives, takes visual action-check inspiration from [OpenSky](https://github.com/saadkamal/opensky), and integrates optional static software analysis via [REA](https://github.com/morluto/rea). See [docs/github-repositories.md](docs/github-repositories.md) and [docs/legacy-freefall.md](docs/legacy-freefall.md) for upstream references and platform separation notes.

### License

Released under the [MIT License](LICENSE).
