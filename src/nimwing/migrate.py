"""Reversible migration of SkyDive Studio projects, team records, and credentials to Nimwing."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import sys

from . import key as key_store
from . import studio

_RECEIPT = ".nimwing-migration.json"


def legacy_studio_dir() -> Path:
    return Path.home() / "PROYECTOS" / "SkyDive Studio"


def _is_link(path: Path) -> bool:
    if path.is_symlink():
        return True
    if path.exists():
        attrs = getattr(path.lstat(), "st_file_attributes", 0)
        return bool(attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    return False


def _plain(path: Path) -> Path:
    for parent in reversed(path.parents):
        if parent != Path(parent.anchor) and _is_link(parent):
            raise ValueError(f"Refusing linked path: {parent}")
    if _is_link(path):
        raise ValueError(f"Refusing linked path: {path}")
    return path


def _digest(path: Path) -> str:
    h = sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _team_count(db_path: Path) -> int:
    if not db_path.is_file():
        return 0
    con = sqlite3.connect(db_path, timeout=2)
    try:
        row = con.execute("SELECT COUNT(DISTINCT team) FROM tasks").fetchone()
        return int(row[0]) if row else 0
    except sqlite3.Error:
        return 0
    finally:
        con.close()


def _project_ids(folder: Path) -> list[str]:
    if not folder.is_dir():
        return []
    return sorted(
        p.name for p in folder.iterdir() if p.is_dir() and (p / "project.json").is_file() and not _is_link(p)
    )


def status(*, legacy_dir: Path | None = None, target_dir: Path | None = None) -> dict:
    src = legacy_dir or legacy_studio_dir()
    dst = target_dir or studio.projects_dir()
    creds = key_store.credential_status() if sys.platform == "win32" else {
        "nimwing_configured": False,
        "legacy_configured": False,
    }
    return {
        "legacy_dir": str(src),
        "legacy_exists": src.is_dir(),
        "legacy_projects": _project_ids(src),
        "legacy_teams": _team_count(src / ".teams" / "tasks.sqlite3"),
        "nimwing_dir": str(dst),
        "nimwing_exists": dst.is_dir(),
        "nimwing_projects": _project_ids(dst),
        "nimwing_teams": _team_count(dst / ".teams" / "tasks.sqlite3"),
        "receipt_present": (dst / _RECEIPT).is_file(),
        **creds,
    }


def migrate_data(
    *,
    apply: bool = False,
    legacy_dir: Path | None = None,
    target_dir: Path | None = None,
    include_credentials: bool = True,
) -> dict:
    """Copy existing SkyDive Studio data into Nimwing Studio non-destructively.

    Never modifies or deletes legacy SkyDive Studio files so rollback is always possible.
    Existing files in Nimwing Studio are preserved and never overwritten.
    """
    src = _plain(legacy_dir or legacy_studio_dir())
    dst = _plain(target_dir or studio.projects_dir())
    planned: list[str] = []
    skipped: list[str] = []
    copied: dict[str, str] = {}

    if src.is_dir():
        for item in sorted(src.rglob("*")):
            if _is_link(item):
                raise ValueError(f"Refusing linked file during migration: {item}")
            if item.is_dir():
                continue
            rel = item.relative_to(src).as_posix()
            if rel == _RECEIPT:
                continue
            dest = dst / rel
            if dest.exists():
                skipped.append(rel)
                continue
            planned.append(rel)
            if apply:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, dest)
                copied[rel] = _digest(dest)

    cred_result = "skipped"
    if include_credentials and sys.platform == "win32":
        if apply:
            cred_result = key_store.migrate_credential()
        else:
            cs = key_store.credential_status()
            cred_result = (
                "already_present"
                if cs["nimwing_configured"]
                else "would_migrate"
                if cs["legacy_configured"]
                else "not_configured"
            )

    if apply and copied:
        dst.mkdir(parents=True, exist_ok=True)
        receipt_path = dst / _RECEIPT
        existing_files: dict[str, str] = {}
        if receipt_path.is_file():
            try:
                old = json.loads(receipt_path.read_text(encoding="utf-8"))
                if isinstance(old.get("copied_files"), dict):
                    existing_files.update(old["copied_files"])
            except (OSError, ValueError):
                pass
        existing_files.update(copied)
        receipt = {
            "format": 1,
            "migrated_at": datetime.now(timezone.utc).isoformat(),
            "source_dir": str(src),
            "target_dir": str(dst),
            "copied_files": existing_files,
        }
        receipt_path.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "applied": apply,
        "source_dir": str(src),
        "target_dir": str(dst),
        "planned_count": len(planned),
        "copied_count": len(copied),
        "skipped_count": len(skipped),
        "credential": cred_result,
        "reversible": True,
    }


def rollback_data(*, target_dir: Path | None = None) -> dict:
    """Remove only unmodified files copied by migrate_data, preserving all new Nimwing work."""
    dst = _plain(target_dir or studio.projects_dir())
    receipt_path = dst / _RECEIPT
    if not receipt_path.is_file():
        return {"ok": True, "removed_count": 0, "kept_modified": [], "message": "No migration receipt found."}
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    copied_files = receipt.get("copied_files", {})
    if not isinstance(copied_files, dict):
        raise ValueError("Invalid migration receipt.")
    removed = 0
    kept_modified: list[str] = []
    for rel, expected_hash in sorted(copied_files.items(), reverse=True):
        target = dst / rel
        if not target.is_file() or _is_link(target):
            continue
        if _digest(target) != expected_hash:
            kept_modified.append(rel)
            continue
        target.unlink()
        removed += 1
    # Clean up now-empty directories inside Nimwing Studio
    for folder in sorted((p for p in dst.rglob("*") if p.is_dir()), reverse=True):
        try:
            folder.rmdir()
        except OSError:
            pass
    if not kept_modified:
        receipt_path.unlink(missing_ok=True)
        try:
            dst.rmdir()
        except OSError:
            pass
    return {
        "ok": True,
        "removed_count": removed,
        "kept_modified": kept_modified,
        "legacy_preserved": os.path.isdir(receipt.get("source_dir", "")),
    }
