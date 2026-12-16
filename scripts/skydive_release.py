"""Publish the tested Python layer of a staged Windows build. Run with system Python.

Keeps the active interpreter and trusted IDE launcher paths. Does not change
registrations. The release and the live install must use identical dependencies,
Windows binaries and interpreter. Keeps the outgoing layer for rollback.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys

OWNER = "SkyDive for Windows / Freefall"
PARTS = ("Lib/site-packages/freefall", "Lib/site-packages/freefall-0.1.0.dist-info", "share/skydive")
STAGE = "2.2.0"


def plain(p):
    if p.is_symlink() or (
        p.exists() and getattr(p.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError(f"Refusing a linked installation path at {p}")
    return p


def layer(root, name):
    path = plain(root)
    for part in Path(name).parts:
        path = plain(path / part)
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("Unexpected layer location")
    return path


def verify(root):
    if (layer(root, "skydive-install.txt")).read_text().strip() != OWNER:
        raise ValueError("Missing SkyDive installation marker.")
    return [str(layer(root, "Scripts/python.exe")), "-I"]


def preflight(root, staged):
    code = "import importlib.metadata as m,sys,json; print(json.dumps([sys.version,sorted((d.name,d.version) for d in m.distributions())]))"

    def inventory(p):
        return json.loads(subprocess.check_output([*verify(p), "-c", code], timeout=15))

    if inventory(root) != inventory(staged):
        raise ValueError("Python dependencies differ. Prepare a matching release first.")
    for exe in ("skydive-worker.exe", "freefall-fixture.exe"):
        if len({sha256(layer(folder, "Scripts/" + exe).read_bytes()).digest() for folder in (root, staged)}) != 1:
            raise ValueError("Windows worker changed. A full runtime upgrade is required.")
    assert_built(staged)


def assert_built(folder):
    report = json.loads(subprocess.check_output([*verify(folder), "-m", "freefall.skydive", "doctor"], timeout=30))
    if report.get("version") != STAGE or not report["ok"] or not report["studio"]["reconstruct_available"]:
        raise ValueError("The staged version did not pass its local checks.")


def publish(root, releases, source, rollback=False):
    verify(root)
    if rollback:
        manifest = json.loads(layer(source, "backup.json").read_text())
        if manifest.get("owner") != OWNER or manifest.get("parts") != list(PARTS):
            raise ValueError("Invalid recovery copy.")
    else:
        preflight(root, source)
    key = "backup-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(4)
    backup = plain(releases) / key
    backup.mkdir()
    incoming = backup / "incoming"
    rejected = backup / "failed"
    changes = []
    for name in PARTS:
        src = layer(source, name)
        dst = layer(root, name)
        if src.exists():
            for file in src.rglob("*"):
                plain(file)
            shutil.copytree(src, incoming / name, ignore=shutil.ignore_patterns("__pycache__"))
        elif not rollback or name != "share/skydive":
            raise ValueError("Incomplete release.")
        dst.parent.mkdir(parents=True, exist_ok=True)
        (backup / name).parent.mkdir(parents=True, exist_ok=True)
    try:
        for name in PARTS:
            dst = layer(root, name)
            if dst.exists():
                dst.rename(backup / name)
            changes.append(name)
            if (incoming / name).exists():
                (incoming / name).rename(dst)
        if rollback:
            subprocess.run(
                [*verify(root), "-m", "freefall.skydive", "demo"], timeout=30, check=True, stdout=subprocess.DEVNULL
            )
        else:
            assert_built(root)
        (backup / "backup.json").write_text(json.dumps({"owner": OWNER, "parts": PARTS}))
    except BaseException:
        for name in reversed(changes):
            dst = layer(root, name)
            if dst.exists():
                (rejected / name).parent.mkdir(parents=True, exist_ok=True)
                dst.rename(rejected / name)
            if (backup / name).exists():
                (backup / name).rename(dst)
        raise
    return backup


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rollback", help="Recovery folder name in SkyDive-Releases")
    parser.add_argument("--rehearse", action="store_true", help="Use an isolated copy of the old installation")
    args = parser.parse_args()
    base = plain(Path(os.environ["LOCALAPPDATA"]) / "Programs")
    root = plain(base / "SkyDive")
    releases = plain(base / "SkyDive-Releases")
    if args.rollback and not re.fullmatch(r"backup-\d{8}-\d{6}-[a-f0-9]{8}", args.rollback):
        parser.error("Use the exact backup folder name.")
    source = plain(releases / (args.rollback or STAGE))
    if Path(sys.executable).resolve().is_relative_to(root.resolve()):
        parser.error("Use system Python.")
    if args.rehearse:
        import tempfile

        with tempfile.TemporaryDirectory(dir=releases) as work:
            clone = Path(work) / "SkyDive"
            verify(root)
            shutil.copytree(root, clone, symlinks=True)
            previous = layer(clone, PARTS[0] + "/skydive.py").read_bytes()
            backup = publish(clone, Path(work), source)
            publish(clone, Path(work), backup, True)
            if previous != layer(clone, PARTS[0] + "/skydive.py").read_bytes():
                raise RuntimeError("Rollback did not restore the original file.")
            print("Isolated upgrade and rollback passed.")
        return
    sys.path.insert(0, str(root / "Lib" / "site-packages"))
    from freefall.skydive_session import Ownership

    lock = Ownership()
    lock.take()
    try:
        recovery = publish(root, releases, source, bool(args.rollback))
    finally:
        lock.release()
    print("Installed and checked. Recovery copy", recovery)


if __name__ == "__main__":
    main()
