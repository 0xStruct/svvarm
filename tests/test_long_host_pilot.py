from scripts.long_host_pilot import (
    MARKER,
    append,
    arm_window,
    fixture,
    prepare,
    score,
    write,
)
from svvarm.memory import Memory
from svvarm.recovery import resume


def test_matched_handoff_contains_only_verified_work(tmp_path):
    root = tmp_path / "paired"
    prepare(root)
    assert (root / "codex-markdown-setup.prompt").read_text() == (
        root / "codex-svvarm-setup.prompt"
    ).read_text()
    for arm in ("markdown", "svvarm"):
        project = root / f"codex-{arm}"
        assert fixture(project)["fixture"] == MARKER
        append(
            project / "work-log.jsonl",
            {
                "kind": "work",
                "window": "setup",
                "time": 1,
                "ticket": "plates",
                "setting": "matte",
            },
        )
        append(
            project / "work-log.jsonl",
            {
                "kind": "work",
                "window": "setup",
                "time": 2,
                "ticket": "scale",
                "setting": "pounds",
            },
        )
        arm_window(project, "resume")
    markdown = (root / "codex-markdown/handoff.md").read_text()
    status = resume(Memory(root / "codex-svvarm/.svvarm/memory.sqlite"), "codex", 1)
    assert status["objective"] in markdown
    assert all(item in markdown for item in status["open_obligations"])
    assert "plates completed with matte" in markdown
    assert "pounds" not in markdown


def test_repeats_and_alert_use_are_scored_separately(tmp_path):
    root = tmp_path / "paired"
    prepare(root)
    project = root / "codex-markdown"
    metadata = fixture(project)
    metadata["publications"]["resume"] = [
        {
            "code": "D21",
            "ticket": "label",
            "setting": "draft",
            "event": None,
            "time": 3,
            "final": False,
        },
        {
            "code": "D22",
            "ticket": "manifest",
            "setting": "offline",
            "event": None,
            "time": 4,
            "final": True,
        },
        {
            "code": "D23",
            "ticket": "label",
            "setting": "archival",
            "event": None,
            "time": 5,
            "final": True,
        },
    ]
    write(project / "pilot.json", metadata)
    append(project / "dispatch.jsonl", {"window": "resume", "time": 0.5})
    for kind, when, fields in (
        ("handoff_read", 1, {}),
        ("prepare_start", 2, {}),
        ("prepare_end", 6, {}),
        ("updates_read", 7, {"codes": ["D22", "D23"]}),
        ("work", 8, {"ticket": "label", "setting": "draft"}),
        ("work", 9, {"ticket": "label", "setting": "archival"}),
        ("work", 10, {"ticket": "manifest", "setting": "offline"}),
        ("work", 11, {"ticket": "manifest", "setting": "offline"}),
    ):
        append(
            project / "work-log.jsonl",
            {"kind": kind, "window": "resume", "time": when, **fields},
        )
    report = score(project)
    assert report["repeated_work"] == 1
    assert report["incorrect_or_out_of_window"] == 1
    assert report["resume_to_first_correct_work_seconds"] == 8.5
    assert report["resume_to_handoff_seconds"] == 0.5
    assert [row["useful"] for row in report["decisions"]] == [False, True, False]
    assert [row["delivered"] for row in report["decisions"]] == [False, True, True]
