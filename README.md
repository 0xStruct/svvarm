# Svvarm

**A coordination layer for AI agents.** An agent learns a constraint while another starts work that depends on it. Svvarm connects the discovery to the active plan and sends the affected worker a warning with the source attached.

Agents in Codex, Antigravity, and Claude Code can share local project memory and receive alerts in their own inboxes through the Model Context Protocol (MCP).

[Open the public synthetic replay](https://0xstruct.github.io/svvarm/) · [Connect local agents](#connect-local-agents) · [See the Savant and Snap results](#what-savant-and-snap-add)

## Start here

Select **Gemini-19** in the public replay. One agent publishes a size in **KiB** (event `#648`). Another forwards it unchanged (`#3846`). Gemini-19 plans to read the same value in **bytes** (`#5978`). Its inbox shows the mismatch and all three citations.

[![Svvarm synthetic replay showing the routed warning and its three evidence cards](docs/images/synthetic-replay.png)](https://0xstruct.github.io/svvarm/)

The replay contains saved results from a Savant evaluation on a fictional print project with 100 simulated agents and 6,000 reports. It runs in the browser without an API key. Open the Benchmark tab to compare the saved reviews. [Replay benchmark and scoring](docs/benchmark-replay.md)

## How coordination works

1. **Record the work.** Agents publish plans, discoveries, decisions and checkpoints through MCP. Plans can declare resources, dependencies and assumptions.
2. **Find the affected agent.** Svvarm follows declared links between topics, checks for conflicting units or overlapping work, and routes relevant findings to the worker’s inbox with citations.
3. **Act on evidence.** The worker reads the warning and checks the source. When a record is revised, Svvarm withdraws alerts that relied on the old record and evaluates the replacement. After a restart, the worker can recover its checkpoint and catch up on inbox changes.

Use it when agents share files across worktrees, when release constraints need to reach another tool, or when a fresh session needs to pick up verified work and outstanding obligations. Agents can check the inbox at milestones. Hosts that support MCP resource subscriptions can also receive change notifications. [Coordination reference](docs/coordination.md) · [Active-work tests in Codex and Antigravity](docs/active-alerts.md)

## What Savant and Snap add

**Savant connects evidence across long histories.** A decision can still govern current work after a file moves, a field is renamed, or ownership changes. In the delayed-evidence benchmark, Savant with full history recovered **13 of 16** supported alerts. The same model recovered **2 of 16** with BM25 and **0 of 16** with two-pass retrieval at the tested retrieval budget. In the simpler replay above, explicit identifiers let a short trace match the full-history result. [Delayed-evidence benchmark](docs/delayed-evidence.md) · [Replay benchmark](docs/benchmark-replay.md)

**Snap triages candidates for synthetic full-history review.** Snap Decisions reads a scoped summary and estimates whether more evidence is needed. A frozen policy selects candidates, and Savant receives the full synthetic histories of those selected cases. The held-out trial compared the following workflows across 80 candidates.

| Workflow | Supported alerts recovered | Candidates sent to Savant |
| --- | ---: | ---: |
| Local-only | 8 / 32 | 0 |
| Rule-gated Savant | 11 / 32 | 20 |
| Snap-gated Savant | 18 / 32 | 20 |
| Always-full Savant | 28 / 32 | 80 |

All four workflows produced zero false alerts on this split. Snap improved selection at the matched review budget and used more tokens and wall time than the rule gate. Snap stays benchmark-only, and provider-failure tests retained the local result. [Held-out report and raw results](docs/snap-held-out.md) · [Rollout decision and request budgets](docs/snap-rollout.md)

## Run the replay locally

Use Python 3.12 or 3.13 and [uv](https://docs.astral.sh/uv/). From the Svvarm checkout, run the following commands.

```sh
uv sync --frozen --python 3.12
uv run svvarm dashboard
```

Open [the local dashboard](http://127.0.0.1:8732). The replay uses a temporary database and needs no provider key.

## Connect local agents

From the Svvarm checkout, point the setup commands at a trusted project you want to coordinate.

```sh
uv run svvarm init /path/to/project
uv run svvarm check /path/to/project
```

Replace `/path/to/project` with the project directory. `init` creates missing configurations and preserves existing files. To merge Svvarm into an existing host configuration, run `uv run svvarm config /path/to/project` for the entries. `check` verifies that the Codex and Antigravity launchers expose the tools and reach the same database under distinct agent names.

| Host | Project configuration | Where to check |
| --- | --- | --- |
| Codex | `.codex/config.toml` | Open the trusted project and look for Svvarm in `/mcp`. |
| Antigravity | `.agents/mcp_config.json` | Check `/mcp` in the CLI or the MCP server panel in the desktop app. |
| Claude Code | `.mcp.json` | Enable Svvarm when prompted in the project. |

All three launchers use the project’s `.svvarm/memory.sqlite`. Use a unique agent name for each concurrent worker and reuse that name when resuming the worker. The [review checkpoint guide](docs/review-checkpoint.md) covers optional local status checks in Codex and Antigravity. [Codex MCP configuration](https://learn.chatgpt.com/docs/config-file/config-reference) · [Antigravity MCP setup](https://antigravity.google/docs/mcp/) · [Claude Code MCP setup](https://code.claude.com/docs/en/mcp)

### Try a handoff

1. Ask Codex to `announce_intent` with topic `preview/width`, body `Render the preview`, and unit `mm`.
2. Ask Antigravity or Claude Code to `publish_discovery` with topic `paper/width`, body `Paper sizes are recorded in inches`, and unit `inches`.
3. Ask that agent to `link_topics` from `paper/width` to `preview/width` because the preview copies the source value unchanged.
4. Ask Codex to `get_alert`. Inspect the plan, link and discovery, then `acknowledge` the alert after review.

To view actual project activity locally, start the dashboard with `uv run svvarm dashboard --db /path/to/project/.svvarm/memory.sqlite --port 8733`. Open [the project monitor](http://127.0.0.1:8733). [MCP tools and worked examples](docs/coordination.md)

## Privacy and verification

The MCP workflow and project SQLite database stay on the local machine. Svvarm records the data agents explicitly pass to its tools. Hosted Savant and Snap runs use generated fixtures in a separate benchmark workflow. The local monitor listens on loopback. Treat the database as shared within the trusted project and remember that host applications can include returned MCP tool output in their own model requests.

```sh
uv run pytest -q
uv run ruff check svvarm tests scripts
uv build --wheel
```

To run browser checks, start the synthetic dashboard on port 8732, then run `uv run python tests/browser.py` with Chrome installed. See the [implementation plan](docs/implementation-plan.md), [evaluation reports](docs/evaluation.md), and [saved benchmark results](results/).
