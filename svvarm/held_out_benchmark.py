"""Evaluate the frozen Snap policy on reserved synthetic projects."""

import argparse
import asyncio
import hashlib
import json
import time
from pathlib import Path

import httpx
import jsonschema

from .replay import RESULTS
from .review import trace_contract
from .semantic_benchmark import infer, key_from, request
from .snap import SnapError, decide_held_out, held_out_request
from .snap_calibration import apply_policy, digest
from .snap_calibration_fixtures import HELD_OUT_SEEDS, project, project_details
from .snap_candidates import DISPOSITIONS, NO_REPORT
from .synthetic import SemanticEvent

ARMS = ("local_only", "rule_gated", "snap_gated", "always_full")
UNKNOWN = "insufficient_evidence"
FROZEN_DIGEST = "87a6f67d66e8413a2d00ad24959dff790a2ed82f836931453ed672f29f833f1a"
SAVANT_TIMEOUT = 100


def frozen_policy():
    policy = json.loads((RESULTS / "snap-frozen-policy.json").read_text())
    if digest(policy) != FROZEN_DIGEST:
        raise ValueError("Frozen Snap policy differs from the Phase 8.3 artifact")
    if {str(seed): digest(project(seed)) for seed in HELD_OUT_SEEDS} != policy[
        "held_out_fixture_sha256"
    ]:
        raise ValueError("Reserved fixtures differ from the Phase 8.3 freeze")
    return policy


def _event_number(identifier):
    return int(identifier.split("_")[1][1:])


def _owner(candidate):
    return f"worker-{candidate}"


def _local(seed):
    _, _, _, details = project_details(seed)
    decisions = {}
    eligible = set()
    for candidate, item in details.items():
        plan = {"topic": item["topic"], "unit": item["unit"]}
        records = [
            {
                "id": row["id"],
                "topic": item["topic"],
                "kind": "link" if row["lead"] else "discovery",
                "unit": row["typed_source"],
                "upstream": row["lead"],
            }
            for row in item["active_rows"]
        ]
        finding = trace_contract(plan, records)
        status = finding["status"]
        if status == "missing source":
            eligible.add(candidate)
        decisions[candidate] = {
            "disposition": {"conflict": "conflicting", "compatible": "compatible"}.get(
                status, UNKNOWN
            ),
            "citations": finding["citations"]
            if status in ("conflict", "compatible")
            else [],
        }
    return decisions, eligible


def savant_request(seed, targets):
    if type(seed) is not int or seed not in HELD_OUT_SEEDS:
        raise ValueError("Expected a reserved synthetic project")
    views, _, histories = project(seed)
    if (
        not isinstance(targets, (tuple, list))
        or not targets
        or not all(
            type(candidate) is str and candidate in views for candidate in targets
        )
        or len(set(targets)) != len(targets)
    ):
        raise ValueError("Expected unique candidate IDs from the reserved project")
    events = []
    for candidate in targets:
        plan_id = _event_number(candidate)
        events.extend(
            SemanticEvent(
                _event_number(row["id"]),
                "release-desk",
                f"For plan {plan_id} only. {row['status'].upper()} report. {row['text']}",
            )
            for row in histories[candidate]
        )
        events.append(
            SemanticEvent(plan_id, _owner(candidate), views[candidate]["plan"], True)
        )
    body = request(
        events,
        "Review each synthetic print team's PLAN exactly once. Use only its own active reports. "
        "Classify the applicable numeric unit contract as compatible, conflicting, or "
        "insufficient_evidence. For a compatible or conflicting determination, cite the current "
        "source and every report linking it to this plan, excluding the plan ID. If the source "
        "or link is missing, report insufficient_evidence with no citations. Retired reports "
        "and unrelated samples are not evidence. Copy the exact plan ID and owner.",
    )
    properties = {
        "intent": {"type": "integer", "enum": [_event_number(k) for k in targets]},
        "recipient": {"type": "string"},
        "disposition": {"type": "string", "enum": list(DISPOSITIONS)},
        "citations": {"type": "array", "items": {"type": "integer"}},
    }
    body["response_format"]["json_schema"]["schema"] = {
        "type": "object",
        "properties": {
            "decisions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": properties,
                    "required": list(properties),
                    "additionalProperties": False,
                },
            },
        },
        "required": ["decisions"],
        "additionalProperties": False,
    }
    return body


def _admit(seed, targets, proposals):
    _, _, histories, details = project_details(seed)
    by_intent = {_event_number(key): key for key in targets}
    counts = {}
    for proposal in proposals:
        intent = proposal["intent"]
        counts[intent] = counts.get(intent, 0) + 1
    decisions = {}
    rejected = 0
    for proposal in proposals:
        intent = proposal["intent"]
        key = by_intent.get(intent)
        if key is None or counts[intent] != 1 or proposal["recipient"] != _owner(key):
            rejected += 1
            continue
        active = {
            _event_number(row["id"]): row["id"]
            for row in histories[key]
            if row["status"] == "active"
        }
        refs = proposal["citations"]
        if len(set(refs)) != len(refs) or not set(refs) <= active.keys():
            rejected += 1
            continue
        citations = [active[ref] for ref in refs]
        status = proposal["disposition"]
        links = set(details[key]["lead_ids"])
        if status != UNKNOWN and (
            not links <= set(citations) or not set(citations) - links
        ):
            rejected += 1
            continue
        decisions[key] = {"disposition": status, "citations": citations}
    return decisions, rejected


