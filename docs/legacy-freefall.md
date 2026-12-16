# Upstream Freefall Attribution & Platform Separation

Nimwing 3.0.0 is a Windows x64 product built on top of the open-source [Freefall](https://github.com/walidboulanouar/freefall) codebase under the [MIT License](../LICENSE).

## What ships in the public Nimwing Windows x64 distribution

`Nimwing-3.0.0-x64.msi` and the per-user Windows installation include **only** Windows components:

- `src/nimwing/` — Nimwing 3.0.0 MCP server (15 `nimwing_*` tools), Win32 floating bar and target marker, OpenRouter free voice (`nadine`), persistent teams, reversible migration, and Nimwing Studio.
- Shared pure-Python parsing and safety helpers from `src/freefall/` (`commands`, `elements`, `instant`, `safety`) plus temporary `freefall.skydive*` compatibility aliases.
- Native Windows x64 Rust workers (`nimwing-worker.exe`, `nimwing-fixture.exe`) compiled from `clients/windows/` and `clients/core/`.
- Bundled standalone Windows CPython 3.13 x64 runtime (`pywin32`, `PyYAML`, `mcp`, `httpx`, `pillow`, `mss`).
- Nimwing Studio REA Reconstruct helper scripts (`share/nimwing/rea-reconstruct/`). REA itself remains an optional add-on.

## Inherited non-Windows upstream components (excluded from Windows distribution)

The following inherited Freefall directories remain in git history for upstream provenance and attribution, and are **excluded** from `Nimwing-3.0.0-x64.msi`, `README.md`, and `.github/workflows/release.yml`:

- `app/` — Legacy macOS Swift application and macOS DMG packaging (`scripts/build_dmg.sh`, `scripts/check_dmg.sh`)
- `clients/linux/` — Legacy Linux X11/Wayland/AT-SPI Rust client and AppImage packaging
- `docs/freefall-*`, `docs/best-openai-skydive-alternatives/`, `docs/openai-skydive-alternative-*/` — Upstream Freefall static website pages
- `assets/freefall-*` — Legacy Freefall macOS screenshots and logos
- `pyobjc-*` — macOS-only optional environment-marker dependencies (never installed on Windows)
