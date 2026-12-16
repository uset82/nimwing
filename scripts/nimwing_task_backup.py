"""Preserve the patched 4.1.0 installation before a Windows 4.2 upgrade.

Use the checkout's Python, outside the installed runtime. Run create, then verify ID.
To roll back, stop the tray and IDE servers, uninstall 4.2 and reinstall the original
4.1.0 MSI. Run restore ID to preview and add --apply to write only the differences.
No live channels, task checkpoints, approvals or desktop credentials are restored.
"""

from __future__ import annotations

import argparse
import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re
import secrets
import stat
import sys
from zipfile import BadZipFile, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import nimwing_clients as clients
finally:
    sys.path.pop(0)

VERSION = "4.1.0"
STARTUP = "Nimwing Task Host.lnk"
SITE = "runtime/python/Lib/site-packages"
META = f"{SITE}/nimwing-{VERSION}.dist-info/METADATA"
FILES = ("nimwing-install.txt", "nimwing.ico", "LICENSE.txt")
TREES = ("bin", "runtime", "scripts", "share")
REQUIRED = {"nimwing-install.txt", META, "runtime/python/python.exe", f"{SITE}/nimwing/tasks/ipc.py"}


@dataclass(frozen=True)
class Layout:
    home: Path
    install: Path
    startup: Path

    @property
    def backups(self):
        return self.home / ".nimwing" / "Backups"

    @property
    def settings(self):
        return {name: self.home / rel for name, rel in clients.PROFILES.items()} | {STARTUP: self.startup / STARTUP}


def windows_layout():
    from win32com.shell import shell, shellcon

    def folder(key):
        return Path(shell.SHGetFolderPath(0, key, 0, 0))

    return Layout(
        folder(shellcon.CSIDL_PROFILE),
        folder(shellcon.CSIDL_LOCAL_APPDATA) / "Programs" / "Nimwing",
        folder(shellcon.CSIDL_STARTUP),
    )


def _plain(path):
    # Never let a junction redirect the backup, source files or restore writes.
    if path.resolve() != path or path.is_symlink():
        raise ValueError("Unexpected redirected location.")
    return path


def _inventory(layout):
    root = _plain(layout.install)
    if (root / FILES[0]).read_text(encoding="utf-8").strip() != "Nimwing for Windows":
        raise ValueError("Unexpected installation.")
    site = root / SITE
    if list(site.glob("nimwing-*.dist-info")) != [(root / META).parent] or (
        f"Version: {VERSION}" not in (root / META).read_text(encoding="utf-8").splitlines()
    ):
        raise ValueError("Install the original 4.1.0 MSI first.")

    def walk(base):
        for p in base.iterdir():
            info = p.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError("Refusing links in the runtime.")
            if stat.S_ISDIR(info.st_mode):
                yield from walk(p)
            elif stat.S_ISREG(info.st_mode):
                yield p
            else:
                raise ValueError("Unexpected file type.")

    paths = {name: _plain(root / name) for name in FILES}
    for tree in TREES:
        paths.update((p.relative_to(root).as_posix(), p) for p in walk(_plain(root / tree)))
    if not REQUIRED <= paths.keys():
        raise ValueError("Incomplete installation.")
    return paths


def _seal(raw):
    import win32crypt

    return win32crypt.CryptProtectData(raw, "Nimwing rollback", None, None, None, 1)


def _unseal(data):
    import win32crypt

    return win32crypt.CryptUnprotectData(data, None, None, None, 1)[1]


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _settings(layout):
    return {name: clients._read(_plain(path)) for name, path in layout.settings.items()}


def create(layout):
    paths = _inventory(layout)
    original = _settings(layout)
    if original[STARTUP] is not None and not _owned(layout):
        raise ValueError("Unrecognized sign-in shortcut.")
    key = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(6)
    folder = _plain(layout.backups / key)
    folder.mkdir(mode=0o700, parents=True)
    archive = folder / "installation.zip"
    with ZipFile(archive, "x") as z:
        for name, path in paths.items():
            z.write(path, name)
    # Verify the archived content against the installation before publishing a manifest.
    with ZipFile(archive) as z:
        for name, path in paths.items():
            with z.open(name) as member:
                if hashlib.file_digest(member, "sha256").hexdigest() != _digest(path):
                    raise ValueError("Installation changed during backup.")
    if paths.keys() != _inventory(layout).keys() or original != _settings(layout):
        raise ValueError("Runtime or configuration changed during backup.")
    entry = {
        "format": 1,
        "version": VERSION,
        "id": key,
        "root": str(layout.install),
        "sha256": _digest(archive),
        "settings": {
            name: base64.b64encode(data).decode("ascii") if data is not None else None
            for name, data in original.items()
        },
    }
    # Configurations can contain unrelated secrets. Keep them out of plaintext files and output.
    with (folder / "manifest.dpapi").open("xb") as stream:
        stream.write(_seal(json.dumps(entry).encode()))
    return key


