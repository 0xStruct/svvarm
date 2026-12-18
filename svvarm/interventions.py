"""Validate and deliver alerts from an isolated synthetic milestone review."""

import argparse
import asyncio
import json
import time
from pathlib import Path

import httpx
import jsonschema
import tiktoken

from .memory import Memory
from .semantic_benchmark import SCHEMA, infer, key_from, request, select
from .synthetic import SEMANTIC_SEEDS, semantic


def fresh(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=False)
    return Memory(path)


def stage(store, events):
    with store.connection(True) as db:
        for event in events:
            db.execute(
                """INSERT INTO events(id,agent,kind,topic,body,evidence,unit,upstream,active)
                   VALUES(?,?,?,?,?,'','','',1)""",
                (
                    event.id,
                    event.agent,
                    "intent" if event.plan else "discovery",
                    f"synthetic/{event.id}",
                    event.text,
                ),
            )


def publish(store, proposed, visible, expected, milestone, source):
    """Check the historical snapshot and the current state before any insertion."""
    if source not in ("synthetic live", "saved replay"):
        raise ValueError("Unknown review source")
    if (
        proposed["uncertainty"] == "high"
        or not 1 <= len(proposed["action"].strip()) <= 600
    ):
        return "unsupported"
    ids = proposed["citations"]
    intent = proposed["intent"]
    recipient = proposed["recipient"]
    label = next(
        (e for e in expected if e.intent == intent and e.agent == recipient), None
    )
    # The known evidence rule is an explicit gate for the synthetic simulation.
    if (
        label is None
        or intent not in visible
        or not label.supports(ids)
        or not set(ids) <= visible
        or len(ids) != len(set(ids))
    ):
        return "unsupported"
    ids = sorted(ids) + [intent]
    with store.connection(True) as db:
        records = db.execute(
            "SELECT id,agent,kind,active FROM events WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps(ids),),
        ).fetchall()
        active = {r["id"]: r for r in records if r["active"]}
        plan = active.get(intent)
        if (
            len(active) != len(ids)
            or plan is None
            or plan["kind"] != "intent"
            or plan["agent"] != recipient
        ):
            return "stale"
        if (
            db.execute(
                "INSERT OR IGNORE INTO intervention_keys(intent, family) VALUES(?,?)",
                (intent, label.family),
            ).rowcount
            == 0
        ):
            return "duplicate"
        alert = db.execute(
            "INSERT INTO alerts(recipient,category,message,refs) VALUES(?,?,?,?) RETURNING id",
            (
                recipient,
                "Cross-agent conflict",
                proposed["action"].strip(),
                json.dumps(ids),
            ),
        ).fetchone()[0]
        db.execute(
            "UPDATE intervention_meta SET source=?,trigger=?,uncertainty=?,priority=? WHERE alert=?",
            (source, milestone, proposed["uncertainty"], proposed["priority"], alert),
        )
    return "delivered"


async def simulate(
    store, seed, method, key=None, *, saved=None, timeout=120, reviewer=infer
):
    events, expected, cutoff = semantic(seed)
    batches = (cutoff - 4, cutoff)
    requests = 2
    tokens_left = 115000
    deadline = time.monotonic() + timeout
    reviews = []
    jobs = []
    first = 0
    for at in batches:
        stage(store, events[first:at])
        first = at
        context, _ = select(events, at, method)
        visible = {e.id for e in context}
        body = request(context)
        size = len(
            tiktoken.get_encoding("cl100k_base").encode_ordinary(json.dumps(body))
        )
        milestone = f"Plan review at event {at}"
        if key and requests and tokens_left >= size + body["max_tokens"]:
            requests -= 1
            tokens_left -= size + body["max_tokens"]
            jobs.append(
                (
                    asyncio.create_task(
                        reviewer(body, key, max(0.01, deadline - time.monotonic()))
                    ),
                    visible,
                    milestone,
                )
            )
            await asyncio.sleep(0)
        else:
            reviews.append(
                {
                    "trigger": milestone,
                    "status": "offline" if not key else "budget exhausted",
                }
            )

    store.record(
        "local-checker", "intent", "sandbox-proof", "Check printed output", unit="mm"
    )
    local = store.record(
        "local-reporter",
        "discovery",
        "sandbox-proof",
        "Paper feed reports inches",
        unit="inches",
    )
    if saved is not None:
        context, _ = select(events, cutoff, method)
        pending = [
            (
                saved,
                {e.id for e in context},
                f"Saved review at event {cutoff}",
                "saved replay",
            )
        ]
    else:
        pending = []

    async def completed(job, visible, milestone):
        try:
            async with asyncio.timeout(max(0.01, deadline - time.monotonic())):
                data, usage = await job
            jsonschema.validate(data, SCHEMA)
            reviews.append({"trigger": milestone, "status": "reviewed", "usage": usage})
            return data, visible, milestone, "synthetic live"
        except (
            TimeoutError,
            httpx.HTTPError,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            jsonschema.ValidationError,
        ) as exc:
            reviews.append({"trigger": milestone, "status": type(exc).__name__})
            return None

    queue = []
    deliveries = []

    def deliver(batch):
        data, visible, milestone, source = batch
        for alert in data["alerts"]:
            if alert["priority"] == "urgent":
                deliveries.append(
                    {
                        "intent": alert["intent"],
                        "at": milestone,
                        "status": publish(
                            store, alert, visible, expected, milestone, source
                        ),
                    }
                )
            else:
                queue.append((alert, visible, milestone, source))

    for batch in pending:
        deliver(batch)
    for done in asyncio.as_completed([completed(*job) for job in jobs]):
        batch = await done
        if batch is not None:
            deliver(batch)
    for alert, visible, milestone, source in queue:
        trigger = milestone + " · end-of-run batch"
        deliveries.append(
            {
                "intent": alert["intent"],
                "at": trigger,
                "status": publish(store, alert, visible, expected, trigger, source),
            }
        )
    return {
        "seed": seed,
        "method": method,
        "reviews": reviews,
        "local_alerts": local["routed"],
        "deliveries": deliveries,
        "delivered_alerts": [
            {
                "alert": item["id"],
                **{
                    key: item[key]
                    for key in (
                        "source",
                        "trigger",
                        "uncertainty",
                        "priority",
                        "delivered",
                        "outcome",
                        "outcome_at",
                        "recipient",
                        "message",
                        "refs",
                    )
                },
            }
            for item in store.monitor()["alerts"]
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--seed", type=int, choices=SEMANTIC_SEEDS, default=SEMANTIC_SEEDS[0]
    )
    parser.add_argument(
        "--method",
        choices=("full", "bm25", "iterative", "hierarchical"),
        default="bm25",
    )
    parser.add_argument("--db", type=Path, required=True, help="New synthetic database")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--timeout", type=float, default=150)
    args = parser.parse_args(argv)
    if not 0 < args.timeout <= 240:
        parser.error("Timeout must be positive and at most 240 seconds")
    key = key_from(args.env_file) if args.live else None
    result = asyncio.run(
        simulate(fresh(args.db), args.seed, args.method, key, timeout=args.timeout)
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
