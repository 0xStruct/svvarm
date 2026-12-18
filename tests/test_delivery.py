import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest

from svvarm.memory import Memory
from svvarm.server import execute


@pytest.fixture
def routed(tmp_path):
    store = Memory(tmp_path / "test.sqlite")
    store.record("reader", "intent", "print", "Read the width", unit="mm")
    store.record(
        "writer", "discovery", "feed", "Width is in inches", "manual:15", unit="inches"
    )
    result = store.record(
        "bridge", "link", "print", "No unit conversion", upstream="feed"
    )
    assert result["routed"] == 1
    return store


def test_order_ownership_ack_and_invalidation(routed):
    store = routed
    packet = store.get_alert("reader")
    assert packet["alert"] == store.inbox("reader")[0]
    assert packet["evidence"] == [store.event(i) for i in (2, 3, 1)]
    assert packet["next_offset"] is None
    assert store.get_alert("writer")["alert"] is None
    with pytest.raises(ValueError, match="Unknown"):
        store.get_alert("writer", 1)
    first = store.changes("reader", 0)
    assert first == store.changes("reader", 0)
    assert len(store.inbox("reader")) == 1
    for _ in range(2):
        store.acknowledge("reader", 1)
    assert store.get_alert("reader")["alert"] is None
    assert store.get_alert("reader", 1)["alert"]["acknowledged"] == 1
    store.close("bridge", 3)
    assert [c["kind"] for c in store.changes("reader", 0)["changes"]] == [
        "new",
        "acknowledged",
        "invalidated",
    ]
    assert store.changes("writer", 0)["changes"] == []


def test_invalid_foreign_cursor_cannot_mutate(routed):
    cursor = routed.version("reader")
    with pytest.raises(ValueError, match="cursor"):
        execute(routed, "writer", "close_event", {"event": 2, "cursor": cursor})
    assert routed.event(2)["active"]
    for bad in (-1, True, 1.1, 2**63, 9999):
        with pytest.raises(ValueError, match="cursor"):
            routed.changes("reader", bad)


def test_citation_limits_and_close_between_pages(routed):
    first = routed.get_alert("reader", limit=1)
    assert first["alert"]["refs"] == [2]
    assert first["next_offset"] == 1
    size = len(json.dumps(first, indent=2).encode())
    assert routed.get_alert("reader", max_bytes=size) == first
    with pytest.raises(ValueError, match=str(size)):
        routed.get_alert("reader", max_bytes=size - 1)
    with pytest.raises(ValueError, match="original alert"):
        routed.get_alert("reader", offset=1)
    tail = routed.get_alert("reader", 1, offset=1)
    assert tail["alert"]["refs"] == [3, 1]
    assert tail["next_offset"] is None
    with pytest.raises(ValueError, match="offset"):
        routed.get_alert("reader", 1, offset=3)
    Memory(routed.path).close("writer", 2)
    with pytest.raises(ValueError, match="invalidated"):
        routed.get_alert("reader", 1, offset=1)


def test_snapshot_survives_concurrent_close(routed, monkeypatch):
    # Coordinate a separate writer between SELECTs, without sleeps or lock timing.
    writer = Memory(routed.path)
    connect = routed.connection
    committed = []

    def before_query(sql):
        if "FROM json_each(" in sql:
            committed.append(writer.close("bridge", 3))

    @contextmanager
    def connection():
        with connect() as db:
            db.set_trace_callback(before_query)
            yield db

    monkeypatch.setattr(routed, "connection", connection)
    result = routed.get_alert("reader", 1)
    assert committed == [{"closed": 3}]
    assert [r["active"] for r in result["evidence"]] == [1, 1, 1]
    with pytest.raises(ValueError, match="invalidated"):
        routed.get_alert("reader", 1)


def test_concurrent_writers_pagination_and_restart(tmp_path):
    store = Memory(tmp_path / "db")
    store.record("a", "intent", "cache", "Reuse existing work")
    with ThreadPoolExecutor(max_workers=6) as pool:
        writes = list(
            pool.map(
                lambda i: store.record("b", "discovery", "cache", f"Fact {i}"),
                range(25),
            )
        )
    assert all(w["routed"] == 1 for w in writes)
    first = store.changes("a", 0)
    assert first["more"] and len(first["changes"]) == 20
    store.acknowledge("a", 1)
    store.close("a", 1)
    reopened = Memory(store.path)
    assert reopened.changes("a", 0) == first
    cursor = first["cursor"]
    changes = first["changes"].copy()
    while True:
        page = reopened.changes("a", cursor)
        changes.extend(page["changes"])
        cursor = page["cursor"]
        if not page["more"]:
            break
    assert len({c["cursor"] for c in changes}) == len(changes) == 51
    assert [c["alert"] for c in changes[:25]] == list(range(1, 26))
    assert changes[25]["kind"] == "acknowledged"
    assert {c["alert"] for c in changes if c["kind"] == "invalidated"} == set(
        range(1, 26)
    )
    assert reopened.changes("a", cursor) == {
        "cursor": cursor,
        "changes": [],
        "more": False,
    }


def test_preexisting_unread_backfilled_once(tmp_path):
    path = tmp_path / "before.db"
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE alerts(id INTEGER PRIMARY KEY,recipient TEXT,
                   category TEXT,message TEXT,refs TEXT,acknowledged INTEGER,active INTEGER)""")
        db.executemany(
            "INSERT INTO alerts VALUES(?,'a','Discovery','message','[1]',?,?)",
            [(1, 0, 1), (2, 1, 1), (3, 0, 0), (4, 0, 1)],
        )
    db.close()
    for _ in range(2):
        assert [r["alert"] for r in Memory(path).changes("a", 0)["changes"]] == [1, 4]


def test_rollback_has_no_phantom_delivery(routed):
    previous = routed.version("reader")
    with pytest.raises(RuntimeError), routed.connection(True) as db:
        routed.insert(db, "writer", "discovery", "print", "More facts")
        raise RuntimeError("cancel write")
    assert routed.version("reader") == previous
    assert len(routed.inbox("reader")) == 1
