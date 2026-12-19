"""Compare Snap judgments on matched synthetic candidate views."""

import argparse
import asyncio
import hashlib
import json
import time
from pathlib import Path

from .semantic_benchmark import key_from
from .snap import SnapError, batch_request, decide_fixture
from .snap_candidates import (
    BATCHES,
    LIMITED_BATCH,
    NO_REPORT,
    SCOPED_BATCH,
    batch_fixture,
)

YES_THRESHOLD = 0.5


def grade(labels, answers):
    results = {}
    for candidate, label in labels.items():
        probability = answers[f"{candidate}_escalate"]["noul"]
        disposition = answers[f"{candidate}_disposition"]["choice"]
        evidence = answers[f"{candidate}_evidence"]["choice"]
        insufficient = disposition == "insufficient_evidence"
        admissible_evidence = evidence == NO_REPORT or evidence in label["scoped_ids"]
        results[candidate] = {
            "yes_no_escalation": probability >= YES_THRESHOLD,
            "choice_escalation": insufficient,
            "choice_with_lead_escalation": insufficient and label["named_lead"],
            "disposition": disposition,
            "disposition_correct": disposition == label["disposition"],
            "evidence": evidence,
            "evidence_in_scope": admissible_evidence,
            "evidence_correct": evidence == label["evidence"],
        }
    return results


async def trial(batch_id, key=None):
    body = batch_request(batch_id)
    _, labels = batch_fixture(batch_id)
    result = {
        "batch": batch_id,
        "request_sha256": hashlib.sha256(
            json.dumps(body, sort_keys=True).encode()
        ).hexdigest(),
        "questions": len(body["questions"]),
        "labels": labels,
        "status": "offline",
    }
    if key is None:
        return result
    start = time.monotonic()
    try:
        response = await decide_fixture(batch_id, key, batch=True)
    except SnapError as exc:
        result.update(
            status="failed",
            error=exc.code,
            http_status=exc.status,
            retry_after_seconds=exc.retry_after,
        )
    else:
        result.update(
            status="reviewed", **response, grades=grade(labels, response["answers"])
        )
    result["elapsed_seconds"] = round(time.monotonic() - start, 3)
    return result


def summarize(rows):
    counts = {
        method: {
            outcome: 0
            for outcome in (
                "true_positives",
                "false_positives",
                "false_negatives",
                "true_negatives",
            )
        }
        for method in ("yes_no", "choice", "choice_with_lead")
    }
    disposition = {
        kind: {"correct": 0, "total": 0}
        for kind in ("compatible", "conflicting", "insufficient_evidence")
    }
    evidence = {
        "correct": 0,
        "local_correct": 0,
        "total": 0,
        "source_correct": 0,
        "local_source_correct": 0,
        "source_total": 0,
        "abstention_correct": 0,
        "local_abstention_correct": 0,
        "abstention_total": 0,
        "out_of_scope": 0,
    }
    agreement = 0
    for row in rows:
        for candidate, assessed in row.get("grades", {}).items():
            label = row["labels"][candidate]
            expected = label["escalate"]
            agreement += assessed["yes_no_escalation"] == assessed["choice_escalation"]
            for method, outcomes in counts.items():
                positive = assessed[f"{method}_escalation"]
                if positive:
                    outcome = "true_positives" if expected else "false_positives"
                else:
                    outcome = "false_negatives" if expected else "true_negatives"
                outcomes[outcome] += 1
            disposition[label["disposition"]]["total"] += 1
            disposition[label["disposition"]]["correct"] += assessed[
                "disposition_correct"
            ]
            category = "source" if label["evidence"] != NO_REPORT else "abstention"
            evidence["total"] += 1
            evidence["correct"] += assessed["evidence_correct"]
            local_correct = label["local_evidence"] == label["evidence"]
            evidence["local_correct"] += local_correct
            evidence[f"{category}_total"] += 1
            evidence[f"{category}_correct"] += assessed["evidence_correct"]
            evidence[f"local_{category}_correct"] += local_correct
            evidence["out_of_scope"] += not assessed["evidence_in_scope"]
    return {
        "batches": len(rows),
        "reviewed_batches": sum(row["status"] == "reviewed" for row in rows),
        "failed_batches": sum(row["status"] == "failed" for row in rows),
        "candidates": sum(len(row["labels"]) for row in rows),
        "escalation": counts,
        "yes_no_and_choice_agreement": agreement,
        "disposition": disposition,
        "evidence": evidence,
        "input_tokens": sum(
            row.get("usage", {}).get("input_tokens", 0) for row in rows
        ),
    }


async def run(batches, key):
    limit = asyncio.Semaphore(4)

    async def one(batch_id):
        async with limit:
            return await trial(batch_id, key)

    return await asyncio.gather(*(one(batch_id) for batch_id in batches))


def _batch_id(value):
    return value if value in (LIMITED_BATCH, SCOPED_BATCH) else int(value)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="svvarm evaluate-snap", description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--env-file", default=".env")
    parser.add_argument(
        "--batches",
        type=_batch_id,
        nargs="+",
        choices=(*BATCHES, SCOPED_BATCH),
        default=BATCHES,
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if len(set(args.batches)) != len(args.batches):
        parser.error("List each fixture batch once")
    rows = asyncio.run(
        run(args.batches, key_from(args.env_file) if args.live else None)
    )
    primary = [row for row in rows if row["batch"] != SCOPED_BATCH]
    scoped = [row for row in rows if row["batch"] == SCOPED_BATCH]
    artifact = {"summary": summarize(primary), "trials": primary}
    if scoped:
        artifact["scope_check"] = {"summary": summarize(scoped), "trials": scoped}
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(artifact, indent=2) + "\n")
    print(
        json.dumps(
            {
                "summary": artifact["summary"],
                **(
                    {"scope_check": artifact["scope_check"]["summary"]}
                    if scoped
                    else {}
                ),
            },
            indent=2,
        )
    )
    if any(row["status"] == "failed" for row in rows):
        raise SystemExit(1)
