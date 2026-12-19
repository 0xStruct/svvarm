import asyncio
import hashlib
import json
from itertools import pairwise

import httpx
import pytest

from svvarm import outcomes, semantic_benchmark
from svvarm.delayed_fixture import DELAYED_METHODS, DELAYED_SEEDS, delayed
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


@pytest.mark.parametrize("seed", DELAYED_SEEDS)
def test_delayed_evidence_requires_four_reports_at_the_shared_cutoff(seed):
    events, expected, cutoff = delayed(seed)
    plans = [event for event in events if event.plan]
    assert len(expected) == 4 and len(plans) == 9
    for label in expected:
        ids = sorted(label.evidence)
        assert len(ids) == 4 and ids[-1] < label.intent <= cutoff
        assert all(right - left > 100 for left, right in pairwise(ids))

    for method in DELAYED_METHODS:
        selected, _ = select(events, cutoff, method)
        assert [event for event in selected if event.plan] == plans
        assert selected[-1].id == cutoff
        visible = {event.id for event in selected}
        payload = request(
            selected, semantic_benchmark.DELAYED_PROMPT, restrict_plan_ids=True
        )
        schema = payload["response_format"]["json_schema"]["schema"]
        fields = schema["properties"]["alerts"]["items"]["properties"]
        assert fields["intent"]["enum"] == [event.id for event in plans]
        assert all(
            label.action not in payload["messages"][1]["content"] for label in expected
        )
        for label in expected:
            complete = alert_for(label)
            partial = {**complete, "citations": complete["citations"][1:]}
            result = score([complete, partial], visible, expected, len(plans))
            assert result["grades"][0]["supported"] == (label.evidence <= visible)
            assert not result["grades"][1]["supported"]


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


def test_saved_delayed_trials_match_live_inputs_and_scores():
    from svvarm.replay import RESULTS

    artifact = json.loads((RESULTS / "delayed-evidence-trials.json").read_text())
    for mode in ("open", "enum"):
        rows = artifact[mode]
        assert len(rows) == len(DELAYED_SEEDS) * len(DELAYED_METHODS)
        assert {(row["seed"], row["method"]) for row in rows} == {
            (seed, method) for seed in DELAYED_SEEDS for method in DELAYED_METHODS
        }
        for row in rows:
            seed, method = row["seed"], row["method"]
            offline = asyncio.run(
                semantic_benchmark.trial(
                    seed, method, suite="delayed", open_plan_ids=mode == "open"
                )
            )
            assert all(row[key] == value for key, value in offline.items())
            events, expected, cutoff = delayed(seed)
            selected, _ = select(events, cutoff, method)
            grades = score(
                row["alerts"],
                {e.id for e in selected},
                expected,
                row["eligible_agents"],
            )
            assert all(row[key] == value for key, value in grades.items())
