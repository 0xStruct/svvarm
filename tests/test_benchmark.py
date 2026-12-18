import hashlib
import json

import httpx
import pytest

from svvarm import benchmark as bench
from svvarm.memory import Memory
from svvarm.replay import replay, reports, verified
from svvarm.synthetic import generate, views


def test_saved_results():
    rows, truth = generate()
    results = {r["method"]: r for r in reports()}
    for name, text, visible, tokens in views(rows):
        r = results[name]
        assert r["estimated_tokens"] == tokens
        assert (
            r["sha256"]
            == hashlib.sha256(
                json.dumps(bench.payload(text), sort_keys=True).encode()
            ).hexdigest()
        )
        assert r["grade"] == bench.grade(r["alerts"], visible, truth)
        if name == "trace":
            assert len(visible) == 72
        if name != "full":
            assert tokens <= 32768
    assert all(verified(rows, a) for a in results["full"]["alerts"])
    assert not verified(rows, results["recent"]["alerts"][0])


@pytest.mark.parametrize("savant", [True, False])
def test_replay(tmp_path, savant):
    path = tmp_path / "test.db"
    report = replay(path, savant)
    assert (report["agents"], report["events"], report["intents"]) == (100, 6000, 24)
    assert (report["grade"]["tp"], report["grade"]["fp"]) == (12, 0)
    with pytest.raises(SystemExit):
        replay(path, savant)


def test_private_marker_stays_local(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SUBQ_API_KEY", "test-token")
    Memory(".svvarm/memory.sqlite").record(
        "a", "intent", "x", "private-must-stay-local"
    )
    calls = []

    def fake(self, url, *, json, headers):
        assert url == bench.ENDPOINT
        calls.append(json)
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": '{"alerts":[]}'}}]},
        )

    monkeypatch.setattr(httpx.Client, "post", fake)
    parsed = bench.run(live=True, size=300)
    assert len(calls) == 4 and all(r["grade"]["tp"] == 0 for r in parsed)
    for forbidden in ("private-must-stay-local", "test-token", "memory.sqlite"):
        assert forbidden not in json.dumps([calls, parsed])


def test_invalid_presets():
    with pytest.raises(ValueError):
        generate("my history")
    with pytest.raises(ValueError):
        generate(size=6001)


def test_invalid_model_call(monkeypatch):
    monkeypatch.setenv("SUBQ_API_KEY", "test-token")

    def fail(self, url, **kwargs):
        return httpx.Response(429, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.Client, "post", fail)
    r = bench.run(live=True, size=300, methods=["recent"])[0]
    assert "grade" not in r and r["error"] == "HTTP 429"
