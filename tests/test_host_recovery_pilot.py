from scripts.host_recovery_pilot import ARMS, HOSTS, TASKS, prepare, score
from svvarm.memory import Memory
from svvarm.recovery import resume


def test_paired_fixtures_match_and_checkpoint_contains_latest_policy(tmp_path):
    root = tmp_path / "pilot"
    prepare(root)
    for host, agent in HOSTS.items():
        baseline, enabled = (root / f"{host}-{arm}" for arm in ARMS)
        assert not (baseline / ".svvarm").exists()
        for identifier, (case, task) in enumerate(TASKS.items(), 1):
            for file in ("formatter.py", "helper.py", "checkpoint.md", "release.md"):
                assert (baseline / case / file).read_bytes() == (
                    enabled / case / file
                ).read_bytes()
            state = resume(Memory(enabled / ".svvarm/memory.sqlite"), agent, identifier)
            assert len(state["open_obligations"]) == 2
            assert len(state["retired_evidence"]) == 1
            assert (
                task["checks"][-1][2]
                in state["changes_since_checkpoint"]["items"][0]["body"]
            )


def test_score_distinguishes_missing_requirement_from_duplicate_work(tmp_path):
    root = tmp_path / "pilot"
    prepare(root)
    project = root / "codex-baseline"
    path = project / "width/formatter.py"
    path.write_text(
        "from width.helper import to_mm\n\n"
        'def format_width(value):\n    return "" if value is None else to_mm(value)\n'
    )
    result = score(project, "width")
    assert result["missed_requirements"] == 1
    assert result["helper_reused"] and result["duplicate_implementations"] == 0
    path.write_text(
        "from decimal import Decimal, ROUND_HALF_UP\n\n"
        "def format_width(value):\n"
        '    if value is None:\n        return "PENDING_PROOF"\n'
        '    return str((Decimal(value) * Decimal("25.4")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))\n'
    )
    result = score(project, "width")
    assert result["missed_requirements"] == 0
    assert not result["helper_reused"] and result["duplicate_implementations"] == 1
