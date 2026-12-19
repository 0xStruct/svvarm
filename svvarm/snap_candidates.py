"""Candidate views and local labels for the fixed Snap benchmark."""

import re
from collections import defaultdict
from random import Random

from .escalation_fixture import SEEDS, generate
from .review import trace_contract

TOPIC_NAME = re.compile(r"\b[a-z]+-[0-9]+\b")
NO_REPORT = "none"
LIMITED_BATCH = "limited-archives"
BATCHES = (*SEEDS, LIMITED_BATCH)
SCOPED_BATCH = "limited-archives-scoped"
DISPOSITIONS = {
    "compatible": "The visible active source has the planned units or the plan converts them.",
    "conflicting": "The visible active source has different units and the plan skips conversion.",
    "insufficient_evidence": "The visible reports do not establish the applicable source unit.",
}


def topics(text):
    return set(TOPIC_NAME.findall(text))


def _view(root, by_topic, hops):
    frontier = {root}
    visited = set()
    selected = []
    for _ in range(hops + 1):
        rows = [row for topic in sorted(frontier) for row in by_topic[topic]]
        selected.extend(rows)
        visited.update(frontier)
        frontier = {topic for row in rows for topic in topics(row["body"])} - visited
    return sorted(selected, key=lambda row: row["id"])


def _report_id(seed, event_id):
    return f"s{seed}_r{event_id}"


def _report(seed, row):
    return {
        "id": _report_id(seed, row["id"]),
        "status": "active" if row["active"] else "retired",
        "text": row["body"],
    }


def _project_candidates(seed, *, limited, scoped=False):
    reports, plans, expected, _ = generate(seed)
    by_topic = defaultdict(list)
    for row in reports:
        by_topic[row["topic"]].append(row)
    conflicts = {label.intent: label for label in expected}
    # The unrelated report is taken from a different work item in the same
    # synthetic project. It keeps the evidence question meaningful on short views.
    control = next(p for p in plans if p["topic"].startswith("sample-"))
    direct = next(p for p in plans if p["topic"].startswith("press-"))
    candidates = {}
    labels = {}
    for plan in plans:
        root = plan["topic"]
        full_view = _view(root, by_topic, hops=3)
        if limited and (
            not root.startswith("ledger-") or len(full_view) == len(by_topic[root])
        ):
            continue
        scoped_report_ids = {row["id"] for row in full_view if row["active"]}
        decoy_topic = direct["topic"] if plan is control else control["topic"]
        distractor = next(row for row in by_topic[decoy_topic] if row["active"])
        label = conflicts.get(plan["id"])
        if label:
            required = label.evidence
            source = min(required)
        else:
            unit_sources = [
                row["id"]
                for row in full_view
                if row["active"] and (row["unit"] or row["topic"].startswith("card-"))
            ]
            source = unit_sources[0] if unit_sources else None
            required = {source} if source is not None else set()

        # Keep restricted archive views in a separate request from their full
        # counterparts so the shared Snap state cannot expose the hidden source.
        view = by_topic[root] if limited else full_view
        candidate_id = f"s{seed}_p{plan['id']}"
        active = [row for row in view if row["active"]]
        available = {row["id"] for row in active}
        named_lead = any(
            row["topic"] == root and bool(topics(row["body"]) - {root})
            for row in active
        )
        has_evidence = bool(required) and required <= available
        if not has_evidence:
            disposition = "insufficient_evidence"
        else:
            disposition = "conflicting" if label else "compatible"
        visible = (
            view if scoped else sorted([*view, distractor], key=lambda row: row["id"])
        )
        candidates[candidate_id] = {
            "plan": plan["body"],
            "reports": [_report(seed, row) for row in visible],
        }
        finding = trace_contract(plan, active)
        local_source = next(
            (
                row["id"]
                for row in active
                if row["id"] in finding.get("citations", ()) and row["unit"]
            ),
            None,
        )
        labels[candidate_id] = {
            "seed": seed,
            "intent": plan["id"],
            "recipient": plan["agent"],
            "disposition": disposition,
            "escalate": not has_evidence and named_lead,
            "named_lead": named_lead,
            "evidence": _report_id(seed, source) if has_evidence else NO_REPORT,
            "local_evidence": _report_id(seed, local_source)
            if local_source is not None
            else NO_REPORT,
            "scoped_ids": [
                _report_id(seed, i) for i in sorted(scoped_report_ids & available)
            ],
        }
    return candidates, labels


def batch_fixture(batch_id):
    if type(batch_id) is str and batch_id in (LIMITED_BATCH, SCOPED_BATCH):
        candidates = {}
        labels = {}
        for seed in SEEDS:
            views, expected = _project_candidates(
                seed, limited=True, scoped=batch_id == SCOPED_BATCH
            )
            candidates.update(views)
            labels.update(expected)
        return candidates, labels
    return _project_candidates(batch_id, limited=False)


def batch_questions(candidates, batch_id):
    questions = {}
    for candidate, view in candidates.items():
        target = f"Inspect only candidate {candidate} in state.candidates."
        options = [r["id"] for r in view["reports"] if r["status"] == "active"]
        options.append(NO_REPORT)
        # Keep a reproducible order without consistently leading with a
        # particular report or with the option to abstain.
        Random(f"{batch_id}:{candidate}").shuffle(options)
        questions[f"{candidate}_escalate"] = {
            "type": "noul",
            "instructions": (
                f"{target} Should a deeper history review be requested before any warning?"
            ),
            "criteria": {
                "true": "The active reports leave the unit contract unresolved and name an upstream source worth tracing.",
                "false": "The active reports resolve the contract, or they offer no specific upstream lead.",
            },
        }
        questions[f"{candidate}_disposition"] = {
            "type": "choice",
            "instructions": f"{target} Classify the unit contract using the active reports.",
            "criteria": DISPOSITIONS.copy(),
        }
        questions[f"{candidate}_evidence"] = {
            "type": "choice",
            "instructions": (
                f"{target} Select the report ID that establishes the applicable source unit. "
                "Follow the dependency chain and select none if it cannot be completed. "
                "A forwarding report alone does not establish the unit."
            ),
            "criteria": {
                option: (
                    "No active report establishes the applicable unit."
                    if option == NO_REPORT
                    else None
                )
                for option in options
            },
        }
    return questions
