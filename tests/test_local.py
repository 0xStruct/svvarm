import json
import tomllib
from concurrent.futures import ThreadPoolExecutor

import pytest

from svvarm.connect import init
from svvarm.memory import Memory


@pytest.fixture
def mem(tmp_path):
    return Memory(tmp_path / "p.sqlite")


def test_prior_discovery_and_closure(mem):
    fact = mem.record("alice", "discovery", "book", "Shared renderer", "file:3")
    mem.record("bob", "intent", "BOOK", "Build renderer")
    alert = mem.inbox("bob")[0]
    assert alert["refs"] == [fact["event"], 2]
    assert mem.inbox("alice") == []
    mem.close("alice", 1)
    assert not mem.inbox("bob")
    assert not mem.search("file:3")
    assert mem.search("file:3", include_closed=True)[0]["active"] == 0
    assert mem.event(2)["body"] == "Build renderer"


def test_two_way_overlap(mem):
    mem.record("one", "intent", "work", "Testing")
    mem.record("two", "intent", "work", "Implement")
    assert mem.inbox("two")[0]["category"] == "Overlap"
    assert mem.inbox("one")[0]["refs"] == [1, 2]
    mem.close("two", 2)
    assert not mem.inbox()


def test_cycles_and_alternate_path(mem):
    mem.record("a", "discovery", "up", "Source")
    mem.record("b", "link", "mid", "Through", upstream="up")
    mem.record("b", "link", "down", "Through", upstream="mid")
    mem.record("b", "link", "down", "Direct", upstream="up")
    mem.record("b", "link", "up", "Cycle", upstream="down")
    mem.record("c", "intent", "down", "Read")
    assert [a["refs"] for a in mem.inbox("c")] == [[1, 4, 6]]
    mem.close("b", 4)
    assert [a["refs"] for a in mem.inbox("c")] == [[1, 2, 3, 6]]


def test_matching_units_and_unrelated_topics(mem):
    mem.record("a", "intent", "print", "Read", unit="mm")
    mem.record("b", "discovery", "print", "Supply", unit="mm")
    mem.record("c", "discovery", "page", "Supply", unit="m")
    assert mem.inbox() == []


def test_concurrent_retry(mem):
    mem.record("a", "intent", "a", "Plan")
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(
            pool.map(lambda _: mem.record("b", "discovery", "a", "Found"), range(20))
        )
    assert sum(r["routed"] for r in results) == 1
    assert len(mem.search()) == 2
    assert len(mem.inbox("a")) == 1


def test_separate_files(mem, tmp_path):
    mem.record("a", "intent", "a", "test")
    assert not Memory(tmp_path / "other.sqlite").search()


def test_init(tmp_path):
    init(tmp_path)
    c = tomllib.loads((tmp_path / ".codex/config.toml").read_text())["mcp_servers"][
        "svvarm"
    ]
    a = json.loads((tmp_path / ".mcp.json").read_text())["mcpServers"]["svvarm"]
    assert c["args"][-1] == a["args"][-1]
    assert c["args"][-3] != a["args"][-3]
    antigravity = json.loads((tmp_path / ".agents/mcp_config.json").read_text())[
        "mcpServers"
    ]["svvarm"]
    assert antigravity["args"][-1] == c["args"][-1]
    assert antigravity["args"][-3] == "antigravity"
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    init(tmp_path)
    assert before == {path: path.read_bytes() for path in before}
