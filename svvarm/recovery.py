"""Local evidence selection and restart recovery for an agent's own plans."""

import json
from contextlib import contextmanager

from .records import MEMORY_KINDS, advice, text, unpack
from .tokenizer import offline_tokenizer


@contextmanager
def snapshot(store):
    with store.connection() as db:
        db.execute("BEGIN")
        yield db


def active_intent(db, agent, intent=None):
    row = db.execute(
        """SELECT * FROM events WHERE agent=? AND active AND kind='intent'
           AND (? IS NULL OR id=?) ORDER BY id DESC LIMIT 1""",
        (agent, intent, intent),
    ).fetchone()
    if row is None:
        raise ValueError("No active intent for this agent")
    return unpack(row)


def candidates(db, plan):
    roots = [plan["topic"], *plan.get("dependencies", [])]
    topics = db.execute(
        """WITH RECURSIVE related(topic) AS (
             SELECT value FROM json_each(?) UNION
             SELECT e.upstream FROM events e JOIN related r ON e.topic=r.topic
             WHERE e.active AND e.kind='link'
           ) SELECT topic FROM related""",
        (json.dumps(roots),),
    )
    relevant = {row[0] for row in topics}
    alerts = db.execute(
        """SELECT id,category,refs FROM alerts WHERE recipient=? AND active AND NOT acknowledged
           AND ? IN (SELECT value FROM json_each(refs))""",
        (plan["agent"], plan["id"]),
    )
    cited = {}
    for row in alerts:
        for ref in json.loads(row["refs"]):
            cited.setdefault(ref, (row["category"], row["id"]))
    rows = db.execute(
        """SELECT * FROM events WHERE active AND id!=? AND
           (topic IN (SELECT value FROM json_each(?)) OR id IN (SELECT value FROM json_each(?)))
           ORDER BY id DESC""",
        (plan["id"], json.dumps(sorted(relevant)), json.dumps(list(cited))),
    )
    ranked = []
    for row in rows:
        event = unpack(row)
        scope = event.get("scope")
        if scope and scope != plan.get("scope") and event["id"] not in cited:
            continue
        if event["kind"] in MEMORY_KINDS and advice(event, plan) is None:
            continue
        conflict = cited.get(event["id"])
        if conflict and conflict[0] in ("Overlap", "Unit mismatch"):
            priority, why = (
                0,
                f"Unresolved {conflict[0].lower()} in alert #{conflict[1]}",
            )
        elif event["kind"] in ("constraint", "decision"):
            priority, why = 1, f"Current {event['kind']} on {event['topic']}"
        elif conflict:
            priority, why = 2, f"Evidence for unread alert #{conflict[1]}"
        elif event["topic"] != plan["topic"]:
            priority, why = 3, "Upstream or declared dependency"
        else:
            priority, why = 4, "Shared active topic"
        ranked.append((priority, -event["id"], why, event))
    return sorted(ranked)


def briefing(db, plan, budget, *, since=0):
    if type(budget) is not int or not 192 <= budget <= 4096:
        raise ValueError("Use a briefing budget from 192 to 4096")
    try:
        codec = offline_tokenizer()
    except SystemExit:
        codec = None

    def cost(value):
        serialized = json.dumps(value, indent=2)
        return (
            len(codec.encode_ordinary(serialized))
            if codec
            else len(serialized.encode())
        )

    matches = []
    seen = set()
    for _, _, why, event in candidates(db, plan):
        if event["id"] <= since:
            continue
        identity = (
            event["kind"],
            event["topic"],
            event.get("scope"),
            event["body"],
            json.dumps(event.get("assumptions", {}), sort_keys=True),
            event.get("reason"),
        )
        if identity in seen:
            continue
        seen.add(identity)
        item = {
            "event": event["id"],
            "kind": event["kind"],
            "why": why,
            "body": event["body"][:240],
        }
        if event.get("reason"):
            item["reason"] = event["reason"][:180]
        if event.get("evidence"):
            item["evidence"] = event["evidence"][:120]
        for key in ("agent", "supersedes"):
            if key in event:
                item[key] = event[key]
        matches.append(item)
    result = {
        "intent": plan["id"],
        "budget": budget,
        "estimator": "cl100k_base" if codec else "UTF-8 bytes",
        "items": [],
        "omitted": len(matches),
        "expand_with": "get_event",
    }
    # Budget describes this object under indented JSON, without MCP framing.
    # Reserve space for the count itself before accepting records.
    for item in matches:
        result["items"].append(item)
        if cost({**result, "estimated_size": budget}) > budget:
            result["items"].pop()
        else:
            result["omitted"] -= 1
    result["estimated_size"] = budget
    for _ in range(4):
        size = cost(result)
        if size == result["estimated_size"]:
            break
        result["estimated_size"] = size
    return result


