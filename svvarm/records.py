"""Validation and representation of optional, project-local event fields."""

import json
import re

MEMORY_KINDS = {
    "decision": "Decision",
    "constraint": "Constraint",
    "failed_approach": "Failed approach",
    "verified_fix": "Verified fix",
}


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,95}", value
    ):
        raise ValueError(
            "Use 1–96 characters starting with a letter or digit, then letters, digits or ._:/-"
        )
    return value


def text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"Expected nonblank text up to {limit} characters")
    return value.strip()


def details_for(kind, evidence, fields):
    """Canonical ordering gives retry-safe identity for sets and assumption maps."""
    allowed = set()
    if kind == "intent":
        allowed.update(
            (
                "objective",
                "resources",
                "assumptions",
                "dependencies",
                "completion_checks",
                "scope",
            )
        )
    if kind in MEMORY_KINDS:
        text(evidence, 500)
        allowed.update(("scope", "assumptions", "reason"))
        if kind == "failed_approach" and "reason" not in fields:
            raise ValueError("A failed approach must explain why it failed")
    if fields.keys() - allowed:
        raise ValueError("Unexpected fields for this event kind")
    values = {}
    for key, value in fields.items():
        if key == "scope":
            values[key] = identifier(value).lower()
        elif key in ("objective", "reason"):
            values[key] = text(value, 500)
        elif key == "assumptions":
            if not isinstance(value, dict) or len(value) > 12:
                raise ValueError("Use up to 12 named assumptions")
            if value:
                values[key] = {identifier(k): text(v, 160) for k, v in value.items()}
        else:
            if not isinstance(value, list) or len(value) > 12:
                raise ValueError(f"Use a list of up to 12 {key}")
            if value:
                items = [
                    identifier(v).lower() if key == "dependencies" else text(v, 240)
                    for v in value
                ]
                values[key] = (
                    list(dict.fromkeys(items))
                    if key == "completion_checks"
                    else sorted(set(items))
                )
    encoded = json.dumps(
        values, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    if len(encoded.encode()) > 8192:
        raise ValueError("Structured event details exceed 8192 UTF-8 bytes")
    return encoded


def unpack(row):
    """Expose only supplied metadata so legacy events retain their wire format."""
    data = dict(row)
    data.update(json.loads(data.pop("details")))
    for key in ("supersedes", "superseded_by"):
        if data.get(key) is None:
            data.pop(key, None)
    return data


def overlap(left, right):
    """Exact resource intersections take precedence over the coarse topic fallback."""
    if left.get("scope") and right.get("scope") and left["scope"] != right["scope"]:
        return None
    if left.get("resources") and right.get("resources"):
        shared = sorted(set(left["resources"]).intersection(right["resources"]))
        return ", ".join(shared) if shared else None
    return left["topic"] if left["topic"] == right["topic"] else None


def advice(fact, plan):
    """A known contradiction rules a conditional claim out. Missing context calls for a check."""
    if fact.get("scope") and fact["scope"] != plan.get("scope"):
        return None
    assumptions = plan.get("assumptions", {})
    requires = fact.get("assumptions", {})
    if any(assumptions[k] != v for k, v in requires.items() if k in assumptions):
        return None
    note = f"{fact['agent']} on {fact['topic']} · {fact['body'][:220]}"
    if fact.get("reason"):
        note += f" Reason: {fact['reason'][:220]}"
    if requires.keys() - assumptions.keys():
        note = "Check assumptions before applying. " + note
    return note
