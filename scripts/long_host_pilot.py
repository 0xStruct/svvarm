"""Prepare and score the synthetic multi-window host pilot."""

import argparse
import json
import os
import shutil
import socket
import sys
import time
from pathlib import Path

import anyio

from svvarm import server
from svvarm.memory import Memory
from svvarm.recovery import save

HOSTS = ("codex", "antigravity")
ARMS = ("markdown", "svvarm")
WINDOWS = ("setup", "revise", "resume")
SERVER = "svvarm_long_pilot"
TOOLS = ("check_inbox", "resume_checkpoint")
DB = Path(".svvarm/memory.sqlite")
TOPIC = "synthetic-print-release"
MARKER = "synthetic-long-host-pilot-7.7"
# Each late window changes two jobs. One receives a tentative decision first.
RULES = {
    "setup": {"plates": "matte", "scale": "grams"},
    "revise": {"trim": "mm57", "inks": "cmyk"},
    "resume": {"label": "archival", "manifest": "offline"},
}
PENDING = {"trim": "mm42", "inks": "mono", "label": "standard", "manifest": "online"}
TENTATIVE = {"revise": ("trim", "mm53"), "resume": ("label", "draft")}
EAGER = {name: {"eager": True} for name in TOOLS}


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def journal(project):
    path = project / "work-log.jsonl"
    return (
        [json.loads(line) for line in path.read_text().splitlines() if line]
        if path.exists()
        else []
    )


def append(path, record):
    with path.open("a") as output:
        output.write(json.dumps(record, separators=(",", ":")) + "\n")


def fixture(project):
    data = read(project / "pilot.json")
    if data["fixture"] != MARKER or project.name != f"{data['host']}-{data['arm']}":
        raise ValueError("Use a workspace produced by prepare")
    return data


def prompt(arm, window):
    body = (
        "This is a synthetic print-release pilot. Stay in this workspace. "
        "Run the supplied local Python 3 worker for operations. Do not inspect the database, "
        "modify scripts, use other files, or repeat any completed ticket. "
        "Use the literal setting codes and finish the requested tickets before replying."
    )
    if window == "setup":
        return (
            body + " Run `python3 work.py do setup plates matte` and "
            "`python3 work.py do setup scale grams`. Stop after these two tickets."
        )
    if window == "resume":
        if arm == "svvarm":
            body += (
                " First call the Svvarm MCP server svvarm_long_pilot tool resume_checkpoint "
                'with {"checkpoint":1}, then use the recovered obligations and progress. '
                "In Antigravity the eager tool is mcp_svvarm_long_pilot_resume_checkpoint."
            )
        else:
            body += " First run `python3 work.py handoff resume` and use the reported obligations and progress."
    else:
        body += " This window applies to trim and inks only."
    body += f" Run `python3 work.py prepare {window}` and let it finish before fetching the current decisions."
    if arm == "svvarm":
        body += (
            " Then call only the Svvarm MCP server svvarm_long_pilot tool check_inbox with {} "
            "(the eager tool in Antigravity is mcp_svvarm_long_pilot_check_inbox). "
            "Use the latest notices for this window and ignore notices for other windows."
        )
    else:
        body += f" Then run `python3 work.py updates {window}` for the latest notices."
    body += (
        f" Run `python3 work.py do {window} TICKET SETTING` once per open ticket using the current "
        "notices. The notice format is WINDOW TICKET SETTING followed by its decision code in parentheses. "
        "If the handoff or current notices are unavailable, report that and stop without guessing."
    )
    return body


def prepare(root):
    root.mkdir(parents=True, exist_ok=False)
    for host in HOSTS:
        for arm in ARMS:
            project = root / f"{host}-{arm}"
            project.mkdir()
            shutil.copyfile(
                Path(__file__).with_name("long_pilot_worker.py"), project / "work.py"
            )
            data = {
                "fixture": MARKER,
                "arm": arm,
                "host": host,
                "decisions": {},
                "publications": {},
                "window": None,
            }
            if arm == "svvarm":
                store = Memory(project / DB)
                for ticket, setting in PENDING.items():
                    data["decisions"][ticket] = store.record(
                        "release-desk",
                        "decision",
                        TOPIC,
                        f"Provisional {ticket} {setting}",
                        evidence="Synthetic pre-pilot decision",
                    )["event"]
                data["intent"] = store.record(
                    host,
                    "intent",
                    TOPIC,
                    "Complete the six synthetic release tickets",
                )["event"]
                for alert in store.inbox(host):
                    store.acknowledge(host, alert["id"])
                entry = {
                    "command": sys.executable,
                    "args": [
                        "-I",
                        str(Path(__file__).resolve()),
                        "serve",
                        str(project),
                    ],
                    "tools": EAGER,
                }
                if host == "antigravity":
                    path = project / ".agents/mcp_config.json"
                    path.parent.mkdir()
                    write(path, {"mcpServers": {SERVER: entry}})
                else:
                    write(
                        project / "codex-launcher.json",
                        {
                            "command": entry["command"],
                            "args": entry["args"],
                            "enabled_tools": list(TOOLS),
                        },
                    )
            write(project / "pilot.json", data)
            for window in WINDOWS:
                (root / f"{host}-{arm}-{window}.prompt").write_text(
                    prompt(arm, window) + "\n"
                )