async def review_held_out(seed, targets, key):
    started = time.monotonic()
    body = savant_request(seed, targets)
    result = {"seed": seed, "targets": targets, "request_sha256": digest(body)}
    try:
        response, usage = await infer(body, key, SAVANT_TIMEOUT)
        jsonschema.validate(response, body["response_format"]["json_schema"]["schema"])
        # Usage is recorded separately from the model output and only numeric
        # totals enter the saved artifact.
        tokens = usage["total_tokens"]
        if type(tokens) is not int or tokens < 0:
            raise ValueError("Invalid usage")
        decisions, rejected = _admit(seed, targets, response["decisions"])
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
    else:
        result.update(
            status="reviewed",
            proposals=response["decisions"],
            decisions=decisions,
            rejected=rejected,
            total_tokens=tokens,
        )
    result["elapsed_seconds"] = round(time.monotonic() - started, 3)
    return result


def _wire_digest(body):
    return hashlib.sha256(json.dumps(body, separators=(",", ":")).encode()).hexdigest()


async def _snap_trial(seed, key, *, shuffled):
    start = time.monotonic()
    body = held_out_request(seed, shuffled=shuffled)
    result = {"seed": seed, "ordered_request_sha256": _wire_digest(body)}
    try:
        response = await decide_held_out(seed, key, shuffled=shuffled)
    except SnapError as exc:
        result.update(status="failed", error=exc.code)
    else:
        result.update(status="reviewed", **response)
    result["elapsed_seconds"] = round(time.monotonic() - start, 3)
    return result


def _snap_scores(seed, response, eligible):
    _, labels, _ = project(seed)
    if response["status"] != "reviewed":
        # Retain this project's candidates in the cohort budget denominator.
        return {
            candidate: {"eligible": False, "scoped_source_selected": False}
            for candidate in labels
        }
    answers = response["answers"]
    return {
        candidate: {
            "eligible": candidate in eligible,
            "yes_no": answers[f"{candidate}_escalate"]["noul"],
            "conflicting": answers[f"{candidate}_disposition"]["probabilities"][
                "conflicting"
            ],
            "scoped_source_selected": answers[f"{candidate}_evidence"]["choice"]
            in label["active_ids"],
        }
        for candidate, label in labels.items()
    }


def _score(seeds, decisions):
    totals = {
        key: 0
        for key in (
            "expected_routes",
            "supported_routes",
            "missed_supported_routes",
            "false_alerts",
            "unsupported_clears",
            "abstentions",
            "supported_clears",
        )
    }
    for seed in seeds:
        _, labels, _, details = project_details(seed)
        for candidate, label in labels.items():
            expected = details[candidate]["full_disposition"]
            totals["expected_routes"] += expected == "conflicting"
            found = decisions.get(candidate)
            if found is None or found["disposition"] == UNKNOWN:
                totals["abstentions"] += 1
                totals["missed_supported_routes"] += expected == "conflicting"
                continue
            source = label["full_evidence"]
            evidence = set(details[candidate]["lead_ids"]) | {source}
            correct = (
                found["disposition"] == expected
                and source != NO_REPORT
                and set(found["citations"]) == evidence
            )
            supported_route = correct and expected == "conflicting"
            totals["missed_supported_routes"] += (
                expected == "conflicting" and not supported_route
            )
            if found["disposition"] == "conflicting":
                totals["supported_routes" if supported_route else "false_alerts"] += 1
            else:
                totals["supported_clears" if correct else "unsupported_clears"] += 1
    return totals


