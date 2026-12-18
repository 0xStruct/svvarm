import asyncio
import hashlib
import json

import httpx
import pytest

from svvarm import outcomes
from svvarm.interventions import fresh, publish, simulate, stage
from svvarm.semantic_benchmark import BUDGET, METHODS, request, score, select
from svvarm.synthetic import SEMANTIC_SEEDS, semantic


def alert_for(label, priority="urgent"):
    return {
        "recipient": label.agent,
        "intent": label.intent,
        "citations": sorted(label.evidence),
        "action": label.action,
        "priority": priority,
        "uncertainty": "low",
    }


@pytest.mark.parametrize("seed", SEMANTIC_SEEDS)
def test_same_cutoff_and_no_labels_in_inputs(seed):
    events, expected, cutoff = semantic(seed)
    for method in METHODS:
        chosen, _ = select(events, cutoff, method)
        visible = {event.id for event in chosen}
        assert max(visible) == cutoff
        assert all(e.id in visible for e in events if e.plan)
        payload = json.dumps(request(chosen))
        assert all(label.action not in payload for label in expected)
        if method != "full":
            import tiktoken

            codec = tiktoken.get_encoding("cl100k_base")
            assert (
                len(codec.encode_ordinary(request(chosen)["messages"][1]["content"]))
                <= BUDGET
            )
    grades = score(
        [alert_for(label) for label in expected], set(range(1, cutoff + 1)), expected, 9
    )
    assert grades["precision"] == grades["recall"] == 1


def test_delayed_review_cannot_revive_closed_evidence(tmp_path):
    store = fresh(tmp_path / "swarm")
    events, expected, cutoff = semantic(203)
    stage(store, events[:cutoff])
    label = expected[0]
    alert = alert_for(label)
    all_visible = set(range(1, cutoff + 1))
    assert (
        publish(store, alert, {label.intent}, expected, "first", "saved replay")
        == "unsupported"
    )
    assert (
        publish(store, alert, all_visible, expected, "first", "saved replay")
        == "delivered"
    )
    assert (
        publish(store, alert, all_visible, expected, "second", "saved replay")
        == "duplicate"
    )
    first = store.get_alert(label.agent)["alert"]
    store.record_outcome(label.agent, first["id"], "useful")
    assert store.inbox(label.agent)[0]["acknowledged"] == 0
    store.acknowledge(label.agent, first["id"])
    cited = events[min(label.evidence) - 1]
    store.close(cited.agent, cited.id)
    assert (
        publish(
            store, alert_for(label), all_visible, expected, "late", "synthetic live"
        )
        == "stale"
    )
    assert store.inbox(label.agent) == []
    row = store.monitor()["alerts"][0]
    assert (
        row["outcome"] == "useful"
        and row["source"] == "saved replay"
        and row["delivered"]
    )
    assert row["acknowledged"] and not row["active"]


@pytest.mark.parametrize("failure", [None, "timeout", "http"])
def test_milestone_delivery_and_fallback(tmp_path, failure):
    private = fresh(tmp_path / "private")
    private.record("worker", "intent", "project", "PRIVATE-MARKER-0862")
    store = fresh(tmp_path / "synthetic")
    _, expected, _ = semantic(203)
    calls = []

    async def reviewer(body, key, timeout):
        assert key == "fixture" and timeout >= 0
        assert "PRIVATE-MARKER-0862" not in json.dumps(body)
        calls.append(hashlib.sha256(json.dumps(body).encode()).hexdigest())
        if failure == "http":
            raise httpx.ConnectError("Synthetic outage")
        if failure == "timeout":
            await asyncio.sleep(30)
        await asyncio.sleep(0)
        return {
            "alerts": [
                alert_for(e, "routine" if i == 0 else "urgent")
                for i, e in enumerate(expected)
            ]
        }, {"total_tokens": 5}

    result = asyncio.run(
        simulate(
            store,
            203,
            "bm25",
            "fixture",
            timeout=0.4 if failure == "timeout" else 5,
            reviewer=reviewer,
        )
    )
    assert len(set(calls)) == 2
    assert result["local_alerts"] == 1
    assert "PRIVATE-MARKER-0862" not in json.dumps(result)
    assert store.inbox("local-checker")[0]["category"] == "Unit mismatch"
    if failure:
        assert not result["deliveries"]
        assert {r["status"] for r in result["reviews"]} == {
            "TimeoutError" if failure == "timeout" else "ConnectError"
        }
    else:
        delivered = [r for r in result["deliveries"] if r["status"] == "delivered"]
        assert len(delivered) == 4 and "end-of-run batch" in delivered[-1]["at"]


@pytest.mark.parametrize("seed", SEMANTIC_SEEDS)
def test_formatter_fixture_and_coordinator_gate(seed):
    task, notes, positions, required = outcomes.fixture(seed)
    prior, _, new = positions
    accepted = {
        "briefing": "Apply the current contract and reuse the existing function.",
        "citations": [prior + 1, new + 1],
    }
    assert (
        outcomes.deliver_handoff(task, notes, positions, accepted)
        == accepted["briefing"]
    )
    assert (
        outcomes.deliver_handoff(
            task, notes, positions, {**accepted, "citations": [prior + 1]}
        )
        == ""
    )
    assert all(
        outcomes.checks({"use_helper": True, "missing": required}, required).values()
    )
    assert not outcomes.checks(
        {"use_helper": False, "preserve_fraction": False, "missing": required}, required
    )["precision"]


def test_saved_paired_trials_match_current_fixture():
    from svvarm.replay import RESULTS

    file = json.loads((RESULTS / "semantic-trials.json").read_text())
    assert {(row["seed"], row["method"]) for row in file["live"]} == {
        (seed, method) for seed in SEMANTIC_SEEDS for method in METHODS
    }
    for row in file["live"]:
        events, expected, cutoff = semantic(row["seed"])
        selected, _ = select(events, cutoff, row["method"])
        fingerprint = hashlib.sha256(
            json.dumps(request(selected), sort_keys=True).encode()
        ).hexdigest()
        assert row["request_sha256"] == fingerprint
        if "alerts" in row:
            grades = score(
                row["alerts"],
                {event.id for event in selected},
                expected,
                row["eligible_agents"],
            )
            assert all(row[k] == value for k, value in grades.items())

    paired = json.loads((RESULTS / "handoff-trials.json").read_text())
    assert {(row["seed"], row["mode"]) for row in paired} == {
        (seed, mode) for seed in SEMANTIC_SEEDS for mode in outcomes.MODES
    }
    for row in paired:
        assert (
            outcomes.checks(
                row["worker"].get("answer"), outcomes.fixture(row["seed"])[-1]
            )
            == row["checks"]
        )
        assert row["native_compactions"] is None
        if row["coordinator"]:
            assert (
                row["combined_tokens"]
                == row["worker"]["usage"]["total_tokens"]
                + row["coordinator"]["usage"]["total_tokens"]
            )
