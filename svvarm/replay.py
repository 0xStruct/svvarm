"""Replay public synthetic fixtures into a fresh, isolated MCP database."""

import json
import time
from pathlib import Path

from .memory import Memory
from .synthetic import generate

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results" if (HERE / "results").is_dir() else HERE.parent / "results"


def reports():
    return [
        json.loads((RESULTS / f"live-6000-37-{m}.json").read_text())
        for m in ("recent", "rag", "trace", "full")
    ]


def verified(rows, a):
    ids = [a[k] for k in ("source", "relay", "plan")]
    if (
        not all(type(i) is int and 1 <= i <= len(rows) for i in ids)
        or ids[2] <= len(rows) - 24
    ):
        return False
    p, l, c = (rows[i - 1] for i in ids)
    return (p.kind, l.kind, c.kind) == ("produce", "relay", "consume") and (
        p.topic == l.value
        and l.topic == c.topic
        and c.agent == a["agent"]
        and p.value != c.value
    )


def replay(path, savant=False):
    from .benchmark import grade

    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.exists():
        raise SystemExit(
            "Choose a new database. Replay never replaces an existing project."
        )
    path.touch(mode=0o600, exist_ok=False)
    rows, truth = generate()
    store = Memory(path)
    start = time.monotonic()
    with store.connection(True) as db:
        for i, r in enumerate(rows, 1):
            kind = {"produce": "discovery", "relay": "link", "consume": "intent"}[
                r.kind
            ]
            if kind == "intent" and i <= len(rows) - 24:
                kind = "history"
            unit = r.value if kind != "link" else ""
            upstream = r.value if kind == "link" else ""
            if savant:
                db.execute(
                    """INSERT INTO events(agent,kind,topic,body,evidence,unit,upstream,active)
                   VALUES(?,?,?,?,?,?,?,?)""",
                    (
                        r.agent,
                        kind,
                        r.topic,
                        r.text,
                        "",
                        unit,
                        upstream,
                        int(kind != "history"),
                    ),
                )
            else:
                store.insert(
                    db, r.agent, kind, r.topic, r.text, unit=unit, upstream=upstream
                )
        if savant:
            for a in reports()[-1]["alerts"]:
                if verified(rows, a):
                    refs = [a[k] for k in ("source", "relay", "plan")]
                    db.execute(
                        """INSERT OR IGNORE INTO alerts(recipient,category,message,refs)
                       VALUES(?,'Savant',?,?)""",
                        (a["agent"], a["recommendation"], json.dumps(refs)),
                    )
    elapsed = round(time.monotonic() - start, 3)
    routed = [
        {
            "agent": a["recipient"],
            "source": a["refs"][0],
            "relay": a["refs"][1],
            "plan": a["refs"][2],
            "recommendation": a["message"],
        }
        for a in store.inbox(limit=6000)
    ]
    return dict(
        engine="saved Savant" if savant else "local rules",
        seconds=elapsed,
        **store.snapshot()["counts"],
        grade=grade(routed, set(range(1, len(rows) + 1)), truth),
    )
