import json

import pytest

from svvarm import recovery
from svvarm.memory import Memory


def test_rank_budget_deduplicate_and_recover(tmp_path):
    store = Memory(tmp_path / "recovery.db")
    store.record(
        "a",
        "intent",
        "preview",
        "Update layout",
        dependencies=["width"],
        resources=["layout.py"],
    )
    store.record("b", "intent", "test", "Exercise renderer", resources=["layout.py"])
    store.record(
        "b", "constraint", "width", "Retain fractional widths", evidence="spec:1"
    )
    store.record(
        "b", "constraint", "width", "Retain fractional widths", evidence="spec:2"
    )
    store.record(
        "b",
        "failed_approach",
        "width",
        "Round early",
        reason="Lost widths",
        evidence="tests:7",
    )
    store.record("b", "discovery", "archive", "Unrelated report")
    brief = recovery.focus(store, "a")
    assert brief["items"][0]["kind"] == "intent"
    assert [i["event"] for i in brief["items"]] == [2, 4, 5]
    assert "overlap" in brief["items"][0]["why"].lower()
    assert brief["estimated_size"] <= brief["budget"]
    small = recovery.focus(store, "a", budget=192)
    assert small["omitted"] and small["estimated_size"] <= 192
    cursor = store.version("a")
    saved = recovery.save(
        store,
        "a",
        "Retain precision",
        [4],
        ["Compare widths", "Run tests"],
        [5],
        cursor=cursor,
    )
    store.record(
        "b", "decision", "width", "Keep full precision", evidence="spec:3", supersedes=4
    )
    store.record(
        "a",
        "intent",
        "preview",
        "Update layout",
        dependencies=["width"],
        resources=["layout.py"],
        completion_checks=["Check both profiles"],
        supersedes=1,
    )
    resumed = recovery.resume(Memory(store.path), "a", saved["checkpoint"])
    assert resumed["intent"] == 8 and resumed["cursor"] == cursor
    assert resumed["open_obligations"] == ["Compare widths", "Run tests"]
    assert resumed["retired_evidence"] == [{"event": 4, "superseded_by": 7}]
    assert resumed["changes_since_checkpoint"]["items"][0]["event"] == 7
    assert resumed["current_completion_checks"] == ["Check both profiles"]
    with pytest.raises(ValueError, match="No checkpoint"):
        recovery.resume(store, "b", saved["checkpoint"])
    store.close("a", 8)
    assert recovery.resume(store, "a")["intent"] is None


def test_offline_estimate_without_vocabulary(tmp_path, monkeypatch):
    def missing():
        raise SystemExit("not cached")

    monkeypatch.setattr(recovery, "offline_tokenizer", missing)
    store = Memory(tmp_path / "test.db")
    store.record("a", "intent", "a", "Publish")
    store.record("b", "discovery", "a", "école")
    result = recovery.focus(store, "a", budget=350)
    assert result["estimator"] == "UTF-8 bytes" and result["estimated_size"] <= 350
    assert len(json.dumps(result, indent=2).encode()) <= 350
