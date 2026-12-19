import asyncio
import json

import pytest

from svvarm import snap, snap_calibration
from svvarm.replay import RESULTS
from svvarm.snap_calibration_fixtures import DEVELOPMENT_SEEDS, HELD_OUT_SEEDS, project


def test_development_collection_cannot_include_reserved_projects(monkeypatch):
    calls = []

    async def decide(seed, key, *, batch=False):
        assert batch and key == "fixture"
        calls.append(seed)
        return {"model": snap.MODEL}

    monkeypatch.setattr(snap_calibration, "decide_fixture", decide)
    rows = asyncio.run(snap_calibration.collect("fixture"))
    assert calls == [row["seed"] for row in rows] == list(DEVELOPMENT_SEEDS)
    assert set(calls).isdisjoint(HELD_OUT_SEEDS)
    for seed in HELD_OUT_SEEDS:
        with pytest.raises(ValueError):
            snap.batch_request(seed)


def test_development_wire_view_excludes_hidden_sources_and_metadata():
    for seed in DEVELOPMENT_SEEDS:
        views, labels, histories = project(seed)
        body = snap.batch_request(seed)
        assert body["state"] == {"candidates": views}
        assert body["store"] is False
        assert len(body["questions"]) == 30
        assert sum(row["escalate"] for row in labels.values()) == 3
        assert {row["family"] for row in labels.values()} >= {
            "retired_only",
            "recoverable_alias",
            "no_lead",
            "complete_alias_control",
        }
        for candidate, view in views.items():
            offered = body["questions"][f"{candidate}_evidence"]["criteria"]
            assert set(offered) == {"none", *labels[candidate]["active_ids"]}
            hidden = {r["id"] for r in histories[candidate]} - {
                r["id"] for r in view["reports"]
            }
            if labels[candidate]["escalate"]:
                assert labels[candidate]["full_evidence"] in hidden
                assert labels[candidate]["eligible"]
            assert not set(offered) & hidden
        assert "full_evidence" not in json.dumps(body)


def test_application_ranks_candidates_and_caps_the_cohort_without_truth_fields():
    policy = {
        "budgets": {"escalation_percent": 25},
        "escalation": {"signal": "yes_no", "threshold_percent": 95},
        "shadow_warning": {"threshold_percent": 95},
    }
    template = {
        "yes_no": 0.99,
        "conflicting": 0.99,
        "eligible": True,
        "scoped_source_selected": True,
    }
    rows = {
        "d": {**template, "eligible": False},
        "c": template,
        "b": {**template, "scoped_source_selected": False},
        "a": {**template, "yes_no": 0.95},
        "e": {**template, "yes_no": 0.94},
        "f": {**template, "yes_no": 0.1},
        "g": {**template, "yes_no": 0.1},
        "h": {**template, "yes_no": 0.1},
    }
    assert snap_calibration.apply_policy(policy, rows) == {
        "escalate": ["b", "c"],
        "budget_deferred": ["a"],
        "shadow_warnings": ["a", "c", "d", "e", "f", "g", "h"],
    }
    assert not snap_calibration.apply_policy(policy, {"c": template})["escalate"]


def test_saved_threshold_policy_is_reproducible_and_budgeted():
    rows = json.loads((RESULTS / "snap-calibration-development.json").read_text())
    policy = json.loads((RESULTS / "snap-frozen-policy.json").read_text())
    assert snap_calibration.freeze(rows) == policy
    assert set(policy["reserved_held_out_seeds"]).isdisjoint(
        policy["development_seeds"]
    )
    assert policy["development_sha256"] == snap_calibration.digest(rows)
    for seed in HELD_OUT_SEEDS:
        assert policy["held_out_fixture_sha256"][str(seed)] == snap_calibration.digest(
            project(seed)
        )

    development = snap_calibration.observations(rows)
    actual = snap_calibration.apply_policy(policy, development)
    limits = policy["budgets"]
    assert len(actual["escalate"]) == policy["escalation"]["selected"]
    assert len(actual["escalate"]) <= limits["development_escalation_limit"]
    assert len(actual["budget_deferred"]) == policy["escalation"]["budget_deferred"]
    assert (
        sum(not development[k]["warning_supported"] for k in actual["shadow_warnings"])
        <= (limits["development_false_shadow_warning_limit"])
    )

    with pytest.raises(ValueError, match="development batches only"):
        snap_calibration.freeze(rows[:-1])
    with pytest.raises(ValueError, match="development batches only"):
        snap_calibration.freeze([*rows[:-1], {**rows[-1], "seed": HELD_OUT_SEEDS[0]}])
    with pytest.raises(ValueError, match="hash mismatch"):
        snap_calibration.freeze([{**rows[0], "request_sha256": "bad"}, *rows[1:]])


def test_existing_policy_is_preserved(tmp_path):
    path = tmp_path / "policy.json"
    path.write_text("locked")
    with pytest.raises(SystemExit):
        snap_calibration.main(
            ["freeze", "--development", str(path), "--output", str(path)]
        )
    assert path.read_text() == "locked"