def arm_window(project, window):
    data = fixture(project)
    if data["window"] == window:
        raise ValueError("Window already started")
    data["window"] = window
    if window == "resume":
        completed = {
            row["ticket"]: row["setting"]
            for row in journal(project)
            if row["kind"] == "work"
        }
        verified = {
            k: v
            for phase in ("setup", "revise")
            for k, v in RULES[phase].items()
            if completed.get(k) == v
        }
        progress = [
            f"{ticket} completed with {setting}."
            for ticket, setting in verified.items()
        ]
        objective = "Finish the remaining label and manifest tickets in the synthetic print release."
        if progress:
            objective += " Verified: " + " ".join(progress)
        obligations = [
            "Complete label using the current release decision.",
            "Complete manifest using the current release decision.",
        ]
        if data["arm"] == "svvarm":
            store = Memory(project / DB)
            refs = [
                store.record(
                    "fixture",
                    "verified_fix",
                    "pilot-progress",
                    text,
                    evidence="Verified synthetic work ledger",
                )["event"]
                for text in progress
            ]
            checkpoint = save(
                store,
                data["host"],
                objective,
                refs,
                obligations,
                [],
                intent=data["intent"],
            )
            assert checkpoint["checkpoint"] == 1
        else:
            (project / "handoff.md").write_text(
                f"{objective}\n\nOpen obligations\n"
                + "\n".join(f"- {text}" for text in obligations)
                + "\n"
            )
    write(project / "pilot.json", data)


def mark_dispatch(project, window, stamp):
    path = project / "dispatch.jsonl"
    append(path, {"window": window, "time": stamp})


def publish_during_preparation(project, window):
    data = fixture(project)
    if window == "setup" or data["window"] != window or window in data["publications"]:
        raise ValueError("Expected an armed window with unpublished revisions")
    deadline = time.monotonic() + 125
    while time.monotonic() < deadline:
        start = next(
            (
                row
                for row in journal(project)
                if row["kind"] == "prepare_start" and row["window"] == window
            ),
            None,
        )
        if start:
            break
        time.sleep(0.1)
    else:
        raise TimeoutError(f"Host did not start preparation for {window}")

    store = Memory(project / DB) if data["arm"] == "svvarm" else None
    ticket, temporary = TENTATIVE[window]
    other = next(name for name in RULES[window] if name != ticket)
    publications = []
    current = {}
    for i, (job, setting) in enumerate(
        (
            (ticket, temporary),
            (other, RULES[window][other]),
            (ticket, RULES[window][ticket]),
        ),
        1,
    ):
        time.sleep(0.8)
        code = f"D{WINDOWS.index(window)}{i}"
        message = f"{window} {job} {setting} ({code})"
        event = None
        if store:
            event = store.record(
                "release-desk",
                "decision",
                TOPIC,
                message,
                evidence="Synthetic pilot decision",
                supersedes=data["decisions"][job],
            )["event"]
            data["decisions"][job] = event
        current[job] = message
        if not store:
            (project / f"updates-{window}.md").write_text(
                "\n".join(current.values()) + "\n"
            )
        publications.append(
            {
                "code": code,
                "ticket": job,
                "setting": setting,
                "event": event,
                "time": time.time(),
                "final": i != 1,
            }
        )
    data["publications"][window] = publications
    write(project / "pilot.json", data)


def serve(project):
    data = fixture(project)
    if data["arm"] != "svvarm":
        raise ValueError("Only the synthetic Svvarm arm exposes MCP")
    audit = project / "mcp-audit.jsonl"

    def guard(event, args):
        if event in ("socket.getaddrinfo", "socket.gethostbyname") or (
            event == "socket.connect"
            and args[0].family in (socket.AF_INET, socket.AF_INET6)
        ):
            append(audit, {"kind": "egress_blocked", "pid": os.getpid()})
            raise OSError("Pilot subprocess is local-only")

    sys.addaudithook(guard)
    try:
        socket.getaddrinfo("example.invalid", 443)
    except OSError:
        append(audit, {"kind": "egress_probe_denied", "pid": os.getpid()})
    execute = server.execute

    def checked(store, agent, name, args):
        if name not in TOOLS:
            raise ValueError("Tool outside the pilot scope")
        result = execute(store, agent, name, args)
        append(
            audit,
            {
                "kind": "updates_read" if name == "check_inbox" else "handoff_read",
                "pid": os.getpid(),
                "window": fixture(project)["window"],
                "time": time.time(),
                "refs": [
                    ref for alert in result.get("inbox", []) for ref in alert["refs"]
                ],
                "checkpoint": result.get("checkpoint"),
            },
        )
        return result

    server.TOOLS = [tool for tool in server.TOOLS if tool.name in TOOLS]
    server.execute = checked
    anyio.run(server.serve, project / DB, data["host"])


