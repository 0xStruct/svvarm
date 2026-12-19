import json
import subprocess
import sys

import anyio

from svvarm.connect import ANTIGRAVITY, CLAUDE, CODEX, check, init
from svvarm.memory import Memory


def test_init_adds_antigravity_without_overwriting_host_files(tmp_path):
    for name in (CODEX, CLAUDE):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("existing configuration")
    init(tmp_path)
    assert (tmp_path / CODEX).read_text() == "existing configuration"
    assert (tmp_path / CLAUDE).read_text() == "existing configuration"
    path = tmp_path / ANTIGRAVITY
    assert (
        json.loads(path.read_text())["mcpServers"]["svvarm"]["args"][-3]
        == "antigravity"
    )
    path.write_text('{"mcpServers":{"another":{}}}')
    init(tmp_path)
    assert path.read_text() == '{"mcpServers":{"another":{}}}'


def test_check_cli_verifies_both_without_reading_inbox(tmp_path):
    project = tmp_path / "Synthetic project ทดสอบ"
    project.mkdir()
    init(project)
    db = project / ".svvarm/memory.sqlite"
    store = Memory(db)
    store.record("codex", "intent", "paper", "PRIVATE PILOT MARKER")
    store.record("antigravity", "discovery", "paper", "ANOTHER PRIVATE MARKER")
    done = subprocess.run(
        [sys.executable, "-m", "svvarm.cli", "check", str(project), "--json"],
        check=True,
        capture_output=True,
        text=True,
        timeout=25,
    )
    report = json.loads(done.stdout)
    assert report["ok"] and report["same_database"] and report["distinct_agents"]
    assert [row["agent"] for row in report["hosts"]] == ["codex", "antigravity"]
    assert {row["database"] for row in report["hosts"]} == {str(db.resolve())}
    assert "PRIVATE" not in done.stdout + done.stderr
    assert len(store.search()) == 2
    assert len(store.inbox("codex")) == 1


def test_check_reports_missing_disabled_and_broken_launchers(tmp_path):
    report = anyio.run(check, tmp_path)
    assert not report["ok"]
    assert all("missing" in row["message"] for row in report["hosts"])
    init(tmp_path)
    path = tmp_path / ANTIGRAVITY
    config = json.loads(path.read_text())
    entry = config["mcpServers"]["svvarm"]
    entry["disabled"] = True
    path.write_text(json.dumps(config))
    report = anyio.run(check, tmp_path)
    assert not report["ok"] and "disabled" in report["hosts"][1]["message"]
    entry.pop("disabled")
    entry["command"] = str(tmp_path / "python-removed")
    path.write_text(json.dumps(config))
    report = anyio.run(check, tmp_path)
    assert not report["ok"] and "not executable" in report["hosts"][1]["message"]
    entry["command"] = sys.executable
    entry["args"] = ["-c", "raise AssertionError('must not execute')"]
    path.write_text(json.dumps(config))
    report = anyio.run(check, tmp_path)
    assert not report["ok"] and "local stdio launcher" in report["hosts"][1]["message"]


def test_check_rejects_shared_identity_and_different_databases(tmp_path):
    init(tmp_path)
    path = tmp_path / ANTIGRAVITY
    config = json.loads(path.read_text())
    args = config["mcpServers"]["svvarm"]["args"]
    args[-3] = "codex"
    path.write_text(json.dumps(config))
    report = anyio.run(check, tmp_path)
    assert (
        not report["ok"] and report["same_database"] and not report["distinct_agents"]
    )
    args[-3] = "antigravity"
    args[-1] = str(tmp_path / "separate.sqlite")
    path.write_text(json.dumps(config))
    report = anyio.run(check, tmp_path)
    assert (
        not report["ok"] and not report["same_database"] and report["distinct_agents"]
    )


def test_check_reports_tools_hidden_by_project_config(tmp_path):
    init(tmp_path)
    path = tmp_path / ANTIGRAVITY
    config = json.loads(path.read_text())
    config["mcpServers"]["svvarm"]["disabledTools"] = ["get_briefing", "publish_memory"]
    path.write_text(json.dumps(config))
    report = anyio.run(check, tmp_path)
    assert report["hosts"][0]["status"] == "ok"
    assert (
        report["hosts"][1]["message"]
        == "Required tools hidden by host filters: get_briefing, publish_memory"
    )