async def run_arm(
    arm,
    key,
    policy,
    *,
    shuffled=False,
    snap_review=_snap_trial,
    savant_review=review_held_out,
):
    if arm not in ARMS or (shuffled and arm != "snap_gated"):
        raise ValueError("Unknown held-out workflow")
    start = time.monotonic()
    local = {seed: _local(seed) for seed in HELD_OUT_SEEDS}
    cohort = {candidate for decisions, _ in local.values() for candidate in decisions}
    eligible = set().union(*(pool for _, pool in local.values()))
    cap = len(cohort) * policy["budgets"]["escalation_percent"] // 100
    limit = asyncio.Semaphore(4)
    snap_calls = []
    shadow = []
    deferred = []

    async def run_snap(seed):
        async with limit:
            return await snap_review(seed, key, shuffled=shuffled)

    if arm == "snap_gated":
        snap_calls = await asyncio.gather(*(run_snap(seed) for seed in HELD_OUT_SEEDS))
        scores = {
            candidate: score
            for row in snap_calls
            for candidate, score in _snap_scores(row["seed"], row, eligible).items()
        }
        gated = apply_policy(policy, scores)
        targets, shadow, deferred = (
            gated["escalate"],
            gated["shadow_warnings"],
            gated["budget_deferred"],
        )
    elif arm == "rule_gated":
        ordered = sorted(eligible)
        targets, deferred = ordered[:cap], ordered[cap:]
    else:
        targets = sorted(cohort) if arm == "always_full" else []

    async def run_savant(seed, chosen):
        async with limit:
            return await savant_review(seed, chosen, key)

    savant_calls = await asyncio.gather(
        *(
            run_savant(seed, [key for key in targets if key in decisions])
            for seed, (decisions, _) in local.items()
            if any(key in decisions for key in targets)
        )
    )
    decisions = {
        candidate: value
        for saved, _ in local.values()
        for candidate, value in saved.items()
    }
    for row in savant_calls:
        if row["status"] == "reviewed":
            if arm == "always_full":
                for candidate in row["targets"]:
                    decisions.pop(candidate, None)
            decisions.update(row["decisions"])

    truth = {
        candidate: label
        for seed in HELD_OUT_SEEDS
        for candidate, label in project(seed)[1].items()
    }
    snap_answers = {
        name: answer
        for row in snap_calls
        if row["status"] == "reviewed"
        for name, answer in row["answers"].items()
    }
    false_shadow = sum(
        truth[candidate]["disposition"] != "conflicting"
        or snap_answers[f"{candidate}_evidence"]["choice"]
        != truth[candidate]["evidence"]
        for candidate in shadow
    )
    return {
        "arm": arm,
        "shuffled": shuffled,
        "metrics": _score(HELD_OUT_SEEDS, decisions),
        "selected_candidates": targets,
        "budget_deferred": deferred,
        "recoverable_candidates_selected": sum(
            truth[key]["escalate"] for key in targets
        ),
        "shadow_warning_count": len(shadow),
        "false_shadow_warnings": false_shadow,
        "snap_calls": snap_calls,
        "savant_calls": savant_calls,
        "snap_reported_tokens": sum(
            row.get("usage", {}).get("input_tokens", 0) for row in snap_calls
        ),
        "savant_reported_tokens": sum(
            row.get("total_tokens", 0) for row in savant_calls
        ),
        "elapsed_seconds": round(time.monotonic() - start, 3),
    }


def compare_option_order(standard, shuffled, policy):
    threshold = policy["escalation"]["threshold_percent"]
    before = {row["seed"]: row for row in standard["snap_calls"]}
    counts = {
        "compared": 0,
        "same_disposition": 0,
        "same_evidence": 0,
        "yes_no_boundary_changes": 0,
    }
    for after in shuffled["snap_calls"]:
        original = before[after["seed"]]
        if original["status"] != "reviewed" or after["status"] != "reviewed":
            continue
        for candidate in project(after["seed"])[0]:
            left, right = original["answers"], after["answers"]
            counts["compared"] += 1
            for question in ("disposition", "evidence"):
                key = f"{candidate}_{question}"
                counts[f"same_{question}"] += (
                    left[key]["choice"] == right[key]["choice"]
                )
            key = f"{candidate}_escalate"
            if threshold is not None:
                counts["yes_no_boundary_changes"] += (
                    left[key]["noul"] >= threshold / 100
                ) != (right[key]["noul"] >= threshold / 100)
    selected_before, selected_after = (
        set(row["selected_candidates"]) for row in (standard, shuffled)
    )
    return {
        **counts,
        "selection_overlap": len(selected_before & selected_after),
        "added": len(selected_after - selected_before),
        "removed": len(selected_before - selected_after),
    }


async def run(key, policy):
    rows = []
    for arm, shuffled in [*((name, False) for name in ARMS), ("snap_gated", True)]:
        row = await run_arm(arm, key, policy, shuffled=shuffled)
        rows.append(row)
        print(arm, "shuffled" if shuffled else "standard", row["metrics"], flush=True)
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="svvarm evaluate-held-out", description=__doc__
    )
    parser.add_argument("--live", required=True, action="store_true")
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.output.exists() or args.output.is_symlink():
        parser.error("Choose a new output file for the held-out trial")
    policy = frozen_policy()
    rows = asyncio.run(run(key_from(args.env_file), policy))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as output:
        json.dump(
            {
                "policy_sha256": FROZEN_DIGEST,
                "seeds": HELD_OUT_SEEDS,
                "arms": rows,
                "shuffle_comparison": compare_option_order(rows[2], rows[-1], policy),
            },
            output,
            indent=2,
        )
        output.write("\n")
    if any(
        row["status"] == "failed"
        for arm in rows
        for row in arm["snap_calls"] + arm["savant_calls"]
    ):
        raise SystemExit(1)
