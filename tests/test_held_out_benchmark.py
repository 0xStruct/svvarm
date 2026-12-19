import asyncio
import json

import httpx
import pytest

from svvarm import held_out_benchmark as held
from svvarm.memory import Memory
from svvarm.snap import held_out_request
from svvarm.snap_calibration import digest
from svvarm.snap_calibration_fixtures import DEVELOPMENT_SEEDS, HELD_OUT_SEEDS, project


def test_frozen_policy_and_shuffled_wire_options():
    policy = held.frozen_policy()
    assert policy["escalation"]["threshold_percent"] == 95
    assert policy["budgets"]["escalation_percent"] == 25
    assert set(policy["reserved_held_out_seeds"]).isdisjoint(DEVELOPMENT_SEEDS)
    for seed in HELD_OUT_SEEDS:
        assert digest(project(seed)) == policy["held_out_fixture_sha256"][str(seed)]
        original, shuffled = (
            held_out_request(seed),
            held_out_request(seed, shuffled=True),
        )
        assert original == shuffled
        assert held._wire_digest(original) != held._wire_digest(shuffled)
        for name, question in original["questions"].items():
            if question["type"] == "choice":
                assert list(question["criteria"]) == list(
                    reversed(shuffled["questions"][name]["criteria"])
                )


def test_saved_live_results_replay_with_the_frozen_policy():
    saved = json.loads((held.RESULTS / "snap-held-out-trials.json").read_text())
    policy = held.frozen_policy()
    assert saved["policy_sha256"] == digest(policy)
    assert saved["seeds"] == list(HELD_OUT_SEEDS)

    def replay(arm):
        snap_rows = {row["seed"]: row for row in arm["snap_calls"]}
        savant_rows = {row["seed"]: row for row in arm["savant_calls"]}

        async def snap_review(seed, key, *, shuffled):
            assert shuffled == arm["shuffled"]
            row = snap_rows.pop(seed)
            assert row["status"] == "reviewed"
            body = held_out_request(seed, shuffled=shuffled)
            assert row["ordered_request_sha256"] == held._wire_digest(body)
            return row

        async def savant_review(seed, targets, key):
            row = savant_rows.pop(seed)
            assert row["status"] == "reviewed" and row["targets"] == targets
            assert row["request_sha256"] == digest(held.savant_request(seed, targets))
            assert held._admit(seed, targets, row["proposals"]) == (
                row["decisions"],
                row["rejected"],
            )
            return row

        result = asyncio.run(
            held.run_arm(
                arm["arm"],
                None,
                policy,
                shuffled=arm["shuffled"],
                snap_review=snap_review,
                savant_review=savant_review,
            )
        )
        assert not snap_rows and not savant_rows
        assert result.keys() == arm.keys()
        for field, value in result.items():
            if field != "elapsed_seconds":
                assert value == arm[field], field
        return result

    rows = [replay(arm) for arm in saved["arms"]]
    assert [row["arm"] for row in rows] == [*held.ARMS, "snap_gated"]
    assert [len(row["selected_candidates"]) for row in rows] == [0, 20, 20, 80, 20]
    assert (
        held.compare_option_order(rows[2], rows[-1], policy)
        == saved["shuffle_comparison"]
    )


def test_admission_rejects_wrong_owner_cross_scope_and_duplicate():
    seed = HELD_OUT_SEEDS[0]
    _, labels, histories = project(seed)
    key = next(
        key for key, label in labels.items() if label["family"] == "direct_conflict"
    )
    other = next(key2 for key2 in histories if key2 != key)
    source = held._event_number(labels[key]["evidence"])
    outside = held._event_number(histories[other][0]["id"])
    proposal = {
        "intent": held._event_number(key),
        "recipient": held._owner(key),
        "disposition": "conflicting",
        "citations": [source],
    }
    assert held._admit(seed, [key], [proposal])[1] == 0
    for bad in [
        [{**proposal, "recipient": "other"}],
        [{**proposal, "citations": [outside]}],
        [proposal, proposal],
        [{**proposal, "citations": [source, source]}],
    ]:
        decisions, rejected = held._admit(seed, [key], bad)
        assert not decisions and rejected == len(bad)


