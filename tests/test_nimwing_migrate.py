"""Tests for reversible migration of SkyDive Studio projects, teams DB, and credentials."""

from __future__ import annotations

from hashlib import sha256
import json
import sqlite3

from nimwing import migrate, studio


def test_reversible_migration_preserves_legacy_projects_and_teams(tmp_path, monkeypatch):
    legacy = tmp_path / "SkyDive Studio"
    target = tmp_path / "Nimwing Studio"

    # Populate a legacy SkyDive project with a legacy .skydive.json build manifest
    proj = legacy / "dive-sample-0123456789"
    rev = proj / "build" / "20261215T210505491729Z-f1411d9f"
    (proj / "tests").mkdir(parents=True)
    rev.mkdir(parents=True)
    html = b"<!doctype html><title>Legacy</title>\n"
    (rev / "index.html").write_bytes(html)
    (rev / ".skydive.json").write_text(
        json.dumps({"entrypoint": "index.html", "files": {"index.html": sha256(html).hexdigest()}}),
        encoding="utf-8",
    )
    (proj / "project.json").write_text(
        json.dumps({"format": 1, "project_id": "dive-sample-0123456789", "template": "blank", "tests": {}}),
        encoding="utf-8",
    )

    # Populate a legacy teams SQLite database
    teams_dir = legacy / ".teams"
    teams_dir.mkdir(parents=True)
    con = sqlite3.connect(teams_dir / "tasks.sqlite3")
    con.execute(
        "CREATE TABLE tasks(team TEXT NOT NULL,n INTEGER NOT NULL,brief TEXT NOT NULL,status TEXT NOT NULL,"
        "result TEXT NOT NULL DEFAULT '',revision INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(team,n))"
    )
    con.execute("INSERT INTO tasks(team,n,brief,status,result) VALUES('team-aaaaaaaaaaaaaaaaaaaaaaaa',1,'Check','done','ok')")
    con.commit()
    con.close()

    # Preview does not copy anything
    preview = migrate.migrate_data(apply=False, legacy_dir=legacy, target_dir=target, include_credentials=False)
    assert preview["planned_count"] == 4
    assert not target.exists()

    # Apply copies cleanly while leaving legacy untouched
    applied = migrate.migrate_data(apply=True, legacy_dir=legacy, target_dir=target, include_credentials=False)
    assert applied["copied_count"] == 4
    assert applied["reversible"] is True
    assert legacy.is_dir()

    # Migrated legacy project verifies cleanly through Nimwing Studio
    monkeypatch.setattr(studio, "projects_dir", lambda: target)
    verified = studio.verify_project("dive-sample-0123456789")
    assert verified["integrity_match"] is True
    assert verified["changed"] == []

    # Check status reports preserved teams and projects
    st = migrate.status(legacy_dir=legacy, target_dir=target)
    assert st["nimwing_projects"] == ["dive-sample-0123456789"]
    assert st["nimwing_teams"] == 1
    assert st["receipt_present"] is True

    # Add a brand-new Nimwing file and verify rollback removes only untouched migrated copies
    new_note = target / "new-nimwing-note.txt"
    new_note.write_text("keep me", encoding="utf-8")
    rb = migrate.rollback_data(target_dir=target)
    assert rb["removed_count"] == 4
    assert rb["legacy_preserved"] is True
    assert new_note.is_file()
    assert (legacy / "dive-sample-0123456789" / "project.json").is_file()
