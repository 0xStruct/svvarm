import argparse
import json
import sys
from pathlib import Path


def main():
    if sys.argv[1:2] == ["semantic-benchmark"]:
        from .semantic_benchmark import main as semantic_benchmark

        return semantic_benchmark(sys.argv[2:])
    if sys.argv[1:2] == ["simulate"]:
        from .interventions import main as simulate

        return simulate(sys.argv[2:])
    if sys.argv[1:2] == ["evaluate-handoffs"]:
        from .outcomes import main as evaluate

        return evaluate(sys.argv[2:])
    if sys.argv[1:2] == ["evaluate-escalation"]:
        from .escalation_benchmark import main as evaluate_escalation

        return evaluate_escalation(sys.argv[2:])
    if sys.argv[1:2] == ["snap-fixture"]:
        from .snap import main as snap_fixture

        return snap_fixture(sys.argv[2:])
    if sys.argv[1:2] == ["evaluate-snap"]:
        from .snap_benchmark import main as evaluate_snap

        return evaluate_snap(sys.argv[2:])
    if sys.argv[1:2] == ["calibrate-snap"]:
        from .snap_calibration import main as calibrate_snap

        return calibrate_snap(sys.argv[2:])
    if sys.argv[1:2] == ["evaluate-held-out"]:
        from .held_out_benchmark import main as evaluate_held_out

        return evaluate_held_out(sys.argv[2:])
    if sys.argv[1:2] == ["benchmark"]:
        from .benchmark import main as benchmark

        return benchmark(sys.argv[2:])
    parser = argparse.ArgumentParser(
        prog="svvarm",
        description="Local MCP coordinator. Use svvarm benchmark --help for the synthetic evaluation.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in [
        (
            "init",
            "Create missing Codex, Claude Code and Antigravity project MCP configs",
        ),
        ("config", "Print configuration snippets"),
    ]:
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("project", type=Path, nargs="?", default=Path.cwd())
        cmd.add_argument(
            "--review-checkpoint",
            action="store_true",
            help="Generate the status-only review launcher",
        )
    verify = commands.add_parser(
        "check", help="Verify the Codex and Antigravity MCP launchers"
    )
    verify.add_argument("project", type=Path, nargs="?", default=Path.cwd())
    verify.add_argument(
        "--json", action="store_true", help="Print the machine-readable result"
    )
    verify.add_argument(
        "--review-checkpoint",
        action="store_true",
        help="Check the status-only review launcher",
    )
    mcp = commands.add_parser("mcp", help="Start a local stdio MCP server")
    mcp.add_argument("--agent", required=True)
    mcp.add_argument("--db", required=True, type=Path)
    review_mcp = commands.add_parser(
        "review-mcp", help="Start the status-only local review MCP server"
    )
    review_mcp.add_argument("--agent", required=True)
    review_mcp.add_argument("--db", required=True, type=Path)
    dashboard = commands.add_parser(
        "dashboard", help="Read-only local monitor with a synthetic demo"
    )
    dashboard.add_argument("--db", type=Path)
    dashboard.add_argument("--port", type=int, default=8732)
    commands.add_parser(
        "measure",
        help="Measure MCP response tokens offline using the saved synthetic replay",
    )
    commands.add_parser(
        "semantic-benchmark", help="Compare context strategies on synthetic swarms"
    )
    commands.add_parser(
        "simulate", help="Run synthetic milestone coordination in a new database"
    )
    commands.add_parser(
        "evaluate-handoffs", help="Compare five controlled-reset workflows"
    )
    commands.add_parser(
        "evaluate-escalation",
        help="Compare local follow-up and hosted review on synthetic projects",
    )
    commands.add_parser(
        "snap-fixture", help="Exercise Snap Decisions on a generated fixture"
    )
    commands.add_parser(
        "evaluate-snap",
        help="Compare Snap decisions on batches of synthetic candidates",
    )
    commands.add_parser(
        "calibrate-snap", help="Freeze a Snap policy from synthetic development batches"
    )
    commands.add_parser(
        "evaluate-held-out",
        help="Compare the frozen Snap policy on reserved synthetic projects",
    )
    review = commands.add_parser(
        "review-intent", help="Check a unit contract in local memory"
    )
    review.add_argument("--db", required=True, type=Path)
    review.add_argument("--agent", required=True)
    review.add_argument("--intent", type=int)
    commands.add_parser("benchmark", help="Run the synthetic swarm evaluation")
    replay = commands.add_parser(
        "replay", help="Replay the seed-37 simulation in a NEW database"
    )
    replay.add_argument("--db", type=Path, required=True)
    replay.add_argument(
        "--savant",
        action="store_true",
        help="Deliver verified saved Savant routes instead of local rules",
    )
    args = parser.parse_args()
    if args.command == "review-intent":
        from .memory import Memory
        from .review import review_intent

        if not args.db.expanduser().is_file():
            review.error("Use an existing project database")
        try:
            result = review_intent(Memory(args.db), args.agent, args.intent)
        except ValueError as exc:
            review.error(str(exc))
        print(json.dumps(result, indent=2))
    if args.command in ("init", "config"):
        from .connect import configs, init

        if args.command == "init":
            return init(args.project, review_checkpoint=args.review_checkpoint)
        for name, body in configs(
            args.project, review_checkpoint=args.review_checkpoint
        ).items():
            print(name, body, sep="\n")
    if args.command == "check":
        import anyio

        from .connect import check, print_check

        async def check_config():
            return await check(args.project, review_checkpoint=args.review_checkpoint)

        report = anyio.run(check_config)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print_check(report)
        if not report["ok"]:
            raise SystemExit(1)
    if args.command == "mcp":
        import anyio

        from .server import serve

        anyio.run(serve, args.db, args.agent)
    if args.command == "review-mcp":
        import anyio

        from .server import serve_review

        anyio.run(serve_review, args.db, args.agent)
    if args.command == "measure":
        from .measure import measure

        print(json.dumps(measure(), indent=2))
    if args.command == "replay":
        from .replay import replay

        print(json.dumps(replay(args.db, args.savant), indent=2))
    if args.command == "dashboard":
        from .dashboard import run

        run(args.port, args.db)


if __name__ == "__main__":
    main()
