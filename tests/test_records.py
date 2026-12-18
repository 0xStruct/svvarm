from concurrent.futures import ThreadPoolExecutor

import pytest

from svvarm.memory import Memory


@pytest.fixture
def mem(tmp_path):
    return Memory(tmp_path / "project.sqlite")


def test_resources_across_topics_and_compatible_work(mem):
    mem.record(
        "alice",
        "intent",
        "render",
        "Paint",
        resources=["lib/render.py", "test.py"],
        scope="main",
    )
    mem.record(
        "bob", "intent", "render", "Write docs", resources=["guide.md"], scope="main"
    )
    mem.record(
        "eve",
        "intent",
        "render",
        "Branch experiment",
        resources=["test.py"],
        scope="preview",
    )
    assert not mem.inbox()
    result = mem.record(
        "carol",
        "intent",
        "tests",
        "Change fixture",
        resources=["test.py"],
        scope="main",
    )
    assert result["routed"] == 2
    assert mem.inbox("alice")[0]["refs"] == [1, 4]
    assert "test.py" in mem.inbox("carol")[0]["message"]
    assert not mem.inbox("eve")
    mem.record(
        "carol",
        "intent",
        "tests",
        "Use separate file",
        resources=["fixture.py"],
        scope="main",
        supersedes=4,
    )
    assert not mem.inbox()


def test_structured_intent_roundtrip_and_retry(mem):
    fields = {
        "objective": "Speed up cold starts",
        "resources": ["b.py", "a.py"],
        "assumptions": {"sdk": "2"},
        "dependencies": ["API", "storage"],
        "completion_checks": ["Measure", "Compare"],
    }
    mem.record("a", "intent", "ui", "Cache", **fields)
    fields.update(resources=["a.py", "b.py"], dependencies=["api", "storage"])
    assert mem.record("a", "intent", "UI", "Cache", **fields)["repeated"]
    for k, v in fields.items():
        assert mem.event(1)[k] == v
    assert mem.search("cold starts")[0]["id"] == 1
    assert mem.search("b.py")[0]["id"] == 1


@pytest.mark.parametrize("order", ["fact_first", "intent_first"])
def test_failed_attempt_only_under_applicable_assumptions(mem, order):
    def fail():
        return mem.record(
            "dev",
            "failed_approach",
            "api",
            "Reused old patch",
            reason="Old parser rounds values",
            assumptions={"parser": "v1"},
            scope="main",
            evidence="test:1",
        )["event"]

    if order == "fact_first":
        fact = fail()
    plan = mem.record(
        "owner",
        "intent",
        "render",
        "Apply patch",
        assumptions={"parser": "v1"},
        dependencies=["api"],
        scope="main",
    )["event"]
    if order == "intent_first":
        fact = fail()
    assert mem.inbox("owner")[0]["refs"] == [fact, plan]
    assert "rounds values" in mem.inbox("owner")[0]["message"]
    mem.record(
        "owner",
        "intent",
        "render",
        "Apply patch",
        assumptions={"parser": "v2"},
        dependencies=["api"],
        scope="main",
        supersedes=plan,
    )
    assert not mem.inbox("owner")
    assert mem.event(fact)["active"]
    mem.record(
        "tester", "intent", "report", "Verify", dependencies=["api"], scope="main"
    )
    assert "Check assumptions" in mem.inbox("tester")[0]["message"]
    mem.record(
        "guest", "intent", "review", "Review", dependencies=["api"], scope="next"
    )
    assert not mem.inbox("guest")


def test_dependency_via_link_and_scoped_search(mem):
    mem.record("a", "constraint", "export", "Preserve size", evidence="spec:7")
    mem.record(
        "b", "verified_fix", "export", "Correct rounding", evidence="test:9", scope="V2"
    )
    mem.record(
        "c", "intent", "preview", "Test preview", scope="v2", dependencies=["render"]
    )
    mem.record("b", "link", "render", "No transform", upstream="export")
    assert [a["refs"] for a in mem.inbox("c")] == [[1, 4, 3], [2, 4, 3]]
    assert [e["id"] for e in mem.search(scope="v2", topic="EXPORT")] == [2, 1]
    assert [e["id"] for e in mem.search(scope="V1", topic="export")] == [1]
    mem.close("a", 1)
    assert [a["refs"] for a in mem.inbox("c")] == [[2, 4, 3]]


def test_supersession_requires_owner_scope_and_topic(mem):
    mem.record("a", "decision", "api", "First", scope="release", evidence="wiki")
    for agent, topic, scope in [
        ("b", "api", "release"),
        ("a", "ui", "release"),
        ("a", "api", "test"),
    ]:
        with pytest.raises(ValueError, match="own active"):
            mem.record(
                agent,
                "decision",
                topic,
                "Second",
                scope=scope,
                supersedes=1,
                evidence="wiki",
            )
    with pytest.raises(ValueError):
        mem.record("a", "intent", "api", "Plan", scope="release", supersedes=1)
    assert mem.event(1)["active"] == 1


def test_concurrent_revisions_and_retry(mem):
    mem.record("author", "decision", "api", "First", evidence="wiki")
    mem.record("user", "intent", "api", "Use API")

    def revise(body):
        try:
            return mem.record(
                "author", "decision", "api", body, evidence="wiki", supersedes=1
            )
        except ValueError as e:
            assert "own active" in str(e)
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(revise, ["Second", "Third"]))
    assert results.count(None) == 1
    assert revise(mem.event(3)["body"])["repeated"]
    assert [e["id"] for e in mem.search()] == [3, 2]
    assert mem.search(include_closed=True)[-1]["superseded_by"] == 3
    assert mem.event(3)["supersedes"] == 1
    assert mem.inbox("user")[0]["refs"] == [3, 2]
    assert [r["kind"] for r in mem.changes("user", 0)["changes"]] == [
        "new",
        "invalidated",
        "new",
    ]


@pytest.mark.parametrize(
    "fields",
    [
        {"resources": "path"},
        {"resources": [" "]},
        {"completion_checks": ["x"] * 13},
        {"assumptions": {"test": 1}},
        {"dependencies": ["not a topic"]},
        {"objective": "  "},
        {"scope": " "},
        {"agent_id": "other"},
    ],
)
def test_invalid_intent(mem, fields):
    with pytest.raises(ValueError):
        mem.record("a", "intent", "topic", "Plan", **fields)
    assert not mem.search()


def test_typed_evidence_and_reason(mem):
    with pytest.raises(ValueError):
        mem.record("a", "failed_approach", "topic", "Attempt", evidence="wiki")
    with pytest.raises(ValueError):
        mem.record("a", "verified_fix", "topic", "Works", evidence=" ")
    assert not mem.search()
