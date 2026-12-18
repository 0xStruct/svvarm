"""Generate opt-in project configs for the installed Python environment."""

import json
import sys
from pathlib import Path


def configs(project):
    db = Path(project).resolve() / ".svvarm" / "memory.sqlite"

    def args(agent):
        return ["-I", "-m", "svvarm.cli", "mcp", "--agent", agent, "--db", str(db)]

    return {
        ".codex/config.toml": "[mcp_servers.svvarm]\ncommand = "
        + json.dumps(sys.executable)
        + "\nargs = "
        + json.dumps(args("codex"))
        + "\n",
        ".mcp.json": json.dumps(
            {
                "mcpServers": {
                    "svvarm": {
                        "type": "stdio",
                        "command": sys.executable,
                        "args": args("claude"),
                    }
                }
            },
            indent=2,
        )
        + "\n",
    }


def init(project):
    folder = Path(project).resolve()
    if not folder.is_dir():
        raise SystemExit("Choose an existing project directory.")
    files = configs(folder)
    if any((folder / name).exists() for name in files):
        raise SystemExit(
            "Existing MCP configuration found. Merge the entries from svvarm config manually."
        )
    private = folder / ".svvarm"
    private.mkdir(mode=0o700, exist_ok=True)
    if not (private / ".gitignore").exists():
        (private / ".gitignore").write_text("*\n")
    for name, body in files.items():
        path = folder / name
        path.parent.mkdir(exist_ok=True)
        with path.open("x") as f:
            f.write(body)
        print(path)
