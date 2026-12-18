"""Atomic SQLite upgrades. Both v0.1 and Phase 1 used user_version 0."""

import sqlite3

# Replay the idempotent Phase 1 schema on new and unversioned databases.
BASE = """
CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY, agent TEXT NOT NULL, kind TEXT NOT NULL,
 topic TEXT NOT NULL, body TEXT NOT NULL, evidence TEXT NOT NULL,
 unit TEXT NOT NULL, upstream TEXT NOT NULL, active INTEGER NOT NULL,
 created TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')));
CREATE INDEX IF NOT EXISTS by_topic ON events(topic,active,kind);
CREATE INDEX IF NOT EXISTS by_intent ON events(kind,active);
CREATE INDEX IF NOT EXISTS by_link ON events(upstream,active);
CREATE TABLE IF NOT EXISTS alerts(
 id INTEGER PRIMARY KEY, recipient TEXT NOT NULL, category TEXT NOT NULL,
 message TEXT NOT NULL, refs TEXT NOT NULL, acknowledged INTEGER DEFAULT 0,
 active INTEGER DEFAULT 1, UNIQUE(recipient,category,refs));
CREATE INDEX IF NOT EXISTS by_recipient ON alerts(recipient,active,acknowledged);

-- Keep transitions in the same transaction as their alert, including replay and
-- writes from older clients. The journal contains identifiers, never messages.
CREATE TABLE IF NOT EXISTS alert_changes(
 cursor INTEGER PRIMARY KEY, recipient TEXT NOT NULL, alert INTEGER NOT NULL,
 kind TEXT NOT NULL, UNIQUE(alert,kind));
CREATE INDEX IF NOT EXISTS by_cursor ON alert_changes(recipient,cursor);
INSERT OR IGNORE INTO alert_changes(recipient,alert,kind)
 SELECT recipient,id,'new' FROM alerts
 WHERE active AND NOT acknowledged AND NOT EXISTS (SELECT 1 FROM alert_changes)
 ORDER BY id;
CREATE TRIGGER IF NOT EXISTS alert_created AFTER INSERT ON alerts
BEGIN
 INSERT INTO alert_changes(recipient,alert,kind) VALUES(NEW.recipient,NEW.id,'new');
END;
CREATE TRIGGER IF NOT EXISTS alert_ack AFTER UPDATE OF acknowledged ON alerts
WHEN NOT OLD.acknowledged AND NEW.acknowledged
BEGIN
 INSERT INTO alert_changes(recipient,alert,kind) VALUES(NEW.recipient,NEW.id,'acknowledged');
END;
CREATE TRIGGER IF NOT EXISTS alert_closed AFTER UPDATE OF active ON alerts
WHEN OLD.active AND NOT NEW.active
BEGIN
 INSERT INTO alert_changes(recipient,alert,kind) VALUES(NEW.recipient,NEW.id,'invalidated');
END;
"""

STRUCTURED_MEMORY = """
ALTER TABLE events ADD COLUMN details TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(details));
ALTER TABLE events ADD COLUMN supersedes INTEGER REFERENCES events(id);
CREATE UNIQUE INDEX one_successor ON events(supersedes) WHERE supersedes IS NOT NULL;
"""

RECOVERY = """
CREATE TABLE checkpoints (
 id INTEGER PRIMARY KEY,
 agent TEXT NOT NULL,
 intent INTEGER NOT NULL REFERENCES events(id),
 state TEXT NOT NULL CHECK(json_valid(state)),
 event_cursor INTEGER NOT NULL,
 alert_cursor INTEGER NOT NULL
);
CREATE INDEX checkpoints_by_agent ON checkpoints(agent, id DESC);
"""

INTERVENTIONS = """
CREATE TABLE intervention_keys (
 intent INTEGER NOT NULL REFERENCES events(id),
 family TEXT NOT NULL,
 PRIMARY KEY(intent, family)
);
CREATE TABLE intervention_meta (
 alert INTEGER PRIMARY KEY REFERENCES alerts(id),
 source TEXT NOT NULL,
 trigger TEXT NOT NULL,
 uncertainty TEXT,
 priority TEXT,
 delivered TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 outcome TEXT,
 outcome_at TEXT
);
CREATE TRIGGER stamp_alert AFTER INSERT ON alerts
BEGIN
 INSERT INTO intervention_meta(alert,source,trigger)
 VALUES(NEW.id, CASE WHEN NEW.category='Savant' THEN 'saved replay' ELSE 'local rule' END,
        CASE WHEN NEW.category='Savant' THEN 'Saved synthetic review' ELSE NEW.category END);
END;
INSERT INTO intervention_meta(alert,source,trigger,delivered)
 SELECT id,CASE WHEN category='Savant' THEN 'saved replay' ELSE 'local rule' END,category,NULL FROM alerts;
"""

MIGRATIONS = (BASE, STRUCTURED_MEMORY, RECOVERY, INTERVENTIONS)


def migrate(db):
    # executescript may implicitly commit. Execute complete statements (including
    # multi-line triggers) individually under one lock and roll back DDL on error.
    with db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if not 0 <= version <= len(MIGRATIONS):
            raise ValueError(f"Unsupported Svvarm database version {version}")
        for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
            statement = ""
            for line in script.splitlines(keepends=True):
                statement += line
                if sqlite3.complete_statement(statement):
                    db.execute(statement)
                    statement = ""
            if statement.strip():
                raise ValueError(f"Incomplete migration {number}")
            db.execute(f"PRAGMA user_version = {number}")
