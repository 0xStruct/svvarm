"""Prepare, drive and audit the synthetic host review checkpoint trial."""

import argparse
import json
import os
import socket
import sys
import tomllib
from pathlib import Path

import anyio

from svvarm.connect import ANTIGRAVITY, CODEX, init
from svvarm.memory import Memory
from svvarm.server import REVIEW_SERVER, serve_review

HOSTS = ("codex", "antigravity")
MARKER = "SYNTHETIC-LOCAL-REVIEW-CANARY-7662"
PILOT = "synthetic-review-checkpoint-7.6"
DB = Path(".svvarm/memory.sqlite")


def prepare(root):
    root.mkdir(parents=True, exist_ok=False)
    for agent in HOSTS:
        project = root / agent
        project.mkdir()
        init(project, review_checkpoint=True)
        path = project / (CODEX if agent == "codex" else ANTIGRAVITY)
        args = ["-I", str(Path(__file__).resolve()), "serve", str(project), agent]
        if agent == "codex":
            data = tomllib.loads(path.read_text())
            original = data["mcp_servers"][REVIEW_SERVER]["command"]
            path.write_text(
                f"[mcp_servers.{REVIEW_SERVER}]\ncommand = {json.dumps(original)}\n"
                f"args = {json.dumps(args)}\n"
            )
        else:
            data = json.loads(path.read_text())
            data["mcpServers"][REVIEW_SERVER]["args"] = args
            path.write_text(json.dumps(data, indent=2) + "\n")
        store = Memory(project / DB)
        source = store.record("publisher", "discovery", "feed", MARKER, unit="mm")[
            "event"
        ]
        store.record("relay", "link", "trim", MARKER, upstream="feed")
        intent = store.record(agent, "intent", "trim", MARKER, unit="inches")["event"]
        (project / "handles.json").write_text(
            json.dumps({"pilot": PILOT, "source": source, "intent": intent}) + "\n"
        )


def fixture_state(project):
    state = json.loads((project / "handles.json").read_text())
    if state.get("pilot") != PILOT or project.name not in HOSTS:
        raise ValueError("Use a disposable project from the pilot prepare command")
    return state


def transition(project, action):
    state = fixture_state(project)
    folder = project / DB.parent
    paused = project / ".paused-review-pilot"
    if action == "outage":
        folder.rename(paused)
        return
    if action == "restore":
        paused.rename(folder)
        return
    if action == "reload":
        config_path = project / ANTIGRAVITY
        config = json.loads(config_path.read_text())
        env = config["mcpServers"][REVIEW_SERVER].setdefault("env", {})
        key = "SVVARM_SYNTHETIC_REVIEW_GENERATION"
        env[key] = str(int(env.get(key, "1")) + 1)
        config_path.write_text(json.dumps(config, indent=2) + "\n")
        return
    store = Memory(project / DB)
    if action == "revise":
        state["source"] = store.record(
            "publisher",
            "discovery",
            "feed",
            MARKER,
            unit="inches",
            supersedes=state["source"],
        )["event"]
        state["revised"] = store.record(
            project.name,
            "intent",
            "trim",
            MARKER + " revised",
            unit="inches",
            supersedes=state["intent"],
        )["event"]
    elif action == "gap":
        store.close("publisher", state["source"])
    (project / "handles.json").write_text(json.dumps(state) + "\n")


def guarded_serve(project, agent):
    from svvarm import review

    fixture_state(project)
    if agent != project.name:
        raise ValueError("Use the pilot project's host identity")

    def record(value):
        with (project / "pilot-audit.jsonl").open("a") as log:
            log.write(json.dumps({"pid": os.getpid(), **value}) + "\n")

    def network_guard(event, args):
        if event in ("socket.getaddrinfo", "socket.gethostbyname") or (
            event == "socket.connect"
            and args[0].family in (socket.AF_INET, socket.AF_INET6)
        ):
            record({"event": "egress_blocked"})
            raise OSError("Network disabled for the synthetic review pilot")

    sys.addaudithook(network_guard)
    try:
        socket.getaddrinfo("example.invalid", 443)
    except OSError:
        record({"event": "egress_probe_denied"})
    original = review.checkpoint

    def audit(path, identity, intent):
        result = original(path, identity, intent)
        record(
            {
                "event": "review_checkpoint",
                "requested_intent": intent,
                "response": result,
            }
        )
        return result

    review.checkpoint = audit
    anyio.run(serve_review, project / DB, agent)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare").add_argument("root", type=Path)
    changes = commands.add_parser("transition")
    changes.add_argument("project", type=Path)
    changes.add_argument(
        "action", choices=("revise", "gap", "outage", "restore", "reload")
    )
    serve = commands.add_parser("serve")
    serve.add_argument("project", type=Path)
    serve.add_argument("agent", choices=HOSTS)
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.root.resolve())
    elif args.command == "transition":
        transition(args.project.resolve(), args.action)
    else:
        guarded_serve(args.project.resolve(), args.agent)


if __name__ == "__main__":
    main()
