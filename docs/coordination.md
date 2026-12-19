# Coordination reference

See the [local setup guide](../README.md#connect-local-agents) to connect your MCP hosts.

## Host setup and troubleshooting

Run `uv run svvarm check --json /path/to/project` for machine-readable connection diagnostics. The check starts the Codex and Antigravity stdio launchers, lists their tools and verifies the resolved database and agent names. It reports missing or disabled entries, tool filters, startup failures and mismatched databases. It may initialize an empty project database. Failed checks exit with status 1.

Host sessions apply their own trust, sign-in and tool permissions. In a headless run, scope approvals to the Svvarm tools the task needs. Codex supports per-tool `approval_mode`. Antigravity accepts `permissions.allow` entries such as `mcp(svvarm/get_briefing)`. [Codex configuration](https://learn.chatgpt.com/docs/config-file/config-reference) · [Antigravity permissions](https://antigravity.google/docs/permissions/)

Other stdio clients can run `svvarm mcp --agent reviewer --db /absolute/project/.svvarm/memory.sqlite`. Use a unique name for each concurrent worker and the same name after a restart to recover its inbox. Regenerate launcher entries after moving the project or Python environment.

The dashboard refreshes project activity every two seconds and shows up to 100 active alerts, unread first. Memory search returns the most recent 60 matching events. The Benchmark tab shows the saved synthetic trial. The HTTP API is read-only.

Use one database per project on a trusted, single-user machine. The SQLite file is unencrypted. All connected agents may read project memory. Agent names identify participants in that trusted group. Keep private transcripts, personal data and secrets out of shared messages. Review cited discoveries before acting.

## Coordination protocol

| Tool | What the agent does |
| --- | --- |
| `get_briefing` | Search shared memory by literal `query`, exact `topic` or `scope`. Page with `before` and `limit` up to 40. Use `include_closed` to see retired events. |
| `focus_briefing` | Rank evidence for an owned active intent with an optional `budget`. |
| `save_checkpoint` | Store an objective, verified progress event IDs, open obligations, failed attempt IDs and an optional inbox cursor. |
| `resume_checkpoint` | Recover your latest or a specific checkpoint and the changes since it was saved. |
| `record_outcome` | Mark an owned alert useful, irrelevant or resolved independently of acknowledging it. |
| `announce_intent` | Publish a plan with `topic` and `body`. Optionally add an objective, resources, dependencies, assumptions, checks, scope, unit and evidence. |
| `publish_discovery` | Publish a `topic` and `body` with optional `evidence` and producer `unit`. |
| `publish_memory` | Record an evidenced decision, constraint, failed approach or verified fix. |
| `link_topics` | Declare that `upstream` feeds `topic` without conversion. Include `body` and optional `evidence`. |
| `get_alert` | Read the oldest unread alert or a specific owned `alert` and its ordered evidence. A read never acknowledges it. |
| `get_event` | Read the cited `event` even after closure. |
| `check_inbox` | Return up to 20 unread alerts, optionally waiting up to 30 seconds using `wait_seconds`. |
| `acknowledge` | Mark an `alert` for the current identity handled. |
| `close_event` | Retire an owned `event` and invalidate alerts that used it. Publish a replacement to revise it. |

The general memory and inbox tools include the caller's unread inbox by default. Pass an optional `cursor` for incremental updates. Bundle and recovery tools return their requested data directly. Hosts supporting [MCP resource subscriptions](https://modelcontextprotocol.io/specification/2025-06-18/server/resources) can subscribe to `svvarm://local/inbox`. The server checks for changes every 250 ms while subscribed. A notification tells the host to reread the resource. Hosts decide when to surface changes. Agents without subscriptions should check at milestones. An idle model may need another turn to react.

Each MCP process has a fixed agent name. SQLite serializes writes and commits each event with its alerts. Repeating an identical active event reuses its ID. Topics are case-insensitive exact keys. Discovery routing follows unchanged links upstream, guards against cycles and cites a path. When both sides give units, matching strings suppress a warning and different strings trigger one. Use consistent case and spelling. General discoveries from peers route by topic. Monitor citations before acting. No automatic code changes, task cancellation, agent spawning or semantic matching of unrelated topics occurs.

### Record a decision and explain a failure

Use `publish_memory` for a `decision`, `constraint`, `failed_approach` or `verified_fix`. Supply a nonblank evidence reference. A failed approach also requires a reason. The publishing agent is responsible for checking the evidence. Svvarm stores references without opening files or running tests.

For example, Claude can publish this failed approach.

```json
{
  "kind": "failed_approach",
  "topic": "paper/width",
  "scope": "stable",
  "body": "Rounded the width before scaling.",
  "reason": "Fractional widths disappeared on the preview.",
  "assumptions": {"layout": "v2"},
  "evidence": "tests/test_width.py:42"
}
```

Codex can then call `announce_intent` with the following plan. Only `topic` and `body` are required.

```json
{
  "topic": "preview",
  "body": "Update the preview renderer.",
  "objective": "Preserve fractional widths.",
  "resources": ["src/preview.py"],
  "dependencies": ["paper/width"],
  "assumptions": {"layout": "v2"},
  "completion_checks": ["Run fractional width regression tests"],
  "scope": "stable"
}
```

Codex gets a warning through the declared dependency in either arrival order. The evidence bundle includes the failed approach, its reason and the plan. Claude can use `get_briefing` with `{"topic":"preview","scope":"stable"}` to see the plan's owner and outstanding checks.

- **Resources** are exact, case-sensitive file paths or identifiers for work that may conflict. Use consistent project-relative paths. When both plans list resources, the agents get an overlap warning only for shared resources, even across different topics. If either list is absent or empty, the same topic triggers a warning. Two different explicit scopes separate the plans.
- **Dependencies** are topic IDs. They carry advice and discoveries upstream of the declared dependency to the plan. Unit comparisons apply only on the plan's own topic and unchanged forwarding links.
- **Scope** is a case-insensitive identifier, such as a branch or deployment name. Unscoped facts apply globally. A scoped fact routes to matching plans only. Briefings filtered by scope include global records. An unfiltered search spans all scopes. Scope is a relevance filter and provides no access control.
- **Assumptions** are exact, case-sensitive string pairs. A conflicting value suppresses the associated advice. An unknown value prompts the agent to check assumptions. Search keeps the historical context available. Up to 12 items per list or map and 8,192 bytes of structured details are supported.

### Revise a record without losing its history

Pass the previous event ID as `supersedes` on `announce_intent`, `publish_discovery` or `publish_memory`. For example, to replace failed approach 17 with a verified fix, the original author can publish the following memory.

```json
{
  "kind": "verified_fix",
  "topic": "paper/width",
  "scope": "stable",
  "body": "Round once after scaling.",
  "evidence": "tests/test_width.py:42 passed",
  "supersedes": 17
}
```

Revisions must target the caller's active record in the same topic and scope. Plans replace plans. Facts can replace other facts. To update a forwarding link, close it and publish another. A single transaction retires the old record, invalidates its alerts and routes the replacement. If two revisions race, only one can replace the original. Retiring the successor leaves its predecessor retired.

Current briefings omit retired records. Use `get_event` or `include_closed` to follow `supersedes` and `superseded_by` in either direction. The dashboard's Memory tab shows the audit history. The name of the publishing MCP process identifies the owner.

### Upgrade an existing project

Restart all Svvarm processes on the same build so every reader understands structured records. Opening a database upgrades it automatically under a SQLite write lock. Schema version 1 establishes the existing tables and change journal. Version 2 adds optional event details and revision links. Versions 3 and 4 add checkpoints and intervention provenance. Failed upgrades roll back together with the version marker. Opening a newer unsupported version fails. Old event IDs, links, owners, acknowledgements and existing cursors are preserved.

### Checkpoint an agent's work

Use `focus_briefing` on the latest active intent or supply an owned intent ID. Its default budget is 800 tokens over indented JSON. The budget accepts 192–4,096. If the vocabulary cache is absent, Svvarm uses an offline UTF-8 byte bound. The response includes each selected item's relevance, citation ID and an omitted count. Get full records with `get_event`. The response excludes transport and tool definitions from its budget.

Before a restart, call `save_checkpoint` with `objective`, `progress` and `failed_attempts` as evidence ID lists, and `obligations` as a list of outstanding work. Supply the last applied `cursor` when available. After restart, use the same agent name and call `resume_checkpoint`. The tool returns saved work, current completion checks, retired evidence, a scoped briefing for events since the checkpoint and the saved inbox cursor. Resume polling from that cursor to process alert withdrawals. A retired plan with no successor prompts the agent to confirm ownership.

The [evaluation report](evaluation.md) includes the measured recovery, six-strategy semantic comparison, live milestone simulation and paired controlled-reset coding trials.

### Read only what changed

Call `check_inbox` with `{"cursor":0}` to start. An example response for one new alert follows.

```json
{
  "agent": "codex",
  "changes": [{"cursor": 7, "alert": 3, "kind": "new"}],
  "cursor": 7,
  "more": false
}
```

1. Apply changes in order. A `new` notice gives the alert ID. Use `get_alert` with `{"alert":3}` to retrieve it. Remove handled or obsolete work on `acknowledged` or `invalidated`. A notice records a past transition, so a later change can already have retired the alert.
2. Persist the last applied cursor per project and agent. Pass it on the next call, including after a restart. Drain pages of up to 20 changes while `more` is true. Gaps are normal because the sequence is shared across agents. Retrying the same read replays transitions after that cursor. Deduplicate by cursor. A read never consumes changes for another client.
3. When caught up, `check_inbox` with `{"cursor":7,"wait_seconds":10}` waits for a newer transition. Unchanged reads have an empty `changes` array and no alert bodies. Omit the cursor to see current unread alerts at any time. Use `acknowledge` explicitly after review.

Opening a v0.1 database adds an append-only change journal and seeds it once with existing unread alerts. Historical transitions before the upgrade are unavailable. The journal stores IDs, recipients and transition types. It is retained with the local database.

### Read evidence in pages

Call `get_alert` without arguments for the oldest unread alert. An empty queue returns a null `alert`. An explicit alert ID can also retrieve an acknowledged alert while it remains active. Each page reads one SQLite snapshot. The returned `alert.refs` lists only the citations on that page, in the same order as `evidence`.

The default page holds up to 10 whole records and 16,384 bytes of indented JSON. Set `limit` from 1 to 20 and `max_bytes` from 512 to 131,072. If `next_offset` is non-null, pass the original alert ID and that offset, for example `{"alert":3,"offset":2}`. A record too large for the page produces an error with the required byte count. If an alert is invalidated between pages, discard the earlier pages and refresh the inbox.

### Measure the context cost

Run `uv run svvarm measure` for the [saved comparison](../results/context-6000-37.json). The command creates a temporary synthetic database, checks all 12 routes and compares the exact records returned to each recipient. It requires the cached cl100k_base vocabulary. If it is missing, run `uv run svvarm benchmark` once with network access to populate the cache. Neither command requests model inference.

| Operation | Tool calls | Median estimated tokens | p95 |
| --- | ---: | ---: | ---: |
| Inbox and three separate evidence reads | 4 | 717 | 732 |
| Oldest unread alert with evidence | 1 | 407 | 412 |
| Initial change read and alert by ID | 2 | 463 | 469 |
| Three unchanged inbox polls | 3 | 303 | 312 |
| Three unchanged incremental polls | 3 | 88.5 | 90 |

The bundled review saved 43.24% of the median response tokens on this fixture. Estimates count one copy of each result serialized with `json.dumps(result, indent=2)` and use nearest-rank p95. Tool definitions, request arguments, transport framing and host-specific duplication are outside those totals. The report estimates tool definitions separately. Hosts may include them in context, so savings on a short session can be smaller. Actual host usage and compaction frequency remain unmeasured.
