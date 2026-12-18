"""Compare MCP result payloads on the saved synthetic replay without inference."""

import json
import math
import tempfile
from collections import defaultdict
from pathlib import Path
from statistics import median

from .memory import Memory
from .replay import replay, reports
from .server import TOOLS, execute
from .tokenizer import offline_tokenizer


def measure():
    codec = offline_tokenizer()
    samples = defaultdict(list)
    calls = {}

    def tokens(value):
        return len(codec.encode_ordinary(json.dumps(value, indent=2)))

    def capture(name, *responses):
        samples[name].append(sum(map(tokens, responses)))
        calls[name] = len(responses)

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "synthetic.sqlite"
        run = replay(path, savant=True)
        expected = reports()[-1]["alerts"]
        if (
            run["grade"]["tp"] != 12
            or run["grade"]["fp"]
            or len({a["agent"] for a in expected}) != 12
        ):
            raise ValueError("Expected 12 distinct, correctly routed seed-37 alerts")
        store = Memory(path)
        for route in expected:
            agent = route["agent"]
            inbox = execute(store, agent, "check_inbox", {})
            (alert,) = inbox["inbox"]
            refs = [route[k] for k in ("source", "relay", "plan")]
            reads = [execute(store, agent, "get_event", {"event": i}) for i in refs]
            bundle = execute(store, agent, "get_alert", {})
            if (
                alert["refs"] != refs
                or bundle["alert"] != alert
                or bundle["next_offset"] is not None
                or bundle["evidence"] != [r["record"] for r in reads]
            ):
                raise ValueError(f"Incomplete evidence for {agent}")
            capture("inbox", inbox)
            capture("three_event_reads", *reads)
            capture("legacy_review", inbox, *reads)
            capture("bundled_review", bundle)
            capture("default_briefing", execute(store, agent, "get_briefing", {}))
            changes = execute(store, agent, "check_inbox", {"cursor": 0})
            capture("initial_changes", changes)
            (notice,) = changes["changes"]
            by_id = execute(store, agent, "get_alert", {"alert": notice["alert"]})
            if notice["kind"] != "new" or by_id != bundle:
                raise ValueError(f"Incremental delivery mismatch for {agent}")
            capture("changes_then_bundle", changes, by_id)
            repeated = [execute(store, agent, "check_inbox", {}) for _ in range(3)]
            incremental = [
                execute(store, agent, "check_inbox", {"cursor": changes["cursor"]})
                for _ in range(3)
            ]
            if any(r["changes"] or "inbox" in r for r in incremental):
                raise ValueError("Repeated incremental read delivered unchanged alerts")
            capture("three_unchanged_polls", *repeated)
            capture("three_unchanged_incremental_polls", *incremental)

    metrics = {
        name: {
            "calls": calls[name],
            "median": median(values),
            "p95": sorted(values)[math.ceil(0.95 * len(values)) - 1],
        }
        for name, values in samples.items()
    }
    return {
        "seed": 37,
        "recipients": len(expected),
        "complete_routes": run["grade"]["tp"],
        "tokenizer": codec.name,
        "serialization": "json.dumps(result, indent=2), one copy per call",
        "p95_method": "nearest rank",
        "host_reported_tokens": None,
        "estimated_result_tokens": metrics,
        "estimated_tool_schema_tokens": tokens(
            [t.model_dump(mode="json", exclude_none=True) for t in TOOLS]
        ),
        "median_reduction_percent": round(
            100
            * (
                1
                - metrics["bundled_review"]["median"]
                / metrics["legacy_review"]["median"]
            ),
            2,
        ),
    }
