"""Compare local unit-contract review and selective Savant on generated projects."""

import argparse
import asyncio
import hashlib
import json
import time
from pathlib import Path

import httpx
import jsonschema
import tiktoken

from .escalation_fixture import SEEDS, generate
from .review import evaluate
from .semantic_benchmark import DELAYED_PROMPT, SCHEMA, infer, key_from, request, score
from .synthetic import SemanticEvent

PROMPT = DELAYED_PROMPT + (
    " Review plans that would consume numeric values in the wrong units. Active reports "
    "establish the current source, transfer and received units. Retired reports are "
    "historical context only and cannot support a warning."
)
REQUEST_TOKEN_LIMIT = 60000
TIMEOUT = 150


def admissible(alerts, plans, active_ids):
    """Check the reviewed snapshot and target without consulting the answer key."""
    confirmed = []
    rejected = []
    ownership = {plan["id"]: plan["agent"] for plan in plans if plan["active"]}
    seen = set()
    for alert in alerts:
        intent, recipient = alert["intent"], alert["recipient"]
        refs = alert["citations"]
        if ownership.get(intent) != recipient:
            reason = "wrong plan or recipient"
        elif not refs or len(refs) != len(set(refs)) or not set(refs) <= active_ids:
            reason = "invalid citations"
        elif (
            alert["uncertainty"] == "high"
            or not 1 <= len(alert["action"].strip()) <= 600
        ):
            reason = "unfit action"
        elif intent in seen:
            reason = "duplicate"
        else:
            seen.add(intent)
            confirmed.append(alert)
            continue
        rejected.append({"alert": alert, "reason": reason})
    return confirmed, rejected


def hosted_input(seed, mode):
    """The outbound boundary takes a fixture seed and never a database or text."""
    reports, plans, _, _ = generate(seed)
    if mode == "selective":
        plans = [
            plan for plan in plans if evaluate(plan, reports)["needs_deeper_review"]
        ]
    elif mode != "full":
        raise ValueError("Unknown hosted review mode")
    if not plans:
        return None, plans, set()
    events = [
        SemanticEvent(
            row["id"],
            row["agent"],
            row["body"] if row["active"] else f"RETIRED. {row['body']}",
        )
        for row in reports
    ]
    events.extend(SemanticEvent(p["id"], p["agent"], p["body"], True) for p in plans)
    return (
        request(events, PROMPT, restrict_plan_ids=True),
        plans,
        {row["id"] for row in reports if row["active"]},
    )


async def hosted_review(seed, mode, key, *, reviewer=infer):
    start = time.monotonic()
    body, plans, active_ids = hosted_input(seed, mode)
    result = {"target_plans": [p["id"] for p in plans], "calls": 0}
    if body is None:
        return {**result, "status": "no trigger"}
    serialized = json.dumps(body, sort_keys=True)
    codec = tiktoken.get_encoding("cl100k_base")
    estimate = len(codec.encode_ordinary(serialized))
    result.update(
        request_sha256=hashlib.sha256(serialized.encode()).hexdigest(),
        estimated_request_tokens=estimate,
    )
    if estimate + body["max_tokens"] > REQUEST_TOKEN_LIMIT:
        return {**result, "status": "budget exceeded"}
    if key is None:
        return {**result, "status": "offline"}
    result["calls"] = 1
    try:
        async with asyncio.timeout(TIMEOUT):
            answer, usage = await reviewer(body, key, TIMEOUT)
        jsonschema.validate(answer, SCHEMA)
        accepted, rejected = admissible(answer["alerts"], plans, active_ids)
        result.update(
            status="reviewed",
            alerts=answer["alerts"],
            admitted=accepted,
            rejected=rejected,
            usage=usage,
        )
    except httpx.HTTPStatusError as exc:
        result.update(status="failed", error=f"HTTP {exc.response.status_code}")
    except (
        TimeoutError,
        httpx.RequestError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        jsonschema.ValidationError,
    ) as exc:
        result.update(status="failed", error=type(exc).__name__)
    result["elapsed_seconds"] = round(time.monotonic() - start, 3)
    return result


def local_alerts(reviews, pass_name):
    alerts = []
    for review in reviews:
        finding = review[pass_name]
        if finding["status"] == "conflict":
            alerts.append(
                {
                    "recipient": review["recipient"],
                    "intent": review["intent"],
                    "citations": finding["citations"],
                    "action": f"Verify conversion from {finding['source_unit']} to {finding['expected_unit']}.",
                    "priority": "routine",
                    "uncertainty": "low",
                }
            )
    return alerts


def grades(alerts, plans, active_ids, expected):
    scored = score(alerts, active_ids | {p["id"] for p in plans}, expected, len(plans))
    hits = sum(scored["families"].values())
    return {"supported": hits, "false_alerts": len(alerts) - hits, **scored}


async def trial(seed, key=None, *, reviewer=infer):
    reports, plans, expected, _ = generate(seed)
    start = time.monotonic()
    reviews = [evaluate(plan, reports) for plan in plans]
    elapsed = round(time.monotonic() - start, 3)
    active_ids = {row["id"] for row in reports if row["active"]}
    arms = {}
    for pass_name in ("bm25", "follow_up"):
        alerts = local_alerts(reviews, pass_name)
        arms[pass_name] = {
            "alerts": alerts,
            **grades(alerts, plans, active_ids, expected),
        }
    local = arms["follow_up"]["alerts"]
    for mode in ("selective", "full"):
        hosted = await hosted_review(seed, mode, key, reviewer=reviewer)
        baseline = local if mode == "selective" else []
        proposed = baseline + hosted.get("alerts", [])
        admitted = baseline + hosted.get("admitted", [])
        arms[mode] = {
            "hosted": hosted,
            "raw_grade": grades(proposed, plans, active_ids, expected),
            "admitted_grade": grades(admitted, plans, active_ids, expected),
        }
    return {
        "seed": seed,
        "cutoff": max(p["id"] for p in plans),
        "eligible_plans": len(plans),
        "expected": len(expected),
        "local_elapsed_seconds": elapsed,
        "reviews": reviews,
        "arms": arms,
    }


async def run(seeds, output, key):
    limit = asyncio.Semaphore(4)
    output.mkdir(parents=True, exist_ok=True)

    async def one(seed):
        async with limit:
            result = await trial(seed, key)
            (output / f"{seed}.json").write_text(json.dumps(result, indent=2) + "\n")
            print(
                seed,
                {
                    mode: arm["hosted"]["status"]
                    for mode, arm in result["arms"].items()
                    if "hosted" in arm
                },
                flush=True,
            )
            return result

    return await asyncio.gather(*(one(seed) for seed in seeds))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--output", type=Path, default=Path(".local/escalation"))
    parser.add_argument("--seeds", type=int, choices=SEEDS, nargs="+", default=SEEDS)
    args = parser.parse_args(argv)
    rows = asyncio.run(
        run(args.seeds, args.output, key_from(args.env_file) if args.live else None)
    )
    if any(
        arm.get("hosted", {}).get("status") == "failed"
        for row in rows
        for arm in row["arms"].values()
    ):
        raise SystemExit(1)
