"""Select and freeze a Snap policy using only the synthetic development split."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from .semantic_benchmark import key_from
from .snap import MODEL, SnapError, _validate, batch_request, decide_fixture
from .snap_calibration_fixtures import DEVELOPMENT_SEEDS, HELD_OUT_SEEDS, project
from .snap_candidates import NO_REPORT

ESCALATION_PERCENT = 25
FALSE_WARNING_PERCENT = 5
THRESHOLDS = (*range(0, 101, 5), None)
SIGNALS = ("yes_no", "insufficient_evidence")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


async def collect(key):
    limit = asyncio.Semaphore(4)

    async def one(seed):
        async with limit:
            response = await decide_fixture(seed, key, batch=True)
            return {
                "seed": seed,
                "request_sha256": digest(batch_request(seed)),
                **response,
            }

    return await asyncio.gather(*(one(seed) for seed in DEVELOPMENT_SEEDS))


def observations(rows):
    """Rebuild fixture labels locally and require every development batch exactly once."""
    if [row["seed"] for row in rows] != list(DEVELOPMENT_SEEDS):
        raise ValueError("Use the ordered development batches only")
    result = {}
    for row in rows:
        seed = row["seed"]
        body = batch_request(seed)
        if row["request_sha256"] != digest(body):
            raise ValueError("Development request hash mismatch")
        answers = _validate(json.dumps(row), body["questions"])["answers"]
        _, labels, _ = project(seed)
        for key, label in labels.items():
            evidence = answers[f"{key}_evidence"]["choice"]
            disposition = answers[f"{key}_disposition"]["probabilities"]
            result[key] = {
                "yes_no": answers[f"{key}_escalate"]["noul"],
                "insufficient_evidence": disposition["insufficient_evidence"],
                "conflicting": disposition["conflicting"],
                "eligible": label["eligible"],
                "scoped_source_selected": evidence != NO_REPORT
                and evidence in label["active_ids"],
                "escalation_expected": label["escalate"],
                "warning_supported": label["disposition"] == "conflicting"
                and evidence == label["evidence"],
                "family": label["family"],
            }
    return result


def _matches(score, threshold):
    return threshold is not None and score >= threshold / 100


def _escalations(rows, signal, threshold):
    return {
        key
        for key, row in rows.items()
        if row["eligible"] and _matches(row[signal], threshold)
    }


def _warnings(rows, threshold):
    return {
        key
        for key, row in rows.items()
        if row["scoped_source_selected"] and _matches(row["conflicting"], threshold)
    }


def _metrics(rows, selected, target):
    hits = sum(rows[key][target] for key in selected)
    return {
        "selected": len(selected),
        "supported": hits,
        "false": len(selected) - hits,
        "missed": sum(row[target] for row in rows.values()) - hits,
    }


def _rank(point):
    threshold = point["threshold_percent"]
    return point["supported"], -point["false"], 101 if threshold is None else threshold


def _capped_escalations(candidates, signal, threshold, limit):
    requested = _escalations(candidates, signal, threshold)
    order = sorted(requested, key=lambda key: (-candidates[key][signal], key))
    return order[:limit], order[limit:]


def apply_policy(policy, candidates):
    """Apply a frozen threshold and cap to a fixture cohort without using labels."""
    signal = policy["escalation"]["signal"]
    limit = len(candidates) * policy["budgets"]["escalation_percent"] // 100
    selected, deferred = _capped_escalations(
        candidates, signal, policy["escalation"]["threshold_percent"], limit
    )
    return {
        "escalate": selected,
        "budget_deferred": deferred,
        "shadow_warnings": sorted(
            _warnings(candidates, policy["shadow_warning"]["threshold_percent"])
        ),
    }


def _escalation_point(candidates, signal, threshold, limit):
    selected, deferred = _capped_escalations(candidates, signal, threshold, limit)
    return {
        "signal": signal,
        "threshold_percent": threshold,
        "qualified": len(selected) + len(deferred),
        "budget_deferred": len(deferred),
        **_metrics(candidates, selected, "escalation_expected"),
    }


def freeze(rows):
    candidates = observations(rows)
    n = len(candidates)
    escalation_limit = n * ESCALATION_PERCENT // 100
    false_warning_limit = n * FALSE_WARNING_PERCENT // 100
    escalation_grid = [
        _escalation_point(candidates, signal, threshold, escalation_limit)
        for signal in SIGNALS
        for threshold in THRESHOLDS
    ]
    warning_grid = [
        {
            "threshold_percent": threshold,
            **_metrics(
                candidates, _warnings(candidates, threshold), "warning_supported"
            ),
        }
        for threshold in THRESHOLDS
    ]
    escalation = max(escalation_grid, key=_rank)
    warning = max(
        (point for point in warning_grid if point["false"] <= false_warning_limit),
        key=_rank,
    )
    frozen = {
        "model": MODEL,
        "development_seeds": list(DEVELOPMENT_SEEDS),
        "reserved_held_out_seeds": list(HELD_OUT_SEEDS),
        "development_sha256": digest(rows),
        "held_out_fixture_sha256": {
            str(seed): digest(project(seed)) for seed in HELD_OUT_SEEDS
        },
        "threshold_grid_percent": list(THRESHOLDS),
        "budgets": {
            "escalation_percent": ESCALATION_PERCENT,
            "false_shadow_warning_percent": FALSE_WARNING_PERCENT,
            "development_escalation_limit": escalation_limit,
            "development_false_shadow_warning_limit": false_warning_limit,
        },
        "development_candidates": n,
        "escalation": escalation,
        "shadow_warning": warning,
        "unguarded_threshold_reference_percent": 50,
        "escalation_reference": {
            signal: _metrics(
                candidates,
                {key for key, row in candidates.items() if _matches(row[signal], 50)},
                "escalation_expected",
            )
            for signal in SIGNALS
        },
        "local_eligibility_reference": _metrics(
            candidates,
            {key for key, row in candidates.items() if row["eligible"]},
            "escalation_expected",
        ),
        "escalation_grid": escalation_grid,
        "shadow_warning_grid": warning_grid,
    }
    return frozen


def main(argv=None):
    parser = argparse.ArgumentParser(prog="svvarm calibrate-snap", description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    live = modes.add_parser("collect", help="Query Snap on the fixed development split")
    live.add_argument("--env-file", default=".env")
    live.add_argument("--output", required=True, type=Path)
    offline = modes.add_parser(
        "freeze", help="Replay saved development results without network access"
    )
    offline.add_argument("--development", required=True, type=Path)
    offline.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.output.exists() or args.output.is_symlink():
        parser.error("Choose a new output file for the calibration artifact")
    if args.mode == "collect":
        try:
            result = asyncio.run(collect(key_from(args.env_file)))
        except SnapError as exc:
            parser.exit(1, f"Snap development request failed ({exc.code}).\n")
    else:
        result = freeze(json.loads(args.development.read_text()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as output:
        output.write(json.dumps(result, indent=2) + "\n")
    if args.mode == "freeze":
        print(
            json.dumps(
                {k: result[k] for k in ("budgets", "escalation", "shadow_warning")},
                indent=2,
            )
        )
