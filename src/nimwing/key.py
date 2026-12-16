"""Local Windows setup for Nimwing's OpenRouter free advisor and voice credential."""

from __future__ import annotations

import re
import sys

from .session import Ownership

_TARGET = "Nimwing/OpenRouter/free"
_LEGACY_TARGET = "SkyDive/OpenRouter/free"
_FORMAT = re.compile(r"sk-or-v1-[a-f0-9]{64}")


def _vault():
    if sys.platform != "win32":
        raise RuntimeError("Nimwing key setup requires Windows.")
    import win32cred

    return win32cred


def _read_target(target: str) -> str:
    try:
        vault = _vault()
        record = vault.CredRead(target, vault.CRED_TYPE_GENERIC, 0)
        value = record["CredentialBlob"].decode("utf-16-le")
        return value if _FORMAT.fullmatch(value) else ""
    except Exception:
        return ""


def read_key() -> str:
    """Read Nimwing's credential, falling back to legacy SkyDive credential for migration."""
    return _read_target(_TARGET) or _read_target(_LEGACY_TARGET)


def credential_status() -> dict[str, bool]:
    """Boolean presence only. Never return or log credential values."""
    return {
        "nimwing_configured": bool(_read_target(_TARGET)),
        "legacy_configured": bool(_read_target(_LEGACY_TARGET)),
    }


def migrate_credential() -> str:
    """Copy a valid legacy SkyDive credential to Nimwing in Windows Credential Manager.

    Leaves the legacy credential intact so rollback remains reversible.
    Never logs, returns, or writes the secret to disk.
    """
    if _read_target(_TARGET):
        return "already_present"
    legacy = _read_target(_LEGACY_TARGET)
    if not legacy:
        return "not_configured"
    vault = _vault()
    vault.CredWrite(
        {
            "TargetName": _TARGET,
            "Type": vault.CRED_TYPE_GENERIC,
            "UserName": "Nimwing",
            "CredentialBlob": legacy,
            "Persist": vault.CRED_PERSIST_LOCAL_MACHINE,
        },
        0,
    )
    return "migrated"


def _prompt() -> str | None:
    import tkinter as tk
    from tkinter import simpledialog

    root = tk.Tk()
    try:
        root.withdraw()
        return simpledialog.askstring(
            "Nimwing · Free OpenRouter models",
            "Revoke any key shared in chat. Enter a new, dedicated key.\n"
            "Disable paid plugins and external provider keys on the account.\n"
            "If an admin forces paid plugins, cancel this setup.\n\n"
            "OK replaces Nimwing’s key in Windows Credential Manager\n"
            "for this account on this PC. No network request is made.",
            parent=root,
            show="•",
        )
    finally:
        root.destroy()


def setup() -> bool:
    """Prompt in the local CLI only. Return False on cancel, and no secret on any path."""
    owner = Ownership()
    owner.take()
    try:
        try:
            vault = _vault()
            value = _prompt()
        except Exception:
            raise RuntimeError("Could not open the local Windows key setup.") from None
        if value is None:
            return False
        if not _FORMAT.fullmatch(value):
            raise RuntimeError("Enter one complete OpenRouter API key without spaces. No key was saved.")
        try:
            vault.CredWrite(
                {
                    "TargetName": _TARGET,
                    "Type": vault.CRED_TYPE_GENERIC,
                    "UserName": "Nimwing",
                    "CredentialBlob": value,
                    "Persist": vault.CRED_PERSIST_LOCAL_MACHINE,
                },
                0,
            )
        except Exception:
            raise RuntimeError("Windows Credential Manager could not save the key.") from None
        return True
    finally:
        owner.release()
