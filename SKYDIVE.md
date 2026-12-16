# SkyDive is now Nimwing 3.0.0

SkyDive for Windows has been renamed to **Nimwing** (*Your AI has hands now.*) starting with version **3.0.0**.

- Main project overview: [README.md](README.md)
- Windows operator guide: [NIMWING.md](NIMWING.md)
- Standalone MSI installation & rollback: [docs/installation.md](docs/installation.md)
- Verification report: [docs/nimwing-verification.md](docs/nimwing-verification.md)

The legacy `skydive` CLI command and `freefall.skydive` Python modules remain available temporarily as compatibility aliases forwarding to `nimwing`. To migrate existing projects, team queues, and credentials reversibly, run:

```powershell
nimwing migrate --apply
```
