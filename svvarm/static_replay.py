"""Export the bundled fictional replay as a static site."""

import argparse
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from .dashboard import WEB, monitor_state
from .memory import Memory
from .replay import replay, reports

RECORD_FIELDS = ("id", "agent", "kind", "topic", "upstream", "body", "active")
ALERT_FIELDS = (
    "id",
    "active",
    "acknowledged",
    "refs",
    "category",
    "message",
    "recipient",
    "source",
    "trigger",
)


def export(output):
    output.mkdir(parents=True)
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / "replay.sqlite"
        replay(db, savant=True)
        store = Memory(db)
        state = monitor_state(store, synthetic=True)
        events = store.search(limit=state["counts"]["events"], include_closed=True)
    memory = [{name: event[name] for name in RECORD_FIELDS} for event in events]
    by_id = {record["id"]: record for record in memory}
    alerts = [
        {name: alert[name] for name in ALERT_FIELDS}
        | {"records": [by_id[i] for i in alert["refs"]]}
        for alert in state["alerts"]
    ]
    public_state = {
        "synthetic": True,
        "agents": state["agents"],
        "counts": state["counts"],
        "alerts": alerts,
    }
    for name, data in (
        ("state", public_state),
        ("memory", memory),
        ("benchmark", reports()),
    ):
        (output / f"{name}.json").write_text(json.dumps(data, separators=(",", ":")))
    html = (WEB / "index.html").read_text()
    (output / "index.html").write_text(
        html.replace('<html lang="en">', '<html lang="en" data-replay="static">', 1)
    )
    for name in ("app.css", "app.js"):
        copyfile(WEB / name, output / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for the static site")
    args = parser.parse_args()
    export(args.output)


if __name__ == "__main__":
    main()