def verify(layout, key):
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{12}", key):
        raise ValueError("Invalid backup ID.")
    folder = layout.backups / key
    entry = json.loads(_unseal(_plain(folder / "manifest.dpapi").read_bytes()))
    archive = _plain(folder / "installation.zip")
    if not (
        entry["format"] == 1
        and entry["version"] == VERSION
        and entry["id"] == key
        and entry["root"] == str(layout.install)
        and entry["settings"].keys() == layout.settings.keys()
        and entry["sha256"] == _digest(archive)
    ):
        raise ValueError("Backup integrity or destination mismatch.")
    settings = {
        name: base64.b64decode(data, validate=True) if data is not None else None
        for name, data in entry["settings"].items()
    }
    with ZipFile(archive) as z:
        names = z.namelist()
        if not REQUIRED <= set(names) or len(set(names)) != len(names) or z.testzip():
            raise ValueError("Incomplete or corrupt archive.")
    return archive, settings


def _owned(layout):
    from nimwing.tasks.tray import owns_shortcut

    return owns_shortcut(layout.settings[STARTUP], layout.install / "runtime/python/pythonw.exe")


def _missing_cache(layout, name):
    """An MSI reinstall can omit caches created on the previous run."""
    rel = PureWindowsPath(name)
    if not (
        name == rel.as_posix()
        and rel.parts[:2] == ("runtime", "python")
        and rel.parent.name == "__pycache__"
        and re.fullmatch(r"[a-zA-Z_0-9]+\.cpython-[0-9]+\.pyc", rel.name)
        and all(re.fullmatch(r"[a-zA-Z0-9_-]+", part) for part in rel.parts[:-1])
    ):
        raise ValueError("Reinstalled runtime is missing a file.")
    target = _plain(layout.install.joinpath(*rel.parts))
    if not target.parent.parent.is_dir():
        raise ValueError("Reinstalled runtime is missing a package.")
    return target


def restore(layout, key, *, apply=False, replace_settings=False):
    archive, saved = verify(layout, key)
    live = _inventory(layout)
    current = _settings(layout)
    changes = []
    # Only restore enumerated destinations and verified generated caches. No extractall.
    with ZipFile(archive) as z:
        names = set(z.namelist())
        if live.keys() - names:
            raise ValueError("Reinstalled runtime has additional files.")
        for name in names - live.keys():
            changes.append((_missing_cache(layout, name), None, z.read(name)))
        for name, path in live.items():
            before = path.read_bytes()
            after = z.read(name)
            if before != after:
                changes.append((path, before, after))
    print(f"Runtime files to restore  {len(changes)}")
    for name, path in layout.settings.items():
        if current[name] == saved[name]:
            continue
        print(f"Changed setting  {name}")
        if name == STARTUP:
            if current[name] is not None and not _owned(layout):
                raise ValueError("Unrecognized sign-in shortcut.")
        elif saved[name] is None:
            raise ValueError("Refusing to delete a newly created client profile.")
        if apply and not replace_settings:
            raise ValueError("Review changed settings before adding --replace-settings.")
        changes.append((path, current[name], saved[name]))
    if not apply or not changes:
        return len(changes)
    if current != saved:
        print(f"Pre-restore backup  {create(layout)}")
    written = []
    try:
        for path, before, after in changes:
            if before is None and path.is_relative_to(layout.install):
                _plain(path.parent).mkdir(exist_ok=True)
            clients._publish(_plain(path), before, after)
            written.append((path, before, after))
        if _settings(layout) != saved:
            raise ValueError("Configuration changed during restore.")
        with ZipFile(archive) as z:
            restored = _inventory(layout)
            if names != restored.keys():
                raise ValueError("Installed file list changed during restore.")
            for name, path in restored.items():
                if path.read_bytes() != z.read(name):
                    raise ValueError("Runtime readback failed.")
    except BaseException:
        for path, before, after in reversed(written):
            try:
                clients._publish(_plain(path), after, before)
            except (OSError, clients.SetupError, ValueError):
                print("A concurrent change prevented full rollback. Inspect the installation.", file=sys.stderr)
        raise
    return len(changes)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("create")
    modes.add_parser("verify").add_argument("id")
    rollback = modes.add_parser("restore")
    rollback.add_argument("id")
    rollback.add_argument("--apply", action="store_true", help="Write the changes after reinstalling the 4.1 MSI")
    rollback.add_argument("--replace-settings", action="store_true", help="Also restore changed IDE files and sign-in")
    args = parser.parse_args(argv)
    try:
        layout = windows_layout()
        if args.mode == "restore":
            from nimwing.session import Ownership
            from nimwing.tasks import ipc

            if Path(sys.executable).resolve().is_relative_to(layout.install):
                raise ValueError("Use a separate development Python to restore.")
            lock = Ownership()
            lock.take()
            try:
                status = ipc.waiting_status()
                if status["supervisor_state"] != "inactive" or status["state"] not in ("missing", "expired"):
                    raise ValueError("Exit the task host and tray before restoring.")
                count = restore(layout, args.id, apply=args.apply, replace_settings=args.replace_settings)
            finally:
                lock.release()
            print("Restored" if args.apply else "Preview only", count)
        else:
            key = create(layout) if args.mode == "create" else args.id
            archive, settings = verify(layout, key)
            print(f"Verified backup  {key}")
            print(f"Location  {archive.parent}")
            print(f"Installation SHA-256  {_digest(archive)}")
            print(f"IDE files  {sum(v is not None for k, v in settings.items() if k != STARTUP)}")
            print(f"Sign-in shortcut present  {settings[STARTUP] is not None}")
        return 0
    except (ValueError, OSError, RuntimeError, BadZipFile, clients.SetupError) as exc:
        print(f"Nimwing backup operation failed. {exc}", file=sys.stderr)
    except Exception:
        print("Could not verify this Windows user's local backup.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
