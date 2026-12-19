# Phase 7.6 · Local review checkpoint

## Enable it for a workspace

```sh
uv run svvarm init --review-checkpoint /absolute/path/to/project
uv run svvarm check --review-checkpoint /absolute/path/to/project
```

These commands generate or check the `svvarm_review` launcher for Codex and the current Antigravity app. For an existing workspace, use `svvarm config --review-checkpoint /absolute/path/to/project` to see the entries. To give a host status-only access, use the review entry in place of that workspace's full Svvarm MCP entry. Point the two launchers at the same existing local database and use the agent names that own the corresponding plans. The connection check verifies the tool catalog and configured paths. A checkpoint call verifies database access.

Ask the host to call `svvarm_review.review_checkpoint` before acting on a pending unit contract or after a revision, restart, or outage. An optional `intent` selects an owned intent and follows its revisions. Omitting it selects the caller's newest active intent. The return value contains only `status` and `intent`. The separate launcher provides one tool and exposes no evidence-reading tools or resources. Its SQLite reads use a single read-only snapshot.

| State | Meaning |
| --- | --- |
| `warning` | The current linked source establishes a unit mismatch. |
| `gap` | The declared contract lacks a usable source or has an ambiguous, cyclic or overlong link chain. |
| `clear` | The current linked source matches the declared unit. |
| `no_contract` | The selected intent has no declared unit. |
| `no_active_intent` | The selected lineage has no active plan owned by this agent. |
| `unavailable` | The database could not be read. |

For a warning or gap, inspect the evidence locally with `svvarm review-intent --db /absolute/path/to/memory.sqlite --agent AGENT --intent ID`. If the checkpoint is unavailable, pause the affected action pending a fresh check. The host makes an explicit call and reports the result. Each pilot prompt asked the host to pause on a warning, gap or unavailable result.

## Synthetic host trial

Both Codex CLI `0.179.0-alpha.5.1` and Antigravity desktop `2.42.0` called the tool with the original intent ID throughout. The hosts reported all ten expected results. The revision replaced the source and intent. The next step retired the revised source while leaving the plan and its link active.

| Check | Codex CLI | Antigravity desktop |
| --- | --- | --- |
| Initial unit mismatch | `warning`, intent 3 | `warning`, intent 3 |
| Source and intent revised | `clear`, intent 5 | `clear`, intent 5 |
| Source retired, fresh conversation and MCP process | `gap`, intent 5 | `gap`, intent 5 |
| Database temporarily unavailable | `unavailable`, null intent | `unavailable`, null intent |
| Database restored | `gap`, intent 5 | `gap`, intent 5 |

Codex used a fresh ephemeral CLI run for each step. Its first attempt requested an interactive MCP approval, which `codex exec` could not collect. The retry set `approval_mode = "approve"` for the one fixture tool through a per-invocation override. The generated configuration leaves approval to the host. [Codex configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference)

Antigravity's first conversation reported the tool unavailable. A new conversation explicitly named the eager tool and reached the one-time approval prompt. After the disposable MCP child was stopped, another fresh conversation still could not invoke it. Reloading just the disposable workspace entry started a replacement child. A fresh conversation then returned the gap and its next two calls observed the outage and restoration in that same conversation. [Antigravity MCP loading and permissions](https://antigravity.google/docs/mcp/)

The host trials used generated prompts and a synthetic database. The MCP subprocess blocked hostname lookups and outbound IP connections, and a deliberate lookup failed in every subprocess that performed a check. Both hosts used their normal model connection for the synthetic prompts and the two-field tool results. No actual session records were opened for the trials. Unit tests placed private canaries in source, link and intent fields and verified that they stayed out of the MCP responses. [Sanitized host results](../results/review-checkpoint-hosts.json)

## Reproduce

```sh
uv run python scripts/review_checkpoint_pilot.py prepare .local/checkpoint-pilot
uv run pytest -q tests/test_review_checkpoint.py
```

Open the generated workspace for each host. Ask it to call `svvarm_review` tool `review_checkpoint` with `{"intent":3}` and report the two returned fields. In Antigravity the eager name is `mcp_svvarm_review_review_checkpoint`. Approve only the named tool when requested. In a noninteractive Codex trial with the fixture launcher enabled, the tested override is `-c 'mcp_servers.svvarm_review.tools.review_checkpoint.approval_mode="approve"'`.

Run `uv run python scripts/review_checkpoint_pilot.py transition .local/checkpoint-pilot/antigravity ACTION` between calls. Substitute `codex` when testing that host. Use `revise`, `gap`, `outage`, then `restore`. Open a fresh conversation for the first gap check. Use `reload` on the Antigravity fixture if the stopped child needs to be relaunched. The fixture writes an audit file with only process IDs, probe outcomes, requested IDs and returned statuses.
