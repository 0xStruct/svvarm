"""Generate project-local MCP configuration and verify local launchers."""

import json
import os
import sys
import tomllib
from pathlib import Path
from tempfile import TemporaryFile

import anyio
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import McpError

from .records import identifier
from .server import CONNECTION, REVIEW_SERVER, REVIEW_TOOL

CODEX = ".codex/config.toml"
CLAUDE = ".mcp.json"
ANTIGRAVITY = ".agents/mcp_config.json"
HOST_CONFIGS = {"Codex": CODEX, "Antigravity": ANTIGRAVITY}
REQUIRED_TOOLS = {
    "publish_memory",
    "announce_intent",
    "check_inbox",
    "get_alert",
    "get_briefing",
    "resume_checkpoint",
    "save_checkpoint",
}


def configs(project, *, review_checkpoint=False):
    db = Path(project).resolve() / ".svvarm" / "memory.sqlite"

    def args(agent):
        command = "review-mcp" if review_checkpoint else "mcp"
        return ["-I", "-m", "svvarm.cli", command, "--agent", agent, "--db", str(db)]

    name = REVIEW_SERVER if review_checkpoint else "svvarm"

    def json_config(agent, **settings):
        server = {"command": sys.executable, "args": args(agent), **settings}
        return json.dumps({"mcpServers": {name: server}}, indent=2) + "\n"

    configs = {
        CODEX: f"[mcp_servers.{name}]\ncommand = "
        + json.dumps(sys.executable, ensure_ascii=False)
        + "\nargs = "
        + json.dumps(args("codex"), ensure_ascii=False)
        + "\n",
    }
    if review_checkpoint:
        configs[ANTIGRAVITY] = json_config(
            "antigravity", tools={REVIEW_TOOL: {"eager": True}}
        )
    else:
        configs[CLAUDE] = json_config("claude", type="stdio")
        configs[ANTIGRAVITY] = json_config("antigravity")
    return configs


def present(path):
    return path.exists() or path.is_symlink()


def init(project, *, review_checkpoint=False):
    folder = Path(project).resolve()
    if not folder.is_dir():
        raise SystemExit("Choose an existing project directory.")
    files = configs(folder, review_checkpoint=review_checkpoint)
    config_command = (
        "svvarm config --review-checkpoint" if review_checkpoint else "svvarm config"
    )
    private = folder / ".svvarm"
    targets = [private / ".gitignore", *(folder / name for name in files)]
    for path in targets:
        if not path.parent.resolve().is_relative_to(folder):
            raise SystemExit(
                f"Config directory points outside the project: {path.parent}"
            )
    private.mkdir(mode=0o700, exist_ok=True)
    for path, body in zip(targets, ["*\n", *files.values()], strict=True):
        if present(path):
            if path.parent != private:
                print(
                    f"Kept {path}  (use {config_command} to see the entry for merging)"
                )
            continue
        path.parent.mkdir(exist_ok=True)
        try:
            with path.open("x") as file:
                file.write(body)
        except FileExistsError:
            print(f"Kept {path}")
        else:
            if path.parent != private:
                print(f"Created {path}")


def launcher(path, *, review_checkpoint=False):
    """Read an entry produced by init, allowing a custom agent and shared DB."""
    is_codex = path.suffix == ".toml"
    option = " --review-checkpoint" if review_checkpoint else ""
    try:
        raw = path.read_text()
        config = tomllib.loads(raw) if is_codex else json.loads(raw)
    except FileNotFoundError:
        raise ValueError(
            f"Config missing. Run svvarm init{option} in the project."
        ) from None
    except (OSError, ValueError):
        raise ValueError("Config unreadable or invalid. Check its syntax.") from None
    table = (
        config.get("mcp_servers" if is_codex else "mcpServers")
        if isinstance(config, dict)
        else None
    )
    name = REVIEW_SERVER if review_checkpoint else "svvarm"
    entry = table.get(name) if isinstance(table, dict) else None
    if not isinstance(entry, dict):
        raise TypeError(
            f"Svvarm entry missing. Merge the snippet from svvarm config{option}."
        )
    if entry.get("enabled") is False or entry.get("disabled") is True:
        raise ValueError("The Svvarm MCP server is disabled in this config.")
    allow_key, deny_key = (
        ("enabled_tools", "disabled_tools")
        if is_codex
        else ("enabledTools", "disabledTools")
    )
    allowed = entry.get(allow_key)
    denied = entry.get(deny_key, [])
    for names in (allowed, denied):
        if names is not None and (
            not isinstance(names, list)
            or not all(isinstance(name, str) for name in names)
        ):
            raise ValueError("Invalid tool filter in the Svvarm entry.")
    required = {REVIEW_TOOL} if review_checkpoint else REQUIRED_TOOLS
    restricted = required & set(denied or [])
    if allowed is not None and (is_codex or allowed):
        restricted |= required - set(allowed)
    if restricted:
        raise ValueError(
            "Required tools hidden by host filters: " + ", ".join(sorted(restricted))
        )
    args = entry.get("args")
    if (
        not isinstance(args, list)
        or len(args) != 8
        or not all(isinstance(arg, str) and "\0" not in arg for arg in args)
        or args[:5]
        != [
            "-I",
            "-m",
            "svvarm.cli",
            "review-mcp" if review_checkpoint else "mcp",
            "--agent",
        ]
        or args[6] != "--db"
        or any(entry.get(key) for key in ("url", "serverUrl", "httpUrl"))
        or entry.get("type", "stdio") != "stdio"
    ):
        raise ValueError("Use the local stdio launcher from svvarm config.")
    try:
        identifier(args[5])
    except ValueError:
        raise ValueError("Invalid agent name in the Svvarm entry.") from None
    if not Path(args[7]).is_absolute():
        raise ValueError("Use an absolute --db path in the Svvarm entry.")
    command = entry.get("command")
    if (
        not isinstance(command, str)
        or "\0" in command
        or not Path(command).is_absolute()
        or not Path(command).is_file()
        or not os.access(command, os.X_OK)
    ):
        raise ValueError(
            "Python launcher missing or not executable. Update the command using svvarm config."
        )
    return command, args


