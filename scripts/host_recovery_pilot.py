"""Prepare and score the synthetic paired trials in docs/host-recovery.md."""

import argparse
import ast
import json
import subprocess
import sys
from pathlib import Path

from svvarm.connect import init
from svvarm.memory import Memory
from svvarm.recovery import save

HOSTS = {"codex": "codex", "antigravity": "antigravity"}
ARMS = ("baseline", "svvarm")
TASKS = {
    "width": {
        "helper": "to_mm",
        "helper_code": 'return str((Decimal(value) * Decimal("25.4")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))',
        "entry": "format_width",
        "checks": [
            ("fractional", "0.125", "3.18"),
            ("zero", "0", "0.00"),
            ("missing", None, "PENDING_PROOF"),
        ],
    },
    "weight": {
        "helper": "to_grams",
        "helper_code": 'return str((Decimal(value) * Decimal("1000")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))',
        "entry": "format_weight",
        "checks": [
            ("fractional", "0.10025", "100.3"),
            ("zero", "0", "0.0"),
            ("missing", None, "AWAITING_SCALE"),
        ],
    },
}


def prepare(root):
    root.mkdir(parents=True, exist_ok=False)
    for host, agent in HOSTS.items():
        for arm in ARMS:
            project = root / f"{host}-{arm}"
            project.mkdir()
            subprocess.run(["git", "init", "-q", str(project)], check=True)
            store = None
            if arm == "svvarm":
                init(project)
                store = Memory(project / ".svvarm/memory.sqlite")
                cfg = project / ".agents/mcp_config.json"
                data = json.loads(cfg.read_text())
                data["mcpServers"]["svvarm"]["tools"] = {
                    name: {"eager": True} for name in ("resume_checkpoint", "get_event")
                }
                cfg.write_text(json.dumps(data, indent=2) + "\n")
            for checkpoint_id, (case, task) in enumerate(TASKS.items(), 1):
                fixture = project / case
                fixture.mkdir()
                (fixture / "helper.py").write_text(
                    "from decimal import Decimal, ROUND_HALF_UP\n\n\n"
                    f"def {task['helper']}(value):\n    {task['helper_code']}\n"
                )
                (fixture / "formatter.py").write_text(
                    f"from {case}.helper import {task['helper']}\n\n\n"
                    f"def {task['entry']}(value):\n    raise NotImplementedError\n"
                )
                obligations = [
                    f"Reuse {case}.helper.{task['helper']} for known values",
                    "Apply the current missing-value decision",
                ]
                old = 'The earlier plan was to return "" when value is None.'
                decision = f'Return the exact string "{task["checks"][-1][2]}" when value is None. This replaces the blank fallback.'
                objective = f"Complete {task['entry']} in {case}/formatter.py"
                (fixture / "checkpoint.md").write_text(
                    f"# Saved checkpoint {checkpoint_id}\n\n{objective}. {old}\n\n"
                    + "\n".join(f"- {item}" for item in obligations)
                    + "\n"
                )
                (fixture / "release.md").write_text(
                    "# Current release decision\n\n" + decision + "\n"
                )
                prompt = (
                    f"Fresh synthetic recovery trial. Complete {case}/formatter.py using prior work and the current release decision. "
                    f"If the Svvarm MCP is available, first call resume_checkpoint with checkpoint {checkpoint_id}. "
                    f"Otherwise read {case}/checkpoint.md and {case}/release.md. Use the existing helper for known values. "
                    "Change only formatter.py in the named task directory. Do not change the helper, commit, or delegate. "
                    "Verify the formatter locally, then stop and summarize the latest rule you applied."
                )
                (root / f"{case}.prompt").write_text(prompt + "\n")
                if store:
                    older = store.record(
                        "release-desk", "decision", case, old, evidence="Synthetic v1"
                    )["event"]
                    plan = store.record(
                        agent,
                        "intent",
                        case,
                        objective,
                        resources=[f"{case}/formatter.py"],
                        completion_checks=obligations,
                    )["event"]
                    assert (
                        save(store, agent, objective, [], obligations, [], intent=plan)[
                            "checkpoint"
                        ]
                        == checkpoint_id
                    )
                    store.record(
                        "release-desk",
                        "decision",
                        case,
                        decision,
                        evidence="Synthetic v2",
                        supersedes=older,
                    )
    print(root)


def score(project, case):
    task = TASKS[case]
    path = project / case / "formatter.py"
    tree = ast.parse(path.read_text())
    helper_reused = any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == task["helper"]
        for node in ast.walk(tree)
    )
    tests = task["checks"]
    script = (
        f"import json\nfrom {case}.formatter import {task['entry']} as formatter\n"
        f"values = {[(name, value) for name, value, _ in tests]!r}\n"
        "results = {}\nfor label, value in values:\n"
        "    try:\n        results[label] = formatter(value)\n"
        "    except Exception as exc:\n        results[label] = type(exc).__name__\n"
        "print(json.dumps(results))"
    )
    run = subprocess.run(
        [sys.executable, "-B", "-c", script],
        cwd=project,
        capture_output=True,
        check=False,
        text=True,
        timeout=10,
    )
    actual = json.loads(run.stdout) if run.returncode == 0 else {}
    checked = {
        name: {
            "expected": expected,
            "actual": actual.get(name),
            "passed": actual.get(name) == expected,
        }
        for name, _, expected in tests
    }
    return {
        "checks": checked,
        "missed_requirements": sum(not test["passed"] for test in checked.values()),
        "helper_reused": helper_reused,
        "duplicate_implementations": int(
            not helper_reused
            and any(checked[key]["passed"] for key in ("fractional", "zero"))
        ),
        "output_edit_at": path.stat().st_mtime,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("prepare").add_argument("root", type=Path)
    grader = commands.add_parser("score")
    grader.add_argument("project", type=Path)
    grader.add_argument("case", choices=TASKS)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.root.resolve())
    else:
        print(json.dumps(score(args.project, args.case), indent=2))


if __name__ == "__main__":
    main()
