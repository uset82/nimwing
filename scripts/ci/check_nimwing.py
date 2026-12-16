"""Run with the isolated Python from a Windows stage or administrative MSI extract."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
from importlib import import_module, metadata
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile


def check_runtime(version: str) -> None:
    python = Path(sys.executable).resolve()
    root = python.parents[2]
    if metadata.version("nimwing") != version:
        raise ValueError("MSI version must match the installed Nimwing package.")
    for module in (
        "tkinter",
        "sqlite3",
        "ssl",
        "comtypes.client",
        "win32pipe",
        "win32com.shell.shell",
        "win32job",
        "nimwing.tasks.host",
        "nimwing.tasks.input",
        "nimwing.tasks.tray",
        "nimwing.tasks.supervisor",
        "nimwing.tasks.prefetch",
    ):
        import_module(module)
    mobile = import_module("nimwing.mobile")
    package = Path(mobile.__file__).resolve().parent
    if not package.is_relative_to(python.parent):
        raise ValueError("Mobile modules must come from the bundled interpreter.")
    source = Path(__file__).resolve().parents[2] / "src/nimwing/mobile"
    if {p.relative_to(source) for p in source.rglob("*.py")} != {p.relative_to(package) for p in package.rglob("*.py")}:
        raise ValueError("Installed mobile modules do not match the source file list.")
    for file in source.parent.rglob("*.py"):
        relative = file.relative_to(source.parent)
        if (package.parent / relative).read_bytes() != file.read_bytes():
            raise ValueError(f"Stale Nimwing source in installer: {relative}")
    helper = "nimwing_clients.py"
    if (Path(__file__).resolve().parents[1] / helper).read_bytes() != (root / "scripts" / helper).read_bytes():
        raise ValueError("The bundled client registration script differs from the build input.")
    for name in ("android", "companion", "airplay", "xcuitest", "preview", "policy", "session"):
        import_module(f"nimwing.mobile.{name}")
    doctor = subprocess.check_output([python, "-I", "-B", "-m", "nimwing", "doctor"], cwd=root, timeout=45)
    report = json.loads(doctor)
    if not (
        report["ok"]
        and report["version"] == version
        and report["windows_tasks"]["version"] == 1
        and report["desktop_accessed"] is False
        and Path(report["worker"]).resolve() == root / "bin/nimwing-worker.exe"
        and {"android", "iphone"} <= report["mobile"].keys()
    ):
        raise ValueError("Bundled Nimwing doctor failed.")
    # Use the shipped client helper's transport directly. Never read or write IDE profiles.
    sys.path.insert(0, str(root / "scripts"))
    import nimwing_clients

    count = asyncio.run(nimwing_clients.probe(python, verify_mobile=True))
    if count != 15:
        raise ValueError(f"Unexpected MCP tool count {count}")
    print(f"Nimwing {version} doctor, {count} stdio tools and mobile routing passed.")


def check_apk(path: Path) -> None:
    # Only the companion, its icon and resources. The v2/v3 signature is outside ZIP entries.
    with ZipFile(path) as apk:
        required = {"AndroidManifest.xml", "classes.dex", "resources.arsc", "res/drawable-nodpi-v4/nimwing.png"}
        if sorted(apk.namelist()) != sorted(required):
            raise ValueError("Unexpected Android companion contents.")
        if apk.testzip() is not None:
            raise ValueError("Corrupt Android companion.")
    print(f"Verified APK contents for {path.name}")


def check_extraction(root: Path, stage: Path) -> None:
    """Compare the whole extracted tree, including compiled Python and native workers."""

    def inventory(folder):
        return {item.relative_to(folder) for item in folder.rglob("*") if item.is_file()}

    files = inventory(stage)
    if not files or files != inventory(root):
        raise ValueError("Extracted MSI inventory differs from the staging directory.")
    for relative in sorted(files):
        with (stage / relative).open("rb") as source, (root / relative).open("rb") as extracted:
            if hashlib.file_digest(source, "sha256").digest() != hashlib.file_digest(extracted, "sha256").digest():
                raise ValueError(f"Extracted MSI file differs from staged input: {relative}")
    print(f"All {len(files)} extracted files match the staged payload.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("version", nargs="?")
    target.add_argument("--apk", type=Path)
    parser.add_argument("--compare-stage", type=Path)
    args = parser.parse_args()
    if args.apk:
        check_apk(args.apk)
    else:
        if args.compare_stage:
            check_extraction(Path(sys.executable).resolve().parents[2], args.compare_stage.resolve(strict=True))
        check_runtime(args.version)
