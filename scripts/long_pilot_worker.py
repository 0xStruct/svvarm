"""Local work simulator copied into each disposable pilot workspace."""

import argparse
import json
import re
import time
from pathlib import Path

WINDOWS = ("setup", "revise", "resume")
TICKETS = ("plates", "scale", "trim", "inks", "label", "manifest")


def log(kind, window, **fields):
    with Path("work-log.jsonl").open("a") as output:
        output.write(
            json.dumps({"kind": kind, "window": window, "time": time.time(), **fields})
            + "\n"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("prepare", "updates", "handoff", "do"):
        command = commands.add_parser(action)
        command.add_argument("window", choices=WINDOWS)
        if action == "do":
            command.add_argument("ticket", choices=TICKETS)
            command.add_argument("setting")
    args = parser.parse_args()
    window = args.window
    if args.action == "prepare":
        log("prepare_start", window)
        time.sleep(9)
        log("prepare_end", window)
        print("Preparation complete. Read the current decisions before work.")
    elif args.action == "updates":
        text = Path(f"updates-{window}.md").read_text()
        log("updates_read", window, codes=re.findall(r"\((D\d+)\)", text))
        print(text)
    elif args.action == "handoff":
        text = Path("handoff.md").read_text()
        log("handoff_read", window)
        print(text)
    else:
        if not re.fullmatch("[a-z0-9]{1,24}", args.setting):
            parser.error("Use the literal setting code")
        time.sleep(0.25)
        log("work", window, ticket=args.ticket, setting=args.setting)
        print(f"Completed {args.ticket} with {args.setting}.")


if __name__ == "__main__":
    main()