def _mock_snap_response(body):
    answers = {}
    for name, question in body["questions"].items():
        if question["type"] == "noul":
            answers[name] = {"type": "noul", "noul": 0.99}
        else:
            choices = question["criteria"]
            selected = next(iter(choices))
            answers[name] = {
                "type": "choice",
                "choice": selected,
                "confidence": 1,
                "probabilities": {
                    choice: int(choice == selected) for choice in choices
                },
            }
    return httpx.Response(
        200,
        json={
            "model": "subq-snap-1.3",
            "answers": answers,
            "usage": {"input_tokens": 1, "output_tokens": 0},
        },
    )


@pytest.mark.parametrize("outage", ["snap-429", "savant-503", "savant-timeout"])
def test_provider_failures_preserve_local_only_results_and_privacy(
    tmp_path, monkeypatch, outage
):
    marker = "PRIVATE_SESSION_CANARY_84"
    db = tmp_path / ".svvarm" / "memory.sqlite"
    store = Memory(db)
    event = store.record("worker", "intent", "private", marker, unit="mm")["event"]
    transcript = tmp_path / "session.jsonl"
    transcript.write_text(marker)
    monkeypatch.chdir(tmp_path)
    calls = []
    original = httpx.AsyncClient

    def transport(request):
        body = json.loads(request.content)
        assert all(
            value not in request.content.decode()
            for value in (marker, str(db), str(transcript))
        )
        assert request.url.host == "api.subq.ai"
        calls.append(request.url.path)
        if request.url.path == "/v1/systemone":
            assert body["store"] is False
            assert set(body["state"]) == {"candidates"}
            if outage == "snap-429":
                return httpx.Response(429, headers={"Retry-After": "120"}, text=marker)
            return _mock_snap_response(body)
        assert request.url.path == "/v1/chat/completions"
        if outage == "savant-timeout":
            raise httpx.ReadTimeout(marker, request=request)
        return httpx.Response(503, text=marker)

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(transport), **kwargs),
    )
    policy = held.frozen_policy()
    baseline = asyncio.run(held.run_arm("local_only", "fixture", policy))
    arms = {
        "snap-429": ["snap_gated"],
        "savant-503": ["rule_gated", "always_full"],
        "savant-timeout": ["snap_gated"],
    }[outage]
    for arm in arms:
        failed = asyncio.run(held.run_arm(arm, "fixture", policy))
        assert failed["metrics"] == baseline["metrics"]
        assert marker not in json.dumps(failed)
        if outage == "snap-429":
            assert len(failed["snap_calls"]) == 8
            assert {row["error"] for row in failed["snap_calls"]} == {"rate_limited"}
            assert not failed["savant_calls"]
        else:
            assert failed["savant_calls"]
            assert {row["error"] for row in failed["savant_calls"]} == {
                "ReadTimeout" if outage == "savant-timeout" else "HTTP 503"
            }
    if outage == "snap-429":
        assert calls == ["/v1/systemone"] * 8
    assert store.event(event)["body"] == marker and transcript.read_text() == marker


def test_savant_rejects_private_or_cross_project_targets_before_transport(monkeypatch):
    def forbidden(**kwargs):
        pytest.fail("unexpected transport")

    monkeypatch.setattr(httpx, "AsyncClient", forbidden)
    seed, other = HELD_OUT_SEEDS[:2]
    different_candidate = next(iter(project(other)[0]))
    for key, targets in (
        (DEVELOPMENT_SEEDS[0], [different_candidate]),
        (seed, [different_candidate]),
        (seed, ["private session path"]),
        (seed, []),
    ):
        with pytest.raises(ValueError):
            asyncio.run(held.review_held_out(key, targets, "fixture"))
