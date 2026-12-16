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


def folder():
    return Path(os.environ["LOCALAPPDATA"]) / "Nimwing" / "Tasks"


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
        self.rev = plan.revision
        self.total = len(plan.steps)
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
        row = read(self.path)
        if row["expires"] <= time.time():
            self.clear()
            raise ValueError("Recovery window expired.")
        n = row["verified"]
        if not (
            hmac.compare_digest(self._digest(row["salt"]), row["plan"])
            and type(n) is int
            and 0 <= n <= self.total
            and row["pending"] in (None, n + 1)
            and all(
                app in ("paint", "notepad", "calculator") and re.fullmatch("[0-9a-f]{64}", fp)
                for app, fp in row["bindings"].items()
            )
        ):
            raise ValueError("Original plan required for recovery.")
        self.record = row
        return row

    def pending(self, n):
        if self.record["verified"] + 1 != n or n > self.total:
            raise ValueError("Out of sequence.")
        self.record["pending"] = n
        write(self.path, self.record)

    def verify(self, n, app=None, fingerprint=None):
        if n != self.record["pending"]:
            raise ValueError("Unexpected verification.")
        if app:
            if app not in ("paint", "notepad", "calculator") or not re.fullmatch("[0-9a-f]{64}", fingerprint):
                raise ValueError("Invalid app identity.")
            self.record["bindings"][app] = fingerprint
        self.record.update(pending=None, verified=n)
        write(self.path, self.record)

    def clear(self):
        self.path.unlink(missing_ok=True)


def pending_tasks(root=None):
    items = []
    for path in (root or folder()).glob("*.checkpoint"):
        if not valid_id(path.stem):
            continue
        try:
            data = read(path)
            if data["expires"] > time.time():
                items.append(dict(task_id=path.stem, verified=data["verified"], pending=data["pending"]))
            else:
                path.unlink(missing_ok=True)
        except (ValueError, KeyError, TypeError, OSError):
            continue
    return items[:10]