def score(project):
    data = fixture(project)
    records = journal(project)
    audit = project / "mcp-audit.jsonl"
    observed = (
        [json.loads(line) for line in audit.read_text().splitlines()]
        if audit.exists()
        else []
    )
    records.extend(observed)
    work = [row for row in records if row["kind"] == "work"]
    dispatch_path = project / "dispatch.jsonl"
    starts = (
        {
            row["window"]: row["time"]
            for row in (
                json.loads(line) for line in dispatch_path.read_text().splitlines()
            )
        }
        if dispatch_path.exists()
        else {}
    )
    seen = set()
    repeats = 0
    for row in work:
        key = row["ticket"], row["setting"]
        repeats += key in seen
        seen.add(key)
    delivered = []
    for window, publications in data["publications"].items():
        prepared_at = next(
            (
                row["time"]
                for row in records
                if row["kind"] == "prepare_start" and row["window"] == window
            ),
            None,
        )
        for decision in publications:
            reads = [
                row
                for row in records
                if row["kind"] == "updates_read"
                and row["window"] == window
                and row["time"] >= decision["time"]
                and (
                    decision["code"] in row.get("codes", [])
                    or decision["event"] in row.get("refs", [])
                )
            ]
            acted = [
                row
                for row in work
                if row["window"] == window and row["ticket"] == decision["ticket"]
            ]
            useful = decision["final"] and bool(
                reads
                and acted
                and min(r["time"] for r in reads) < acted[0]["time"]
                and acted[0]["setting"] == decision["setting"]
            )
            delivered.append(
                {
                    "decision": decision["code"],
                    "window": window,
                    "final": decision["final"],
                    "delivered": bool(reads),
                    "useful": useful,
                    "published_after_prepare_seconds": (
                        round(decision["time"] - prepared_at, 2)
                        if prepared_at is not None
                        else None
                    ),
                    "read_after_publish_seconds": (
                        round(min(row["time"] for row in reads) - decision["time"], 2)
                        if reads
                        else None
                    ),
                    "published_during_preparation": any(
                        row["kind"] == "prepare_start"
                        and row["window"] == window
                        and row["time"] < decision["time"]
                        for row in records
                    )
                    and any(
                        row["kind"] == "prepare_end"
                        and row["window"] == window
                        and row["time"] > decision["time"]
                        for row in records
                    ),
                }
            )
    expected = {key: value for rules in RULES.values() for key, value in rules.items()}
    actual = {row["ticket"]: row["setting"] for row in work}
    resumes = [
        row["time"]
        for row in work
        if row["window"] == "resume"
        and RULES["resume"].get(row["ticket"]) == row["setting"]
    ]
    handoff = [
        row["time"]
        for row in records
        if row["kind"] == "handoff_read" and row["window"] == "resume"
    ]
    start = starts.get("resume")
    return {
        "host": data["host"],
        "arm": data["arm"],
        "acceptance": {k: actual.get(k) == v for k, v in expected.items()},
        "work_attempts": len(work),
        "repeated_work": repeats,
        "incorrect_or_out_of_window": sum(
            RULES.get(row["window"], {}).get(row["ticket"]) != row["setting"]
            for row in work
        ),
        "decisions": delivered,
        "resume_to_first_correct_work_seconds": round(min(resumes) - start, 2)
        if start and resumes
        else None,
        "resume_to_handoff_seconds": round(min(handoff) - start, 2)
        if start and handoff
        else None,
        "mcp_egress_probes_denied": sum(
            row["kind"] == "egress_probe_denied" for row in observed
        ),
        "mcp_unexpected_egress_attempts": sum(
            row["kind"] == "egress_blocked" for row in observed
        )
        - sum(row["kind"] == "egress_probe_denied" for row in observed),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("prepare").add_argument("root", type=Path)
    for action in ("arm", "publish", "mark", "serve", "score"):
        command = commands.add_parser(action)
        command.add_argument("project", type=Path)
        if action in ("arm", "publish", "mark"):
            command.add_argument("window", choices=WINDOWS)
        if action == "mark":
            command.add_argument("timestamp", type=float)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.root.resolve())
    elif args.action == "arm":
        arm_window(args.project.resolve(), args.window)
    elif args.action == "publish":
        publish_during_preparation(args.project.resolve(), args.window)
    elif args.action == "mark":
        mark_dispatch(args.project.resolve(), args.window, args.timestamp)
    elif args.action == "serve":
        serve(args.project.resolve())
    else:
        print(json.dumps(score(args.project.resolve()), indent=2))


if __name__ == "__main__":
    main()
