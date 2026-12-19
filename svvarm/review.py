"""Read-only contract follow-up over project-local memory."""

import sqlite3
from collections import defaultdict
from contextlib import closing
from operator import itemgetter
from pathlib import Path

from .records import unpack
from .recovery import active_intent, snapshot
from .retrieval import rank
from .synthetic import terms

BM25_LIMIT = 24
MAX_LINKS = 8


def trace_contract(plan, records):
    """Check one unit contract. An unfinished chain cannot support a warning."""
    topic = plan["topic"]
    path = []
    visited = set()
    if not plan["unit"]:
        return {"status": "no signal"}
    by_topic = defaultdict(list)
    for record in records:
        by_topic[record["topic"]].append(record)

    while topic not in visited:
        visited.add(topic)
        rows = by_topic[topic]
        sources = [row for row in rows if row["kind"] == "discovery" and row["unit"]]
        units = {row["unit"] for row in sources}
        links = {row["upstream"]: row["id"] for row in rows if row["kind"] == "link"}
        if len(units) > 1 or len(links) > 1 or (sources and links):
            return {
                "status": "ambiguous",
                "topic": topic,
                "citations": sorted(
                    {*path, *links.values(), *(row["id"] for row in sources)}
                ),
            }
        if sources:
            source = max(sources, key=itemgetter("id"))
            return {
                "status": "compatible"
                if source["unit"] == plan["unit"]
                else "conflict",
                "topic": topic,
                "citations": sorted([source["id"], *path]),
                "expected_unit": plan["unit"],
                "source_unit": source["unit"],
            }
        if not links:
            if path:
                return {
                    "status": "missing source",
                    "topic": topic,
                    "citations": sorted(path),
                }
            return {"status": "no signal"}
        if len(path) == MAX_LINKS:
            return {"status": "link limit", "topic": topic, "citations": sorted(path)}
        topic, link = next(iter(links.items()))
        path.append(link)
    return {"status": "cycle", "topic": topic, "citations": sorted(path)}


def evaluate(plan, records):
    reports = scoped_reports(plan, records)
    query = terms(f"{plan['topic']} {plan['body']} {plan['unit']}")
    ranked = rank(reports, query, text=itemgetter("body"), identity=itemgetter("id"))
    limited = ranked[:BM25_LIMIT]
    initial = trace_contract(plan, limited)
    followed = trace_contract(plan, reports)
    return {
        "intent": plan["id"],
        "recipient": plan["agent"],
        "bm25": initial,
        "bm25_ids": [row["id"] for row in limited],
        "follow_up": followed,
        # Unrelated plans, cycles and ambiguous topology are never hosted triggers.
        "needs_deeper_review": followed["status"] == "missing source",
    }


def scoped_reports(plan, records):
    return [
        row
        for row in records
        if row["active"]
        and row["kind"] != "intent"
        and (not row.get("scope") or row["scope"] == plan.get("scope"))
    ]


def review_intent(store, agent, intent=None):
    with snapshot(store) as db:
        plan = active_intent(db, agent, intent)
        reports = [
            unpack(row)
            for row in db.execute(
                "SELECT * FROM events WHERE active AND kind!='intent' ORDER BY id"
            )
        ]
        result = evaluate(plan, reports)
    status = result["follow_up"]["status"]
    if result["needs_deeper_review"] or status in ("ambiguous", "cycle", "link limit"):
        result["disposition"] = "local review required"
    elif status == "conflict":
        result["disposition"] = "check cited unit mismatch"
    else:
        result["disposition"] = "no supported warning"
    return result


def checkpoint(path, agent, intent=None):
    """Return only the current intent handle and its status to a host."""
    uri = Path(path).expanduser().resolve().as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            if intent is None:
                plan = db.execute(
                    """SELECT id,topic,unit,json_extract(details,'$.scope') AS scope
                       FROM events WHERE agent=? AND kind='intent' AND active
                       ORDER BY id DESC LIMIT 1""",
                    (agent,),
                ).fetchone()
            else:
                plan = db.execute(
                    """WITH RECURSIVE lineage(id) AS (
                         SELECT id FROM events WHERE id=? AND agent=? AND kind='intent'
                         UNION
                         SELECT e.id FROM events e JOIN lineage p ON e.supersedes=p.id
                         WHERE e.agent=? AND e.kind='intent'
                       ) SELECT id,topic,unit,json_extract(details,'$.scope') AS scope
                         FROM events JOIN lineage USING(id) WHERE active
                         ORDER BY id DESC LIMIT 1""",
                    (intent, agent, agent),
                ).fetchone()
            if plan is None:
                return {"status": "no_active_intent", "intent": None}
            if not plan["unit"]:
                return {"status": "no_contract", "intent": plan["id"]}
            reports = (
                dict(row)
                for row in db.execute(
                    """SELECT id,kind,topic,unit,upstream,active,json_extract(details,'$.scope') AS scope
                       FROM events WHERE active AND (kind='link' OR (kind='discovery' AND unit!=''))
                       ORDER BY id"""
                )
            )
            finding = trace_contract(plan, scoped_reports(plan, reports))
            status = {"conflict": "warning", "compatible": "clear"}.get(
                finding["status"], "gap"
            )
            return {"status": status, "intent": plan["id"]}
    except sqlite3.Error:
        return {"status": "unavailable", "intent": None}
