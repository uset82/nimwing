"""Smoke-test an extracted runtime with disposable client registrations. No live IDE or desktop access."""

import asyncio
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import tomllib

import yaml


def read_entry(path):
    raw = path.read_text(encoding="utf-8-sig")
    if path.suffix == ".toml":
        return tomllib.loads(raw)["mcp_servers"]["nimwing"]
    if path.suffix == ".yml":
        return next(e["config"] for p in yaml.safe_load(raw) for e in p["insert"] if e["id"] == "nimwing-mcp")
    return json.loads(raw)["mcpServers"]["nimwing"]


async def check():
    python = Path(sys.executable).resolve()
    scripts = python.parents[2] / "scripts"
    if not (scripts / "nimwing_clients.py").is_file():
        raise RuntimeError("Run with the staged or extracted Nimwing runtime.")
    sys.path.insert(0, str(scripts))
    import nimwing_clients as clients

    with tempfile.TemporaryDirectory(prefix="nimwing-profile-check-") as folder:
        home = Path(folder)
        originals = {}
        for relative in clients.PROFILES.values():
            path = home / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            raw = {".toml": b"# disposable\n", ".json": b'{"mcpServers":{}}\n', ".yml": b"[]\n"}[path.suffix]
            path.write_bytes(raw)
            originals[path] = raw
        changes = clients.plan(home, python, clients.PROFILES)
        with redirect_stdout(io.StringIO()):
            manifest = clients.apply(changes, manifest_dir=home / "backups")
        try:
            for change in changes:
                entry = read_entry(change.path)
                if entry["args"] != clients.ARGS or Path(entry["command"]) != python:
                    raise RuntimeError("Unexpected client registration.")
                if await clients.probe(python, verify_mobile=True) != 15:
                    raise RuntimeError("Unexpected tool count.")
                print(f"{change.client}  PASS  disposable profile and candidate stdio preview")
        finally:
            if clients.rollback(manifest) != len(originals) or any(
                p.read_bytes() != raw for p, raw in originals.items()
            ):
                raise RuntimeError("Failed to restore disposable profiles.")
        print("Restored all disposable registrations byte for byte.")


if __name__ == "__main__":
    asyncio.run(check())