def focus(store, agent, intent=None, budget=800):
    with snapshot(store) as db:
        return briefing(db, active_intent(db, agent, intent), budget)


def save(
    store,
    agent,
    objective,
    progress,
    obligations,
    failed_attempts,
    intent=None,
    cursor=None,
):
    objective = text(objective, 500)
    if len(obligations) > 12 or len(progress) > 12 or len(failed_attempts) > 12:
        raise ValueError("Use up to 12 items for each checkpoint field")
    obligations = list(dict.fromkeys(text(item, 240) for item in obligations))
    if cursor is not None:
        store.validate_cursor(agent, cursor)
    with store.connection(True) as db:
        plan = active_intent(db, agent, intent)

        def refs(ids, allowed=None):
            result = []
            for event_id in dict.fromkeys(ids):
                record = db.execute(
                    "SELECT id,kind FROM events WHERE id=?", (event_id,)
                ).fetchone()
                if record is None or (allowed and record["kind"] not in allowed):
                    raise ValueError(f"Invalid checkpoint evidence #{event_id}")
                result.append(event_id)
            return result

        state = {
            "objective": objective,
            "verified_progress": refs(progress),
            "open_obligations": obligations,
            "failed_attempts": refs(failed_attempts, {"failed_approach"}),
            "known_decisions": [
                e["id"]
                for _, _, _, e in candidates(db, plan)
                if e["kind"] in ("decision", "constraint")
            ],
        }
        # Cursor 0 preserves unread history if the agent has never polled changes.
        cursor = 0 if cursor is None else cursor
        event_cursor = db.execute("SELECT max(id) FROM events").fetchone()[0]
        checkpoint = db.execute(
            """INSERT INTO checkpoints(agent,intent,state,event_cursor,alert_cursor)
               VALUES(?,?,?,?,?)""",
            (agent, plan["id"], json.dumps(state), event_cursor, cursor),
        ).lastrowid
    return {"checkpoint": checkpoint, "intent": plan["id"], "cursor": cursor}


def resume(store, agent, checkpoint=None, budget=800):
    with snapshot(store) as db:
        row = db.execute(
            """SELECT * FROM checkpoints WHERE agent=? AND (? IS NULL OR id=?)
               ORDER BY id DESC LIMIT 1""",
            (agent, checkpoint, checkpoint),
        ).fetchone()
        if row is None:
            raise ValueError("No checkpoint for this agent")
        saved = json.loads(row["state"])
        chain = db.execute(
            """WITH RECURSIVE revisions(id) AS (
                SELECT ? UNION ALL SELECT e.id FROM events e JOIN revisions r ON e.supersedes=r.id
            ) SELECT e.* FROM revisions JOIN events e USING(id) ORDER BY id DESC LIMIT 1""",
            (row["intent"],),
        ).fetchone()
        correction = []
        for ref in dict.fromkeys(
            [
                *saved.pop("known_decisions"),
                *saved["verified_progress"],
                *saved["failed_attempts"],
            ]
        ):
            status = db.execute(
                """SELECT active,(SELECT id FROM events WHERE supersedes=e.id) AS successor
                   FROM events e WHERE id=?""",
                (ref,),
            ).fetchone()
            if status and not status["active"]:
                correction.append({"event": ref, "superseded_by": status["successor"]})
        current = unpack(chain)
        delta = (
            briefing(db, current, budget, since=row["event_cursor"])
            if current["active"]
            else None
        )
        active_plan = current["id"] if current["active"] else None
        checks = current.get("completion_checks", []) if current["active"] else []
        if active_plan is None:
            next_step = (
                "Confirm ownership before resuming. The saved intent was retired."
            )
        elif correction or (delta and (delta["items"] or delta["omitted"])):
            next_step = "Review changed evidence before acting on saved obligations."
        else:
            next_step = (
                "Resume the open obligations and check the current completion criteria."
            )
        return {
            "checkpoint": row["id"],
            "intent": active_plan,
            "saved_intent": row["intent"],
            **saved,
            "current_completion_checks": checks,
            "retired_evidence": correction,
            "changes_since_checkpoint": delta,
            "cursor": row["alert_cursor"],
            "next_step": next_step,
        }
