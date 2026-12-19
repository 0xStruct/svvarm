import asyncio
import json

import httpx
import pytest

from svvarm import cli, escalation_benchmark
from svvarm.escalation_fixture import SEEDS, generate
from svvarm.memory import Memory
from svvarm.review import evaluate, review_intent


def test_follow_up_recovers_hidden_link_and_respects_revisions(tmp_path):
    store = Memory(tmp_path / "local.sqlite")
    older = store.record("source", "discovery", "source", "Old unit", unit="inches")[
        "event"
    ]
    newer = store.record(
        "source", "discovery", "source", "Current unit", unit="mm", supersedes=older
    )["event"]
    middle = store.record("relay", "link", "bridge", "Carry source", upstream="source")[
        "event"
    ]
    tail = store.record(
        "relay",
        "link",
        "current",
        "Current trim values come from bridge",
        upstream="bridge",
    )["event"]
    for i in range(30):
        store.record(
            "observer", "discovery", "current", f"Current trim values layout check {i}"
        )
    intent = store.record(
        "worker",
        "intent",
        "current",
        "Use current trim values in inches",
        unit="inches",
    )["event"]
    after = review_intent(store, "worker", intent)
    assert after["bm25"]["status"] != "conflict"
    assert after["follow_up"]["status"] == "conflict"
    assert after["follow_up"]["citations"] == [newer, middle, tail]
    assert not after["needs_deeper_review"]
    with pytest.raises(ValueError, match="No active intent"):
        review_intent(store, "other", intent)

    store.close("source", newer)
    missing = review_intent(store, "worker", intent)
    assert missing["follow_up"] == {
        "status": "missing source",
        "topic": "source",
        "citations": [middle, tail],
    }
    assert missing["needs_deeper_review"]
    assert missing["disposition"] == "local review required"

    store.record("relay", "link", "source", "Refer to current", upstream="current")
    cycle = review_intent(store, "worker", intent)
    assert cycle["follow_up"]["status"] == "cycle"
    assert not cycle["needs_deeper_review"]


def test_scoped_contract_conflict_and_ambiguous_sources():
    plan = {
        "id": 5,
        "agent": "worker",
        "unit": "mm",
        "topic": "trim",
        "scope": "production",
        "body": "Use mm for trim",
    }
    source = {
        "active": True,
        "kind": "discovery",
        "topic": "trim",
        "scope": "rehearsal",
        "id": 1,
        "unit": "inches",
        "body": "trim inches",
    }
    assert evaluate(plan, [source])["follow_up"]["status"] == "no signal"
    global_source = {**source, "id": 2, "scope": ""}
    production_source = {**source, "id": 3, "scope": "production", "unit": "mm"}
    review = evaluate(plan, [source, global_source, production_source])
    assert review["follow_up"]["status"] == "ambiguous"
    assert review["follow_up"]["citations"] == [2, 3]
    assert not review["needs_deeper_review"]


def test_private_cli_and_outbound_request_are_isolated(tmp_path, monkeypatch, capsys):
    marker = "PRIVATE-SESSION-MARKER-70081"
    store = Memory(tmp_path / "private.sqlite")
    store.record("user", "history", "private", marker)
    store.record("relay", "link", "trim", marker, upstream="untyped")
    plan = store.record("worker", "intent", "trim", marker, unit="mm")["event"]
    calls = []
    original = httpx.AsyncClient

    def transport(request):
        payload = request.content.decode()
        calls.append(json.loads(payload))
        assert request.url == httpx.URL("https://api.subq.ai/v1/chat/completions")
        assert marker not in payload and str(store.path) not in payload
        assert "supplier reported new units after the review deadline" not in payload
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"alerts":[]}'}}],
                "usage": {"total_tokens": 1},
            },
        )

    monkeypatch.setenv("SUBQ_API_KEY", "fixture")
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(transport), **kwargs),
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "svvarm",
            "review-intent",
            "--db",
            str(store.path),
            "--agent",
            "worker",
            "--intent",
            str(plan),
        ],
    )
    cli.main()
    local_output = capsys.readouterr().out
    assert json.loads(local_output)["disposition"] == "local review required"
    assert not calls
    # Try to add the real database to the benchmark CLI. Only fixed seeds are accepted.
    with pytest.raises(SystemExit) as exc:
        escalation_benchmark.main(["--live", "--db", str(store.path)])
    assert exc.value.code == 2 and not calls
    capsys.readouterr()

    result = asyncio.run(escalation_benchmark.trial(2411, "fixture"))
    assert len(calls) == 2
    exported = json.dumps(result)
    assert marker not in exported and marker not in local_output
    assert store.event(plan)["body"] == marker


def test_structural_validation_and_provider_failure():
    reports, plans, expected, future = generate(2411)
    source = next(label for label in expected if label.family == "archive")
    alert = {
        "recipient": source.agent,
        "intent": source.intent,
        "citations": sorted(source.evidence),
        "action": source.action,
        "uncertainty": "low",
        "priority": "routine",
    }
    active = {row["id"] for row in reports if row["active"]}
    retired = next(row["id"] for row in reports if not row["active"])
    bad = [
        {**alert, "recipient": "wrong-worker"},
        {**alert, "citations": [retired]},
        {**alert, "citations": [future["id"]]},
        {**alert, "uncertainty": "high"},
        alert,
    ]
    allowed, rejected = escalation_benchmark.admissible([alert, *bad], plans, active)
    assert allowed == [alert]
    assert [row["reason"] for row in rejected] == [
        "wrong plan or recipient",
        "invalid citations",
        "invalid citations",
        "unfit action",
        "duplicate",
    ]

    async def unavailable(body, key, timeout):
        raise httpx.ConnectError("synthetic failure details")

    result = asyncio.run(
        escalation_benchmark.trial(2411, "fixture", reviewer=unavailable)
    )
    selective = result["arms"]["selective"]
    assert selective["hosted"]["error"] == "ConnectError"
    assert (
        selective["admitted_grade"]["supported"]
        == result["arms"]["follow_up"]["supported"]
    )
    assert "synthetic failure details" not in json.dumps(result)


def test_saved_escalation_trials_match_fixture_requests():
    from svvarm.replay import RESULTS

    saved = json.loads((RESULTS / "escalation-trials.json").read_text())
    assert [row["seed"] for row in saved] == list(SEEDS)
    for row in saved:
        seed = row["seed"]
        regenerated = asyncio.run(escalation_benchmark.trial(seed))
        reports, plans, expected, _ = generate(seed)
        active = {record["id"] for record in reports if record["active"]}
        assert row["reviews"] == regenerated["reviews"]
        for mode in ("selective", "full"):
            arm = row["arms"][mode]
            assert arm["hosted"]["status"] in ("reviewed", "no trigger")
            offline = regenerated["arms"][mode]["hosted"]
            for field in ("request_sha256", "estimated_request_tokens", "target_plans"):
                assert arm["hosted"].get(field) == offline.get(field)
            _, targets, report_ids = escalation_benchmark.hosted_input(seed, mode)
            confirmed, _ = escalation_benchmark.admissible(
                arm["hosted"].get("alerts", []), targets, report_ids
            )
            baseline = row["arms"]["follow_up"]["alerts"] if mode == "selective" else []
            assert arm["admitted_grade"] == escalation_benchmark.grades(
                baseline + confirmed, plans, active, expected
            )