async def probe(root, command, args, *, review_checkpoint=False):
    params = StdioServerParameters(command=command, args=args, cwd=root)
    # Avoid forwarding child diagnostics or any project data to the report.
    with TemporaryFile(mode="w+") as stderr:
        with anyio.fail_after(10):
            async with (
                stdio_client(params, errlog=stderr) as streams,
                ClientSession(*streams) as session,
            ):
                info = await session.initialize()
                if info.serverInfo.name != (
                    REVIEW_SERVER if review_checkpoint else "svvarm"
                ):
                    raise ValueError("The launcher did not start Svvarm.")
                tools = {tool.name for tool in (await session.list_tools()).tools}
                if review_checkpoint:
                    if tools != {REVIEW_TOOL}:
                        raise ValueError(
                            "The review launcher must expose only the review checkpoint."
                        )
                    # This endpoint exposes no connection resource or database path.
                    return {"agent": args[5], "database": str(Path(args[7]).resolve())}
                if not REQUIRED_TOOLS <= tools:
                    raise ValueError(
                        "Required Svvarm tools are missing. Update the installation."
                    )
                result = await session.read_resource(CONNECTION)
                contents = result.contents
                if len(contents) != 1 or not isinstance(
                    contents[0], types.TextResourceContents
                ):
                    raise ValueError("Invalid Svvarm connection response.")
                state = json.loads(contents[0].text)
                if state != {
                    "agent": args[5],
                    "database": str(Path(args[7]).resolve()),
                }:
                    raise ValueError(
                        "The running server reported a different agent or database."
                    )
                return state


async def check(project, *, review_checkpoint=False):
    root = Path(project).resolve()
    rows = []
    for host, name in HOST_CONFIGS.items():
        row = {"host": host, "config": name}
        try:
            command, args = launcher(root / name, review_checkpoint=review_checkpoint)
        except (TypeError, ValueError) as exc:
            row.update(status="error", message=str(exc))
        else:
            try:
                row.update(
                    await probe(
                        root, command, args, review_checkpoint=review_checkpoint
                    ),
                    status="ok",
                )
            except TimeoutError:
                row.update(status="error", message="The local MCP server timed out.")
            except (ExceptionGroup, McpError, OSError, ValueError):
                row.update(
                    status="error",
                    message="MCP startup or handshake failed. Check the launcher, installed Svvarm version and database permissions.",
                )
        rows.append(row)
    ready = all(row["status"] == "ok" for row in rows)
    same_database = ready and rows[0]["database"] == rows[1]["database"]
    distinct_agents = ready and rows[0]["agent"] != rows[1]["agent"]
    result = {
        "ok": same_database and distinct_agents,
        "same_database": same_database,
        "distinct_agents": distinct_agents,
        "hosts": rows,
    }
    if review_checkpoint:
        result["mode"] = "review_checkpoint"
    return result


def print_check(report):
    review_only = report.get("mode") == "review_checkpoint"
    for row in report["hosts"]:
        host = row["host"]
        if row["status"] == "ok":
            if review_only:
                print(
                    f"{host}  launcher connected as {row['agent']} · configured database {row['database']}"
                )
            else:
                print(f"{host}  connected as {row['agent']} using {row['database']}")
        else:
            print(f"{host}  {row['config']}  {row['message']}")
    if all(row["status"] == "ok" for row in report["hosts"]):
        print(
            (
                "Both launchers target the same database."
                if review_only
                else "Both launchers share a database."
            )
            if report["same_database"]
            else "Set the same --db path in both host configs."
        )
        if not report["distinct_agents"]:
            print("Give the two hosts distinct --agent names.")
        if report["ok"]:
            print(
                "For in-host verification, trust the project and check the Svvarm entry in each host's MCP list."
            )
            print("Host sign-in and tool approvals are checked inside each host.")
