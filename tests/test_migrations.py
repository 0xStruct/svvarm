import sqlite3
from contextlib import closing

import pytest

from svvarm import migrations
from svvarm.memory import Memory


def legacy(path, phase1=False):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(migrations.BASE.split("-- Keep transitions")[0])
        db.executemany(
            """INSERT INTO events(id,agent,kind,topic,body,evidence,unit,upstream,active)
            VALUES(?,?,?,?,?,'','',?,1)""",
            [
                (2, "author", "discovery", "api", "Use v2", ""),
                (5, "bridge", "link", "web", "Pass through", "api"),
                (7, "owner", "intent", "web", "Render", ""),
                (10, "qa", "intent", "web", "Test", ""),
            ],
        )
        db.executemany(
            """INSERT INTO alerts(id,recipient,category,message,refs,acknowledged)
            VALUES(?,?,'Discovery','Use v2',?,?)""",
            [(3, "owner", "[2, 5, 7]", 1), (8, "qa", "[2, 5, 10]", 0)],
        )
        if phase1:
            db.executescript(migrations.BASE)
            db.execute("UPDATE alerts SET acknowledged=1 WHERE id=8")


@pytest.mark.parametrize("phase1", [False, True])
def test_upgrade_populated_database_twice(tmp_path, phase1):
    path = tmp_path / "old.db"
    legacy(path, phase1)
    for _ in range(2):
        store = Memory(path)
        with store.connection() as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == len(
                migrations.MIGRATIONS
            )
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert [e["id"] for e in store.search()] == [10, 7, 5, 2]
        assert store.event(7)["agent"] == "owner"
        assert store.event(5)["upstream"] == "api"
        assert [e["id"] for e in store.get_alert("owner", 3)["evidence"]] == [2, 5, 7]
        assert not store.inbox("owner")
        assert store.get_alert("owner", 3)["alert"]["acknowledged"] == 1
        expected = ["new", "acknowledged"] if phase1 else ["new"]
        assert [c["kind"] for c in store.changes("qa", 0)["changes"]] == expected
    assert (
        store.record(
            "author", "decision", "api", "Use v3", evidence="spec:17", supersedes=2
        )["event"]
        == 11
    )
    assert store.inbox("owner")[0]["refs"] == [11, 5, 7]


def test_upgrade_fails_atomically_then_retries(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    legacy(path)
    with monkeypatch.context() as patch:
        patch.setattr(
            migrations,
            "MIGRATIONS",
            (*migrations.MIGRATIONS, "ALTER TABLE events ADD COLUMN details INTEGER;"),
        )
        with pytest.raises(sqlite3.OperationalError, match="duplicate column"):
            Memory(path)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 0
        assert "details" not in [r[1] for r in db.execute("PRAGMA table_info(events)")]
        assert not db.execute(
            "SELECT name FROM sqlite_master WHERE name='alert_changes'"
        ).fetchall()
        assert db.execute(
            "SELECT id,acknowledged FROM alerts ORDER BY id"
        ).fetchall() == [(3, 1), (8, 0)]
    assert Memory(path).inbox("qa")[0]["id"] == 8


def test_future_database_rejected(tmp_path):
    path = tmp_path / "newer.db"
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version=999")
    with pytest.raises(ValueError, match="Unsupported"):
        Memory(path)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 999
        assert not db.execute("SELECT name FROM sqlite_master").fetchall()
