import json
import socket
import sys

import pytest

from svvarm.cli import main
from svvarm.measure import measure
from svvarm.memory import Memory
from svvarm.replay import RESULTS


def test_reproducible_offline_measurement(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    Memory(".svvarm/memory.sqlite").record("alice", "intent", "work", "private project")

    def deny_network(*args, **kwargs):
        pytest.fail("Measurement must stay offline")

    monkeypatch.setattr(socket.socket, "connect", deny_network)
    monkeypatch.setattr(sys, "argv", ["svvarm", "measure"])
    main()
    report = json.loads(capsys.readouterr().out)
    assert report == json.loads((RESULTS / "context-6000-37.json").read_text())
    assert report["recipients"] == report["complete_routes"] == 12
    assert report["host_reported_tokens"] is None
    assert report["median_reduction_percent"] >= 30
    metrics = report["estimated_result_tokens"]
    assert metrics["legacy_review"]["calls"] == 4
    assert metrics["bundled_review"]["calls"] == 1
    assert (
        metrics["changes_then_bundle"]["median"]
        <= 0.7 * metrics["legacy_review"]["median"]
    )
    assert (
        metrics["three_unchanged_incremental_polls"]["p95"]
        < metrics["three_unchanged_polls"]["p95"]
    )


def test_missing_tokenizer_is_offline(tmp_path, monkeypatch):
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", str(tmp_path))
    with pytest.raises(SystemExit, match="not cached"):
        measure()
    assert not list(tmp_path.iterdir())
