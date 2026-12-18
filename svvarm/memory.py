"""A project is one local SQLite file. No transcript readers or provider imports."""

import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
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
"""


def identifier(value):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,95}", value):
        raise ValueError(
            "Use 1–96 characters starting with a letter or digit, then letters, digits or ._:/-"
        )
    return value


class Memory:
    def __init__(self, path):
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not self.path.exists():
            self.path.touch(mode=0o600, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def record(self, agent, kind, topic, body, evidence="", unit="", upstream=""):
        with self.connection(True) as db:
            return self.insert(db, agent, kind, topic, body, evidence, unit, upstream)

    @staticmethod
    def insert(db, agent, kind, topic, body, evidence="", unit="", upstream=""):
        identifier(agent)
        topic = identifier(topic).lower()
        if upstream:
            upstream = identifier(upstream).lower()
        if (
            kind not in ("intent", "discovery", "link", "history")
            or (kind == "link") != bool(upstream)
            or upstream == topic
        ):
            raise ValueError("Invalid event or link")
        if (
            not body.strip()
            or len(body) > 1500
            or len(evidence) > 500
            or len(unit) > 60
        ):
            raise ValueError("Check the message, evidence or unit length")
        unit = unit.strip()
        args = (agent, kind, topic, body.strip(), evidence, unit, upstream)
        previous = db.execute(
            """SELECT id FROM events WHERE active AND agent=? AND kind=? AND topic=?
            AND body=? AND evidence=? AND unit=? AND upstream=?""",
            args,
        ).fetchone()
        if previous:
            return {"event": previous[0], "repeated": True, "routed": 0}
        i = db.execute(
            """INSERT INTO events(agent,kind,topic,body,evidence,unit,upstream,active)
            VALUES(?,?,?,?,?,?,?,?)""",
            (*args, int(kind != "history")),
        ).lastrowid
        before = db.total_changes
        if kind != "history":
            route(db, i, topic, kind)
        return {"event": i, "repeated": False, "routed": db.total_changes - before}

    def close(self, agent, event):
        with self.connection(True) as db:
            closed = db.execute(
                "UPDATE events SET active=0 WHERE agent=? AND id=? AND active RETURNING kind,topic",
                (agent, event),
            ).fetchone()
            if not closed:
                raise ValueError("No active event owned by this agent")
            db.execute(
                "UPDATE alerts SET active=0 WHERE active AND ? IN (SELECT value FROM json_each(alerts.refs))",
                (event,),
            )
            if closed["kind"] == "link":
                # A different active path may still connect these topics.
                route(db, event, closed["topic"], "link")
        return {"closed": event}

    def acknowledge(self, agent, alert):
        with self.connection(True) as db:
            if not db.execute(
                "UPDATE alerts SET acknowledged=1 WHERE recipient=? AND id=? AND active",
                (agent, alert),
            ).rowcount:
                raise ValueError("Unknown or inactive alert for this agent")
        return {"acknowledged": alert}

    def search(self, query="", limit=12, include_closed=False, before=None):
        with self.connection() as db:
            return [
                dict(r)
                for r in db.execute(
                    """SELECT * FROM events WHERE (active OR ?)
                AND instr(lower(agent||' '||topic||' '||upstream||' '||body||' '||evidence),lower(?))
                AND (? IS NULL OR id<?) ORDER BY id DESC LIMIT ?""",
                    (include_closed, query, before, before, limit),
                )
            ]

    def event(self, event):
        with self.connection() as db:
            row = db.execute("SELECT * FROM events WHERE id=?", (event,)).fetchone()
            if not row:
                raise ValueError("No such event")
            return dict(row)

    def inbox(self, agent=None, limit=20):
        with self.connection() as db:
            rows = db.execute(
                """SELECT * FROM alerts WHERE active AND
                (? IS NULL OR (recipient=? AND NOT acknowledged)) ORDER BY acknowledged,id LIMIT ?""",
                (agent, agent, limit),
            )
            return [dict(dict(r), refs=json.loads(r["refs"])) for r in rows]

    def version(self, agent):
        with self.connection() as db:
            return tuple(
                db.execute(
                    """SELECT count(*),max(id),sum(id) FROM alerts
                WHERE recipient=? AND active AND NOT acknowledged""",
                    (agent,),
                ).fetchone()
            )

    def snapshot(self):
        with self.connection() as db:
            counts = dict(
                db.execute("""SELECT count(*) events,count(DISTINCT agent) agents,
                coalesce(sum(active AND kind='intent'),0) intents FROM events""").fetchone()
            )
            counts["alerts"] = db.execute(
                "SELECT count(*) FROM alerts WHERE active AND NOT acknowledged"
            ).fetchone()[0]
        return {
            "counts": counts,
            "events": self.search(limit=100, include_closed=True),
            "alerts": self.inbox(limit=100),
        }


def route(db, event, topic, kind):
    """Walk explicit dependencies in either arrival order. Each message cites every hop."""

    def notify(intent, category, message, refs):
        db.execute(
            "INSERT OR IGNORE INTO alerts(recipient,category,message,refs) VALUES(?,?,?,?)",
            (intent["agent"], category, message, json.dumps(refs)),
        )

    if kind == "intent":
        current = db.execute("SELECT * FROM events WHERE id=?", (event,)).fetchone()
        for other in db.execute(
            """SELECT * FROM events WHERE topic=? AND kind='intent' AND active
                AND agent!=?""",
            (topic, current["agent"]),
        ):
            for a, b in ((current, other), (other, current)):
                notify(
                    a,
                    "Overlap",
                    f"{b['agent']} also plans work on {topic}. Compare scopes before editing.",
                    [other["id"], event],
                )
        intents = [current]
    else:
        intents = db.execute(
            """WITH RECURSIVE affected(name) AS (VALUES(?) UNION
            SELECT topic FROM events JOIN affected ON upstream=name WHERE active AND kind='link')
            SELECT * FROM events WHERE kind='intent' AND active AND topic IN affected""",
            (topic,),
        )
    for plan in intents:
        queue = [(plan["topic"], [])]
        visited = set()
        for name, links in queue:
            if name in visited:
                continue
            visited.add(name)
            for row in db.execute(
                """SELECT * FROM events WHERE active AND topic=? AND kind IN ('link','discovery')
                                    ORDER BY id""",
                (name,),
            ):
                if row["kind"] == "link":
                    queue.append((row["upstream"], [row["id"], *links]))
                    continue
                a, b = row["unit"], plan["unit"]
                if a and b:
                    if a != b:
                        notify(
                            plan,
                            "Unit mismatch",
                            f"{name} supplies {a}. {plan['topic']} expects {b}. Verify conversion before proceeding.",
                            [row["id"], *links, plan["id"]],
                        )
                elif row["agent"] != plan["agent"]:
                    notify(
                        plan,
                        "Discovery",
                        f"{row['agent']} on {name} · {row['body'][:220]}",
                        [row["id"], *links, plan["id"]],
                    )
