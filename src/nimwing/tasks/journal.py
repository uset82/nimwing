"""Task recovery: small sealed records, never a grant of desktop access."""

from __future__ import annotations

import hmac
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import time

_LAUNCH_PHASES = ("preparing", "launch_possible", "tab_possible")


def folder():
    if os.name == "nt":
        from win32com.shell import shell, shellcon

        # Packaged launchers can transparently redirect *files* in LocalAppData
        # to their own LocalCache. A native IDE cannot see that registration.
        # Resolve the profile from the user's token, independently of the IDE's env.
        profile = shell.SHGetFolderPath(0, shellcon.CSIDL_PROFILE, 0, 0)
        return Path(profile) / ".nimwing" / "Tasks"
    return Path.home() / ".nimwing" / "Tasks"


def _legacy_folder():
    if os.name == "nt":
        from win32com.shell import shell, shellcon

        base = shell.SHGetFolderPath(0, shellcon.CSIDL_LOCAL_APPDATA, 0, 0)
        return Path(base) / "Nimwing" / "Tasks"
    return folder()


def valid_id(value):
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{32}", value))


def protect(data):
    import win32crypt

    return win32crypt.CryptProtectData(data, "Nimwing task", None, None, None, 1)


def unprotect(data):
    import win32crypt

    try:
        return win32crypt.CryptUnprotectData(data, None, None, None, 1)[1]
    except Exception:
        raise ValueError("Unreadable local task record.") from None


def write(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(protect(json.dumps(data, allow_nan=False).encode()))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def read(path):
    with path.open("rb") as f:
        data = f.read(256_001)
    if len(data) > 256_000:
        raise ValueError("Oversized task record.")
    return json.loads(unprotect(data))


class Journal:
    def __init__(self, task_id, plan, root=None):
        if not valid_id(task_id):
            raise ValueError("Invalid recovery ID.")
        self.path = (root or folder()) / (task_id + ".checkpoint")
        self.allow_legacy = root is None
        self.rev = plan.revision
        steps = plan.steps
        self.total = len(steps)
        self.launches = {n: step["app"] for n, step in enumerate(steps, 1) if step["op"] == "open"}
        self.record = None

    def _digest(self, salt):
        return hmac.digest(bytes.fromhex(salt), self.rev.encode(), "sha256").hex()

    def begin(self):
        if self.path.exists():
            raise ValueError("Task already exists.")
        salt = secrets.token_hex(32)
        self.record = dict(
            salt=salt, plan=self._digest(salt), verified=0, pending=None, bindings={}, expires=time.time() + 86400
        )
        write(self.path, self.record)

    def load(self):
        try:
            row = read(self.path)
        except FileNotFoundError:
            # Only a missing checkpoint may use the previous location. Never
            # fall back for a damaged record, an explicit root or a live pipe.
            if not self.allow_legacy:
                raise
            legacy = _legacy_folder() / self.path.name
            row = read(legacy)
            self.path = legacy
        if row["expires"] <= time.time():
            self.clear()
            raise ValueError("Recovery window expired.")
        n = row["verified"]
        if not (
            hmac.compare_digest(self._digest(row["salt"]), row["plan"])
            and type(n) is int
            and 0 <= n <= self.total
            and (row["pending"] is None or (type(row["pending"]) is int and row["pending"] == n + 1 <= self.total))
            and all(
                app in ("paint", "notepad", "calculator") and re.fullmatch("[0-9a-f]{64}", fp)
                for app, fp in row["bindings"].items()
            )
        ):
            raise ValueError("Original plan required for recovery.")
        if "launch_phase" in row and (
            row["pending"] not in self.launches
            or row["launch_phase"] not in _LAUNCH_PHASES
            or (row["launch_phase"] == "tab_possible" and self.launches[row["pending"]] != "notepad")
        ):
            raise ValueError("Invalid launch checkpoint.")
        self.record = row
        return row

    def pending(self, n, *, preparing=False):
        if self.record["verified"] + 1 != n or n > self.total:
            raise ValueError("Out of sequence.")
        updated = dict(self.record, pending=n)
        if preparing:
            if n not in self.launches or (self.record["pending"] and self.record.get("launch_phase") != "preparing"):
                raise ValueError("A launch may already have been sent.")
            updated["launch_phase"] = "preparing"
        write(self.path, updated)
        self.record.update(updated)

    def launch_phase(self, n, phase):
        # Persist intent *before* the OS call. Only the live caller can restore
        # 'preparing' if cancellation arrived during the write, before dispatch.
        previous = self.record.get("launch_phase")
        if n != self.record["pending"] or (previous, phase) not in (
            ("preparing", "launch_possible"),
            ("launch_possible", "preparing"),
            ("launch_possible", "tab_possible"),
        ):
            raise ValueError("Invalid launch transition.")
        if phase == "tab_possible" and self.launches[n] != "notepad":
            raise ValueError("Unexpected tab request.")
        updated = dict(self.record, launch_phase=phase)
        write(self.path, updated)
        self.record.update(updated)

    def verify(self, n, app=None, fingerprint=None):
        if n != self.record["pending"]:
            raise ValueError("Unexpected verification.")
        updated = dict(self.record, pending=None, verified=n)
        if app:
            if app not in ("paint", "notepad", "calculator") or not re.fullmatch("[0-9a-f]{64}", fingerprint):
                raise ValueError("Invalid app identity.")
            updated["bindings"] = {**self.record["bindings"], app: fingerprint}
        updated.pop("launch_phase", None)
        write(self.path, updated)
        self.record.pop("launch_phase", None)
        self.record.update(updated)

    def clear(self):
        self.path.unlink(missing_ok=True)


def pending_tasks(root=None):
    items = []
    roots = (root,) if root is not None else (folder(), _legacy_folder())
    seen = set()
    for path in (p for base in roots for p in base.glob("*.checkpoint")):
        if not valid_id(path.stem) or path.stem in seen:
            continue
        seen.add(path.stem)
        try:
            data = read(path)
            if data["expires"] > time.time():
                items.append(dict(task_id=path.stem, verified=data["verified"], pending=data["pending"]))
            else:
                path.unlink(missing_ok=True)
        except (ValueError, KeyError, TypeError, OSError):
            continue
    return items[:10]
