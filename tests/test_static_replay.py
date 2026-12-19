import json

import pytest

from svvarm.memory import Memory
from svvarm.static_replay import export


def test_static_site_exports_only_bundled_fixtures(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    private = Memory(tmp_path / ".svvarm" / "memory.sqlite")
    private.record("worker", "intent", "private", "PRIVATE_STATIC_EXPORT_CANARY")
    output = tmp_path / "site"
    export(output)
    assert {p.name for p in output.iterdir()} == {
        "app.css",
        "app.js",
        "benchmark.json",
        "index.html",
        "memory.json",
        "state.json",
    }
    for path in output.iterdir():
        assert "PRIVATE_STATIC_EXPORT_CANARY" not in path.read_text()
    state = json.loads((output / "state.json").read_text())
    memory = json.loads((output / "memory.json").read_text())
    assert state["synthetic"] and len(state["alerts"]) == 12
    assert len(memory) == 6000 and memory[0]["id"] == 6000
    alert = next(a for a in state["alerts"] if a["recipient"] == "Gemini-19")
    assert [r["id"] for r in alert["records"]] == [648, 3846, 5978]
    assert len(json.loads((output / "benchmark.json").read_text())) == 4
    assert 'data-replay="static"' in (output / "index.html").read_text()
    with pytest.raises(FileExistsError):
        export(output)
