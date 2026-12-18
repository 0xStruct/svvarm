"""A project is one local SQLite file. No transcript readers or provider imports."""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .migrations import migrate
from .records import MEMORY_KINDS, advice, details_for, identifier, overlap, unpack


class Memory:
    def __init__(self, path):
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not self.path.exists():
            self.path.touch(mode=0o600, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            migrate(db)

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def record(
        self, agent, kind, topic, body, evidence="", unit="", upstream="", **fields
    ):
        with self.connection(True) as db:
            return self.insert(
                db, agent, kind, topic, body, evidence, unit, upstream, **fields
            )

    @staticmethod
    def insert(
        db,
        agent,
        kind,
        topic,
        body,
        evidence="",
        unit="",
        upstream="",
        *,
        supersedes=None,
        **fields,
    ):
        identifier(agent)
        topic = identifier(topic).lower()
        if upstream:
            upstream = identifier(upstream).lower()
        if (
            kind not in ("intent", "discovery", "link", "history", *MEMORY_KINDS)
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
        details = details_for(kind, evidence, fields)
        if supersedes is not None and (
            type(supersedes) is not int or not 1 <= supersedes < 2**63
        ):
            raise ValueError("Invalid supersedes ID")
        args = (
            agent,
            kind,
            topic,
            body.strip(),
            evidence,
            unit,
            upstream,
            details,
            supersedes,
        )
        previous = db.execute(
            """SELECT id FROM events WHERE active AND agent=? AND kind=? AND topic=?
            AND body=? AND evidence=? AND unit=? AND upstream=? AND details=? AND supersedes IS ?""",
            args,
        ).fetchone()
        if previous:
            return {"event": previous[0], "repeated": True, "routed": 0}
        if supersedes is not None:
            old = db.execute(
                "SELECT * FROM events WHERE id=? AND active AND agent=? AND topic=?",
                (supersedes, agent, topic),
            ).fetchone()
            compatible = (
                {"intent"} if kind == "intent" else {"discovery", *MEMORY_KINDS}
            )
            if (
                old is None
                or kind not in compatible
                or old["kind"] not in compatible
                or json.loads(old["details"]).get("scope")
                != json.loads(details).get("scope")
            ):
                raise ValueError(
                    "Replace your own active plan or fact in the same topic and scope"
                )
            retire(db, agent, supersedes)
        i = db.execute(
            """INSERT INTO events(agent,kind,topic,body,evidence,unit,upstream,details,supersedes,active)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (*args, int(kind != "history")),
        ).lastrowid
        count = route(db, i, topic, kind) if kind != "history" else 0
        return {"event": i, "repeated": False, "routed": count}

    def close(self, agent, event):
        with self.connection(True) as db:
            closed = retire(db, agent, event)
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

    def record_outcome(self, agent, alert, outcome):
        if outcome not in ("useful", "irrelevant", "resolved"):
            raise ValueError("Unknown intervention outcome")
        with self.connection(True) as db:
            if not db.execute(
                """UPDATE intervention_meta SET outcome=?,outcome_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                   WHERE alert=? AND EXISTS (SELECT 1 FROM alerts WHERE id=? AND recipient=?)""",
                (outcome, alert, alert, agent),
            ).rowcount:
                raise ValueError("Unknown alert for this agent")
        return {"alert": alert, "outcome": outcome}

    def monitor(self):
        state = self.snapshot()
        with self.connection() as db:
            rows = db.execute(
                """SELECT a.*, m.source,m.trigger,m.uncertainty,m.priority,m.delivered,
                          m.outcome,m.outcome_at
                   FROM alerts a JOIN intervention_meta m ON m.alert=a.id
                   WHERE a.active OR m.outcome IS NOT NULL
                   ORDER BY a.active DESC,a.acknowledged,a.id DESC LIMIT 100"""
            ).fetchall()
        state["alerts"] = sorted(
            [dict(dict(r), refs=json.loads(r["refs"])) for r in rows],
            key=lambda r: (not r["active"], r["acknowledged"], r["id"]),
        )
        return state

    def search(
        self,
        query="",
        limit=12,
        include_closed=False,
        before=None,
        topic=None,
        scope=None,
    ):
        with self.connection() as db:
            return [
                unpack(r)
                for r in db.execute(
                    """SELECT e.*, (SELECT id FROM events WHERE supersedes=e.id) AS superseded_by
                FROM events e WHERE (active OR ?)
                AND instr(lower(agent||' '||topic||' '||upstream||' '||body||' '||evidence||' '||details),lower(?))
                AND (? IS NULL OR topic=lower(?))
                AND (? IS NULL OR json_extract(details,'$.scope') IS NULL
                     OR json_extract(details,'$.scope')=lower(?))
                AND (? IS NULL OR id<?) ORDER BY id DESC LIMIT ?""",
                    (
                        include_closed,
                        query,
                        topic,
                        topic,
                        scope,
                        scope,
                        before,
                        before,
                        limit,
                    ),
                )
            ]

    def event(self, event):
        with self.connection() as db:
            row = db.execute(
                """SELECT e.*, (SELECT id FROM events WHERE supersedes=e.id) AS superseded_by
                            FROM events e WHERE e.id=?""",
                (event,),
            ).fetchone()
            if not row:
                raise ValueError("No such event")
            return unpack(row)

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
            return db.execute(
                "SELECT coalesce(max(cursor),0) FROM alert_changes WHERE recipient=?",
                (agent,),
            ).fetchone()[0]

    def validate_cursor(self, agent, cursor):
        if type(cursor) is not int or not 0 <= cursor <= 2**63 - 1:
            raise ValueError("Invalid inbox cursor")
        if cursor:
            with self.connection() as db:
                if not db.execute(
                    "SELECT 1 FROM alert_changes WHERE recipient=? AND cursor=?",
                    (agent, cursor),
                ).fetchone():
                    raise ValueError("Unknown cursor for this inbox. Restart from 0.")

    def changes(self, agent, cursor):
        """Read a page without consuming it. Clients persist their last applied cursor."""
        self.validate_cursor(agent, cursor)
        with self.connection() as db:
            rows = db.execute(
                """SELECT cursor,alert,kind FROM alert_changes
                WHERE recipient=? AND cursor>? ORDER BY cursor LIMIT 21""",
                (agent, cursor),
            ).fetchall()
        page = [dict(row) for row in rows[:20]]
        return {
            "changes": page,
            "cursor": page[-1]["cursor"] if page else cursor,
            "more": len(rows) > 20,
        }

    def get_alert(self, agent, alert=None, offset=0, limit=10, max_bytes=16384):
        """Fetch an owned alert and whole citation records in a single read snapshot."""
        if not 1 <= limit <= 20 or not 512 <= max_bytes <= 131072 or offset < 0:
            raise ValueError("Invalid evidence page bounds")
        if offset and alert is None:
            raise ValueError("Continue with the original alert ID and next_offset")
        with self.connection() as db:
            db.execute("BEGIN")
            if alert is None:
                row = db.execute(
                    """SELECT * FROM alerts WHERE recipient=? AND active AND NOT acknowledged
                    ORDER BY id LIMIT 1""",
                    (agent,),
                ).fetchone()
                if row is None:
                    return {"alert": None, "evidence": [], "next_offset": None}
            else:
                row = db.execute(
                    "SELECT * FROM alerts WHERE recipient=? AND id=?", (agent, alert)
                ).fetchone()
                if row is None:
                    raise ValueError("Unknown alert for this agent")
                if not row["active"]:
                    raise ValueError(
                        "Alert invalidated. Discard earlier pages and refresh the inbox."
                    )
            header = dict(row)
            refs = json.loads(header.pop("refs"))
            if offset >= len(refs):
                raise ValueError("Evidence offset out of range")
            page = refs[offset : offset + limit]
            records = db.execute(
                """SELECT e.* FROM json_each(?) AS ref JOIN events e ON e.id=ref.value
                WHERE e.active ORDER BY ref.key""",
                (json.dumps(page),),
            ).fetchall()
            if len(records) != len(page):
                raise ValueError("Evidence unavailable. Refresh the inbox.")

        # Match the MCP SDK's indented JSON text representation. Never truncate
        # an individual record or return a continuation that makes no progress.
        result = {"alert": {**header, "refs": []}, "evidence": [], "next_offset": None}
        for i, record in enumerate(records, 1):
            result["alert"]["refs"].append(record["id"])
            result["evidence"].append(unpack(record))
            end = offset + i
            result["next_offset"] = end if end < len(refs) else None
            size = len(json.dumps(result, indent=2).encode())
            if size > max_bytes:
                if i == 1:
                    raise ValueError(
                        f"First citation needs max_bytes of at least {size}"
                    )
                result["alert"]["refs"].pop()
                result["evidence"].pop()
                result["next_offset"] = end - 1
                break
        return result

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


def retire(db, agent, event):
    """Invalidate all routes that cite a retired event in the same write transaction."""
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
    return closed


def route(db, event, topic, kind):
    """Walk explicit dependencies in either arrival order. Each message cites every hop."""

    routed = 0

    def notify(intent, category, message, refs):
        nonlocal routed
        routed += db.execute(
            "INSERT OR IGNORE INTO alerts(recipient,category,message,refs) VALUES(?,?,?,?)",
            (intent["agent"], category, message, json.dumps(refs)),
        ).rowcount

    if kind == "intent":
        current = unpack(
            db.execute("SELECT * FROM events WHERE id=?", (event,)).fetchone()
        )
        for row in db.execute(
            """SELECT * FROM events WHERE kind='intent' AND active AND agent!=?""",
            (current["agent"],),
        ):
            other = unpack(row)
            shared = overlap(current, other)
            if shared:
                for a, b in ((current, other), (other, current)):
                    notify(
                        a,
                        "Overlap",
                        f"{b['agent']} also plans work on {shared}. Compare scopes before editing.",
                        [other["id"], event],
                    )
        intents = [current]
    else:
        rows = db.execute(
            """WITH RECURSIVE affected(name) AS (VALUES(?) UNION
            SELECT topic FROM events JOIN affected ON upstream=name WHERE active AND kind='link')
            SELECT * FROM events WHERE kind='intent' AND active AND
            (topic IN affected OR EXISTS (
                SELECT 1 FROM json_each(events.details,'$.dependencies') WHERE value IN affected
            ))""",
            (topic,),
        )
        intents = map(unpack, rows)
    for plan in intents:
        # Walk the plan's own channel before dependencies. Only unchanged links
        # within that channel imply a unit contract.
        visited = set()
        for root in (plan["topic"], *plan.get("dependencies", [])):
            queue = [(root, [])]
            for name, links in queue:
                if name in visited:
                    continue
                visited.add(name)
                for row in db.execute(
                    """SELECT * FROM events WHERE active AND topic=? AND kind!='intent' ORDER BY id""",
                    (name,),
                ):
                    if row["kind"] == "link":
                        queue.append((row["upstream"], [row["id"], *links]))
                        continue
                    refs = [row["id"], *links, plan["id"]]
                    if row["kind"] in MEMORY_KINDS:
                        message = advice(unpack(row), plan)
                        if message:
                            notify(plan, MEMORY_KINDS[row["kind"]], message, refs)
                        continue
                    a, b = row["unit"], plan["unit"]
                    if a and b and root == plan["topic"]:
                        if a != b:
                            notify(
                                plan,
                                "Unit mismatch",
                                f"{name} supplies {a}. {plan['topic']} expects {b}. Verify conversion before proceeding.",
                                refs,
                            )
                    elif row["agent"] != plan["agent"]:
                        notify(
                            plan,
                            "Discovery",
                            f"{row['agent']} on {name} · {row['body'][:220]}",
                            refs,
                        )
    return routed
